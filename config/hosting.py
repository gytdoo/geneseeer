"""Hosting settings: one small file, hosting.json, in the data folder.

Everything about *running* Geneseeer on a machine lives here, not in code: the port, who may reach it,
backups, login limits; and how this copy looks. The Settings pages edit it (Server and Backups, and Users and
Appearance their own parts of it); so can a text editor. Two kinds of setting:

    'now'      read every time it is needed, so a change applies instantly
    'restart'  read once when the server starts, so a change applies after a restart

RUNNING is what this process started with. Comparing it with the file is how the Server page (and Users, for
the session length) knows which saved changes are still waiting for a restart.

The data folder holds everything that is yours (the database, tracing images, backups, the secret key,
this file, the log). It is ./data in the app folder (geneseeer-data beside the single-file binary) unless
GENESEEER_DATA says otherwise, and is never touched by replacing the app.
"""
import contextlib
import fcntl
import functools
import hashlib
import ipaddress
import json
import logging
import os
import pwd
import re
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as TookTooLong
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent
FROZEN = getattr(sys, 'frozen', False)              # running as the single-file binary
# Run from the code, the data folder is ./data in it. The binary keeps its data in geneseeer-data beside itself.
DATA = Path(os.environ.get('GENESEEER_DATA') or (Path(sys.executable).resolve().parent / 'geneseeer-data' if FROZEN
                                                 else BASE_DIR / 'data')).resolve()
MODE = os.environ.get('GENESEEER_MODE', '')         # 'server' under `geneseeer serve`, 'dev' under `geneseeer dev`
STARTED = time.time()

# ---------- time zones ----------
# A time zone is known by its name in the zone database (America/Chicago). Python reads a zone from this machine's own
# zone files, and, for one they lack, from the program's own copy of the database (the tzdata library), which knows
# every name: older ones too, such as US/Central, which newer systems keep in a package of their own that a server
# need not have (Ubuntu 24.04's tzdata-legacy). Django is given a zone by a name this machine's own files have: it will
# not start with one they lack, and the clock the log is written by reads them too.
SYSTEM_ZONES = Path('/usr/share/zoneinfo')          # (where Django looks, and the system's clock)


def own_zones():
    """The program's own copy of the zone database (the tzdata library), as a folder; None where it is not there."""
    try:
        import tzdata
    except ImportError:
        return None
    return Path(tzdata.__file__).parent / 'zoneinfo'


@functools.cache
def old_names():
    """What each name the zone database keeps for an older one stands for, by the database's own list (tzdata.zi, in
    the program's copy): {'US/Central': 'America/Chicago', ...}. Empty where there is no copy."""
    try:
        said = (own_zones() / 'tzdata.zi').read_text(encoding='utf-8') if own_zones() else ''
    except (OSError, ValueError):
        said = ''
    return {words[2]: words[1] for words in map(str.split, said.splitlines()) if len(words) == 3 and words[0] == 'L'}


def zone_here(name):
    """The name this machine's own zone files have for a time zone: the name itself where they have it, or where there
    are none at all; the zone an older name stands for, where they lack the older name (US/Central: America/Chicago,
    the same zone); '' where they have neither."""
    if not SYSTEM_ZONES.is_dir() or (SYSTEM_ZONES / name).is_file():
        return name
    stands_for = old_names().get(name, '')
    return stands_for if stands_for and (SYSTEM_ZONES / stands_for).is_file() else ''


def system_zone():
    """This machine's own time zone, by name: where a new copy starts from. UTC if the machine does not say."""
    try:
        name = Path('/etc/timezone').read_text().strip()
    except OSError:
        name = ''
    try:
        name = name or str(Path('/etc/localtime').resolve()).partition('zoneinfo/')[2]
        ZoneInfo(name)
        if zone_here(name):
            return name
    except Exception:
        pass
    return 'UTC'


# key: (default, when it applies, label)
EVERY = ('hour', 'day', 'week', 'month')                    # how often a backup is taken (backup_every)
PARTS = ('pictures', 'gear', 'downloads', 'settings', 'log')  # what a backup can leave out; its database, buildings and models list it always holds (backup_left_out)
FIELDS = {
    'port': (8000, 'restart', 'Port'),
    'listen': ('all', 'restart', 'Listen on'),
    'hosts': ([], 'now', 'Extra names'),
    'link_address': ('', 'now', 'Address for links'),         # what Copy link puts before a file's address (empty: the page's own); where the server listens is not changed
    # https, either way (see config/web.py): a certificate and key of our own, or a proxy in front (empty: one on this machine)
    'certificate': ('', 'restart', 'Certificate file'),
    'certificate_key': ('', 'restart', 'Private key file'),
    'proxy': ('', 'restart', 'Proxy address'),
    'hsts': (False, 'now', 'HTTPS only'),      # tell browsers to use https only for this name, from now on (see security.Headers)
    'timezone': (system_zone(), 'restart', 'Time zone'),
    'session_days': (14, 'restart', 'Session length'),
    'throttle_tries': (8, 'now', 'Failed logins allowed'),
    'throttle_minutes': (10, 'now', 'Lockout time'),
    'backup_every': ('day', 'now', 'Schedule'),               # how often a backup is taken, where something has changed (EVERY): see inventory/backups.py, due
    'backup_weekday': ('0', 'now', 'Day of the week'),         # with every week: '0' Sunday ... '6' Saturday
    'backup_monthday': ('1', 'now', 'Day of the month'),       # with every month: '1' ... '28', or 'last'
    'backup_at': ('2', 'now', 'Time of day'),                  # with every day, week or month: the hour, '0' ... '23'
    'backup_left_out': ([], 'now', 'Backup contents'),         # any of PARTS that backups go without (none to begin with: one backup is the whole setup, and so is a part added later)
    'backup_places': ([], 'now', 'Backup locations'),       # folders besides the data folder's own: see inventory/backups.py
    'backup_history': ('1y', 'now', 'History'),              # how long one backup a month is kept (HISTORY): see inventory/backups.py, thin
    'backup_deleted': ('30', 'now', 'Deleted files'),          # how many days a file deleted from Geneseeer stays in the backups (DELETED; '0': as long as they do): backups.prune
    'email_domain': ('', 'now', 'Email domain'),             # set on Settings → Users & permissions: bbob@<this> for Big Bob
    'email_logins': (False, 'now', 'Email logins'),          # everyone in People with an address of their own may log in with it (inventory/logins.py)
    'email_approval': (True, 'now', 'Approval of new accounts'),        # while on (as a new copy starts), an email login set up waits for an admin's approval (inventory/logins.py)
    'admin_file_each': (100, 'now', 'Admin max file size'),          # in GB: an admin's room for uploads (everyone else's is their permissions: Role.file_each)
    'admin_files_all': (None, 'now', 'Admin storage quota'),               # in GB, or None: no limit (Role.files_all)
    # Who a file's link lets in, for a file with no access of its own, by its collection (set on Settings → Users &
    # permissions; see inventory/links.py): public, signed (the logins that may see it) or admins; and whether one
    # anyone with the link may open is for the network alone
    'access_general': ('public', 'now', 'General files'),
    'access_buildings': ('public', 'now', "Buildings' files"),
    'access_gear': ('signed', 'now', 'Devices & models files'),
    'access_own': ('signed', 'now', "Users' own files"),
    'inside_general': (False, 'now', 'General files in the network only'),
    'inside_buildings': (False, 'now', "Buildings' files in the network only"),
    'inside_gear': (False, 'now', 'Devices & models files in the network only'),
    'inside_own': (False, 'now', "Users' own files in the network only"),
    # How this copy looks: set on Settings → Appearance, and turned into pages by inventory/appearance.py
    'site_name': ('Geneseeer', 'now', 'Name'),
    'logo': ('', 'now', 'Logo'),                                     # a picture under media/brand, or none: the mark that comes with the program
    'color_main': ('#047857', 'now', 'Main color'),               # (green and gold; tokens.css says the same)
    'color_highlight': ('#d9a521', 'now', 'Highlight color'),
    'cable_colors': ({}, 'now', 'Cable colors'),                     # by kind of cable; only those changed from what they start as
    # Where newer versions of the program are published: an https address or a folder (see config/update.py). A new
    # copy looks to this program's own repository, and only when an admin asks (Check for updates, `geneseeer update`).
    'update_source': ('https://github.com/gytdoo/geneseeer', 'now', 'Update address'),
}
# Whose each setting is. The place's go wherever its data goes: how it looks, who may log in and how, files' access,
# its time zone, how often and how much it backs up. This machine's stay with the machine: where and how it is
# reached, where its updates come from and its backups go. A restore brings the place's with the data and this
# machine's only when asked, but never how backups are kept, nor where this server listens and whose word it takes
# (inventory/backups.py). Every setting is one or the other.
PLACE = ('site_name', 'logo', 'color_main', 'color_highlight', 'cable_colors', 'email_domain', 'email_logins', 'email_approval',
         'admin_file_each', 'admin_files_all', 'access_general', 'access_buildings', 'access_gear', 'access_own', 'inside_general',
         'inside_buildings', 'inside_gear', 'inside_own', 'session_days', 'throttle_tries', 'throttle_minutes', 'timezone',
         'backup_every', 'backup_weekday', 'backup_monthday', 'backup_at', 'backup_left_out', 'backup_history', 'backup_deleted')
