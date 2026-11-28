"""Backups: snapshots of the running setup, kept in one place or in several.

A backup is a folder named for when it was taken, laid out exactly as the data folder is:

    db.sqlite3      the database: every building, room, device, cable, wall jack, person, model, login
                    (but not who is logged in at the moment: see take)
    media/          the pictures: tracing images, photos, pictures of models, the logo
    files/          the files kept to be downloaded: drivers, installers, firmware, devices' configurations
    hosting.json    the settings: the place's (how it looks, who may log in and how, files' access, its time
                    zone, how it backs up) and this machine's (port, names, https, updates, backup locations)
    geneseeer.log   the activity log, and downloads.log beside it (files downloaded)
    backup.json     when it was taken, why, by which version, and what it holds

The database is always in it. The Backups page says which of the rest are (all of them, to begin with: pictures and
files go together, as what was uploaded). Copied back over an empty data folder, a backup *is* the setup as it was; a restore puts back
what was recorded, the pictures and the place's settings, and this machine's settings only when asked (restore). The
log here goes on: a backup's stays in it, but on a copy nobody has set up yet, which takes it in before its own
(take_logs).

A picture or a file is never copied twice within a place: every backup after the first shares those that have not
changed with the one before it (hard links), so a folder is whole to look at and costs only what is new. (Neither
ever changes under its name: a new one is kept under a new name.)

Where: the data folder's backups/ is always one place. Any number of others can be added on the Backups page
(another disk, a network share connected to this machine), and every backup then goes to all of them. Each place
keeps its own. Taken on a schedule, by hand, before an update that converts the data, and always just before a
restore, a building replaced from a map file and an import of contacts: the way back from each of these three, which
holds the pictures and files whatever the others hold (WAY_BACK).

Sealed: every backup this server makes carries its seal (in backup.json), made with its secret key, over the
backup's name, what it says of itself, and its database and settings. One in another place is believed to be this
server's only if its seal holds: one put there by anyone else, or changed since, is "not sealed by this server" on
the page, is never restored with its settings, and its restore says so first. (One in the data folder is as much
the server's as the data folder itself; one uploaded is from elsewhere, whatever it says.)
"""
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor, TimeoutError as TookTooLong
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.db.models import FileField
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from config import VERSION, hosting, web

from .models import KEPT_NAME

MOST_SENT = 250 * 1024 * 1024       # the largest backup that can be sent through the browser to be restored (a larger one: geneseeer restore FILE)
MOST_SAID = f'{MOST_SENT // 1024 ** 2} MB'
TOO_LARGE = f'This file is too large to send through the browser ({MOST_SAID} maximum). Copy it to the server and run: ./geneseeer restore FILE'

NAME = re.compile(r'^geneseeer-\d{8}-\d{6}(-[a-z-]+)?$')
WHY = {'': 'Scheduled', '-manual': 'Manual', '-before-restore': 'Before restore', '-before-replace': 'Before replacing a building',
       '-before-import': 'Before an import', '-before-update': 'Before update', '-uploaded': 'Uploaded'}
HOLDS = {'pictures': 'Pictures and files', 'settings': 'Settings', 'log': 'Activity log'}      # besides the database, which always is
# A backup that is the way back from something (a restore, a building replaced from a map file, an import of contacts)
# holds what going back takes, whatever the Backups page says backups hold: the pictures and files, and before a restore
# the settings too. In the data folder that costs nothing: a backup shares the files that are there already (share). The
# other places are given such a backup with what the page says and no more (copy_to): there, every picture and file
# would be copied whole each time.
WAY_BACK = {'before-restore': ('pictures', 'settings'), 'before-replace': ('pictures',), 'before-import': ('pictures',)}
# How backups are kept (how often, how many, what they hold, where): settings of the backups there are now, not of the data a backup holds. A
# restore leaves them as they are, with server settings or without: put back, a smaller number kept would delete the backups taken since, at once.
BACKUPS_AS_THEY_ARE = ('backup_hours', 'backup_keep', 'backup_holds', 'backup_places')
# Who can reach this server and whose word it takes about each visitor (Listen on, Proxy address): this server's own,
# never a restore's, with server settings or without. (A proxy address left empty is a proxy on this machine, not none:
# web.build.) Taken from a backup, either could open the server to the network, or have it believe another's word and
# no longer its own proxy's, whose logins would then be refused.
THIS_SERVERS_OWN = ('listen', 'proxy')
LISTEN_SAID = {'all': 'all addresses', 'local': 'this server only'}           # (as the Server page says them)
PICTURE = re.compile(r'^media/(models|people|underlays|photos|brand)/[^/\\]+\.(webp|png|jpe?g|gif)$', re.I)         # what a backup's pictures are called
FILE = re.compile(r'^files/' + KEPT_NAME.pattern + '$')         # and its files to download, by the names files are kept under (models.KEPT_NAME)
UPLOADED = ('media', 'files')                             # the folders of the data folder that hold what was uploaded: a backup's "pictures and files"
MARK = 'geneseeer-backups.txt'          # left in a place when it is set up: see reachable()
NOTE = ('Geneseeer backups are stored in this folder: one folder per backup, each laid out like the data folder.\n'
        'To restore one, open Geneseeer and go to Settings > Backups. To start a new server from one, copy its\n'
        'contents into the new data folder before the first run.\n'
        'Do not delete this file: Geneseeer uses it to confirm that this is the folder that was set up.\n'
        'It belongs to the copy of Geneseeer named on the next line. Another copy needs a folder of its own.\n')
log = logging.getLogger('geneseeer')
_one_at_a_time = threading.RLock()
_inside = []                            # the lock file, while a backup or restore is under way in this process
_probes = ThreadPoolExecutor(max_workers=4, thread_name_prefix='place')
_hung = {}                              # place -> when it last failed to answer at all


