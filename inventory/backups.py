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
import errno
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import stat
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

from . import backup_contents as contents
from .models import KEPT_NAME

MOST_SENT = 250 * 1024 * 1024       # the largest backup that can be sent through the browser to be restored (a larger one: geneseeer restore FILE)
MOST_SAID = f'{MOST_SENT // 1024 ** 2} MB'
TOO_LARGE = f'This file is too large to send through the browser ({MOST_SAID} maximum). Copy it to the server and run: ./geneseeer restore FILE'

NAME = re.compile(r'^geneseeer-\d{8}-\d{6}(-[a-z-]+)?$')
WHY = {'': 'Scheduled', '-manual': 'Manual', '-before-restore': 'Before restore', '-before-replace': 'Before replacing a building',
       '-before-import': 'Before an import', '-before-update': 'Before update', '-uploaded': 'Uploaded'}
HOLDS = {'pictures': 'Pictures', 'gear': 'Device and model files', 'downloads': 'Downloads', 'settings': 'Settings', 'log': 'Activity log'}    # besides the database, buildings and models list, which always are (hosting.PARTS)
FILES = ('pictures', 'gear', 'downloads')       # the parts that are pictures and files: media/, and files/ (file_parts says whose each is)
MARKS = 'marks.json'            # what has been said of a backup since it was taken (marks): beside its files, sealed by nothing, as it changes
REMARKED = ('manual', 'before-restore', 'before-replace', 'before-import')         # what a scheduled backup can come to be kept as (taking)
MOST_NOTE = 200                 # the longest note a backup is given (marks)
failure = {}                    # while scheduled backups fail: the last one's {'at': when, 'said': why} (cli.upkeep_forever), for the Backups page
# A backup that is the way back from something (a restore, a building replaced from a map file, an import of contacts)
# holds what going back takes, whatever the Backups page says backups hold: the pictures and files, and before a restore
# the settings too. In the data folder that costs nothing: a backup shares the files that are there already (share). The
# other places are given such a backup with what the page says and no more (copy_to): there, every picture and file
# would be copied whole each time.
WAY_BACK = {'before-restore': (*FILES, 'settings'), 'before-replace': FILES, 'before-import': FILES}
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
    """Whether a folder is one of this version's backups (one an earlier version made is not: earlier)."""
    return _is_any(found) and not earlier(found)


def _is_any(found):
    try:           # (never a link to a folder somewhere else: what is done to a backup, taking files out of it, is done there)
        return bool(NAME.match(found.name)) and not found.is_symlink() and (found / 'db.sqlite3').is_file()
    except OSError:                             # (one that cannot be looked into does not hide the rest)
        return False


FIRST_READ = (1, 3)             # the first version whose backups this one reads
_made_by = {}                   # a backup's folder -> (when its backup.json was written, the earlier version it names, or None)


def earlier(found):
    """The version that made a backup, where it is one before FIRST_READ, else None. Its backups are left as they
    are: neither listed, thinned, verified nor restored here. One is restored by going back to the version that made
    it. (Asked of every folder whenever backups are listed: what each says is read once, where it could be read: a
    read that failed, a network share's moment, say, is tried again next time, never kept as the answer.)"""
    try:
        written = (found / 'backup.json').stat().st_mtime_ns
    except OSError:
        return None
    if _made_by.get(found, (None,))[0] != written:
        said, _ = json_in(found / 'backup.json')
        if not isinstance(said, dict):
            return None
        version = said.get('version')
        number = re.match(r'(\d+)\.(\d+)\.', version) if isinstance(version, str) else None
        _made_by[found] = (written, version if number and (int(number[1]), int(number[2])) < FIRST_READ else None)
    return _made_by[found][1]


def earlier_in(place):
    """The backups in a place that an earlier version made (earlier), oldest first."""
    try:
        return sorted(f for f in place.iterdir() if _is_any(f) and earlier(f))
    except OSError:
        return []


def remove_earlier():
    """Delete every backup an earlier version made, from every place that can be reached (in turn with backups and
    restores: alone). Returns how many backups were deleted (by name: one in two locations is one), how many could not
    be, and the places that could not be reached, where some may be still."""
    with alone():
        done, left, away = set(), set(), []
        for place in places():
            if not reachable(place):
                away.append(place)
                continue
            for backup in earlier_in(place):
                try:
                    discard(backup)
                    done.add(backup.name)
                except OSError as e:
                    log.warning('Backup %s in %s could not be deleted: %s', backup.name, place, e)
                    left.add(backup.name)
        return len(done - left), len(left), away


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
    hexed = lambda value: value if isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) else None
    maps = said.get('maps')
    if not (isinstance(maps, dict) and all(isinstance(pk, str) and pk.isascii() and pk.isdigit() and isinstance(m, list) and len(m) == 3 and isinstance(m[0], str) and hexed(m[1]) and hexed(m[2])
                                           for pk, m in maps.items())):
        maps = None             # (one that does not record its buildings, or says so in a way no backup does)
    return {'size': said['size'] if isinstance(said.get('size'), int) and said['size'] >= 0 else 0,
            'holds': [key for key in said['holds'] if isinstance(key, str)] if isinstance(said.get('holds'), list) else [],
            'here': [key for key in said['here'] if key in HOLDS] if isinstance(said.get('here'), list) else [],
            'taken': moment(said.get('taken')),
            'fingerprint': hexed(said.get('fingerprint')), 'maps': maps, 'models': hexed(said.get('models')), 'contents': hexed(said.get('contents')),
            'db': hexed(said.get('db')), 'changes': changes_said(said.get('changes'))}


def file_parts(database):
    """Whose each file to download is, as a backup's database has it: {name: 'gear' (a model's or a device's) or
    'downloads' (any other: General's, a building's, a person's)}; {} where it cannot be read."""
    try:
        data = sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro&immutable=1', uri=True)
        try:
            return {name: 'gear' if product or device else 'downloads'
                    for name, product, device in data.execute("select file, product_id, device_id from inventory_download where file != ''") if isinstance(name, str)}
        finally:
            data.close()
    except sqlite3.Error:
        return {}


def changes_said(change):
    """What changed since the backup before, as a backup's backup.json says it (backup_contents.changes), as far as it can be
    believed; None where it says nothing (the first, or one that does not record it) or nothing that can be."""
    if not isinstance(change, dict):
        return None
    buildings = change.get('buildings')
    counts = [change.get(kind) for kind in ('models', 'people', 'files')]
    if not (isinstance(buildings, list) and all(isinstance(b, str) for b in buildings) and all(isinstance(n, int) and n >= 0 for n in counts)):
        return None
    return {'buildings': buildings, 'models': counts[0], 'people': counts[1], 'files': counts[2], 'other': change.get('other') is True}


def marks(backup):
    """What has been said of a backup since it was taken (its marks.json, which no seal covers: it changes), as far as
    it can be believed: {'kind': what a scheduled one is kept as since it was found to be how things stood when another
    kind was asked for (taking), 'until': when it was last found to be how things stood, 'asked': when it was last
    found so as another kind was asked for (kept as one from then), 'keep': True where it is
    marked Keep (to stay until it is deleted: thin), 'note': what someone wrote of it, 'removed': the files deleted
    from Geneseeer that were taken out of it since (prune)}; {} where nothing."""
    said, _ = json_in(backup / MARKS)
    if not isinstance(said, dict):
        return {}
    found = {}
    if said.get('kind') in REMARKED:
        found['kind'] = said['kind']
    if until := moment(said.get('until')):
        found['until'] = until
    if asked := moment(said.get('asked')):
        found['asked'] = asked
    if said.get('keep') is True:
        found['keep'] = True
    if isinstance(said.get('note'), str) and said['note'].strip():
        found['note'] = said['note'].strip()[:MOST_NOTE]
    if isinstance(said.get('removed'), list):
        found['removed'] = [name for name in said['removed'] if isinstance(name, str) and KEPT_NAME.fullmatch(name)]
    return found


def mark(backup, **changes):
    """Say more of a backup (marks: kind, until, a moment, keep, note, removed), in every place that holds it and can be reached now; one
    that cannot is given it when it is brought up to date (bring_up_to_date). (In turn with backups and restores: alone.)"""
    with alone():
        now = {**marks(backup), **changes}
        text = (json.dumps({key: timezone.localtime(value).isoformat(timespec='seconds') if isinstance(value, datetime) else value
                            for key, value in now.items()}, indent=1) + '\n').encode()
        for place in places():
            there = place / backup.name
            try:
                if reachable(place) and there.is_dir():
                    put_marks(there, text)
            except OSError as e:
                log.warning('What is said of backup %s could not be written to %s: %s', backup.name, place, e)


def put_marks(backup, text):
    """Write a backup's marks as they are given (text: the file's bytes), whole: never half-written."""
    new = backup / (MARKS + '.part')
    new.write_bytes(text)
    new.replace(backup / MARKS)