MACHINE = ('port', 'listen', 'hosts', 'link_address', 'certificate', 'certificate_key', 'proxy', 'hsts', 'update_source', 'backup_places')
# How backups are kept: no part of what they hold (backup_contents.fingerprint), and never restored from one (backups.chosen:
# a shorter History put back would delete the backups taken since, at once).
BACKUP_SETTINGS = ('backup_every', 'backup_weekday', 'backup_monthday', 'backup_at', 'backup_left_out', 'backup_places', 'backup_history', 'backup_deleted')
HISTORY = ('3m', '6m', '1y', '2y', '5y', 'forever')         # how long one backup a month is kept: 3 months ... 5 years, or for good
DELETED = ('7', '30', '90', '365', '0')                     # days a deleted file stays in the backups ('0': as long as the backups holding it)
LISTEN = {'all': '0.0.0.0', 'local': '127.0.0.1'}
# What each collection's default access may be. Everyone's own files are never admins only by default: that would keep
# each login from its own.
ACCESS_DEFAULTS = {'access_general': ('public', 'signed', 'admins'), 'access_buildings': ('public', 'signed', 'admins'),
                   'access_gear': ('public', 'signed', 'admins'), 'access_own': ('public', 'signed')}


def uploads():
    """The folder, in the data folder, for what is on its way in or out: a file being uploaded, one being looked at
    before it is loaded, a download being put together. (Not the system's place for temporary files, which is
    often kept in memory.) What is left in it is swept out a day later: see cli.upkeep_forever."""
    path = DATA / 'uploads'
    path.mkdir(exist_ok=True)
    return path


def file():
    return DATA / 'hosting.json'


# ---------- this copy, among others ----------
# Any number of copies can run on one machine, each with a data folder of its own. Each has a name of its own, made
# the first time it is asked for and kept in its data folder: its backups and the places they are kept are marked
# with it, and so are its map files (inventory/backups.py, mapfile.py), and its cookies are named for it.

def installation():
    """This copy's own name (the data folder's installation file), made the first time it is asked for."""
    return made_once(DATA / 'installation', lambda: secrets.token_hex(8))


def secret_key():
    """The key that signs this copy's logins (the data folder's secret_key), made the first time the app runs, or
    again where the file has been emptied: everyone is then logged out, which is all that depends on it."""
    from django.core.management.utils import get_random_secret_key
    return made_once(DATA / 'secret_key', get_random_secret_key)