@contextmanager
def alone():
    """One backup or restore at a time: within this server, and between it and the geneseeer command. (A restore
    takes a backup first, and a backup is spread to the other places: those are already inside, and go ahead.)"""
    with _one_at_a_time:
        if _inside:
            yield
            return
        with open(folder() / '.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _inside.append(lock)
            try:
                yield
            finally:
                _inside.pop()


# ---------- places ----------

def folder():
    """The place that is always there: backups/ in the data folder."""
    path = hosting.DATA / 'backups'
    path.mkdir(parents=True, exist_ok=True)
    return path


def places():
    """Every place backups are kept, the data folder's own first."""
    return [folder()] + [Path(p) for p in hosting.load()['backup_places']]


def marked(place):
    """Whether a place carries this copy's note."""
    try:
        return (place / MARK).read_text().strip().endswith(hosting.installation())
    except OSError:
        return False


def reachable(place):
    """Whether a place can be used right now. One added on the page had a note left in it when it was set up,
    naming this copy. With the note missing, the folder is not the one that was set up (a share that is not
    connected shows as an empty folder), and nothing is written there. The note is looked for every time; a
    share that has stopped answering is asked in the background and given two seconds, and then left alone for a
    minute, so that looking at it never holds a page or the backups up."""
    if place == folder():
        return True
    if time.time() - _hung.get(place, 0) < 60:
        return False
    try:
        return _probes.submit(marked, place).result(timeout=2)
    except TookTooLong:
        _hung[place] = time.time()
        return False


def set_up(place):
    """Make a folder ready to keep backups in, and leave the note there. ValueError, saying why, if it cannot be."""
    try:
        if (place / MARK).is_file() and not marked(place):
            raise ValueError(f'{place} already holds the backups of another installation of Geneseeer. Each installation needs a folder of its own: '
                             'add a folder inside it, for example.')
        place.mkdir(parents=True, exist_ok=True)
        place.chmod(0o700)                      # for the account that runs Geneseeer: a backup holds the accounts and the pictures
        (place / MARK).write_text(NOTE + hosting.installation() + '\n')
        _hung.pop(place, None)
    except OSError as e:
        raise ValueError(f'Cannot store backups in {place}: {e.strerror or e}. Check that the folder exists and that the '
                         'account Geneseeer runs as can write to it.')


def is_one(found):
    try:
        return bool(NAME.match(found.name)) and (found / 'db.sqlite3').is_file()
    except OSError:                             # (one that cannot be looked into does not hide the rest)
        return False


def backups_in(place):
    """The backups in a place, oldest first."""
    try:
        return sorted(f for f in place.iterdir() if is_one(f))
    except OSError:
        return []


def taken_at(backup, said=None):
    """When a backup was taken, as a moment: as it says itself (backup.json's taken, written with its offset from UTC),
    so that it is shown right whatever time zone this copy is in now; where it does not say that, as its name says, in
    this copy's time zone. said: what it says of itself (told), where that has been read already."""
    return (told(backup) if said is None else said).get('taken') or timezone.make_aware(datetime.strptime(backup.name[10:25], '%Y%m%d-%H%M%S'))


def moment(text):
    """A time written with its offset from UTC ("2026-11-27T08:15:00-06:00"), as a moment; None for anything else (one
    with no offset, which could be in any time zone, or a year no backup was taken in: what a backup says may be anything)."""
    try:
        when = datetime.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        return None
    return when if when is not None and when.utcoffset() is not None and 1970 < when.year < 9999 else None


def json_in(path):
    """What one of a backup's JSON files says, and its bytes as they were read: (said, raw); said is None where it
    cannot be read, and raw too where it cannot be read at all. What is in a backup, or in a backup location others can
    write to, may be anything (cut short, not JSON, nested past what any reader takes): such a file is unreadable and
    says nothing, never an error that keeps the page from opening or a restore from saying so."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None, None
    try:
        return json.loads(raw), raw
    except Exception:               # (not JSON, not text, nested past what the reader takes, too large to hold: whatever it is)
        return None, raw


def told(backup):
    """What a backup says of itself (its backup.json), as far as it can be believed; nothing if it does not say."""
    said, _ = json_in(backup / 'backup.json')
    if not isinstance(said, dict):
        return {}
    return {'size': said['size'] if isinstance(said.get('size'), int) and said['size'] >= 0 else 0,
            'holds': [key for key in said['holds'] if isinstance(key, str)] if isinstance(said.get('holds'), list) else [],
            'taken': moment(said.get('taken'))}


def listing():
    """Every backup in every place that can be reached, newest first: [{'name', 'when', 'why', 'size', 'holds':
    what it holds besides the database, 'places', 'own': whether it is this server's (as restored: the first place's),
    'earlier': the beta to restore it with first, where it is an older beta's (earlier_beta), else ''}]. Newest by when
    each was taken (taken_at), not by its name: a name is the time in the zone the copy had then, and after its zone
    changes (a restore brings the place's), an earlier backup can bear a later name."""
    found = {}
    for place in places():
        for f in backups_in(place) if reachable(place) else []:
            if f.name not in found:
                said = told(f)
                found[f.name] = {'name': f.name, 'when': taken_at(f, said), 'size': said.get('size', 0),
                                 'why': WHY.get(NAME.match(f.name).group(1) or '', 'Other'),
                                 'holds': [key for key in HOLDS if key in said.get('holds', [])], 'places': [], 'own': ours(f),
                                 'earlier': LAST_BETA if earlier_beta(f) else ''}
            found[f.name]['places'].append(place)
    return sorted(found.values(), key=lambda b: (b['when'], b['name']), reverse=True)


# ---------- sealed: this server's own, as it made them ----------

SEAL = 'geneseeer.backups.seal'         # what a seal is made for, with the server's secret key (settings.SECRET_KEY)


def _digest(path):
    """A file's SHA-256, or '' where there is none."""
    if not path.is_file():
        return ''
    found = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 20):
            found.update(chunk)
    return found.hexdigest()


def _vouched(backup, said, name, settings=None):
    """What a seal vouches for: the backup's name, what it says of itself (but its seal), its database and its
    settings (settings: the settings file's contents as read to be applied, in place of the file as it stands)."""
    return json.dumps({'name': name, 'said': {key: value for key, value in said.items() if key != 'seal'}, 'database': _digest(backup / 'db.sqlite3'),
                       'settings': _digest(backup / 'hosting.json') if settings is None else hashlib.sha256(settings).hexdigest()}, sort_keys=True)


def seal(backup, name):
    """Put this server's seal on a backup it has just made (name: what it is called once made)."""
    path = backup / 'backup.json'
    said = json.loads(path.read_text())
    said['seal'] = salted_hmac(SEAL, _vouched(backup, said, name), algorithm='sha256').hexdigest()
    path.write_text(json.dumps(said, indent=1) + '\n')


_seals = {}             # backup folder -> (how its files stood, whether its seal held then): a database is read once, not at every look


def _stood(path):
    """How a file stands, to tell whether it has been changed since (any change to it, its time set back or not,
    moves its ctime): None where there is none."""
    try:
        found = os.stat(path)
    except FileNotFoundError:
        return None
    return found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns


def sealed(backup, settings=None):
    """Whether a backup carries this server's seal, and is as it was when sealed. settings: its settings file as read
    to be applied, which is then what is checked, afresh (the file could be changed between a look and its use)."""
    try:
        stood = tuple(_stood(backup / name) for name in ('backup.json', 'db.sqlite3', 'hosting.json'))
        if settings is None and _seals.get(backup, (None,))[0] == stood:
            return _seals[backup][1]
        said, _ = json_in(backup / 'backup.json')
        held = isinstance(said, dict) and isinstance(said.get('seal'), str) and constant_time_compare(
            said['seal'], salted_hmac(SEAL, _vouched(backup, said, backup.name, settings), algorithm='sha256').hexdigest())
    except Exception:                   # (one that cannot even be looked at, whatever is in it, is not this server's)
        return False
    if settings is None:
        if len(_seals) > 1000:
            _seals.clear()
        _seals[backup] = (stood, held)
    return held


def ours(backup, settings=None):
    """Whether a backup is this server's own: one in the data folder (but one uploaded, which is from elsewhere), or
    one elsewhere that carries its seal (over these settings, if given: see sealed). A folder by a name no backup has
    (one given by its path to `geneseeer restore`, renamed) is from elsewhere too: a seal is made for its backup's name."""
    named = NAME.match(backup.name)
    if not named or named.group(1) == '-uploaded':
        return False
    return backup.parent == folder() or sealed(backup, settings)


def settings_in(backup):
    """The settings a backup keeps, read once to be applied, so that what is applied is what was checked, and whether
    they are this server's own (ours: its seal over these very settings): (settings, own). (None, False) where it keeps
    none, or they cannot be read (json_in)."""
    settings, kept = json_in(backup / 'hosting.json')
    return (settings, ours(backup, kept)) if isinstance(settings, dict) else (None, False)


def chosen(backup, server=False, whoever=False):
    """What a restore puts back of a backup's settings (read once: settings_in), each as this version takes it: the
    place's always (hosting.PLACE), and with server this machine's too (hosting.MACHINE), of a backup this server
    sealed or, whoever, of any; never how backups are kept (BACKUPS_AS_THEY_ARE), nor where this server listens and whose
    word it takes (THIS_SERVERS_OWN: said, where the backup's differ). One this version does not take stays as it is
    here, and so does one of this machine's that would cut off how this server is reached now (reached): a restore never
    leaves the server where it cannot be reached. Returns them, whether this machine's are among them, and what stays as
    it is here, in words."""
    settings, own = settings_in(backup)
    if settings is None:
        return {}, False, ["Its settings could not be read, so this server's were kept." if (backup / 'hosting.json').exists()
                           else "It holds no settings, so this server's were kept."]
    machine, now, wanted, unusable, said = server and (own or whoever), hosting.load(), {}, [], []
    for key in hosting.PLACE + (hosting.MACHINE if machine else ()):
        if key in settings and key not in BACKUPS_AS_THEY_ARE + THIS_SERVERS_OWN:
            try:
                wanted[key] = hosting.clean({**now, key: settings[key]})[key]
            except Exception:           # (whatever is in it: one that cannot be taken is not)
                unusable.append(hosting.FIELDS[key][2])
                zone = settings[key] if key == 'timezone' else None         # (one this server does not know is said, with where to choose another)
                if isinstance(zone, str) and zone.isprintable() and 0 < len(zone) <= 60:
                    unusable[-1] += f': {zone} is not known on this server: choose one on Settings → Server'
    if server and not machine:
        said.append('Its server settings were not restored: it is not sealed by this server.')
    if machine:
        said += kept_own(settings, now) + reached(wanted, now)
    if unusable:
        unusable.sort(key=lambda kept: ': ' in kept)            # (one said with what to do about it, last)
        said.append(f"Some of its settings could not be used here, so this server's were kept: {', '.join(unusable)}.")
    return wanted, machine, said


def kept_own(settings, now):
    """What a restore with server settings says of this server's own (THIS_SERVERS_OWN), where a backup's differ: kept,
    with the backup's, as far as this version can read them (one it cannot is taken for none)."""
    theirs = {}
    for key in THIS_SERVERS_OWN:
        try:
            theirs[key] = hosting.clean({**now, key: settings[key]})[key]
        except Exception:
            theirs[key] = now[key]
    if all(theirs[key] == now[key] for key in THIS_SERVERS_OWN):
        return []
    return [f"Listen on and Proxy address are this server's own and were kept (the backup's: {LISTEN_SAID[theirs['listen']]}, "
            f"{theirs['proxy'] or 'a proxy on this server'}). Set them on Settings → Server if you want the backup's."]


def reached(wanted, now):
    """A backup's server settings (wanted), less whatever would cut off how this server is reached now (now: its
    settings as they stand): never a port it cannot listen on or a certificate it cannot load, which would leave it
    answering nowhere on the network, and never without an extra name it answers to now (the backup's are added to
    them). (Where it listens and whose word it takes are never a restore's at all: THIS_SERVERS_OWN.) Changes wanted in
    place, and says what was kept, and why."""
    said = []
    port = wanted.get('port', now['port'])
    if port not in (hosting.RUNNING['port'], now['port']) and (problem := hosting.port_problem(port, now['listen'])):
        del wanted['port']
        said.append(f"Its port, {port}, {problem}, so this server's port was kept.")
    if 'hosts' in wanted:
        dropped = [name for name in now['hosts'] if name not in wanted['hosts']]
        wanted['hosts'] = now['hosts'] + [name for name in wanted['hosts'] if name not in now['hosts']]
        if dropped:
            said.append(f"This server's Extra names were kept beside the backup's: {', '.join(dropped)}.")
    pair = (wanted.get('certificate', now['certificate']), wanted.get('certificate_key', now['certificate_key']))
    if any(pair) and pair != (now['certificate'], now['certificate_key']) and (problem := web.certificate_problem(*pair)):
        wanted.pop('certificate', None)
        wanted.pop('certificate_key', None)
        said.append(f"Its certificate cannot be used here ({problem}), so this server's HTTPS settings were kept.")
    return said


def find(name):
    """The backup with this name, from the first place that has it, or None. Names are checked, so nothing outside
    the places can be asked for."""
    for place in places() if NAME.match(name or '') else []:
        if reachable(place) and (place / name / 'db.sqlite3').is_file():
            return place / name
    return None


# ---------- taking, copying, thinning ----------

def new_name(why=''):
    """What a backup made now is called: named for the moment, and never a name already taken in the data folder,
    even by one from this same second."""
    when = datetime.now()
    while True:
        name = f'geneseeer-{when:%Y%m%d-%H%M%S}{"-" + why if why else ""}'
        if not any(folder().glob(name[:25] + '*')):         # (nor one still being written)
            return name
        when += timedelta(seconds=1)


def share(source, target, like=None):
    """Put a file in a backup. If the backup before it in this place has the very same file (like), or the file
    itself is on the same disk, the two share one copy; otherwise it is copied. Returns whether it was shared."""
    target.parent.mkdir(parents=True, exist_ok=True)
    for same in (like, source):
        try:
            if same and same.is_file():
                os.link(same, target)
                return True
        except OSError:
            pass
    shutil.copy2(source, target)
    return False


_cannot_share = set()           # places already said to be unable to share


def said_if_full(place, copied):
    """A place whose file system cannot share a file between two folders (some network shares) holds every picture
    again in every backup. That is worth knowing before the disk says so: said once for each place."""
    if copied and place not in _cannot_share:
        _cannot_share.add(place)
        log.warning(
            'Backups in %s hold a full copy of every picture and file each time: the file system there cannot share unchanged files between backups. '
            'Keep fewer backups there, or leave pictures and files out, if space is short.', place)


def make(place, name, why, holds, database, here=()):
    """Write one backup into a place, whole, then give it its name: a backup is never seen half-made.
    database: writes the database to the path it is given. here: what of holds it holds in the data folder alone (take)."""
    part = place / (name + '.part')
    shutil.rmtree(part, ignore_errors=True)
    try:
        part.mkdir(parents=True)
        part.chmod(0o700)
        database(part / 'db.sqlite3')
        before = next(iter(reversed(backups_in(place))), None)
        if 'pictures' in holds:
            copied = 0                              # pictures and files the backup before already had, and that could not be shared with it
            for under, folder in (('media', Path(settings.MEDIA_ROOT)), ('files', hosting.DATA / 'files')):
                for kept in folder.rglob('*') if folder.is_dir() else []:
                    if kept.is_file() and not kept.is_symlink():
                        inside = kept.relative_to(folder)
                        # Neither ever changes under a name (see models.KeptIn, models.kept_as), so the same name is the same file.
                        had = before / under / inside if before else None
                        copied += not share(kept, part / under / inside, had) and bool(had and had.is_file())
            said_if_full(place, copied)
        if 'settings' in holds:                     # as they stand, whether or not any has been changed from how it began
            (part / 'hosting.json').write_text(json.dumps(hosting.load(), indent=1) + '\n')
        if 'log' in holds:                          # the log and the older parts of it that were rolled over
            from .security import SETUP_WORD
            for kept in sorted([*hosting.DATA.glob('geneseeer.log*'), *hosting.DATA.glob('downloads.log*')]):
                # (A setup link's word, which the server's own line says while nobody can log in, is cut out, spent or
                # not: it is the way in, kept in the data folder alone, never in a backup, a location or a download.)
                said = kept.read_bytes().decode('utf-8', 'surrogateescape')
                (part / kept.name).write_bytes(SETUP_WORD.sub(r'\1…', said).encode('utf-8', 'surrogateescape'))
                shutil.copystat(kept, part / kept.name)
        describe(part, why, holds, here)
        seal(part, name)
        (part / 'db.sqlite3').chmod(0o600)
        part.replace(place / name)
    except BaseException:                           # whatever stopped it (a full disk, the server being stopped): nothing half-made is left behind
        shutil.rmtree(part, ignore_errors=True)
        raise
    return place / name


def describe(backup, why, holds, here=()):
    """Write a backup's own account of itself (backup.json): when, why, by which version and copy, and what it holds
    (here: what of that it holds in the data folder alone, as the way back from what it was taken before: WAY_BACK)."""
    files = [f for f in backup.rglob('*') if f.is_file()]
    (backup / 'backup.json').write_text(json.dumps({
        'taken': timezone.localtime().isoformat(timespec='seconds'), 'why': why or 'scheduled', 'version': VERSION, 'by': hosting.installation(),
        'holds': ['database'] + [key for key in HOLDS if key in holds], **({'here': [key for key in HOLDS if key in here]} if here else {}),
        'size': sum(f.stat().st_size for f in files), 'files': len(files)}, indent=1) + '\n')


def copy_to(place, backup):
    """Put a backup that is in the data folder into another place that does not have it yet. What it holds in the data
    folder alone (as the way back from something: WAY_BACK) stays there: the place is given what the Backups page says
    backups hold, with its own account of that and this server's seal on it."""
    if (place / backup.name).exists():
        return
    said, _ = json_in(backup / 'backup.json')
    here = {key for key in said['here'] if key in HOLDS} if isinstance(said, dict) and isinstance(said.get('here'), list) else set()
    stays = lambda inside: bool(here) and (inside.as_posix() == 'backup.json' or ('pictures' in here and inside.parts[0] in UPLOADED)
                                           or ('settings' in here and inside.as_posix() == 'hosting.json'))
    part = place / (backup.name + '.part')
    shutil.rmtree(part, ignore_errors=True)
    try:
        part.mkdir(parents=True)
        part.chmod(0o700)
        before = next(iter(reversed(backups_in(place))), None)
        copied = 0
        for f in backup.rglob('*'):
            if f.is_file() and not stays(f.relative_to(backup)):
                inside = f.relative_to(backup)
                had = before / inside if before and inside.parts[0] in UPLOADED else None
                copied += not share(f, part / inside, had) and bool(had and had.is_file())
        if here:
            files = [f for f in part.rglob('*') if f.is_file()]
            (part / 'backup.json').write_text(json.dumps({
                **{key: value for key, value in said.items() if key not in ('here', 'seal')}, 'holds': [key for key in said.get('holds', []) if key not in here],
                'size': sum(f.stat().st_size for f in files), 'files': len(files)}, indent=1) + '\n')
            seal(part, backup.name)
        said_if_full(place, copied)
        part.replace(place / backup.name)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise


def thin(place):
    """Keep the newest scheduled backups in a place, as many as the Backups page says: newest by when each was taken, as
    they are listed (listing), not by its name, which is the time in the zone the copy had then. Ones taken by hand,
    uploaded, or taken before a restore, a replace, an import or an update were asked for, and stay until removed."""
    if hosting.broken():                # (how many to keep cannot be read just now: none are thrown away on a guess)
        return
    keep = hosting.load()['backup_keep']
    scheduled = sorted((f for f in backups_in(place) if not NAME.match(f.name).group(1)), key=lambda f: (taken_at(f), f.name))
    now = time.time()             # (the one taken last, by the clock as it is now: one named for a time to come was taken while the clock was wrong)
    latest = max((f for f in scheduled if f.stat().st_mtime <= now + 60), key=lambda f: f.stat().st_mtime, default=None)
    for old in [f for f in scheduled[:-keep] if f != latest]:
        shutil.rmtree(old, ignore_errors=True)
    for left in place.glob('geneseeer-*.part'):         # what a backup that was cut short left behind, an hour on
        if time.time() - left.stat().st_mtime > 3600:
            shutil.rmtree(left, ignore_errors=True)
    for left in place.glob('geneseeer-*.upload'):       # and the file of one brought in, where that was cut short before it was unpacked (take_in)
        if time.time() - left.stat().st_mtime > 3600:
            left.unlink(missing_ok=True)


def take(why='', spread_it=True):
    """Back up now, to every place. why: '' (scheduled), 'manual', 'before-restore', 'before-replace',
    'before-import', 'before-update'. Returns the backup in the data folder. A place that cannot be written to is
    passed over, with a line in the log saying so. spread_it=False: only into the data folder for now (see restore).
    One that is the way back from something holds what going back takes, whatever backups are set to hold (WAY_BACK)."""
    if connection.in_atomic_block:
        raise RuntimeError('A backup cannot be taken during a database transaction.')

    def database(target):
        connection.ensure_connection()
        copy = sqlite3.connect(target)
        with copy:
            connection.connection.backup(copy)
        # Who is logged in at this moment is no part of a backup. A session's key is all a browser needs to be
        # that login, and a backup is a file that gets carried about and kept in other places.
        if copy.execute("select 1 from sqlite_master where name = 'django_session'").fetchone():
            with copy:
                copy.execute('delete from django_session')
            copy.execute('vacuum')          # (so the keys are gone from the file, not merely struck out in it)
        copy.close()
    with alone():
        holds = hosting.load()['backup_holds']
        here = [key for key in WAY_BACK.get(why, ()) if key not in holds]       # what going back takes that backups do not hold by themselves
        taken = make(folder(), new_name(why), why, [*holds, *here], database, here)
        if spread_it:
            spread(taken)
    if why in ('', 'manual'):
        log.info('Backup taken: %s', taken.name)
    return taken


def spread(taken):
    """Give every other place the backups it lacks, and thin each place out."""
    with alone():
        for place in places():
            try:
                if not reachable(place):
                    raise OSError('the location is unreachable')
                if place != folder():
                    bring_up_to_date(place)         # this backup, and any taken while the place was out of reach
                thin(place)
            except OSError as e:
                log.warning('Backup %s could not be copied to %s: %s', taken.name, place, e)


def bring_up_to_date(place):
    """Give a place every backup the data folder has that it lacks. Returns how many it was given."""
    missing = [f for f in backups_in(folder()) if not (place / f.name).exists()]
    for f in missing:
        copy_to(place, f)
    return len(missing)


def remove(name):
    """Remove a backup from every place that can be reached. ValueError if no place has it."""
    if not find(name):
        raise ValueError('That backup no longer exists.')
    for place in places():
        if reachable(place) and (place / name).is_dir():
            shutil.rmtree(place / name)


def due():
    """True when the newest backup of any kind is older than the schedule allows (or claims to be from a time
    that has not come yet: the clock was wrong when it was taken)."""
    newest = max((f.stat().st_mtime for f in backups_in(folder())), default=0)
    return not 0 <= time.time() - newest <= hosting.load()['backup_hours'] * 3600


def overdue():
    """True when the newest backup is older than twice what the schedule allows: backups are failing."""
    newest = max((f.stat().st_mtime for f in backups_in(folder())), default=0)
    return time.time() - newest > 2 * hosting.load()['backup_hours'] * 3600


# ---------- putting one back ----------

def unknown_steps(applied, loader):
    """The steps a database has taken (applied: its migrations, (app, name)) that this version does not know: those of
    a newer version. (The betas' are known: BETA_STEPS.)"""
    known = set(loader.disk_migrations) | {('inventory', name) for name in BETA_STEPS}
    return [name for app, name in applied if app == 'inventory' and (app, name) not in known]


# ---------- the betas' data, moved to 1.0 ----------
# 1.0 begins with one step (migrations/0001_version_1). The copies that ran the betas recorded the betas' steps
# instead. Data that took all of the last beta's (LAST_BETA) is the same database, table for table (which is checked:
# unmoved): it is recorded as 1.0's as it is brought up to date (moved). Data that took only some is an older beta's, and
# is refused (older_beta).
# All of this, and where it is called (cli.bring_up_to_date, check, restore), can go once every copy has passed 1.0.
LAST_BETA = '1.0.0-beta.59'
BETA_STEPS = (
    # (the twenty-two that the betas took into one, 0001_base)
    '0001_initial', '0002_view_cones_and_photos', '0003_view_reach', '0004_view_spread', '0005_roles_and_labels', '0006_cable_kinds',
    '0007_room_types', '0008_cable_route_note', '0009_person_phone', '0010_room_open', '0011_web_interfaces', '0012_roles_and_downloads',
    '0013_files_by_role', '0014_staff_member_files', '0015_logins', '0016_permissions', '0017_upload_limits',
    '0001_start', '0002_no_status', '0003_own_accounts', '0004_one_file_name', '0005_racks_and_stacks',
    # (and the last beta's own, every one of which its data has taken)
    '0001_base', '0002_stacks', '0003_files_in_places', '0004_models', '0005_folder_tags', '0006_person_building',
    '0007_hidden_buildings', '0008_file_access', '0009_folder_access', '0010_account_approval', '0011_account_was',
)
LAST_BETAS_OWN = BETA_STEPS[-11:]
FIRST = '0001_version_1'            # what that data is recorded as having taken
# The inventory's tables as the last beta's steps made them, which is what FIRST makes (tables_made): the data recorded as
# having taken it must have them, as nothing after makes what it lacks.
LAST_BETAS_TABLES = 'f0b0bb92b18f9bf05d3b54ff279aec5b9eea7f657759b3ca6c2acaee3cee8b11'


def _parts(body):
    """A table's column definitions and constraints, as its CREATE TABLE lists them (split at the commas between them),
    in an order of their own."""
    found, depth, now, quote = [], 0, '', None
    for c in body:
        if quote:
            quote = None if c == quote else quote
        elif c in '"\'`[':
            quote = ']' if c == '[' else c
        elif c in '()':
            depth += 1 if c == '(' else -1
        elif c == ',' and not depth:
            found.append(now)
            now = ''
            continue
        now += c
    return sorted(' '.join(part.split()) for part in found + [now] if part.strip())


def tables_made(db):
    """The inventory's tables and indexes as SQLite keeps them, summed up as one SHA-256: each table's columns and
    constraints in an order of their own (a copy's columns stand in the order its steps added them), and each index as it
    was made. (Django's own tables are left out: their steps are Django's.) db: a connection, or anything that runs SQL."""
    tables, indexes = {}, []
    for kind, name, sql in db.execute("select type, name, sql from sqlite_master where tbl_name like 'inventory%' and name not like 'sqlite_%'").fetchall():
        made = re.match(r'(?is)\s*create\s+table\s+\S+\s*\((.*)\)\s*$', sql or '') if kind == 'table' else None
        if made:
            tables[name] = _parts(made.group(1))
        else:
            indexes.append(' '.join((sql or f'{kind} {name}').split()))
    return hashlib.sha256(json.dumps({'tables': tables, 'indexes': sorted(indexes)}, sort_keys=True).encode()).hexdigest()


def _betas_taken(applied):
    return {name for app, name in applied if app == 'inventory' and name in BETA_STEPS}


def older_beta(applied):
    """Whether a database (applied: its migrations, (app, name)) is an older beta's than LAST_BETA: it took some of the
    betas' steps, but not all of the last one's."""
    taken = _betas_taken(applied)
    return bool(taken) and not set(LAST_BETAS_OWN) <= taken


def last_beta(applied):
    """Whether a database (applied: its migrations, (app, name)) took all of the last beta's own steps: it is that beta's."""
    return set(LAST_BETAS_OWN) <= _betas_taken(applied)


_earlier = {}           # backup folder -> (how its database stood, whether an older beta's): read once, not at every look


def earlier_beta(backup):
    """Whether a backup's database is an older beta's (older_beta), which this version does not restore: the Backups
    page says so, and offers no Restore. Its steps are read from it only where they are a table of its own: never
    through a view or a virtual table (see check); one that cannot be read says nothing, and its restore says why."""
    database = backup / 'db.sqlite3'
    stood = _stood(database)
    if _earlier.get(backup, (None,))[0] != stood:
        said = False
        try:
            db = sqlite3.connect(f'{database.resolve().as_uri()}?mode=ro', uri=True)
            try:
                db.execute('pragma trusted_schema = off')
                kept = db.execute("select coalesce(rootpage, 0), sql from sqlite_master where name = 'django_migrations' and lower(type) = 'table'").fetchone()
                if kept and kept[0] and not VIRTUAL.match(re.sub(r'/\*.*?\*/|--[^\n]*', ' ', kept[1] or '', flags=re.DOTALL)):
                    said = older_beta(set(db.execute('select app, name from django_migrations')))
            finally:
                db.close()
        except (sqlite3.Error, OSError, ValueError):
            pass
        if len(_earlier) > 1000:
            _earlier.clear()
        _earlier[backup] = (stood, said)
        return said
    return _earlier[backup][1]


def unmoved(applied):
    """Why the live database, the last beta's by its steps (applied), is not moved: its tables are not what that beta
    made (LAST_BETAS_TABLES), which 1.0 would then take for its own. '' where they are, or where it is not that beta's."""
    connection.ensure_connection()
    if not last_beta(applied) or tables_made(connection.connection) == LAST_BETAS_TABLES:
        return ''
    return (f"this data's tables are not what {LAST_BETA} made, so it was not moved, and nothing was changed. To keep using it, "
            f"put the program before this one back: its file is kept beside this one as geneseeer.previous.")


def moved():
    """The live database recorded as 1.0's where it is the last beta's (it took all of that beta's steps; a newer
    version's was refused before this is called): its inventory steps are replaced by FIRST, taken, in one transaction.
    Nothing else changes, as nothing else differs: its tables are checked to be what that beta made first, and are
    refused, with ValueError and nothing changed, where they are not (unmoved). The backup that is wanted is taken
    before this, by whoever calls it. Returns whether it was the last beta's."""
    from django.db import transaction
    from django.db.migrations.recorder import MigrationRecorder
    recorder = MigrationRecorder(connection)
    if not recorder.has_table():
        return False
    applied = recorder.applied_migrations()
    if not last_beta(applied):
        return False
    if why := unmoved(applied):
        raise ValueError(why)
    with transaction.atomic():
        recorder.migration_qs.filter(app='inventory').delete()
        recorder.record_applied('inventory', FIRST)
        admins = _admins_leftovers(recorder, applied)
    log.info('The data from %s now records the one database step 1.0 begins with (%s) in place of its %s.%s Nothing else was changed.',
             LAST_BETA, FIRST, sum(app == 'inventory' for app, _ in applied), f" What Django's admin left in it, unused ({admins}), is gone." if admins else '')
    return True


def _admins_leftovers(recorder, applied):
    """Part of the move: what Django's admin left in a copy that had it in the betas' first weeks, which nothing here
    uses (its log table, empty, with its indexes, and its steps), taken away. Only where the admin is not installed and
    its table holds nothing: where it holds anything, all of it is left as it is. Says what went, in words ('': none)."""
    steps = sum(app == 'admin' for app, _ in applied)
    with connection.cursor() as cursor:
        table = bool(cursor.execute("select 1 from sqlite_master where type = 'table' and name = 'django_admin_log'").fetchone())
        if apps.is_installed('django.contrib.admin') or not (table or steps) or (table and cursor.execute('select 1 from django_admin_log limit 1').fetchone()):
            return ''
        if table:
            cursor.execute('drop table django_admin_log')          # (its indexes with it)
    recorder.migration_qs.filter(app='admin').delete()
    return ' and '.join(filter(None, ['an empty table' if table else '', f'{steps} step{"" if steps == 1 else "s"}' if steps else '']))


VIRTUAL = re.compile(r'\s*create\s+virtual\b', re.IGNORECASE)          # how a virtual table's own line of the schema begins (check)


def check(database):
    """Raise ValueError unless the file is a healthy Geneseeer database, of a version this one reads."""
    try:
        db = sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro', uri=True)
        tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
        # (A trigger or a view runs, or is read, as the app works: no Geneseeer database has one, and one brought in
        # with a backup from elsewhere could change what it was not asked to, an account made an admin, say. Only
        # tables and indexes are let in, however their kind is written. Nor a virtual table, which is listed as a
        # table and is code of the database library's, run on whatever the file holds for it: told by its place in
        # the file, which a real table has and it has not, and by how its own line begins, comments aside.)
        extra = db.execute("select count(*) from sqlite_master where lower(type) not in ('table', 'index') or coalesce(rootpage, 0) = 0").fetchone()[0]
        extra += sum(bool(VIRTUAL.match(re.sub(r'/\*.*?\*/|--[^\n]*', ' ', sql or '', flags=re.DOTALL)))
                     for (sql,) in db.execute("select sql from sqlite_master where lower(type) = 'table' and coalesce(rootpage, 0) != 0"))
        healthy = bool(extra) or db.execute('pragma integrity_check').fetchone()[0] == 'ok'          # (one with any of those is not looked into further)
        applied = set(db.execute('select app, name from django_migrations')) if 'django_migrations' in tables else set()
        made = tables_made(db)
        db.close()
    except sqlite3.Error:
        raise ValueError('This file is not a Geneseeer backup.')          # (neither a backup's zip nor a bare database: whatever it is, not one)
    if not {'inventory_device', 'inventory_room', 'auth_user', 'django_session'} <= tables or not any(app == 'inventory' for app, _ in applied):
        raise ValueError('This database is not from Geneseeer.')
    if extra:
        raise ValueError('This database holds triggers, views or virtual tables, which no Geneseeer database has. It was not restored.')
    if unknown_steps(applied, MigrationLoader(None, ignore_no_migrations=True)):
        raise ValueError('This backup is from a newer version of Geneseeer than this one. Update first, then restore it.')
    if older_beta(applied):
        raise ValueError(f'This backup is from a version before {LAST_BETA}. Restore it with {LAST_BETA} first, then update to 1.0.')
    if last_beta(applied) and made != LAST_BETAS_TABLES:
        raise ValueError(f"This backup's tables are not what {LAST_BETA} made, so it cannot be restored.")
    if not healthy:
        raise ValueError('This backup is corrupted.')


RESTORING = 'restoring'             # in the data folder while a backup is being put in place: see under_way


@contextmanager
def under_way(backup):
    """While a backup is being put in place (its database, then its pictures and files, then its settings): a note of
    it in the data folder, gone once the restore is whole or undone. One found later was left by a restore cut short,
    the server stopped under it: unfinished says which."""
    note = hosting.DATA / RESTORING
    try:
        note.write_text(backup.name + '\n')
    except OSError:                     # (nothing depends on it but the saying so)
        pass
    try:
        yield
    finally:
        note.unlink(missing_ok=True)


def unfinished():
    """The backup whose restore was cut short, by name: its database is in place, its pictures, files and settings
    perhaps not. '' where none was."""
    try:
        return (hosting.DATA / RESTORING).read_text().strip()[:80]
    except OSError:
        return ''


def damaged():
    """What is wrong with the live database where it fails its own check, in SQLite's words; '' where it is sound."""
    try:
        connection.ensure_connection()
        found = connection.connection.execute('pragma integrity_check').fetchone()[0]
    except sqlite3.Error as e:
        return str(e)
    return '' if found == 'ok' else str(found)


TAILS = ('', '-journal', '-wal', '-shm')            # a database file, and what SQLite keeps beside it while it is being written


def set_aside(database):
    """A database that cannot be read, moved beside where it was with what belongs to it (db.sqlite3.damaged-WHEN): a
    restore then puts another in its place, and writes over nothing that might yet be got out of this one. Returns where
    it is now, or None where the database is no file (the tests keep theirs in memory)."""
    connection.close()
    if not Path(database).is_file():
        return None
    aside = Path(f'{database}.damaged-{datetime.now():%Y%m%d-%H%M%S}')
    for tail in TAILS:
        if Path(f'{database}{tail}').exists():
            os.replace(f'{database}{tail}', f'{aside}{tail}')
    return aside


def restore(backup, server=False, whoever=False):
    """Put a backup in place of the current data: what was recorded, any picture or file in it that is no longer here,
    and its settings (chosen: the place's, and with server this machine's too, each taking effect as it normally
    does), all of it judged before anything is changed. The current setup is backed up first (with its pictures, files
    and settings, whatever backups hold: WAY_BACK), so this can be undone. Where that backup cannot be taken (no room on
    the disk), the restore is refused with nothing changed. It is passed over only where there is nothing yet to back up
    (a new, empty copy) or the data cannot be read at all (the reason for restoring: a database that fails its own
    check), and that database is then set aside as it is, never written over (set_aside). Whatever goes wrong midway, the
    data and the settings from a moment ago stay. Everyone is logged out by it: the logins are now the backup's, and no
    session from before, here or in the backup, is good for them. A copy nobody has set up yet takes the backup's
    activity log too (take_logs): it is the installation moved here. Returns the backup of how things stood (None if none
    was taken), what else is to be said of it, in words ('' if nothing: what became of the data that was here where
    no backup holds it, and what was not as asked), and whether this machine's settings came."""
    check(backup / 'db.sqlite3')
    with alone():
        wanted, machine, said = chosen(backup, server, whoever)
        live = Path(str(connection.settings_dict['NAME']))
        safety = aside = None
        empty = new = False
        try:
            connection.ensure_connection()
            empty = not connection.connection.execute("select 1 from sqlite_master where name = 'inventory_device'").fetchone()
            new = empty or nobody_set_up()
            safety = None if empty else take('before-restore', spread_it=False)        # (carried to the other places once the restore is done)
        except (sqlite3.Error, OSError) as e:
            wrong = damaged()
            if not wrong:               # (data that can be read is never put at risk for want of room to back it up)
                log.error('The current data could not be backed up before a restore (%s), so the backup %s was not restored. Nothing was changed.', e, backup.name)
                raise ValueError(f'The current data could not be backed up first ({type(e).__name__}: {str(e)[:200]}), so the backup was not restored. '
                                 'Nothing was changed. Check the free disk space (Settings → Server, under Health), then try again.')
            aside = set_aside(live)
            log.error('The current data cannot be read (%s), so it could not be backed up before the restore of %s. %s The restore went ahead.', wrong[:200], backup.name,
                      f'It was set aside as {aside.name} in the data folder.' if aside else 'It could not be set aside.')
        kept = (['There was no earlier data to keep.'] if empty else
                [f'The data that was here could not be read, so no backup of it was taken: it was set aside as {aside.name} in the data folder.'] if aside else
                [] if safety else ['The data that was here could not be read, so no backup of it was taken.'])

        def put(database):
            source = sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro', uri=True)
            connection.ensure_connection()
            source.backup(connection.connection)
            source.close()
            connection.connection.execute('delete from django_session')
            connection.connection.commit()
            connection.close()
        with under_way(backup):
            try:
                put(backup / 'db.sqlite3')
                if live.is_file():
                    os.chmod(live, 0o600)           # (made anew where the one before was set aside: for this account only, as it always is)
                moved()                             # (the last beta's, recorded as 1.0's)
                call_command('migrate', interactive=False, verbosity=0)     # an older backup is brought up to this version
                for model in apps.get_models(include_auto_created=True):    # and is all there: every table can be read (the many-to-many ones too)
                    model.objects.order_by().first()
            except Exception as e:                  # whatever went wrong, the data from a moment ago goes back
                log.error('The backup %s could not be restored: %s: %s', backup.name, type(e).__name__, e)
                connection.close()
                why = f'{type(e).__name__}: {str(e)[:200]}'
                if safety:
                    put(safety / 'db.sqlite3')
                    raise ValueError(f'The backup could not be restored ({why}). Nothing was changed.')
                if aside or (empty and live.is_file()):         # what was half put in place goes, and what was set aside comes back where it was
                    for tail in TAILS:
                        Path(f'{live}{tail}').unlink(missing_ok=True)
                        if aside and Path(f'{aside}{tail}').exists():
                            os.replace(f'{aside}{tail}', f'{live}{tail}')
                    raise ValueError(f'The backup could not be restored ({why}). Nothing was changed'
                                     + (': the data that cannot be read is where it was.' if aside else '.'))
                # (Nothing to go back to, and no file to put back. Say so; never "nothing was changed".)
                raise ValueError(f'The backup could not be restored ({why}), and the data as it stood could not be backed up '
                                 f'first: the database is now this backup, partly brought up to date. Restore another backup.')
            skipped, unlike = put_back(backup)
            missed = []
            if skipped:
                log.error('Restoring %s: %s pictures or files could not be put back (the data folder cannot be written to).', backup.name, skipped)
                missed.append(f'{skipped} picture{"" if skipped == 1 else "s"} or file{"" if skipped == 1 else "s"} could not be put back: the data folder cannot be written to.')
            if unlike:
                log.error('Restoring %s: %s not put back: %s not what the backup\'s database recorded (its SHA-256 is another). It was changed after the backup was made.',
                          backup.name, ', '.join(unlike[:5]) + (f' and {len(unlike) - 5} more' if len(unlike) > 5 else ''), 'it is' if len(unlike) == 1 else 'they are')
                missed.append(f'{len(unlike)} file{" was" if len(unlike) == 1 else "s were"} not put back: changed after the backup was made. Activity names {"it" if len(unlike) == 1 else "them"}.')
            try:
                _, later = hosting.save(wanted) if wanted else ([], [])
            except (ValueError, OSError) as e:      # (as with the database: the data from a moment ago goes back, with the settings it had)
                log.error('The settings in backup %s could not be saved: %s', backup.name, e)
                connection.close()
                if safety:
                    put(safety / 'db.sqlite3')
                    raise ValueError(f'The backup could not be restored: its settings could not be saved ({e}). Nothing was changed.')
                raise ValueError(f'The backup was restored, but its settings could not be saved ({e}): this server\'s were kept.')
            if new:                                 # (only now: a restore that is undone above leaves this copy's log as it was)
                try:
                    take_logs(backup)
                except OSError as e:
                    log.error('Restoring %s: its activity log could not be put in place: %s', backup.name, e)
                    missed.append('Its activity log could not be put in place: the data folder cannot be written to.')
            if later:
                # (Where: a restore from the setup page ends on the login page, which has no Restart, and leaves no one logged in to
                # have one. The admin logs in next, and Settings → Server shows what waits, with its Restart button.)
                said.append(f'Restart the server to apply: {", ".join(later)} (Settings → Server → Restart).' if hosting.MODE == 'server'
                            else f'Applies the next time the server starts: {", ".join(later)}.')
            if safety:
                spread(safety)
    return safety, ' '.join(kept + said + missed), machine


def nobody_set_up():
    """Whether the live data has no admin who can log in: a new copy, waiting for its setup link (or one that lost its
    admins). No, where that cannot be read."""
    try:
        return not connection.connection.execute('select 1 from auth_user where is_staff and is_active limit 1').fetchone()
    except sqlite3.Error:
        return False


LOG_MOST = 4 * 1024 * 1024          # the most taken of each of a backup's log files: its newest (a file of the log is rolled over at 2 MB: cli.serve)


def _log_lines(path):
    """A log file's lines, each ending in its line break: of its newest LOG_MOST bytes at the most (what is in a backup
    may be anything), the line the cut falls in left out. Nothing of a file that is not there, or is a link to another."""
    try:
        if path.is_symlink():
            return []
        with open(path, 'rb') as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(size - LOG_MOST, 0))
            lines = f.read().split(b'\n')           # (only a real line break ends a line, as the Activity page reads them)
    except OSError:
        return []
    return [line + b'\n' for line in lines[1 if size > LOG_MOST else 0:] if line]


def _first_line(path):
    """A file's first line, with its line break; None where it cannot be read."""
    try:
        with open(path, 'rb') as f:
            return f.readline()
    except OSError:
        return None


def take_logs(backup):
    """Part of a restore onto a copy nobody has set up yet: the backup's activity log and downloads log, where it holds
    them (as backups do when Settings → Backups says so), put before this copy's own, so that the installation moved
    here keeps its history. What this copy wrote itself (as it started, its setup link, the restore) stays where it is,
    in the file the server writes on; the backup's lines go into the file before that one (geneseeer.log.1), followed by
    any this copy had rolled over, as one file, which the next roll-over moves on as it moves any. Where the backup's
    lines run on into this copy's own (a backup of this same copy), what they share is kept once."""
    from .activity_page import ACTIVITY, DOWNLOADS
    for files in (ACTIVITY, DOWNLOADS):                 # each log's files, oldest first: the last is the one being written
        theirs = [line for name in files for line in _log_lines(backup / name)]
        ours = [line for name in files[:-1] for line in _log_lines(hosting.DATA / name)]
        first = ours[0] if ours else _first_line(hosting.DATA / files[-1])          # (this copy's oldest line)
        if first in theirs:
            theirs = theirs[:theirs.index(first)]
        if not theirs:
            continue
        before = hosting.DATA / files[-2]
        coming = before.with_name(f'.{before.name}.{secrets.token_hex(4)}')
        try:
            coming.write_bytes(b''.join(theirs + ours))
            coming.chmod(0o600)
            coming.replace(before)
        finally:
            coming.unlink(missing_ok=True)
        for older in files[:-2]:                        # (its lines are in that one now)
            (hosting.DATA / older).unlink(missing_ok=True)


def put_back(backup):
    """Part of a restore: the pictures and files a backup has that are no longer here. Those still here are left
    alone (a restore never removes one). A file whose contents are not what the restored database recorded of it
    (its SHA-256) is not put back: it was changed after the backup was made. From a backup among the data folder's
    own (one uploaded, too), each is shared with it where the disk allows (a hard link, as backups share theirs:
    neither ever changes under its name), so that nothing is written twice; from one anywhere else, which others may
    be able to write to, each is copied. Returns how many could not be put back, and the names of those that were
    not what was recorded."""
    from .models import Download
    recorded = dict(Download.objects.exclude(sha256='').values_list('file', 'sha256'))
    skipped, unlike, own = 0, [], backup.parent == folder()
    for under, place, called in (('media', Path(settings.MEDIA_ROOT), PICTURE), ('files', hosting.DATA / 'files', FILE)):
        for kept in (backup / under).rglob('*'):
            inside = kept.relative_to(backup).as_posix()
            here = place / kept.relative_to(backup / under)
            if kept.is_symlink() or not kept.is_file() or not called.match(inside) or here.exists():
                continue                        # only pictures and files, by the names they have, and never by way of a link to something else
            coming = here.with_name(f'.{here.name}.{secrets.token_hex(4)}')
            try:
                here.parent.mkdir(parents=True, exist_ok=True)
                if own and _linked(kept, coming):
                    found = _digest(coming)
                else:
                    digest = hashlib.sha256()
                    with open(kept, 'rb') as source, open(coming, 'xb') as out:
                        while chunk := source.read(1 << 20):
                            digest.update(chunk)
                            out.write(chunk)
                    shutil.copystat(kept, coming)
                    found = digest.hexdigest()
                said = recorded.get(kept.relative_to(backup / under).as_posix()) if under == 'files' else None
                if said and found != said.lower():
                    unlike.append(here.name)
                    continue
                coming.replace(here)
            except OSError:
                skipped += 1
            finally:
                coming.unlink(missing_ok=True)
    return skipped, unlike


def _linked(source, target):
    """A file shared into another place (a hard link): whether it could be, which not every disk allows."""
    try:
        os.link(source, target)
        return True
    except OSError:
        return False


def linkable(source):
    """Whether the pictures and files of a backup among the data folder's own (source: one being unpacked) can be put
    back as links to them (put_back), rather than copies: tried, with a file of nothing, between the two. (Cut short,
    what it left in uploads/ goes with the day's sweep of it.)"""
    probe, twin = source / '.probe', hosting.uploads() / f'.probe-{secrets.token_hex(4)}'
    try:
        probe.touch()
        return _linked(probe, twin)
    except OSError:
        return False
    finally:
        probe.unlink(missing_ok=True)
        twin.unlink(missing_ok=True)


_unused = {}            # what the sweep found nobody's, by where it is, and since when (sweep)
HALF = re.compile(r'^\..+\.[0-9a-f]{8}$')           # a picture or file half put back, as put_back names one until it is whole


def _columns():
    """Every column that names a picture or a file: (model, field name)."""
    return [(model, field.name) for model in apps.get_app_config('inventory').get_models() for field in model._meta.fields if isinstance(field, FileField)]


def _all_named():
    """Every picture and file something names: the rows (read once, a column at a time) and the logo (a setting)."""
    named = {hosting.load().get('logo') or ''}
    for model, column in _columns():
        named.update(model.objects.exclude(**{column: ''}).values_list(column, flat=True))
    return named


def _named(name):
    """Whether something names this picture or file, asked afresh: a row (each column that holds one), or the logo."""
    return name == (hosting.load().get('logo') or '') or any(model.objects.filter(**{column: name}).exists() for model, column in _columns())


def sweep(after=24 * 3600, now=None):
    """What was uploaded and is nobody's any more, let go of: the pictures (media/) and files (files/) that no row
    names and no setting names (the logo). A restore puts back what its backup has and never takes away (put_back):
    this finds what it left, once a day (cli.upkeep_forever). Only what is named as a picture or a kept file is touched (PICTURE,
    FILE), and what a restore cut short left half put back (HALF); the backups keep their own.

    One is deleted only once it has been nobody's for a day (after): noted when first found so, and let go of at a
    sweep a day or more later, if it is nobody's still. (A file is written a moment before its row, and a catalog
    import's pictures some minutes before; noted in memory, so a server started again waits a day more.) It is done
    holding what a backup or a restore holds (alone), and each is asked of the database again just before it goes,
    so that nothing a restore is putting back is taken for nobody's. Returns how many it deleted, and how large."""
    now = time.time() if now is None else now
    gone, size, seen = 0, 0, set()
    with alone():
        named = _all_named()
        for under, place, called in (('media', Path(settings.MEDIA_ROOT), PICTURE), ('files', hosting.DATA / 'files', FILE)):
            for kept in place.rglob('*') if place.is_dir() else ():
                name = kept.relative_to(place).as_posix()
                if kept.is_symlink() or not kept.is_file() or name in named:
                    continue
                # Left by a restore cut short as it put one back (HALF), a day after it was written; anything else nobody's,
                # a day after it was first found so. (A file uploaded with a dot before its name and eight digits as its
                # ending is kept under a name that reads alike: named by its row, it is never one.)
                if HALF.match(kept.name):
                    if now - kept.stat().st_mtime < after:
                        continue
                elif not called.match(f'{under}/{name}'):
                    continue
                else:
                    seen.add(kept)
                    if now - _unused.setdefault(kept, now) < after:
                        continue
                if _named(name):                # (asked again, just before: a restore may have put back what names it)
                    continue
                try:
                    held = kept.stat().st_size
                    kept.unlink()
                    gone, size = gone + 1, size + held
                except OSError:                 # (gone already, or not ours to delete: left, and tried again tomorrow)
                    pass
        for kept in set(_unused) - seen:        # (named again since, or gone: no longer waiting to go)
            del _unused[kept]
    return gone, size


def as_one_file(backup):
    """A backup as one zip file, laid out as the backup is, to carry to another machine or keep somewhere else by
    hand. Returns it open, ready to send. (It is put together beside the backups, on disk: the system's place
    for temporary files is often kept in memory, and this can be large.)"""
    out = tempfile.TemporaryFile(dir=folder())
    with zipfile.ZipFile(out, 'w') as z:
        for f in sorted(backup.rglob('*')):
            if f.is_file():
                inside = f.relative_to(backup).as_posix()
                z.write(f, inside, compress_type=zipfile.ZIP_STORED if inside.startswith(('media/', 'files/')) else zipfile.ZIP_DEFLATED)       # (pictures are as small as they get; files, mostly so)
    out.seek(0)
    return out


def take_in(chunks, most=4 * 1024 ** 3):
    """A backup brought from elsewhere, as chunks of a file: one downloaded here (a zip, laid out as a backup is),
    or a bare database. It joins the data folder's backups as an uploaded one. ValueError, and nothing kept, if it
    is neither. What it says of itself is not kept: it is described afresh, from what is in it. most: how large
    it may be once unpacked (nothing, for none)."""
    with alone():
        name = new_name('uploaded')
        part, given = folder() / (name + '.part'), folder() / (name + '.upload')
        try:
            with open(given, 'wb') as out:
                for chunk in chunks:
                    out.write(chunk)
            part.mkdir()
            part.chmod(0o700)
            if zipfile.is_zipfile(given):
                with zipfile.ZipFile(given) as z:
                    members = {i.filename: i for i in z.infolist() if not i.is_dir()}
                    if 'db.sqlite3' not in members:
                        raise ValueError('This .zip file is not a Geneseeer backup.')
                    unpacked = sum(i.file_size for i in members.values())
                    if most and unpacked > most:
                        raise ValueError('This file is too large when unpacked to be a backup.')
                    from .security import Limits
                    # (As an upload must, it leaves room for the database and the log; and for its pictures and files again
                    # where they cannot be put back as links to these: put_back.)
                    if unpacked * (1 if linkable(part) else 2) > shutil.disk_usage(folder()).free - Limits.SPARE:
                        raise ValueError('There is not enough disk space on the server to unpack this backup. Nothing was kept.')
                    for inside, info in members.items():
                        if inside in ('db.sqlite3', 'hosting.json') or re.fullmatch(r'geneseeer\.log(\.[12])?|downloads\.log(\.1)?', inside) or PICTURE.match(inside) or FILE.match(inside):
                            (part / inside).parent.mkdir(parents=True, exist_ok=True)
                            with z.open(info) as source, open(part / inside, 'wb') as out:
                                shutil.copyfileobj(source, out)
            else:
                given.replace(part / 'db.sqlite3')
            check(part / 'db.sqlite3')
            (part / 'db.sqlite3').chmod(0o600)
            describe(part, 'uploaded', [key for key, there in (('pictures', (part / 'media').is_dir() or (part / 'files').is_dir()), ('settings', (part / 'hosting.json').is_file()),
                                                                ('log', (part / 'geneseeer.log').is_file())) if there])
            part.replace(folder() / name)
            return folder() / name
        except (zipfile.BadZipFile, OSError) as e:
            raise ValueError(f'This file could not be read as a backup ({type(e).__name__}).')
        except (NotImplementedError, RuntimeError, zlib.error, EOFError):         # (what Python's zip reader cannot unpack, as it says)
            raise ValueError('This file could not be unpacked: it is damaged, encrypted, or compressed in a way that is not supported.')
        finally:
            shutil.rmtree(part, ignore_errors=True)
            given.unlink(missing_ok=True)


def restore_sent(upload):
    """A backup sent through the browser (upload: the file as Django has it), restored: Settings → Backups' Upload and
    restore, and a new copy's setup page (security.welcome), alike. A .zip downloaded from Settings → Backups, or a bare
    database, up to MOST_SENT (a larger one is restored with the command), taken in as an uploaded backup and restored,
    never with its server settings: it is from elsewhere, whatever it says (ours). One that cannot be restored does not
    stay among the backups. Returns what restore does."""
    if not upload:
        raise ValueError('Choose a backup file first.')
    if upload.size > MOST_SENT:
        raise ValueError(TOO_LARGE)
    path = take_in(upload.chunks())             # refused, and not kept, if it is not a backup
    try:
        return restore(path)
    except Exception:                   # not usable after all: it does not stay in the list
        shutil.rmtree(path, ignore_errors=True)
        raise


def healthy():
    """'ok', or what SQLite says is wrong with the live database."""
    with connection.cursor() as c:
        c.execute('pragma integrity_check')
        return c.fetchone()[0]