def kind(backup, said=None):
    """What a backup is kept as: '' (scheduled), 'manual', 'before-restore', 'before-replace', 'before-import',
    'before-update' or 'uploaded', as its name says; but a scheduled one marked since as another (marks: said, where
    they have been read already)."""
    named = NAME.match(backup.name)
    own = (named.group(1) or '').removeprefix('-') if named else ''
    return own or (marks(backup) if said is None else said).get('kind', '')


def said_when(backup):
    """When a backup was taken, as a page says it: "Dec 18, 2026, 2:04 AM"."""
    return f'{timezone.localtime(taken_at(backup)):%b %-d, %Y, %-I:%M %p}'


def listing():
    """Every backup in every place that can be reached, newest first: [{'name', 'when', 'why', 'kind' (kind), 'size',
    'holds': what it holds besides the database, 'places', 'own': whether it is this server's (as restored: the first
    place's), 'until': when it was last found to be how things stood, or None, 'note', 'keep' (marks), 'path': its copy in the
    first place that has it, 'said': what it says of itself there (told)}]. Newest by when each was taken (taken_at),
    not by its name: a name is the time in the zone the copy had then, and after its zone changes (a restore brings the
    place's), an earlier backup can bear a later name."""
    found = {}
    for place in places():
        for f in backups_in(place) if reachable(place) else []:
            if f.name not in found:
                said, since = told(f), marks(f)
                found[f.name] = {'name': f.name, 'when': taken_at(f, said), 'size': said.get('size', 0), 'kind': (k := kind(f, since)),
                                 'why': WHY.get(f'-{k}' if k else '', 'Other'), 'until': since.get('until'), 'note': since.get('note', ''),
                                 'keep': since.get('keep', False), 'holds': [key for key in HOLDS if key in said.get('holds', [])], 'places': [], 'own': ours(f),
                                 'path': f, 'said': said}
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


def lineage(database=None):
    """Which database a backup's is (its db.sqlite3), or the data's own (database None): a number a restore gives the
    data anew (SQLite's user_version, which every copy of a database keeps). Two with the same one are one database at
    two times, where an id names the same thing in both: none is given out twice. A restore of an older backup gives
    out again the ids given out since it was taken, to other things. None where it cannot be read."""
    try:
        if database is None:
            connection.ensure_connection()
            return connection.connection.execute('pragma user_version').fetchone()[0]
        data = sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro&immutable=1', uri=True)
        try:
            return data.execute('pragma user_version').fetchone()[0]
        finally:
            data.close()
    except sqlite3.Error:
        return None


def same_ids(backup, said=None):
    """Whether what a backup names by its ids (a building, a device, a person, a login, a folder) is named so here: it
    was taken by this installation, records its map files, and is of this very database (lineage:
    no restore since). Otherwise what it holds is matched with what is here by names."""
    said = told(backup) if said is None else said
    by, _ = json_in(backup / 'backup.json')
    here = lineage()
    return (not backup.name.endswith('-uploaded') and isinstance(by, dict) and by.get('by') == hosting.installation() and said.get('maps') is not None
            and here is not None and lineage(backup / 'db.sqlite3') == here)


def note_damaged(backup, inside):
    """Say that one part of a backup was found not as it was written (as verifying does: checked), with what was found
    of it before; its page then offers Repair."""
    wrong = (checked()['places'].get(str(backup.parent), {}).get(backup.name) or {}).get('wrong') or []
    if [inside, 'damaged'] not in wrong:
        note_checked({backup.parent: {backup.name: [*wrong, [inside, 'damaged']]}})


def settings_in(backup):
    """The settings a backup keeps, read once to be applied, so that what is applied is what was checked, and whether
    they are this server's own (ours: its seal over these very settings): (settings, own). (None, False) where it keeps
    none, or they cannot be read (json_in)."""
    settings, kept = json_in(backup / 'hosting.json')
    return (settings, ours(backup, kept)) if isinstance(settings, dict) else (None, False)


def chosen(backup, server=False, whoever=False):
    """What a restore puts back of a backup's settings (read once: settings_in), each as this version takes it: the
    place's always (hosting.PLACE), and with server this machine's too (hosting.MACHINE), of a backup this server
    sealed or, whoever, of any; never how backups are kept (hosting.BACKUP_SETTINGS), nor where this server listens and whose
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
        if key in settings and key not in hosting.BACKUP_SETTINGS + THIS_SERVERS_OWN:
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
        if reachable(place) and is_one(place / name):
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


def make(place, name, why, holds, database, here=(), look=None):
    """Write one backup into a place, whole, then give it its name: a backup is never seen half-made.
    database: writes the database to the path it is given. here: what of holds it holds in the data folder alone (take).
    look: what is said of it besides (backup_contents), as read from its database once written (looked); where that
    says nothing has changed since the newest backup (None), no backup is made, and None is returned."""
    part = place / (name + '.part')
    shutil.rmtree(part, ignore_errors=True)
    try:
        part.mkdir(parents=True)
        part.chmod(0o700)
        database(part / 'db.sqlite3')
        seen = look(part / 'db.sqlite3') if look else {}
        if seen is None:                            # (nothing has changed since the newest: no second copy of the same is made)
            shutil.rmtree(part, ignore_errors=True)
            return None
        before = _shared_with(place)
        if set(FILES) & set(holds):
            whose = file_parts(part / 'db.sqlite3')
            copied = 0                              # pictures and files the backup before already had, and that could not be shared with it
            for under, folder in (('media', Path(settings.MEDIA_ROOT)), ('files', hosting.DATA / 'files')):
                for kept in folder.rglob('*') if folder.is_dir() and (under == 'files' or 'pictures' in holds) else []:
                    if kept.is_file() and not kept.is_symlink():
                        inside = kept.relative_to(folder)
                        if under == 'files' and whose.get(inside.as_posix()) not in holds:
                            continue                # (a model's or a device's, or any other in Downloads, as backups hold them; and none that nothing names)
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
        describe(part, why, holds, here, **(record(part, newest(place), seen) if look else {}))
        seal(part, name)
        (part / 'db.sqlite3').chmod(0o600)
        read_back(part)
        part.replace(place / name)
    except BaseException:                           # whatever stopped it (a full disk, the server being stopped): nothing half-made is left behind
        shutil.rmtree(part, ignore_errors=True)
        raise
    note_checked({place: {name: []}})
    return place / name


def _shared_with(place, backup=None):
    """The backup in a place a new one there shares its pictures and files with, by their names (the last by name):
    never one uploaded, whose files under a name may not be this server's; and none at all for one uploaded."""
    if backup is not None and backup.name.endswith('-uploaded'):
        return None
    return next((b for b in reversed(backups_in(place)) if not b.name.endswith('-uploaded')), None)


def newest(place, now=None):
    """The backup in a place taken last (by when it says it was: taken_at), but one uploaded (from elsewhere, perhaps:
    not how things stood here) or one that claims a time to come (the clock was wrong when it was taken: one taken now
    follows the last before it), or None."""
    soon = (now or timezone.now()) + timedelta(minutes=1)
    return max((f for f in backups_in(place) if not f.name.endswith('-uploaded') and taken_at(f) <= soon), key=lambda f: (taken_at(f), f.name), default=None)