def made_once(kept, make):
    """What one of the data folder's own files holds, made (make()) where it is not there yet, or is empty. Two programs
    starting at once on a new data folder (the tray and a command, say) take turns, holding the folder itself while
    one looks and makes: the first one's is kept, and the other reads it. Written whole, then put in place."""
    try:
        said = kept.read_text().strip()
    except OSError:
        said = ''
    if said:
        return said
    kept.parent.mkdir(parents=True, exist_ok=True)
    held = os.open(kept.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(held, fcntl.LOCK_EX)
        except OSError:                 # (a file system that cannot hold a folder, as some network shares cannot: it goes on without)
            pass
        try:
            said = kept.read_text().strip()             # (made by the other, while this one waited)
        except FileNotFoundError:
            said = ''
        if not said:
            new = kept.with_name(kept.name + '.new')
            new.touch(mode=0o600)
            new.write_text(make() + '\n')
            new.replace(kept)
            said = kept.read_text().strip()
        return said
    finally:
        os.close(held)


def cookie_prefix(name):
    """What begins the name of every cookie a copy hands out (name: the copy's own), the same for as long as the copy
    lasts and another for every other copy. A browser keeps cookies by the server's name or address, not by its port,
    so two copies on one machine would otherwise read and write each other's: a login, the Edit switch, the floor last
    looked at. (A letter, eight of a digest, a hyphen: nothing a cookie's name may not hold.)"""
    return 'g' + hashlib.sha256(name.encode()).hexdigest()[:8] + '-'


# ---------- a new copy, waiting to be set up ----------
# A new copy has nobody who can log in. Its first admin account is made in a browser, by whoever has its setup
# link: an address ending in a long random word, which the server says where it is started (and in its log) and
# the tray icon opens. The word is kept in the data folder, so having it means having this copy's own files:
# nobody else who can reach the server gets to make themselves its admin first. Once there is an admin it is gone.

SETUP_LOG = 'geneseeer.setup'          # the name under which a setup link is logged: see config/cli.py, Console


def setup_file():
    return DATA / 'setup'


def awaiting_setup():
    """The word that ends a new copy's setup link, while it is waiting to be set up; nothing once it has been."""
    try:
        return setup_file().read_text().strip()
    except OSError:
        return ''


# What a data folder says of itself, for whoever opens it: written into it as README.txt.
FOLDER_NOTE = """\
This is a Geneseeer data folder: everything one installation knows. The program (the file named
geneseeer) holds none of it, so replacing the program with a newer one changes nothing here.

db.sqlite3      Everything that was entered: buildings, floors, rooms, devices, wiring, people,
                models and accounts. It is one database; there is no file for each building.
                To have a building as a file of its own, export it as a map file
                (Settings > Buildings, the download button in its row, or: geneseeer map export).
db.sqlite3.damaged-DATE    A database that could not be read, set aside by a restore instead of
                being written over. Delete it once nothing more is wanted from it.
media/          Pictures: tracing images, photos, model pictures and the logo.
files/          Files kept to be downloaded (Downloads): drivers, installers, firmware, and
                files kept with devices, such as configurations. Each under the name it was
                given here; its own name is in the database.
backups/        Backups: scheduled (daily unless changed), manual and uploaded ones, and one taken before
                each restore, each building replaced from a map file, each import of contacts that updates
                people already here, and each update that converts the data. One is taken only when
                something has changed since the newest.
                Each is laid out like this folder, plus backup.json: when and why it was taken, by which
                version and installation, what it holds, and its seal, which shows it was made here;
                maps/, models.json.gz and contents.json.gz: each building as a map file, the models list,
                and the pictures and files it needs; and marks.json, where there is one: what has been
                said of it since (the type it was marked with, when it was last found to hold the data as
                it stands, Keep, a note, and the deleted files taken out of it once their time was up).
backups/.lock   Lets backups and restores take turns, one at a time. It stays when none is under way.
backups/checked.json  When each backup in each location was last verified (read back as it was
                written, and every night), and what was found wrong with it.
hosting.json    Settings: port, host names, HTTPS, updates, backups, logging in, files' access, and the
                name and colors.
geneseeer.log   The activity log (.log.1 and .log.2 are the files before it).
downloads.log   Files downloaded or viewed, by logins and by their links (.log.1 is the file before it): read with
                the activity log.
errors.log      Technical details of errors (.log.1 is the file before it).
secret_key      The key that signs login sessions.
installation    This installation's own identifier: its backups are marked with it, and its cookies
                named for it.
setup           The setup link's code, until there is an admin account: created with the link,
                or restored with a backup on its page.
running.json, running.lock    There while the server runs, and gone when it stops.
restoring       There while a backup is being restored. Left behind only by a restore that the
                server stopped under: the Backups page then says to restore that backup again.
uploads/        Temporary files for uploads and downloads. Cleared daily.
cache/          Copies of pictures, made for showing. Made again when needed, so safe to delete.
start/          Optional: catalog and map files to import on the first run.

Leave these files as they are while the server runs. To move the installation, stop it and copy
the whole folder with cp -a, rsync -aH or tar: backups share their unchanged pictures and files,
and a plain copy writes them again for every backup. Or start the new server with an empty folder
and restore a backup on its setup page (or: geneseeer restore). To go back to an earlier day,
restore a backup (Settings > Backups, or: geneseeer restore).
"""


def note_folder():
    """The data folder explains itself: README.txt in it says what each file is. (Written at every start if it is
    not there or not as this version would write it.)"""
    note = DATA / 'README.txt'
    try:
        if not note.exists() or note.read_text() != FOLDER_NOTE:
            note.write_text(FOLDER_NOTE)
    except OSError:
        pass                        # nothing depends on it


def begin_setup():
    """Nobody can log in yet: the setup link is made ready (and stays the same until it is used). Returns its word."""
    word = awaiting_setup()
    if not word:
        word = secrets.token_urlsafe(24)
        DATA.mkdir(parents=True, exist_ok=True)
        scratch = setup_file().with_suffix('.tmp')
        scratch.write_text(word + '\n')
        scratch.chmod(0o600)
        scratch.replace(setup_file())
    return word


def end_setup():
    setup_file().unlink(missing_ok=True)


def origin(at):
    """An address typed for links as it is kept, or None if it is anything but one: http or https, a host name (letters,
    digits and hyphens, label by label) or an IP address (IPv6 in brackets), a port if it has one, and nothing else (a
    slash at its end let go of). In lowercase, its port as a number."""
    found = re.fullmatch(r'(https?)://([a-z0-9.-]{1,253}|\[[0-9a-f:.]{2,45}\])(?::([0-9]{1,5}))?/?', at, re.I | re.A)
    if not found:
        return None
    scheme, host, port = found[1].lower(), found[2].lower(), found[3]
    try:
        if host.startswith('['):
            ipaddress.IPv6Address(host[1:-1])
        elif re.fullmatch(r'[0-9.]+', host):
            ipaddress.IPv4Address(host)
        elif not re.fullmatch(r'(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*', host) or host.rpartition('.')[2].isdigit():
            return None             # (a name ends in letters: 10.0.0.300 is no name, and no address)
    except ValueError:
        return None
    if port is not None and not 0 < int(port) < 65536:
        return None
    return f'{scheme}://{host}{f":{int(port)}" if port else ""}'


def clean(values):
    """Check a whole set of settings; returns them tidied, or raises ValueError saying what is wrong."""
    out = {}
    whole = lambda key, low, high, what: _whole(values.get(key), low, high, what)
    out['port'] = whole('port', 1, 65535, 'Port must be a number from 1 to 65535.')
    out['listen'] = values.get('listen')
    if not isinstance(out['listen'], str) or out['listen'] not in LISTEN:
        raise ValueError('Listen on: choose one of the options.')
    hosts = values.get('hosts') or []
    if isinstance(hosts, str):
        hosts = re.split(r'[\s,]+', hosts.strip())
    if not isinstance(hosts, list) or not all(isinstance(h, str) for h in hosts):
        raise ValueError('Extra names must be a list of host names or addresses.')
    out['hosts'] = [h.lower() for h in hosts if h]
    for h in out['hosts']:
        if not re.fullmatch(r'[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?', h):
            raise ValueError(f'"{h}" is not a valid host name or address. Leave out http:// and the port.')
    for key in ('certificate', 'certificate_key'):
        out[key] = str(values.get(key) or '').strip()
        if out[key] and (not os.path.isabs(out[key]) or len(out[key]) > 300):
            raise ValueError(f'{FIELDS[key][2]} must be the full path of a file on this server, starting with a slash.')
    out['proxy'] = str(values.get('proxy') or '').strip()
    if out['proxy']:
        try:
            out['proxy'] = str(ipaddress.ip_address(out['proxy']))
        except ValueError:
            raise ValueError('Proxy address must be an IP address such as 10.20.0.5, or empty if the proxy runs on this server.')
    out['hsts'] = values.get('hsts') in (True, 1, '1', 'on', 'true')
    at = str(values.get('link_address') or '').strip()
    if at:
        at = origin(at)
        if at is None:
            raise ValueError('Address for links must be http:// or https://, a host name or an IP address, and a port if it needs one, with nothing after it, '
                             'such as https://maps.example.org.')
    out['link_address'] = at
    out['timezone'] = str(values.get('timezone') or '').strip()
    try:
        ZoneInfo(out['timezone'])
        if not zone_here(out['timezone']):      # (known to the program's own copy, but this machine has no name for it: Django would not start)
            raise ValueError
    except Exception:
        raise ValueError(f'"{out["timezone"]}" is not a valid time zone. Example: America/Chicago.')
    out['session_days'] = whole('session_days', 1, 365, 'Session length must be 1 to 365 days.')
    out['throttle_tries'] = whole('throttle_tries', 3, 100, 'Failed logins allowed must be 3 to 100.')
    out['throttle_minutes'] = whole('throttle_minutes', 1, 1440, 'Lockout time must be 1 to 1440 minutes.')
    for key, allowed, wrong in (('backup_every', EVERY, 'Backups are taken every hour, day, week or month.'),
                                ('backup_weekday', [str(n) for n in range(7)], 'The day of the week must be Sunday to Saturday.'),
                                ('backup_monthday', [str(n) for n in range(1, 29)] + ['last'], 'The day of the month must be the 1st to the 28th, or the last.'),
                                ('backup_at', [str(n) for n in range(24)], 'The time of day must be a whole hour.')):
        out[key] = str(values.get(key))
        if out[key] not in allowed:
            raise ValueError(wrong)
    out['backup_history'] = values.get('backup_history')
    if out['backup_history'] not in HISTORY:
        raise ValueError('History must be 3 months, 6 months, 1 year, 2 years, 5 years or Forever.')
    out['backup_deleted'] = values.get('backup_deleted')
    if out['backup_deleted'] not in DELETED:
        raise ValueError('Deleted files are kept 7, 30, 90 or 365 days, or as long as the backups that hold them.')
    left = values.get('backup_left_out')
    if not isinstance(left, list) or not set(left) <= set(PARTS):
        raise ValueError('Backups can leave out pictures, device and model files, downloads, settings and the activity log.')
    out['backup_left_out'] = [key for key in PARTS if key in left]
    places = values.get('backup_places') or []
    if not isinstance(places, list) or not all(isinstance(p, str) for p in places) or len(places) > 20:
        raise ValueError('Backup locations must be a list of up to 20 folders.')
    out['backup_places'] = []
    for place in places:
        place = os.path.normpath(place.strip())
        if not os.path.isabs(place) or len(place) > 300:
            raise ValueError(f'"{place}" is not a valid backup location. Enter the full path of a folder on this server, starting with a slash.')
        if Path(place) == DATA / 'backups':
            continue
        # Not among Geneseeer's own files: what is kept there would be backed up into itself, and some of those
        # folders are handed out to browsers.
        if any(Path(place) == own or own in Path(place).parents for own in ([DATA] if FROZEN else [DATA, BASE_DIR])):
            raise ValueError(f'"{place}" is inside Geneseeer\'s own folder. Choose a folder somewhere else, ideally on another disk.')
        if place not in out['backup_places']:
            out['backup_places'].append(place)
    out['email_logins'] = values.get('email_logins') in (True, 1, '1', 'on', 'true')
    out['email_approval'] = values.get('email_approval') in (True, 1, '1', 'on', 'true')
    out['admin_file_each'] = whole('admin_file_each', 1, 100000, 'Admin max file size must be 1 to 100,000 GB.')
    out['admin_files_all'] = None if values.get('admin_files_all') in (None, '') else whole('admin_files_all', 1, 1000000, 'Admin storage quota must be 1 to 1,000,000 GB, or empty for no limit.')
    for key in ('access_general', 'access_buildings', 'access_gear', 'access_own'):
        out[key] = str(values.get(key) or '')
        if out[key] not in ACCESS_DEFAULTS[key]:
            raise ValueError(f'{FIELDS[key][2]}: choose one of the options.')
    for key in ('inside_general', 'inside_buildings', 'inside_gear', 'inside_own'):
        out[key] = values.get(key) in (True, 1, '1', 'on', 'true')
    out['email_domain'] = str(values.get('email_domain') or '').strip().lstrip('@').lower()
    if out['email_domain'] and not re.fullmatch(r'[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?', out['email_domain']):
        raise ValueError('Email domain must look like example.org.')
    out['site_name'] = ' '.join(str(values.get('site_name') or '').split()) or FIELDS['site_name'][0]
    if len(out['site_name']) > 40 or not out['site_name'].isprintable():
        raise ValueError('Name can have up to 40 characters.')
    out['logo'] = str(values.get('logo') or '')
    if out['logo'] and not re.fullmatch(r'brand/logo-[a-z0-9]{6,16}\.png', out['logo']):
        raise ValueError('Logo must be a picture uploaded on Settings → Appearance.')
    for key in ('color_main', 'color_highlight'):
        out[key] = str(values.get(key) or '').strip().lower()
        if not re.fullmatch(r'#[0-9a-f]{6}', out[key]):
            raise ValueError(f'{FIELDS[key][2]} must be a color such as {FIELDS[key][0]}.')
    colors = values.get('cable_colors') or {}
    if not isinstance(colors, dict) or len(colors) > 40 or not all(
            isinstance(kind, str) and re.fullmatch(r'[a-z]{1,12}', kind) and isinstance(color, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', color)
            for kind, color in colors.items()):
        raise ValueError('Cable colors must each be a color such as #1d4ed8.')
    out['cable_colors'] = {kind: color.lower() for kind, color in sorted(colors.items())}
    at = str(values.get('update_source') or '').strip()
    at = at.rstrip('/') or at[:1]
    if at.startswith('/'):                          # a folder on this machine
        at = os.path.normpath(at)
    elif at:
        try:
            parts = urlsplit(at)
            fine = parts.scheme.lower() == 'https' and parts.hostname and not set('@?#') & set(at) and parts.port != 0
        except ValueError:
            fine = False
        if not fine:
            raise ValueError('Update address must be an https:// address (such as a GitHub repository) or the full path of a folder on this server.')
    if len(at) > 300 or not at.isprintable() or any(c.isspace() and c != ' ' for c in at) or (not at.startswith('/') and ' ' in at):
        raise ValueError('Update address must be an https:// address or the full path of a folder on this server.')
    out['update_source'] = at
    return out


def _whole(value, low, high, what):
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(what)
    if not low <= n <= high:
        raise ValueError(what)
    return n


_read = {'stamp': None, 'values': None, 'broken': ''}


def load():
    """The saved settings, with defaults for anything missing. Re-read only when the file changes.

    A file that is there and cannot be read (a slip of the text editor, a file that has come to belong to another
    account) does not quietly become the defaults: the settings in use are kept as they were, or, if there were
    none yet, the defaults. broken() says so, the Server page shows it, and the log has a line."""
    try:
        found = file().stat()
        # (Not the time alone: on many systems two saves a few thousandths of a second apart carry the same
        # time. A save puts a new file in the old one's place, and that is told by the file itself.)
        stamp = (str(file()), found.st_ino, found.st_mtime_ns, found.st_size)
    except OSError:
        stamp = (str(file()), None)
    if stamp != _read['stamp']:
        values, wrong = {key: default for key, (default, _, _) in FIELDS.items()}, ''
        try:
            saved = json.loads(file().read_text())
            if not isinstance(saved, dict):
                raise ValueError
        except FileNotFoundError:
            saved = {}                  # no file yet: a new copy
        except (OSError, ValueError) as e:
            saved, wrong = None, f'cannot be read ({e.strerror if isinstance(e, OSError) else "it is not valid JSON"})'
            values = _read['values'] or values
        fell_back = []
        for key in FIELDS if saved else []:     # each value is judged on its own: a bad one falls back, the rest are kept
            if key in saved:
                try:
                    values[key] = clean({**values, key: saved[key]})[key]
                except (ValueError, TypeError, AttributeError):
                    fell_back.append(FIELDS[key][2])
        if fell_back:
            wrong = f'has values that cannot be used, so these are at their defaults: {", ".join(fell_back)}'
        _read.update(stamp=stamp, values=values, broken=wrong)
        if wrong:
            logging.getLogger('geneseeer').error('The settings file %s %s. Correct it, or save the settings again from Settings → Server.', file(), wrong)
    return dict(_read['values'])


def broken():
    """What is wrong with the settings file as it stands, in a few words; nothing when it can be read."""
    load()
    return _read['broken']


# ---------- what this machine answers to ----------

_found = {'at': 0.0, 'names': []}


def discover():
    """This machine's names and addresses on the network, as they are at this moment."""
    names = {'localhost', '127.0.0.1', '[::1]'}
    try:
        host = socket.gethostname()
        names.update({host, socket.getfqdn(), f'{host.split(".")[0]}.local'})          # (on the local network a machine goes by the first part of its name)
        names.update(typed(info[4][0]) for info in socket.getaddrinfo(host, None))
        names.add(facing())
    except OSError:
        pass
    names.update(port_addresses())
    return sorted(n for n in names if n)


def typed(address):
    """An address as it is typed in an address bar: an IPv6 one in brackets. Nothing for an IPv6 one that reaches only
    its own cable (it needs a zone there)."""
    try:
        ip = ipaddress.ip_address(address.split('%')[0])
    except ValueError:
        return ''
    return str(ip) if ip.version == 4 else '' if ip.is_link_local else f'[{ip}]'


ADDRESSES = Path('/proc/net/fib_trie'), Path('/proc/net/if_inet6')         # where Linux lists them (port_addresses)


def port_addresses():
    """Every address this machine has on its network ports, as the system lists them (Linux's /proc): a second
    network card's, or a second network's on one card, which neither the machine's name nor the one address that
    faces the network (facing) tells. Not the loopback ones, nor an IPv6 one that reaches only its own cable (it
    needs a zone in an address bar). IPv6 ones in brackets, as they are typed in an address. Elsewhere: none."""
    found = []
    with contextlib.suppress(OSError):          # (IPv4: each address the system answers at, a line under its own)
        lines = ADDRESSES[0].read_text().splitlines()
        found += [above.strip().removeprefix('|--').strip() for above, line in zip(lines, lines[1:]) if line.strip() == '/32 host LOCAL']
    with contextlib.suppress(OSError):          # (IPv6: the address in hex, its port's number, its prefix, its scope: 00 is global)
        found += [str(ipaddress.IPv6Address(bytes.fromhex(line.split()[0]))) for line in ADDRESSES[1].read_text().splitlines()
                  if len(line.split()) > 3 and line.split()[3] == '00' and len(line.split()[0]) == 32]
    kept = set()
    for address in found:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
            kept.add(typed(address))
    return kept


def own_names():
    """discover(), remembered for a few seconds so it is not asked on every request."""
    if time.time() - _found['at'] > 15:
        _found.update(at=time.time(), names=discover())
    return _found['names']


def facing():
    """The one address of this machine that faces the network: what a name in DNS would be pointed at."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:     # sends nothing; just asks which
            probe.connect(('10.255.255.255', 1))
            return probe.getsockname()[0]
    except OSError:
        return ''


_asked = {}             # name -> (when, the addresses it led to)
_lookups = ThreadPoolExecutor(max_workers=4, thread_name_prefix='lookup')


def lookup(name):
    """The addresses a name leads to, as this machine finds them; none if nobody on the network knows the name.
    Asked in the background and given up on after two seconds (a network with no working DNS answers slowly),
    and remembered for a minute."""
    when, found = _asked.get(name, (0, []))
    if time.time() - when > 60:
        try:
            found = sorted({info[4][0] for info in _lookups.submit(socket.getaddrinfo, name, None).result(timeout=2)})
        except (OSError, TookTooLong):
            found = []
        _asked[name] = (time.time(), found)
    return found


def extra_names():
    """Each saved extra name, and whether typing it would get anyone here. Saving a name only makes Geneseeer
    answer to it; something on the network (DNS, or a proxy) has to lead the name to this machine.
    [{'name', 'state': 'here' (leads to this machine), 'elsewhere' or 'nowhere', 'addresses'}]"""
    mine = {name.strip('[]') for name in own_names()} | {'127.0.0.1', '::1'}
    out = []
    for name in load()['hosts']:
        found = lookup(name)
        out.append({'name': name, 'addresses': found,
                    'state': 'nowhere' if not found else 'here' if mine & set(found) else 'elsewhere'})
    return out


class AllowedHosts(list):
    """What Django accepts in the address bar: this machine's current names and addresses, plus the saved extra names.

    It is looked up when asked, so moving to another network or saving a new extra name needs no restart.
    (Django insists on a list here; this one answers from the live lookup instead of from stored items.)

    Django goes through these until one fits. The names found last time come first, so a request for one of them
    costs no lookup at all; only a name that is not among them has this machine asked what it is called now.
    """
    def __iter__(self):
        yield from _found['names']
        yield from load()['hosts']
        if time.time() - _found['at'] > 15:
            yield from own_names()

    def __len__(self):
        return 1                    # never empty: this machine is always localhost


def save(changes):
    """Change some settings. Returns the labels of those that changed, and of those among them that will only
    apply after a restart."""
    DATA.mkdir(parents=True, exist_ok=True)
    with _saving:               # (read and written in one turn: two saves at once must not each undo the other's)
        before = load()
        after = clean({**before, **changes})
        if broken().startswith('cannot be read'):          # what could not be read is set aside, not written over
            file().replace(file().with_name(f'hosting.json.unreadable-{time.strftime("%Y%m%d-%H%M%S")}'))
        scratch = file().with_suffix('.tmp')
        try:
            scratch.write_text(json.dumps(after, indent=1) + '\n')
            scratch.chmod(0o600)
            scratch.replace(file())
        except OSError:                 # (no room, as a rule: the settings stay as they were, with nothing half-written beside them)
            scratch.unlink(missing_ok=True)
            raise
    changed = [(when, label) for key, (_, when, label) in FIELDS.items() if after[key] != before[key]]
    return [label for _, label in changed], [label for when, label in changed if when == 'restart']


_saving = threading.Lock()
RUNNING = load()
HTTPS = False                   # whether this server speaks https itself (a certificate on the Server page): set as it starts
PORT_FLAG = int(os.environ.get('GENESEEER_PORT') or 0)        # `geneseeer serve --port N`: for that run, N wins over the saved port
if PORT_FLAG:
    RUNNING['port'] = PORT_FLAG


def waiting(using=None, https=None):
    """Saved settings the server is not using yet: [(label, running value, saved value)]. using, https: the settings the
    server started with and whether it speaks https, when asked from outside it (they are in its run file). Listen on
    is not one of them while the server keeps to this machine for want of a usable certificate (held_local): a restart
    alone does not change that."""
    saved, using = load(), RUNNING if using is None else using
    held = held_local(using, HTTPS if https is None else https)
    return [(label, said(key, using[key]), said(key, saved[key])) for key, (_, when, label) in FIELDS.items()
            if when == 'restart' and key in using and saved[key] != using[key] and not (key == 'port' and PORT_FLAG) and not (key == 'listen' and held)]


def said(key, value):
    """A setting's value as the Server page names it, where what is kept is not that: Listen on by its choice's name, and a
    Proxy address left empty as the proxy on this server it stands for."""
    if key == 'listen':
        return {'all': 'All addresses', 'local': 'This server only'}.get(value, value)
    return 'This server' if key == 'proxy' and not value else value


def held_local(using, https):
    """Whether the server keeps to this machine because the certificate it started with could not be used (config/web.py),
    whatever Listen on says. using, https: the settings it started with, and whether it speaks https."""
    return bool(using.get('certificate') or using.get('certificate_key')) and not https and using.get('listen') == 'local'


def reach(port, listen, https=False):
    """The addresses the server itself answers at: this machine's own names and addresses, and any extra name
    that leads here, each once. https: whether it speaks https itself. (Reached through a proxy, the address is the
    proxy's, which only the proxy knows.) A 169.254 address reaches only what is on the same cable (a server's own
    management port, as a rule): it is listed only where it is the one facing the network."""
    names = ['localhost'] + ([] if listen == 'local' else
                             [h for h in own_names() if h not in ('localhost', '127.0.0.1', '[::1]') and ':' not in h
                              and (not h.startswith('169.254.') or h == facing())]
                             + [extra['name'] for extra in extra_names() if extra['state'] == 'here'])
    names = dict.fromkeys(names)                # (an extra name may be one of its own: saved before the machine had it, say)
    usual = 443 if https else 80                # the port a browser assumes, and so need not be typed
    return [f'http{"s" if https else ""}://{name}{"" if port == usual else f":{port}"}/' for name in names]


def under_systemd():
    """True when systemd itself started this server (as a service): it then starts by itself after a reboot, and
    it is systemd that must start it again after a restart. Not true merely because something further up was
    started by systemd: a terminal, or the tray icon."""
    launched = os.environ.get('SYSTEMD_EXEC_PID')            # the process systemd started: this one, or the binary's loader above it
    return bool(os.environ.get('GENESEEER_SERVICE')) or launched in (str(os.getpid()), str(os.getppid()))


def account():
    """The account this runs as, by name (by number, where it has none)."""
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return str(os.geteuid())


def uptime(started):
    up = time.time() - started
    if up < 60:
        return 'less than a minute'
    return f'{int(up // 86400)} d {int(up % 86400 // 3600)} h' if up > 86400 else f'{int(up // 3600)} h {int(up % 3600 // 60)} min' if up >= 3600 else f'{int(up // 60)} min'


# ---------- the running server ----------

def run_file():
    return DATA / 'running.json'


# One server at a time has a data folder. The one that has it holds a lock on a file there for as long as it lives:
# the system lets go of it when the process ends, however it ends, so nothing stale is ever left to be misread.
# A server that stops in the ordinary way takes the file away with it: a folder nothing is running in has
# nothing in it that says "running".
_held = []


def _still_there(lock):
    """Whether the file a lock was taken on is still the one of that name (a server that was just leaving may have
    taken it away in the same moment)."""
    try:
        return os.fstat(lock.fileno()).st_ino == os.stat(lock.name).st_ino
    except OSError:
        return False


def hold(patience=3):
    """Take this data folder for a server about to run in it. False if another server has it (and still has it
    after `patience` seconds)."""
    for _ in range(max(1, patience * 5)):
        try:
            lock = open(DATA / 'running.lock', 'w')
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:                 # (a server that is just leaving, to be started again, has it for a moment more)
            lock.close()
            time.sleep(0.2)
            continue
        except OSError:
            return True                         # a file system that cannot lock (some network shares): the run file is all there is to go by
        if not _still_there(lock):              # a hold on a file that has just gone is a hold on nothing: take the new one
            lock.close()
            continue
        _held.append(lock)
        return True
    return False


def let_go():
    """The server is stopping: the file it held the folder by goes (while it is still held, so that nobody takes a
    hold on a file about to go), and then the hold."""
    for lock in _held:
        try:
            os.unlink(lock.name)
        except OSError:
            pass
        lock.close()
    _held.clear()


def held():
    """Whether a server has this data folder: True or False, or None where that cannot be told (none has ever run
    here, or the file system cannot lock)."""
    if _held:
        return True
    try:
        with open(DATA / 'running.lock') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)        # (only a look: let go of as the file is closed)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return None


def running():
    """{'pid', 'port', 'started', 'using'} of the server using this data folder, or None."""
    taken = held()
    if taken is False:
        return None
    try:
        info = json.loads(run_file().read_text())
        pid = info['pid']
        if not isinstance(pid, int) or isinstance(pid, bool) or pid < 2 or not isinstance(info.get('started'), (int, float)):
            return None
        if taken:                               # the server that has the folder wrote this, after clearing away any older one
            return info
        # No lock to go by (a file system that cannot lock): the process number is all there is. After a crash or a
        # reboot it may belong to something else entirely.
        try:
            os.kill(pid, 0)                     # raises if there is no such process
        except PermissionError:
            pass                                # it is there, under another account (a system service)
        ours = Path(f'/proc/{pid}/cmdline')
        if ours.exists() and b'geneseeer' not in ours.read_bytes().lower():
            return None
        return info
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None


def launch(args=('serve',)):
    """Start the app afresh from the program on disk (the server, unless told otherwise), standing on its own: in
    the background, not tied to whatever started it."""
    launcher = [sys.executable] if FROZEN else [sys.executable, sys.argv[0]]
    # (The binary unpacks itself as it starts; the new one must get its own copy, not share the caller's.)
    subprocess.Popen(launcher + list(args), start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'})


def launch_command():
    """What runs this copy: the binary, or from source its own Python and then the launcher."""
    run = [sys.executable] if FROZEN else [sys.executable, str(Path(sys.argv[0]).resolve())]
    return [str(Path(run[0]).absolute())] + run[1:]


def passing(place):
    """Whether a folder is in one of the system's places for temporary files."""
    return any(str(Path(place).resolve()).startswith(tmp) for tmp in ('/tmp/', '/var/tmp/'))


def systemd_version():
    """Which systemd this system has (255, say), or None if it will not say."""
    try:
        said = subprocess.run(['systemctl', '--version'], capture_output=True, text=True, timeout=10).stdout.split()
        return int(said[1])
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None


# What the unit asks of systemd that older ones do not know, and the version each came with. A line an old
# systemd does not know it only grumbles about; but the list of calls a service may make, read by one that does
# not know the list's name (before 239), lets the service make none, and it is killed as it starts.
SINCE = {'SystemCallFilter=@system-service': 239, 'RestrictSUIDSGID=': 242, 'ProtectKernelLogs=': 244, 'ProtectClock=': 245, 'ProtectProc=': 247}


def kept_from_services(file):
    """Whether this system's guard on what programs may do (SELinux, where it is enforced) would keep systemd from
    running this file as a service: it does for anything in a home folder, which it marks as such."""
    try:
        if Path('/sys/fs/selinux/enforce').read_text().strip() != '1':
            return False
        marked = os.getxattr(file, 'security.selinux').decode().rstrip('\0').split(':')
        return len(marked) > 2 and marked[2].endswith('home_t')
    except (OSError, ValueError, AttributeError):
        return False


def as_typed():
    """This copy's command as it is typed on the server, in parts: with where its data is, if that is not beside it."""
    return ([f'GENESEEER_DATA={DATA}'] if os.environ.get('GENESEEER_DATA') else []) + launch_command()


def command(*words):
    """This copy's command with these words after it, as whoever reads the line would type it (the program is not on
    the PATH): ./geneseeer in its own folder, its full path anywhere else and in the system's journal; with where its
    data is, if that is not beside it."""
    program = Path(sys.executable).absolute() if FROZEN else BASE_DIR / 'geneseeer'          # (from the source, the launcher is what is typed)
    try:
        here = not under_systemd() and Path.cwd() == program.parent
    except OSError:                     # (a folder that has gone from under it)
        here = False
    data = [f'GENESEEER_DATA={shlex.quote(str(DATA))}'] if os.environ.get('GENESEEER_DATA') else []          # (its value quoted, not the whole: a shell takes that for an assignment)
    return ' '.join(data + [shlex.quote(part) for part in ('./geneseeer' if here else str(program), *words)])


# Where the unit `geneseeer service` writes is put, as its steps say: systemd knows it by this name (geneseeer).
UNIT = Path('/etc/systemd/system/geneseeer.service')


def in_a_unit(path):
    """A path as a systemd unit takes it. systemd splits on spaces unless a path is quoted, reads % as the start of one of
    its own codes, and $ as a variable (which ExecStart= is written with: runs_this)."""
    path = str(path).replace('%', '%%')
    return f'"{path}"' if ' ' in path else path


def runs_this():
    """The lines of this copy's unit that say what it runs: this program (ExecStart=), and its data folder where that
    is not beside it (Environment=GENESEEER_DATA=; '' where it is)."""
    return (f'ExecStart={" ".join(in_a_unit(part).replace("$", "$$") for part in launch_command())} serve',
            f'Environment={in_a_unit(f"GENESEEER_DATA={DATA}")}' if os.environ.get('GENESEEER_DATA') else '')


def the_service():
    """Whether this copy is the one installed as the system service: its unit is where the steps put it (UNIT), and runs
    this program on this data folder. Then it is systemd that starts it (as after a reboot), not a command typed here."""
    try:
        lines = UNIT.read_text().splitlines()
    except OSError:                     # (none, or one that cannot be read: nothing to go by)
        return False
    runs, elsewhere = runs_this()
    return runs in lines and (elsewhere in lines if elsewhere else not any(line.startswith('Environment=') and 'GENESEEER_DATA=' in line for line in lines))


def service_state():
    """What systemd says of the system service (UNIT): its state ('active', 'inactive', 'failed'...) and, for one that
    failed, why (its Result: 'start-limit-hit' where it was started too often in a short time, and is not started again
    until told to). ('', '') where systemd cannot be asked."""
    try:
        said = subprocess.run(['systemctl', 'show', '-p', 'ActiveState', '-p', 'Result', UNIT.stem], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return '', ''
    values = dict(line.partition('=')[::2] for line in said.splitlines())
    return values.get('ActiveState', ''), values.get('Result', '')


def install_steps():
    """How the unit `geneseeer service` writes is put in place, step by step, as typed on the server. (Said at the unit's
    top, and again below it where it is read on a screen: cli.service.)"""
    typed = ' '.join(shlex.quote(part) for part in as_typed())
    return [f'{typed}               (once, manually, if it has never run: it creates its data folder and prints the setup link for the first admin account)',
            f'{typed} stop          (if a manually started copy is running)',
            f'{typed} service | sudo tee {UNIT}',
            f'sudo systemctl enable --now {UNIT.stem}']


def service_unit():
    """What systemd needs to run this copy in the background and start it again after a reboot, written for where
    this copy is and for the account asking. `geneseeer service` prints it, with how to put it in place.
    ValueError, saying why, if it is asked for by an account that should not run a web server."""
    if os.getuid() == 0:
        raise ValueError('run this as the account that is to run Geneseeer (the one its data folder belongs to), not as root.')
    command = launch_command()
    folder = Path(command[-1]).parent
    # The binary's own folder (where the file really is, should it be reached through a link) is read-only to the
    # service wherever it stands; see the unit's own words below.
    own = Path(command[0]).resolve().parent if FROZEN else None
    places = [DATA] + [Path(place) for place in load()['backup_places']]
    if any(passing(place) for place in (folder, DATA)):
        raise ValueError('an installation under /tmp cannot run as a service: the service is given a temporary folder of its own, and would not see this one. '
                         'Move the program and its data folder somewhere lasting first.')
    if kept_from_services(command[0]):
        raise ValueError('on this system (SELinux) a service may not run a program that is kept in a home folder: it would be refused as it starts.\n'
                         'Stop Geneseeer, move the installation (the program and its data folder) out of /home, to a folder this account owns, and ask again there:\n'
                         f'    sudo mkdir /opt/geneseeer && sudo chown {pwd.getpwuid(os.getuid()).pw_name}: /opt/geneseeer\n'
                         f'    mv {shlex.quote(str(folder))}/* /opt/geneseeer/ && sudo restorecon -R /opt/geneseeer\n'
                         '    cd /opt/geneseeer && ./geneseeer service')
    if any(c in str(p) for p in command + places for c in '"\n\\'):
        raise ValueError('a folder with a quote mark or a backslash in its name cannot be written into a systemd unit. Rename it.')
    quoted = in_a_unit
    runs, elsewhere = runs_this()
    elsewhere = elsewhere + '\n' if elsewhere else ''
    typed = ' '.join(shlex.quote(part) for part in as_typed())
    if own and any(c in str(own) for c in '"\n\\'):
        raise ValueError('a folder with a quote mark or a backslash in its name cannot be written into a systemd unit. Rename it.')
    kept_from_itself = '' if not own else f'''# The program itself is read-only to the service, wherever it is installed. So an update is not installed from
# Settings → Server, which only says when there is one: it is installed on the server, with
#     {typed} update          (as {pwd.getpwuid(os.getuid()).pw_name})
# To let the Server page install updates itself, put a # before the ReadOnlyPaths line below and take the # off
# the ReadWritePaths line after it (then: sudo systemctl daemon-reload, and restart). The service can then
# replace its own program.
'''
    own_lines = '' if not own else f'ReadOnlyPaths={quoted(own)}\n#ReadWritePaths={quoted(own)}\n'
    systemd = systemd_version() or 999              # (one that will not say is taken for a current one)
    steps = '\n'.join(f'#     {step}' for step in install_steps())
    unit = f'''# systemd unit for Geneseeer: runs it in the background and starts it on boot.
#
# To install:
{steps}
#
# After that, manage it from Settings → Server and Backups (restart, settings, backups), or on the server with:
#     {typed} status | restart | stop
# Run those as {pwd.getpwuid(os.getuid()).pw_name}, the account the service runs as, never with sudo.
# What goes wrong at start is in:  journalctl -u geneseeer

[Unit]
Description=Geneseeer network map
After=network-online.target
Wants=network-online.target
# A start that cannot work is given up on, rather than tried every few seconds for good; a restart asked for never is.
# systemd counts every start, those of a restart too (Settings → Server, ./geneseeer restart, an update), and refuses
# one more once 30 have come within 15 minutes. A start that fails comes round every 6 to 10 seconds as a rule (the 5
# of RestartSec, and the moments it takes the program to start and fail), and one slow to fail (a large database being
# converted, a slow disk) in up to 30: either loop is given up on within 15 minutes. A person setting up a server
# restarts it a handful of times, not 30 in 15 minutes. (Given up on, it is started again with:
# sudo systemctl reset-failed geneseeer && sudo systemctl start geneseeer)
StartLimitIntervalSec=900
StartLimitBurst=30

[Service]
Type={'exec' if systemd >= 240 else 'simple'}
User={pwd.getpwuid(os.getuid()).pw_name}
WorkingDirectory={str(folder).replace('%', '%%')}
{runs}
ExecReload=/bin/kill -HUP $MAINPID
# "Shut down" on the Server page stops the service. A crash restarts it, and so does "Restart": the server exits
# with code 75 and systemd starts it again (this is also how an updated binary is picked up). Code 78 means it
# cannot start as things are (its port is taken, another copy is running): that is not tried again.
# GENESEEER_SERVICE tells the server it is running as a service, for older versions of systemd that do not.
Environment=GENESEEER_SERVICE=1
{elsewhere}Restart=on-failure
RestartSec=5
SuccessExitStatus=75
RestartForceExitStatus=75
RestartPreventExitStatus=78
KillMode=mixed
# The binary unpacks itself into the temporary folder as it starts. Where that folder does not allow programs to
# be run from it (mounted "noexec"), name another here:
#Environment=TMPDIR=/var/tmp

# What it may use: enough for a few thousand connections, and no more memory than a busy day could need.
LimitNOFILE=8192
TasksMax=512
MemoryMax=4G

# Where it may write: its data folder and the backup locations named below, and nowhere else. System folders and
# home folders are read-only to it, the program it runs included. A backup location added later must be added to
# ReadWritePaths= as well if it is under /home, /usr, /boot or /etc (then: sudo systemctl daemon-reload, and restart).
{kept_from_itself}# It is kept from what a web app has no business with (kernel settings, devices, other accounts' processes,
# gaining privileges), and given one thing: leave to listen on the standard web ports (80, 443).
# What it writes is readable by its own account only.
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=read-only
ReadWritePaths={" ".join(quoted(f"-{place}") for place in places)}
{own_lines}PrivateTmp=true
PrivateDevices=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectKernelLogs=true
ProtectControlGroups=true
ProtectClock=true
ProtectProc=invisible
RestrictSUIDSGID=true
RestrictRealtime=true
RestrictNamespaces=true
LockPersonality=true
RemoveIPC=true
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK
SystemCallArchitectures=native
SystemCallFilter=@system-service
UMask=0077
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE

[Install]
WantedBy=multi-user.target
'''
    older = [line for line in unit.splitlines() if any(line.startswith(asked) and systemd < since for asked, since in SINCE.items())]
    if older:               # said in the unit itself, where whoever installs it will read it
        unit = '\n'.join(line for line in unit.splitlines() if line not in older).replace(
            '\n[Unit]\n', f'\n# This system has systemd {systemd}, which does not know these lines of the unit; they are left out, and the\n'
                           f'# service runs without what each would have kept from it:  {"  ".join(older)}\n\n[Unit]\n', 1) + '\n'
    return unit


def port_problem(port, listen):
    """Why the server could not listen on this port, in a few words, or '' if it could."""
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((LISTEN[listen], port))
        except PermissionError:
            return 'requires elevated privileges on this server (ports below 1024 usually do)'
        except OSError:
            return 'is already in use by another program on this server'
    return ''


def ask(what, delay=1.0):
    """Ask this server to 'restart' or 'stop', a moment from now so the page saying so gets sent first."""
    if MODE == 'dev':
        # Developer mode runs under Django's reloader: leaving with code 3 makes it start a fresh copy,
        # and stopping means stopping the reloader (this process's parent) as well.
        def act():
            if what == 'stop':
                os.kill(os.getppid(), signal.SIGTERM)
            os._exit(3 if what == 'restart' else 0)
        threading.Timer(delay, act).start()
        return
    threading.Timer(delay, os.kill, [os.getpid(), signal_for(what, {'restart': RESTART})]).start()


RESTART = int(signal.SIGUSR1)       # what a server of this version restarts on; it says so in its run file


def signal_for(what, info):
    """The signal that asks a running server (info: what its run file says) to 'restart' or 'stop'."""
    return signal.SIGTERM if what == 'stop' else info.get('restart', RESTART)