def _same_or_written(target, data, like):
    """Put one of the files said of a backup in it (backup_contents): shared with the backup before's (like) where that is
    the very same, as read now, else written."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if like is not None and like.is_file() and like.stat().st_size == len(data) and contents.sha(like.read_bytes()) == contents.sha(data):
            os.link(like, target)
            return
    except OSError:
        pass
    target.write_bytes(data)


def record(part, before, look):
    """Write what is said of a backup besides its database (backup_contents): each building's map file, the models list
    and its contents, each shared with the backup before's (before) where it is the same; returns what its backup.json
    says of them, with what changed since that one. (look: as looked has it; where it says too little, so does this.)"""
    if 'maps' not in look:
        return {key: look[key] for key in ('fingerprint',) if key in look}
    had = told(before) if before is not None else {}
    was = had.get('maps') or {}
    maps = {}
    for pk, (called, file, digest, own) in look['maps'].items():
        _same_or_written(part / 'maps' / f'{pk}.json.gz', file, before / 'maps' / f'{pk}.json.gz' if pk in was and was[pk][1] == digest else None)
        maps[pk] = [called, digest, own]
    _same_or_written(part / 'models.json.gz', look['models'], before / 'models.json.gz' if before is not None and had.get('models') == contents.sha(look['models']) else None)
    kept = contents.packed({'needs': look['needs'], 'digests': look['digests']})
    _same_or_written(part / 'contents.json.gz', kept, before / 'contents.json.gz' if before is not None and had.get('contents') == contents.sha(kept) else None)
    said = {'fingerprint': look['fingerprint'], 'maps': maps, 'models': contents.sha(look['models']), 'contents': contents.sha(kept)}
    earlier = {**had, 'digests': (contents.unpacked(before / 'contents.json.gz') or {}).get('digests')} if had.get('maps') is not None else None
    said['changes'] = contents.changes(earlier, {**said, 'digests': look['digests']})
    return said


def describe(backup, why, holds, here=(), **more):
    """Write a backup's own account of itself (backup.json): when, why, by which version and copy, and what it holds
    (here: what of that it holds in the data folder alone, as the way back from what it was taken before: WAY_BACK;
    more: what is said of it besides its database, as record has it)."""
    files = [f for f in backup.rglob('*') if f.is_file()]
    (backup / 'backup.json').write_text(json.dumps({
        'taken': timezone.localtime().isoformat(timespec='seconds'), 'why': why or 'scheduled', 'version': VERSION, 'by': hosting.installation(),
        'holds': ['database'] + [key for key in HOLDS if key in holds], **({'here': [key for key in HOLDS if key in here]} if here else {}),
        'size': sum(f.stat().st_size for f in files), 'files': len(files), 'db': _digest(backup / 'db.sqlite3'), **more}, indent=1) + '\n')


def copy_to(place, backup):
    """Put a backup that is in the data folder into another place that does not have it yet. What it holds in the data
    folder alone (as the way back from something: WAY_BACK) stays there: the place is given what the Backups page says
    backups hold, with its own account of that and this server's seal on it."""
    if (place / backup.name).exists():
        return
    said, _ = json_in(backup / 'backup.json')
    here = set(told(backup).get('here', ()))           # (nothing, where its own account cannot be read: it is copied as it is)
    whose = file_parts(backup / 'db.sqlite3') if here & {'gear', 'downloads'} else {}
    stays = lambda inside: bool(here) and (inside.as_posix() == 'backup.json' or ('pictures' in here and inside.parts[0] == 'media')
                                           or (inside.parts[0] == 'files' and (whose[inside.name] in here if inside.name in whose else bool(here & {'gear', 'downloads'})))
                                           or ('settings' in here and inside.as_posix() == 'hosting.json'))
    part = place / (backup.name + '.part')
    shutil.rmtree(part, ignore_errors=True)
    try:
        part.mkdir(parents=True)
        part.chmod(0o700)
        before = _shared_with(place, backup)
        copied = 0
        for f in backup.rglob('*'):
            if f.is_file() and not stays(f.relative_to(backup)):
                inside = f.relative_to(backup)
                if before and (inside.parts[0] == 'maps' or inside.as_posix() in ('models.json.gz', 'contents.json.gz')):      # (as they were in the one before)
                    _same_or_written(part / inside, f.read_bytes(), before / inside)
                    continue
                had = before / inside if before and inside.parts[0] in UPLOADED else None
                copied += not share(f, part / inside, had) and bool(had and had.is_file())
        if here:
            files = [f for f in part.rglob('*') if f.is_file()]
            (part / 'backup.json').write_text(json.dumps({
                **{key: value for key, value in said.items() if key not in ('here', 'seal')}, 'holds': [key for key in told(backup).get('holds', ()) if key not in here],
                'size': sum(f.stat().st_size for f in files), 'files': len(files)}, indent=1) + '\n')
            seal(part, backup.name)
        said_if_full(place, copied)
        read_back(part)
        part.replace(place / backup.name)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    note_checked({place: {backup.name: []}})


# How backups thin out as they age (weigh): every backup is kept for ALL days; after that, the one that shows how things
# stood at the start of each day for DAILY days, of each week (from Sunday) for WEEKLY, of each month for as long as
# History says (HISTORY_DAYS: None, for good). One taken by hand or before a change, and one uploaded, from its upload,
# for SPECIAL at least; one marked Keep until it is deleted. The newest good backup is never taken away.
ALL, DAILY, WEEKLY, SPECIAL = 2, 14, 60, 30          # days
HISTORY_DAYS = {'3m': 92, '6m': 183, '1y': 366, '2y': 731, '5y': 1827, 'forever': None}
HISTORY_SAID = {'3m': '3 months', '6m': '6 months', '1y': '1 year', '2y': '2 years', '5y': '5 years', 'forever': 'for good'}


def good(backup, said=None):
    """Whether a backup can stand for how things stood: it says when it was taken and what it holds (its backup.json can
    be read). Only such a one shows the start of a day, a week or a month, and the newest of them is never taken away."""
    return bool(told(backup) if said is None else said)


def _midnight(day):
    """The moment a day began, in this copy's time zone."""
    return timezone.make_aware(datetime.combine(day, datetime.min.time()))


def shows(order, now):
    """The day, week and month whose start each backup shows (the latest of each): it was the newest when they began.
    order: (backup, when it was taken) for this data's own good backups, oldest first. So what is kept of each day, week
    and month depends on nothing but when the backups were taken: a schedule changed later changes nothing of it, and
    the days a backup stood for while nothing changed are its own. {backup: {'day', 'week', 'month'}: a date or None}."""
    found = {}
    for i, (backup, when) in enumerate(order):
        then = order[i + 1][1] if i + 1 < len(order) else now          # (it was the newest until the next was taken)
        last = timezone.localtime(then).date()
        if _midnight(last) >= then:
            last -= timedelta(days=1)
        slots = {'day': last, 'week': last - timedelta(days=(last.weekday() + 1) % 7), 'month': last.replace(day=1)}
        found[backup] = {key: day if _midnight(day) >= when else None for key, day in slots.items()}
    return found


def until(backup, sort, since, slots, when, history):
    """When a backup's time comes, and why it is kept that long: the longest of what applies to it ((None, why): never).
    sort: what it is kept as (kind); since: its marks; slots: what it shows (shows); history: the History setting."""
    if since.get('keep'):
        return None, 'Marked Keep'
    spans = [(when + timedelta(days=ALL), f'Every backup is kept for {ALL} days')]
    asked = max(when, since['asked']) if since.get('asked') else when          # (asked for again, nothing having changed: from then)
    if sort == 'uploaded':
        spans.append((when + timedelta(days=SPECIAL), 'An uploaded backup is kept for a month from its upload'))
    elif sort:
        spans.append((asked + timedelta(days=SPECIAL), 'A manual backup is kept for a month' if sort == 'manual' else 'One taken before a change is kept for a month'))
    if slots.get('day'):
        spans.append((_midnight(slots['day']) + timedelta(days=DAILY), 'One backup a day is kept for 2 weeks'))
    if slots.get('week'):
        spans.append((_midnight(slots['week']) + timedelta(days=WEEKLY), 'One backup a week is kept for 2 months'))
    if slots.get('month'):
        if HISTORY_DAYS[history] is None:
            return None, 'One backup a month is kept for good'
        spans.append((_midnight(slots['month']) + timedelta(days=HISTORY_DAYS[history]), f'One backup a month is kept for {HISTORY_SAID[history]}'))
    return max(spans, key=lambda span: span[0])


def weigh(place, now=None):
    """Every backup in a place, oldest first, with when its time comes and why (until), and whether it has come: [{'path',
    'when', 'kind', 'slots', 'until', 'why', 'due', 'newest'}]. Nothing is taken away here (thin does). One uploaded is of
    another day, or another copy: it shows no day's start and is never the newest. One that claims a time to come (taken
    while the clock was wrong) is never due before then. The newest good one is never due: it holds the data as it
    stands for as long as nothing changes."""
    now = now or timezone.now()
    history = hosting.load()['backup_history']
    seen = []
    for f in backups_in(place):
        said, since = told(f), marks(f)
        seen.append({'path': f, 'when': taken_at(f, said), 'kind': kind(f, since), 'since': since, 'good': good(f, said)})
    seen.sort(key=lambda b: (b['when'], b['path'].name))
    own = [b for b in seen if b['good'] and b['kind'] != 'uploaded' and b['when'] <= now + timedelta(minutes=1)]
    slots = shows([(b['path'], b['when']) for b in own], now)
    newest = own[-1]['path'] if own else None
    for b in seen:
        b['slots'] = slots.get(b['path'], {})
        b['until'], b['why'] = (until(b['path'], b['kind'], b.pop('since'), b['slots'], b['when'], history) if b['good'] else
                                (None, 'Its own account (backup.json) cannot be read: kept until you delete it'))
        b['newest'] = b['path'] == newest
        b['due'] = b['until'] is not None and b['until'] <= now and not b['newest']
    return seen


def thin(place, now=None):
    """Take away the backups in a place whose time has come (weigh), and what a backup cut short left behind. Nothing is
    taken away while backups are failing (overdue: what is kept is how things stood before), or while the settings
    cannot be read. It is done after each backup is taken (spread): a new one is always there first. Returns those
    taken away."""
    with alone():                       # (in turn with backups and restores: never a copy being made, nor one being restored from)
        return _thin(place, now)


def _thin(place, now):
    if hosting.broken():                # (what is kept cannot be read just now: none are thrown away on a guess)
        return []
    for left in place.glob('geneseeer-*.part'):         # what a backup that was cut short left behind, an hour on
        if time.time() - left.stat().st_mtime > 3600:
            shutil.rmtree(left, ignore_errors=True)
    for left in place.glob('geneseeer-*.upload'):       # and the file of one brought in, where that was cut short before it was unpacked (take_in)
        if time.time() - left.stat().st_mtime > 3600:
            left.unlink(missing_ok=True)
    for left in place.glob('geneseeer-*.gone'):         # and what a removal cut short left behind (discard): nothing writes into it
        shutil.rmtree(left, ignore_errors=True)
    if overdue(now):
        return []
    gone = []
    for b in weigh(place, now):
        if b['due'] and not earlier(b['path']):         # (asked again as it goes: never one an earlier version made)
            try:
                discard(b['path'])
                gone.append(b['path'])
            except OSError as e:
                log.warning('Backup %s could not be thinned out: %s', b['path'].name, e)
    return gone


def discard(backup):
    """Take a backup away: out of the list first, in one step (renamed NAME.gone, which no backup is called), then off
    the disk. Whatever stops it midway (the server, the power) leaves no half of it listed as damaged, nor any of it
    where nothing would find it: what is left goes at the next thinning (_thin). OSError where it cannot be moved."""
    going = backup.with_name(f'{backup.name}.gone')
    shutil.rmtree(going, ignore_errors=True)            # (one left by a removal cut short under the same name)
    os.rename(backup, going)
    shutil.rmtree(going, ignore_errors=True)


# ---------- deleted files: kept in the backups for a while, then taken out of them ----------

def needed(backup):
    """The files to download a backup's data names (its contents: backup_contents.needs), by the names they are kept
    under; None where it does not say (one taken without its contents)."""
    said = contents.unpacked(backup / 'contents.json.gz')
    needs = said.get('needs') if isinstance(said, dict) else None
    if not isinstance(needs, dict):
        return None
    return {key.removeprefix('files/') for key in needs if isinstance(key, str) and FILE.match(key)}


def held(backup):
    """The files to download a backup holds itself, by the names they are kept under."""
    found = backup / 'files'
    return {f.name for f in found.iterdir() if KEPT_NAME.fullmatch(f.name) and f.is_file() and not f.is_symlink()} if found.is_dir() and not found.is_symlink() else set()


def gone(place):
    """The files deleted from Geneseeer (or replaced: a new one is kept under a new name) that backups in a place still
    hold: {name: (when it was found gone, [the backups holding it])}. One is gone once a backup taken after every one
    that named or held it names it no more (needed: one that does not say is passed over), and it is not in the data
    folder. One deleted since the newest backup is not gone yet: the next backup says
    so. Backups uploaded (from elsewhere, perhaps) say nothing of it, and keep what they hold."""
    order = []
    for b in backups_in(place):
        if b.name.endswith('-uploaded'):
            continue
        said = told(b)
        has = held(b)
        names = needed(b) if said else None
        order.append((taken_at(b, said), b.name, b, has, names))
    order.sort(key=lambda x: (x[0], x[1]))
    last = {}
    for i, (_, _, _, has, names) in enumerate(order):
        for name in has | (names or set()):
            last[name] = i
    there = hosting.DATA / 'files'
    found = {}
    for name, i in last.items():
        holding = [b for _, _, b, has, _ in order if name in has]
        after = next((when for when, _, _, _, names in order[i + 1:] if names is not None), None)
        if holding and after is not None and not (there / name).exists():
            found[name] = (after, holding)
    return found


def prune(place, now=None):
    """Take out of the backups in a place the deleted files whose time in them is up (gone: as long as the Deleted
    files setting says, from when each was found gone), to free the room they take. Each backup that held one says so
    (marks: removed): a restore from it then goes without the file, and says so. Returns the names taken out, with how
    large each was."""
    if hosting.broken():
        return []
    days = hosting.load()['backup_deleted']
    if days == '0':                     # (as long as the backups that hold them)
        return []
    now = now or timezone.now()
    due = []
    for name, (when, holding) in gone(place).items():
        if when + timedelta(days=int(days)) <= now:
            due.append((name, holding))
    return take_out(due)


def take_out(due):
    """Take files out of the backups that hold them (due: [(name, [backups])]), and say so in each backup's marks
    (removed). Returns [(name, how large it was)]."""
    sizes, freed, each = {}, set(), {}
    with alone():
        for name, holding in due:
            for b in holding:
                if not ((b / 'files').is_symlink() or (b / 'files' / name).is_symlink()):         # (a link: what it points at is not the backup's to take out)
                    each.setdefault(b, []).append(name)
        for b, names in each.items():
            # (What it goes without is said in its marks first, then taken out: a stop between the two leaves a file said
            # to be gone that is still there, taken out the next time; never one gone that nothing says is gone.)
            mark(b, removed=sorted({*marks(b).get('removed', ()), *names}))
            kept_on = []
            for name in names:
                kept = b / 'files' / name
                try:
                    sizes[name] = sizes.get(name) or kept.stat().st_size
                    kept.unlink()
                    freed.add(name)
                except FileNotFoundError:
                    pass
                except OSError as e:
                    log.warning('Deleted file %s could not be taken out of backup %s: %s', name, b.name, e)
                    kept_on.append(name)
            if kept_on:
                mark(b, removed=sorted(set(marks(b).get('removed', ())) - set(kept_on)))
        out = [(name, sizes.get(name, 0)) for name, _ in due if name in freed]
    if out:
        log.info('Deleted files taken out of the backups, their time in them up: %s.', ', '.join(name for name, _ in out[:10]) + (f' and {len(out) - 10} more' if len(out) > 10 else ''))
    return out


def deleted(now=None):
    """The deleted files the backups in the data folder still hold (gone), newest gone first: [{'name': as it is kept,
    'filename': as it was listed, 'where': where it was (was_in), 'size', 'gone': when it was found gone, 'leaves':
    when it is taken out of the backups (None: not while they last), 'backup': the newest holding it}]. It leaves at the
    end of Deleted files, or sooner as the backups holding it are thinned out (weigh): with the last of them."""
    days = hosting.load()['backup_deleted']
    ends = {b['path'].name: None if b['newest'] else b['until'] for b in weigh(folder(), now)}          # (the newest stays while it is: no end)
    found = []
    for name, (when, holding) in gone(folder()).items():
        newest_holding = max(holding, key=lambda b: (taken_at(b), b.name))
        try:
            size = (newest_holding / 'files' / name).stat().st_size
        except OSError:
            continue
        filename, where = was_in(newest_holding, name)
        lasts = [ends.get(b.name) for b in holding]
        held = None if None in lasts else max(lasts)            # (when the last backup holding it goes)
        kept = None if days == '0' else when + timedelta(days=int(days))
        found.append({'name': name, 'filename': filename or name, 'where': where, 'size': size, 'gone': when,
                      'leaves': min((t for t in (kept, held) if t is not None), default=None), 'backup': newest_holding})
    return sorted(found, key=lambda f: (f['gone'], f['name']), reverse=True)


def listed_as(backup, name):
    """The name a file kept under name was listed as, in a backup's data; None where it cannot be read."""
    return was_in(backup, name)[0]


def was_in(backup, name):
    """What a backup's data says of a file kept under name: (the name it was listed as, where it was: "General /
    Installers", "Buildings / Northgate", "Aruba AP-515 (model)"); (None, '') where it cannot be read."""
    try:
        data = sqlite3.connect(f'{(backup / "db.sqlite3").resolve().as_uri()}?mode=ro', uri=True)
        try:
            row = data.execute('select filename, folder_id, product_id, device_id, person_id, building_id, account_id from inventory_download where file = ?',
                               (name,)).fetchone()
            if not row:
                return None, ''
            filename, folder_id, product, device, person, building, account = row
            one = lambda sql, pk: (data.execute(sql, (pk,)).fetchone() or ('',))
            if product:
                return filename, f'{" ".join(filter(None, one("select maker, name from inventory_product where id = ?", product)))} (model)'
            if device:
                return filename, f'{one("select name from inventory_device where id = ?", device)[0]} (device)'
            if person:
                return filename, f'{" ".join(filter(None, one("select first_name, last_name from inventory_person where id = ?", person)))} (staff member)'
            trail, seen = [], set()
            while folder_id and folder_id not in seen and len(trail) < 50:          # (the folders it was in, from the top)
                seen.add(folder_id)
                called, folder_id = data.execute('select name, parent_id from inventory_folder where id = ?', (folder_id,)).fetchone() or ('', None)
                trail.insert(0, called)
            top = (['Buildings', one('select name from inventory_building where id = ?', building)[0]] if building
                   else ['Users', one('select username from auth_user where id = ?', account)[0]] if account else ['General'])
            return filename, ' / '.join(str(x) for x in top + trail if x)
        finally:
            data.close()
    except sqlite3.Error:
        return None, ''


# ---------- verified: each backup read back as it is written, and every one again each night ----------

CHECKED = 'checked.json'        # in the data folder's backups/: when each backup in each location was last verified, and what was wrong with it


def _read(path, seen=None):
    """A file's SHA-256 as it reads now; None where it cannot be read (missing, or the disk fails). seen: what was
    read already (by device, inode, size and time), so that a file shared by many backups is read once."""
    try:
        found = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(found.st_mode):
            return None
        key = (found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns)
        if seen is not None and key in seen:
            return seen[key]
        digest = _digest(path)
    except OSError:
        return None
    if seen is not None:
        seen[key] = digest
    return digest


def expected(backup, said=None, needs=None):
    """What each part of a backup should read as (its SHA-256), as it was recorded when the backup was written:
    {inside: SHA-256 or None (recorded nowhere: read through, at least)}, for its database, map files, models list and
    contents, and the pictures and files its contents name (or, for a file, its database)."""
    said = told(backup) if said is None else said
    want = {'db.sqlite3': said.get('db')}
    for pk, (_, digest, _) in (said.get('maps') or {}).items():
        want[f'maps/{pk}.json.gz'] = digest
    for key in ('models', 'contents'):
        if said.get(key):
            want[f'{key}.json.gz'] = said[key]
    if needs is None:
        listed = contents.unpacked(backup / 'contents.json.gz') if said.get('contents') else None
        needs = listed.get('needs') if isinstance(listed, dict) and isinstance(listed.get('needs'), dict) else {}
    for inside, entry in needs.items():
        if isinstance(inside, str) and (PICTURE.match(inside) or FILE.match(inside)) and isinstance(entry, list) and len(entry) == 2:
            want[inside] = entry[1] if isinstance(entry[1], str) and re.fullmatch(r'[0-9a-f]{64}', entry[1]) else None
    return want


def recorded_files(database):
    """The SHA-256 each file to download was recorded with when it came, as a backup's database has it: {name: SHA-256}."""
    try:
        data = sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro&immutable=1', uri=True)
        try:
            return {name: digest.lower() for name, digest in data.execute("select file, sha256 from inventory_download where sha256 != ''")
                    if isinstance(name, str) and isinstance(digest, str)}
        finally:
            data.close()
    except sqlite3.Error:
        return {}


def verify(backup, seen=None, whole=True, only=None):
    """What is wrong with a backup as it reads now: [[what, how]], [] where nothing. Read: its own account of itself
    (backup.json); its database, as SQLite checks one and against the SHA-256 it was written with; its map files, models
    list and contents against theirs; and, whole, every picture and file it holds, against the SHA-256 recorded of it
    (expected), or read through at least, and any its contents name that it should hold and does not. seen: as _read
    has it. only: those parts alone (what was found wrong before, read again)."""
    said, _ = json_in(backup / 'backup.json')
    if not isinstance(said, dict):
        return [['backup.json', 'cannot be read']]
    said = told(backup)
    wrong = []
    asked = lambda inside: only is None or inside in only
    if asked('db.sqlite3'):
        try:
            data = sqlite3.connect(f'{(backup / "db.sqlite3").resolve().as_uri()}?mode=ro&immutable=1', uri=True)
            try:
                sound = data.execute('pragma integrity_check').fetchone()[0] == 'ok'
            finally:
                data.close()
        except sqlite3.Error:
            sound = False
        digest = _read(backup / 'db.sqlite3')
        if digest is None:
            wrong.append(['db.sqlite3', 'missing' if not (backup / 'db.sqlite3').exists() else 'cannot be read'])
        elif not sound or (said['db'] and digest != said['db']):
            wrong.append(['db.sqlite3', 'damaged'])
    want = expected(backup, said)
    files = recorded_files(backup / 'db.sqlite3') if whole else {}
    whose = file_parts(backup / 'db.sqlite3') if whole else {}
    removed = set(marks(backup).get('removed', ()))
    held = set()
    for under in UPLOADED if whole else ():
        for f in (backup / under).rglob('*') if (backup / under).is_dir() else ():
            inside = f.relative_to(backup).as_posix()
            if (PICTURE.match(inside) or FILE.match(inside)) and f.is_file() and not f.is_symlink():
                held.add(inside)
    for inside in sorted(set(want) - {'db.sqlite3'} | held):
        if not asked(inside) or (not whole and inside.split('/')[0] in UPLOADED):
            continue
        holds_it = inside in held or inside.split('/')[0] not in UPLOADED
        if not holds_it:                    # (one its contents name: it should be here where the backup holds pictures and files)
            part = 'pictures' if inside.startswith('media/') else whose.get(inside.removeprefix('files/'), 'downloads')
            if want.get(inside) and part in said['holds'] and inside.removeprefix('files/') not in removed:
                wrong.append([inside, 'missing'])
            continue
        digest = _read(backup / inside, seen)
        should = (want.get(inside) or files.get(inside.removeprefix('files/'))) if inside.startswith('files/') else want.get(inside)
        if digest is None:
            wrong.append([inside, 'missing' if not (backup / inside).exists() else 'cannot be read'])
        elif should and digest != should:
            wrong.append([inside, 'damaged'])
    return wrong


def read_back(part):
    """Read a backup back as it has just been written, its database and what is said of it (verify, but its pictures
    and files: those are read every night): OSError where it does not read as written, for it to be thrown away."""
    wrong = verify(part, whole=False)
    if wrong:
        raise OSError(f'it did not read back as written ({", ".join(f"{what} {how}" for what, how in wrong[:3])})')


def checked():
    """What verifying last found, as kept: {'night': when every backup was last verified, or None, 'places': {place:
    {backup name: {'at': when, 'wrong': [[what, how]]}}}}."""
    said, _ = json_in(folder() / CHECKED)
    said = said if isinstance(said, dict) else {}
    places_said = {}
    for place, found in (said.get('places') or {}).items() if isinstance(said.get('places'), dict) else ():
        if isinstance(place, str) and isinstance(found, dict):
            places_said[place] = {name: {'at': moment(entry.get('at')), 'wrong': [w for w in entry.get('wrong', []) if isinstance(w, list) and len(w) == 2 and all(isinstance(x, str) for x in w)]}
                                  for name, entry in found.items() if isinstance(name, str) and NAME.match(name) and isinstance(entry, dict) and moment(entry.get('at'))}
    return {'night': moment(said.get('night')), 'places': places_said}


def note_checked(found, night=False, since=None, at=None):
    """Keep what verifying found ({place: {backup name: [[what, how]]}}), as of now. night: a whole night's check, of
    every backup in those places, begun at since, each read at at ({place: {backup name: a moment}}): what was kept of
    the backups there before is replaced, but what was found of one after the check read it (one written or repaired
    while it went on)."""
    with alone():
        now = timezone.now()
        had = checked()
        for place, them in found.items():
            old = had['places'].get(str(place), {})
            entry = {} if night else dict(old)
            read = (at or {}).get(place, {})
            entry.update({name: {'at': read.get(name, now), 'wrong': wrong} for name, wrong in them.items()})
            if night and since is not None:
                entry.update({name: e for name, e in old.items() if e['at'] > entry.get(name, {'at': since})['at']})
            had['places'][str(place)] = entry
        if night:
            had['night'] = now
        stamp = lambda when: timezone.localtime(when).isoformat(timespec='seconds') if when else None
        text = json.dumps({'night': stamp(had['night']), 'places': {place: {name: {'at': stamp(e['at']), 'wrong': e['wrong']} for name, e in sorted(them.items())}
                                                                     for place, them in had['places'].items()}}, indent=1) + '\n'
        try:
            new = folder() / (CHECKED + '.part')
            new.write_text(text)
            new.replace(folder() / CHECKED)
        except OSError as e:
            log.warning('What verifying the backups found could not be kept: %s', e)


_up_since = time.time()


def night_due(now=None):
    """Whether every backup is to be verified again now: once a night, between 2 and 6 in the morning (local time),
    or at any hour where that has not been for two days (a server that is off at night)."""
    now = timezone.localtime(now or timezone.now())
    last = checked()['night']
    if 2 <= now.hour < 6:
        return last is None or timezone.localtime(last).date() < now.date()
    return (last.timestamp() if last else _up_since) < now.timestamp() - 2 * 24 * 3600


def verify_all():
    """Verify every backup in every location that can be reached, whole (verify): each file shared by many backups is
    read once. What is found wrong is read again holding what backups and restores hold (alone: never a backup
    being thinned away, or a file being taken out), and said in the activity log. Returns {place: {name: wrong}}."""
    found, began, read = {}, timezone.now(), {}
    for place in places():
        if not reachable(place):
            continue
        seen, found[place], read[place] = {}, {}, {}
        for b in backups_in(place):
            wrong = verify(b, seen)
            if wrong:
                with alone():
                    wrong = verify(b, only={what for what, _ in wrong}) if b.is_dir() else None
            if wrong is not None:
                found[place][b.name], read[place][b.name] = wrong, timezone.now()
    note_checked(found, night=True, since=began, at=read)
    _walks[0] += 1
    bad = [(place, name, wrong) for place, them in found.items() for name, wrong in them.items() if wrong]
    for place, name, wrong in bad:
        log.error('Backup %s in %s is damaged: %s. Repair it on Settings → Backups.', name, place,
                  ', '.join(f'{what} {how}' for what, how in wrong[:5]) + (f' and {len(wrong) - 5} more' if len(wrong) > 5 else ''))
    if not bad:
        log.info('Verified every backup: %s, all as written.', ', '.join(f'{len(them)} in {place}' for place, them in found.items()) or 'none yet')
    return found


def repair(name, made=None):
    """Put right what is wrong with a backup's copies (verify), each part from a sound copy of it: the same backup's in
    another location, or, for a picture or file, the one in use, where it reads as recorded. Each is written beside
    the damaged one, read back, then put in its place; the backup is verified again. A part put right in one backup
    is shared with the others in the same location that want the very same (made: {(location, SHA-256): the part put
    right}, kept from one backup to the next), as it was before it was damaged: a file shared by many backups is
    written once. A map file, the models list or the contents with no sound copy anywhere is made again from the
    backup's own database (remade), where that reads as was recorded. Returns what could not be put right: [[location, what, why]]."""
    if not NAME.match(name):
        raise ValueError('That backup no longer exists.')
    made = {} if made is None else made
    with alone():
        copies = {place: place / name for place in places() if reachable(place) and is_one(place / name)}
        left, found, fixed, seen, again = [], {}, 0, {}, {}
        for place, backup in copies.items():
            wrong = verify(backup)
            want = expected(backup)
            files = recorded_files(backup / 'db.sqlite3')
            for inside, _ in wrong:
                should = want.get(inside) or (files.get(inside.removeprefix('files/')) if inside.startswith('files/') else None)
                sources = [c / inside for p, c in copies.items() if p != place]
                if inside.startswith('media/'):
                    sources.append(Path(settings.MEDIA_ROOT) / inside.removeprefix('media/'))
                elif inside.startswith('files/'):
                    sources.append(hosting.DATA / 'files' / inside.removeprefix('files/'))
                shared = made.get((place, should))
                if shared is not None and _read(shared, seen) != should:
                    shared = None
                source = shared or next((f for f in sources if should and _read(f, seen) == should), None)
                if source is None and should and not inside.split('/')[0] in UPLOADED:
                    if backup not in again:
                        again[backup] = remade(backup)
                    source = next((raw for raw in [again[backup].get(inside)] if raw and hashlib.sha256(raw).hexdigest() == should), None)
                if source is None:
                    left.append([place, inside, 'no sound copy'])
                    continue
                coming = backup / f'{inside}.{secrets.token_hex(4)}.part'
                try:
                    coming.parent.mkdir(parents=True, exist_ok=True)
                    if isinstance(source, bytes):
                        coming.write_bytes(source)
                    elif not (shared is not None and _linked(shared, coming)):
                        shutil.copy2(source, coming)
                    if _read(coming, seen if shared is not None else None) != should:          # (a copy just written is read through)
                        raise OSError('it did not read back as written')
                    coming.replace(backup / inside)
                    made[(place, should)] = backup / inside
                    fixed += 1
                except OSError as e:
                    log.warning('Repairing %s in backup %s in %s failed: %s', inside, name, place, e)
                    left.append([place, inside, e.strerror or str(e)])
                finally:
                    coming.unlink(missing_ok=True)
            found.setdefault(place, {})[name] = verify(backup)
        note_checked(found)
        _walks[0] += 1
    lost = [what for _, what, why in left if why == 'no sound copy']          # (the others said why as each failed)
    if fixed:
        log.info('Backup %s repaired: %s put right from a sound copy%s.', name, f'{fixed} part' + ('' if fixed == 1 else 's'),
                 f'; {len(left)} could not be' + (', with no sound copy anywhere' if len(lost) == len(left) else '') if left else '')
    elif lost:
        log.error('Backup %s could not be repaired: no sound copy of %s anywhere.', name, ', '.join(lost[:5]))
    return left


def remade(backup):
    """A backup's map files, models list and contents made again from its own database and the settings it holds, as
    taking made them (backup_contents.look: equal data, equal bytes): {inside: bytes}, {} where they cannot be. Used
    only where what is made reads as was recorded (repair)."""
    stands, _ = json_in(backup / 'hosting.json')
    try:
        look = contents.look(backup / 'db.sqlite3', stands if isinstance(stands, dict) else {})
    except Exception:
        return {}
    out = {f'maps/{pk}.json.gz': file for pk, (_, file, _, _) in (look.get('maps') or {}).items()}
    if 'models' in look:
        out['models.json.gz'] = look['models']
    if 'needs' in look:
        out['contents.json.gz'] = contents.packed({'needs': look['needs'], 'digests': look['digests']})
    return out


def take_out_now(name):
    """Take one deleted file out of every backup now, in every place (Remove, on the Backups page), where it is gone.
    Returns how large it was, or None where it is not gone (not deleted, or not held)."""
    with alone():
        size = None
        for place in places():
            if reachable(place) and (found := gone(place).get(name)):
                out = take_out([(name, found[1])])
                size = (out[0][1] if out else None) or size
        return size


def take(why='', spread_it=True):
    """Back up now (taking): the backup in the data folder that holds the data as it stands."""
    return taking(why, spread_it)[0]


def taking(why='', spread_it=True):
    """Back up now, to every place. why: '' (scheduled), 'manual', 'before-restore', 'before-replace',
    'before-import', 'before-update'. Returns the backup in the data folder that holds the data as it stands, whether
    it is a new one, and whether one already there was marked as what was asked for. A place that cannot be written to
    is passed over, with a line in the log saying so. spread_it=False: only into the data folder for now (see
    restore). One that is the way back from something holds what going back takes, whatever backups are set to hold
    (WAY_BACK).

    A backup is taken only where something has changed since the newest one (its fingerprint is not the data's:
    logging in is no change), or where that one does not hold all this one would, or is not as it was made (its seal
    fails). Otherwise that one is it: it is marked as found to be how things stood (until), and a scheduled one asked
    for as another kind (Back up now, the way back before a restore, a replace or an import) is marked as that kind,
    to be listed and kept as one. The backup before an update is always taken: it is found by its name."""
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
        stands = hosting.load()
        holds = [key for key in hosting.PARTS if key not in stands['backup_left_out']]
        here = [key for key in WAY_BACK.get(why, ()) if key not in holds]       # what going back takes that backups do not hold by themselves
        latest = newest(folder()) if why != 'before-update' else None
        had = told(latest) if latest is not None else {}
        # (It holds all this one would: what backups hold, in every place too, and what going back takes, here at least.)
        holding = had.get('fingerprint') and {'database', *holds} <= set(had['holds']) - set(had['here']) and set(here) <= set(had['holds'])
        # (and what is said of it besides, as read back: not one taken without its map files and models list, nor one the
        # night's check found damaged; a new one is written sound)
        holding = holding and had['maps'] is not None and had['models'] and had['contents'] and str(folder()) not in damaged_now().get(latest.name, {})
        same = had['fingerprint'] if holding and sealed(latest) else None
        taken = make(folder(), new_name(why), why, [*holds, *here], database, here, lambda copy: looked(copy, stands, why != 'before-update', same))
        new = taken is not None
        marked = not new and bool(why) and not kind(latest)
        if not new:         # (asked for as another kind: kept as one from now, not from when it was taken)
            mark(latest, until=timezone.now(), **({'kind': why} if marked else {}), **({'asked': timezone.now()} if why else {}))
            taken = latest
        if spread_it:
            spread(taken)
    if new and why in ('', 'manual'):
        log.info('Backup taken: %s', taken.name)
    elif why == 'manual':
        log.info('Backup asked for: nothing has changed since %s%s.', taken.name, ', now marked Manual' if marked else '')
    return taken, new, marked


def looked(copy, settings, whole, same=None):
    """What is said of a backup besides its database, read from its own copy of it (backup_contents.look): all of it
    with whole, else (before an update: data of an earlier version, which nothing that knows only this one reads) its
    fingerprint alone; None where that fingerprint is same (the newest backup's: nothing has changed since it). A
    backup is taken whatever can be said of it: where its map files and models list cannot be read, it is taken
    without them, and restores only as a whole."""
    if whole:
        try:
            return contents.look(copy, settings, unless=same)
        except Exception as e:
            log.warning('A backup is being taken without its map files and models list: they could not be read (%s: %s).', type(e).__name__, str(e)[:200])
    try:
        return contents.look(copy, settings, whole=False, unless=same)
    except (sqlite3.Error, OSError) as e:
        log.warning('A backup is being taken without its fingerprint: its database could not be read (%s: %s).', type(e).__name__, str(e)[:200])
        return {}


def spread(taken):
    """Give every other place the backups it lacks, and thin each place out: one that cannot take them all (full, say)
    is thinned out still, which may make room. What went wrong is said in the log, and on the Backups page (behind)."""
    with alone():
        for place in places():
            if not reachable(place):
                log.warning('Backup %s could not be copied to %s: the location is unreachable', taken.name, place)
                continue
            if place != folder():
                try:
                    bring_up_to_date(place)         # this backup, and any taken while the place was out of reach
                    behind.pop(str(place), None)
                except Exception as e:
                    behind[str(place)] = (e.strerror if isinstance(e, OSError) and e.strerror else str(e)) or type(e).__name__
                    log.warning('Backup %s could not be copied to %s: %s', taken.name, place, e)
            try:
                thin(place)
                prune(place)
            except Exception as e:
                log.warning('The backups in %s could not be thinned out: %s', place, e)


behind = {}             # a location -> why it could not take the backups it lacks, the last time they were copied (spread)


def bring_up_to_date(place):
    """Give a place every backup the data folder has that it lacks, and what has been said of each since (marks).
    Returns how many backups it was given."""
    missing = [f for f in backups_in(folder()) if not (place / f.name).exists()]
    first = None
    for f in missing:                   # (one that cannot be copied holds up none of the rest, but where the disk is full)
        try:
            copy_to(place, f)
        except Exception as e:
            log.warning('Backup %s could not be copied to %s: %s', f.name, place, e)
            first = first or e
            if isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT):
                break
    if first is not None:
        raise first
    for said in folder().glob(f'geneseeer-*/{MARKS}'):
        there = place / said.parent.name
        if NAME.match(said.parent.name) and there.is_dir() and is_one(said.parent):
            text = said.read_bytes()
            if not (there / MARKS).is_file() or (there / MARKS).read_bytes() != text:
                put_marks(there, text)
    return len(missing)


def remove(name):
    """Remove a backup from every place that can be reached (in turn with backups and restores: alone). Returns the
    places that could not be, where it may be still. ValueError if no place has it."""
    with alone():
        if not find(name):
            raise ValueError('That backup no longer exists.')
        away = []
        for place in places():
            if not reachable(place):
                away.append(place)
            elif (place / name).is_dir():
                discard(place / name)
        return away


_whose = {}             # a backup's database -> (its size and time, file_parts of it): read once, as it never changes once written


def whose_in(backup):
    """file_parts of a backup's database, read once while it stays as it is."""
    db = backup / 'db.sqlite3'
    try:
        found = db.stat()
    except OSError:
        return {}
    stood_as = (found.st_size, found.st_mtime_ns)
    if _whose.get(str(db), (None,))[0] != stood_as:
        if len(_whose) > 2000:
            _whose.clear()
        _whose[str(db)] = (stood_as, file_parts(db))
    return _whose[str(db)][1]


def part_of(inside, whose):
    """Which part of a backup a file in it is (as the Backups page counts them): 'database' (with what is said of it),
    'buildings' (the map files), 'models' (the models list), or one of HOLDS; whose: file_parts of its database."""
    top = inside.split('/', 1)[0]
    if top == 'maps':
        return 'buildings'
    if top == 'media':
        return 'pictures'
    if top == 'files':
        return whose.get(inside[6:], 'downloads')
    if inside == 'models.json.gz':
        return 'models'
    if inside == 'hosting.json':
        return 'settings'
    if re.fullmatch(r'(geneseeer|downloads)\.log.*', inside):
        return 'log'
    return 'database'


_walked = {}            # backup folder -> (how it stood, {(device, inode): bytes}, {part: bytes}): its files walked once, not at every look
_walks = [0]            # moved on by repair and by the night's check: every backup walked afresh


def walked(backup):
    """A backup's files as measure counts them: ({(device, inode): bytes}, {part: bytes}). Walked afresh once its
    folder has changed (as it does when take_out marks what it took out: marks are put in whole, put_marks), once
    repair has put a file right, and after each night's check of every backup all the same (whatever changed one by
    hand, that is when it is found). (What a backup says of itself is written before it is in place.)"""
    stood = (_stood(backup), _walks[0])
    known = _walked.get(str(backup))
    if known and known[0] == stood:
        return known[1], known[2]
    whose, files, each, top = whose_in(backup), {}, {}, len(str(backup)) + 1
    for at, _, names in os.walk(backup):
        for f in names:
            path = os.path.join(at, f)
            try:
                found = os.lstat(path)
            except OSError:
                continue
            part = part_of(path[top:], whose)
            each[part] = each.get(part, 0) + found.st_size
            files[(found.st_dev, found.st_ino)] = found.st_size
    _walked[str(backup)] = (stood, files, each)
    return files, each


def measure(place):
    """How much room the backups in a place take, and how large each one's parts are: (bytes, {name: {part: bytes}}).
    A file shared by many backups is counted once, and one that is the very picture or file in use (as the way back
    holds them in the data folder) not at all: it takes no room twice. (The files in use are looked at every time:
    a file deleted from Downloads a moment ago is counted at once.)"""
    live = set()
    for kept in (Path(settings.MEDIA_ROOT), hosting.DATA / 'files'):
        for at, _, names in os.walk(kept):
            for f in names:
                try:
                    found = os.lstat(os.path.join(at, f))
                except OSError:
                    continue
                live.add((found.st_dev, found.st_ino))
    held, parts = {}, {}
    for b in backups_in(place) if reachable(place) else []:
        files, parts[b.name] = walked(b)
        held.update((key, size) for key, size in files.items() if key not in live)
    for gone in [kept for kept in _walked if Path(kept).parent == place and Path(kept).name not in parts]:
        del _walked[gone]                       # (thinned out, deleted: not kept in mind)
    return sum(held.values()), parts


def damaged_now():
    """The backups that verifying last found not as they were written, and that are still there: {name: {place: [[what,
    how]]}}."""
    found, here = {}, str(folder())
    for place, them in checked()['places'].items():
        if not any(entry['wrong'] for entry in them.values()) or place != here and not reachable(Path(place)):
            continue                    # (a location that does not answer is not waited on: every page's bar asks this)
        for name, entry in them.items():
            if entry['wrong'] and is_one(Path(place) / name):         # (one an earlier version made is not checked: earlier)
                found.setdefault(name, {})[place] = entry['wrong']
    return found


def trouble():
    """What is wrong with the backups, as the Backups page says it and Settings marks it on every page: 'overdue' (the
    schedule has asked twice since the data was last backed up: backups are failing), 'damaged' (a copy is not as it
    was written: damaged_now), 'away' (a location cannot be reached), 'behind' (one could not take the backups it
    lacks: full, say). [] where all is well."""
    found = []
    if hosting.MODE != 'dev' and (failure or backups_in(folder())) and overdue():          # (a copy started for development takes no scheduled backups)
        found.append('overdue')
    if damaged_now():
        found.append('damaged')
    if any(not reachable(place) for place in places()[1:]):
        found.append('away')
    if any(str(place) in behind and reachable(place) for place in places()[1:]):
        found.append('behind')
    _lately[:] = [time.monotonic(), found]
    return found


_lately = [0.0, []]           # trouble as last found, and when (time.monotonic): for the mark every page's bar shows


def trouble_lately():
    """trouble, as found within the last minute: the mark on Settings in every page's bar asks this, and a page should
    not wait on the backups' locations to be drawn. The Backups page asks trouble itself, and so brings this up to date."""
    if time.monotonic() - _lately[0] > 60:
        _lately[:] = [time.monotonic(), trouble()]
    return _lately[1]


def stood(now=None):
    """When the data was last backed up as it stood, as a time (seconds since 1970; 0 where never): the latest of when
    the data folder's backups were taken and when one was last found to be how things stood (marks' until: a backup is
    taken only where something has changed). By what each says, not by when its folder last changed: what is said of
    a backup since (marks) changes that. Not one uploaded (from elsewhere, perhaps: not how things stood here), nor one
    that claims a time to come (the clock was wrong when it was taken: the schedule takes one now, dated right)."""
    soon = (now or timezone.now()) + timedelta(minutes=1)
    latest = 0
    for f in backups_in(folder()):
        when = taken_at(f)
        if f.name.endswith('-uploaded') or when > soon:
            continue
        since = marks(f)
        latest = max(latest, when.timestamp(), since['until'].timestamp() if 'until' in since and since['until'] <= soon else 0)
    return latest


def slots(count=1, now=None):
    """The moments the schedule has asked for a backup, latest first, up to now: count of them. Every hour, at the top
    of each; every day, week or month, at its time of day, on its day (the 1st to the 28th of a month, or its last)."""
    saved = hosting.load()
    now = timezone.localtime(now or timezone.now())
    every, at = saved['backup_every'], int(saved['backup_at'])
    if every == 'hour':             # (hours as they pass, not as the wall clock reads them: the hour that daylight saving time skips is not asked twice)
        top = now.replace(minute=0, second=0, microsecond=0).timestamp()
        return [datetime.fromtimestamp(top - 3600 * n, tz=now.tzinfo) for n in range(count)]
    found, day = [], now.date()
    while len(found) < count:
        on = (every == 'day' or every == 'week' and (day.weekday() + 1) % 7 == int(saved['backup_weekday'])
              or every == 'month' and ((day + timedelta(days=1)).day == 1 if saved['backup_monthday'] == 'last' else day.day == int(saved['backup_monthday'])))
        if on and (moment := timezone.make_aware(datetime(day.year, day.month, day.day, at))) <= now:
            found.append(moment)
        day -= timedelta(days=1)
    return found


def due(now=None):
    """True when the schedule has asked for a backup since the data was last backed up as it stood (stood: where every
    backup claims a time to come, it has not been)."""
    return stood(now) < slots(1, now)[0].timestamp()


def overdue(now=None):
    """True when the schedule has asked for a backup twice since the data was last backed up as it stood (stood):
    backups are failing. (Not merely that the newest is old: where nothing has changed, none is taken.)"""
    return stood(now) < slots(2, now)[1].timestamp()


# ---------- putting one back ----------

def unknown_steps(applied, loader):
    """The steps a database has taken (applied: its migrations, (app, name)) that this version does not know: those of
    a newer version (or of the test versions before 1.0)."""
    return [name for app, name in applied if app == 'inventory' and (app, name) not in loader.disk_migrations]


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
        db.close()
    except sqlite3.Error:
        raise ValueError('This file is not a Geneseeer backup.')          # (neither a backup's zip nor a bare database: whatever it is, not one)
    if not {'inventory_device', 'inventory_room', 'auth_user', 'django_session'} <= tables or not any(app == 'inventory' for app, _ in applied):
        raise ValueError('This database is not from Geneseeer.')
    if extra:
        raise ValueError('This database holds triggers, views or virtual tables, which no Geneseeer database has. It was not restored.')
    if unknown_steps(applied, MigrationLoader(None, ignore_no_migrations=True)):
        raise ValueError('This backup is from a version of Geneseeer this one cannot read: a newer one (update first, then restore it), '
                         'or a test version from before 1.0.')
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
    if made_by := earlier(backup):
        raise ValueError(f'This backup was made by Geneseeer {made_by}: restore it with that version.')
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
                call_command('migrate', interactive=False, verbosity=0)     # an older backup is brought up to this version
                for model in apps.get_models(include_auto_created=True):    # and is all there: every table can be read (the many-to-many ones too)
                    model.objects.order_by().first()
                connection.ensure_connection()      # (a database of its own from now on: the ids given out after it was taken are given out again, to other things: same_ids)
                connection.connection.execute(f'pragma user_version = {secrets.randbelow(2 ** 31 - 2) + 1}')
                connection.connection.commit()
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
            went = without_removed(backup)
            if went:
                log.info('Restoring %s: %s deleted after it was taken %s no longer kept in it, so it was restored without %s.', backup.name,
                         f'{len(went)} file' + ('' if len(went) == 1 else 's'), 'was' if len(went) == 1 else 'were', 'it' if len(went) == 1 else 'them')
                missed.append(f'{len(went)} file{" deleted after this backup was taken was" if len(went) == 1 else "s deleted after this backup was taken were"} '
                              f'no longer kept in it (Settings → Backups → Deleted files), so it was restored without {"it" if len(went) == 1 else "them"}: '
                              + ', '.join(went[:5]) + (f' and {len(went) - 5} more' if len(went) > 5 else '') + '.')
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


def put_back(backup, only=None, placed=None, sums=None, digests=None):
    """Part of a restore: the pictures and files a backup has that are no longer here. Those still here are left
    alone (a restore never removes one). A file whose contents are not what the restored database recorded of it
    (its SHA-256) is not put back: it was changed after the backup was made. From a backup among the data folder's
    own (one uploaded, too), each is shared with it where the disk allows (a hard link, as backups share theirs:
    neither ever changes under its name), so that nothing is written twice; from one anywhere else, which others may
    be able to write to, each is copied. Returns how many could not be put back, and the names of those that were
    not what was recorded. only: those alone, by where they are in the backup ('media/…', 'files/…': one building
    put back, put_back.building); placed: a list, given each one put here (its path); sums: {name kept under:
    SHA-256} to check the files by, in place of what the database records (a deleted file put back: put_back.file);
    digests: {'media/…' or 'files/…': SHA-256} to check pictures and files by, as a backup's contents recorded them (one
    building or the models list put back): one recorded with none is not put back."""
    from .models import Download
    recorded = dict(Download.objects.exclude(sha256='').values_list('file', 'sha256')) if sums is None else sums
    skipped, unlike, own, whole = 0, [], backup.parent == folder(), backup.resolve()
    for under, place, called in (('media', Path(settings.MEDIA_ROOT), PICTURE), ('files', hosting.DATA / 'files', FILE)):
        for kept in (backup / under).rglob('*') if only is None else (backup / inside for inside in sorted(only) if inside.startswith(f'{under}/')):
            inside = kept.relative_to(backup).as_posix()
            here = place / kept.relative_to(backup / under)
            if not called.match(inside) or kept.is_symlink() or not kept.is_file() or not kept.resolve().is_relative_to(whole) or here.exists():
                continue                        # only pictures and files, by the names they have, and never by way of a link to something else (nor a folder that is one)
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
                if digests is not None:
                    said = digests.get(inside) or 'none recorded'
                else:
                    said = recorded.get(kept.relative_to(backup / under).as_posix()) if under == 'files' else None
                if said and found != said.lower():
                    unlike.append(here.name)
                    continue
                coming.replace(here)
                if placed is not None:
                    placed.append(here)
            except OSError:
                skipped += 1
            finally:
                coming.unlink(missing_ok=True)
    return skipped, unlike


def without_removed(backup):
    """Part of a restore: the files deleted from Geneseeer that were taken out of a backup since, their time in the
    backups up (marks: removed), are gone from what it restores too, rather than listed with nothing to download.
    Returns the names they were listed as."""
    from .models import Download
    removed = set(marks(backup).get('removed', ()))
    if not removed:
        return []
    there = hosting.DATA / 'files'
    lost = [(pk, listed) for pk, name, listed in Download.objects.filter(file__in=removed).values_list('pk', 'file', 'filename') if not (there / name).is_file()]
    Download.objects.filter(pk__in=[pk for pk, _ in lost]).delete()
    return sorted(listed for _, listed in lost)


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


def as_one_file(backup, leave=()):
    """A backup as one zip file, laid out as the backup is, to carry to another machine or keep somewhere else by
    hand. Returns it open, ready to send. (It is put together beside the backups, on disk: the system's place
    for temporary files is often kept in memory, and this can be large.) leave: parts of it (HOLDS) to leave out: the
    database, the buildings and the models list are always in it, so it restores whatever is left out."""
    out = tempfile.TemporaryFile(dir=folder())
    whose = file_parts(backup / 'db.sqlite3') if {'gear', 'downloads'} & set(leave) else {}
    with zipfile.ZipFile(out, 'w') as z:
        for f in sorted(backup.rglob('*')):
            if f.is_file() and f.name != MARKS and part_of(f.relative_to(backup).as_posix(), whose) not in leave:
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
            whose = file_parts(part / 'db.sqlite3')
            held = {whose.get(f.name, 'downloads') for f in (part / 'files').iterdir()} if (part / 'files').is_dir() else set()
            # (Said of it as of one taken here, from its own database: its buildings and models list to compare with now.
            # Read with this version's models: one from an earlier version, which they cannot read, is said by its
            # fingerprint alone, and restores only as a whole.)
            stands, _ = json_in(part / 'hosting.json')
            seen = looked(part / 'db.sqlite3', stands if isinstance(stands, dict) else {}, True)
            describe(part, 'uploaded', [key for key, there in (('pictures', (part / 'media').is_dir()), ('gear', 'gear' in held), ('downloads', 'downloads' in held),
                                                                ('settings', (part / 'hosting.json').is_file()), ('log', (part / 'geneseeer.log').is_file())) if there],
                     **record(part, None, seen))
            read_back(part)
            part.replace(folder() / name)
            note_checked({folder(): {name: []}})
            return folder() / name
        except (zipfile.BadZipFile, OSError) as e:
            raise ValueError(f'This file could not be read as a backup ({type(e).__name__}).')
        except (NotImplementedError, RuntimeError, zlib.error, EOFError):         # (what Python's zip reader cannot unpack, as it says)
            raise ValueError('This file could not be unpacked: it is damaged, encrypted, or compressed in a way that is not supported.')
        finally:
            shutil.rmtree(part, ignore_errors=True)
            given.unlink(missing_ok=True)


def restore_sent(upload):
    """A backup sent through the browser (upload: the file as Django has it), restored at once: a new copy's setup page
    (security.welcome; Settings → Backups' Upload takes one in alone, take_in, to be restored from its own page). A .zip
    downloaded from Settings → Backups, or a bare database, up to MOST_SENT (a larger one is restored with the command),
    taken in as an uploaded backup and restored, never with its server settings: it is from elsewhere, whatever it says
    (ours). One that cannot be restored does not stay among the backups. Returns what restore does."""
    if not upload:
        raise ValueError('Choose a backup file first.')
    if upload.size > MOST_SENT:
        raise ValueError(TOO_LARGE)
    path = take_in(upload.chunks())             # refused, and not kept, if it is not a backup
    try:
        return restore(path)
    except Exception:                   # not usable after all: it does not stay in the list
        try:
            discard(path)
        except OSError:
            pass
        raise


def healthy():
    """'ok', or what SQLite says is wrong with the live database."""
    with connection.cursor() as c:
        c.execute('pragma integrity_check')
        return c.fetchone()[0]
