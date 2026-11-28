"""Updating the program: finding a newer version where releases are published, and putting it in this one's place.

Releases are laid out the way GitHub lays out a repository's, so the update address (Settings → Server) can be a
repository there, any web server that answers the same way, or a folder on this machine:

    ADDRESS/releases/latest/download/latest.json     the latest release: its version and, for each kind of
                                                     machine, the program's file name, size and SHA-256
    ADDRESS/releases/download/TAG/FILE               the program itself

(deploy/release.py lays a release out like this.) A new copy's address is this program's own repository on GitHub
(config/hosting.py). Nothing is asked of the address until someone asks: Check for updates on the Server page, or
`geneseeer update`. An update is the program and nothing else: the data folder is
not touched, and the data is brought up to the new version, after a backup, when the new program first starts
(config/cli.py, bring_up_to_date), exactly as when the file is replaced by hand.

Installing one is: the file fetched beside the program in use (over https, or read from the folder); its size
and SHA-256, as it lies on disk, checked against the release's; the new program asked for its version, to see
that it runs on this machine and is what the release says it is; a copy of the program in use made beside it;
the new one renamed into its place; and the copy named geneseeer.previous. Whoever asked then restarts the
server. Until the rename, nothing has changed. One update is installed at a time, and none over a program that
has already been replaced and is waiting for its restart.

What is trusted is the publisher, not the address: a release must be signed with a key this program was built
knowing (config/signing.py). The signature covers what the release says of itself, latest.json, which names the
program's file, its size and its SHA-256; so a file that matches a signed description is the publisher's,
wherever it was fetched from, and whoever takes over the address can offer nothing that will be installed.
Even so, only https is spoken, with certificates checked, and the address is changed only with an admin's
password (inventory/server_page.py): where requests go is the admin's to say.
"""
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import platform
import re
import shlex
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION, hosting, signing

MANIFEST = 'releases/latest/download/latest.json'
SIGNATURE = MANIFEST + '.sig'           # its signature: 64 bytes, Ed25519
MACHINE = f'{sys.platform}-{platform.machine()}'           # 'linux-x86_64': which of a release's files is this machine's
MOST = 400 * 1024 * 1024                # no program is this large; a file that is, is something else
MOST_SAID = 64 * 1024                   # nor is what a release says of itself longer than this
PATIENCE = 30                           # seconds without an answer before an address is given up on
LONGEST_SAID = 120                      # seconds what a release says of itself (latest.json and its signature) may take in all,
LONGEST = 30 * 60                       # and the program: PATIENCE is for each wait, and a byte every few seconds never tries it
A_VERSION, A_NAME = r'[0-9]{1,9}(\.[0-9]{1,9}){1,3}(-[0-9A-Za-z]{1,20}(\.[0-9A-Za-z]{1,20}){0,5})?', r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}'
UNREACHABLE = (OSError, http.client.HTTPException)         # an address that does not answer, stops answering, or answers nonsense


class Refused(ValueError):
    """An update that cannot be looked for or installed, in words for whoever asked."""


class Missing(Refused):
    """What was asked for is not at the address, though the address answers."""


class Unpublished(Refused):
    """Nothing is published at the address yet: nothing to update to, which is no failure. A folder that is there and
    holds no release is just that; an https address answers so (404) for a repository with no release, but also for a
    private one, and for an address mistyped, so the words leave that open."""


def order(version):
    """A version as something to compare: 1.0.0-beta.5 < 1.0.0-beta.10 < 1.0.0 < 1.0.1. (What follows a hyphen
    comes before the version without it; its parts compare as numbers where they are numbers.)"""
    main, _, before = version.partition('-')
    numbers = tuple(int(n) for n in main.split('.'))
    numbers += (0,) * (4 - len(numbers))
    return numbers, (1,) if not before else (0, *((0, int(part), '') if part.isdigit() else (1, 0, part) for part in before.split('.')))


def program():
    """The file this program runs from."""
    return Path(sys.executable).resolve()


def _stamp(path):
    """What tells one program file from another that has been put in its place."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_ino, found.st_size, found.st_mtime_ns


_started_as = _stamp(program())         # the program on disk as this process began: the one it is running


def unable():
    """Why this copy cannot put a new program in its own place; '' if it can."""
    if not hosting.FROZEN:
        return 'This installation runs from the source code. Update it there (see Updating in docs/maintenance.md), not from a release.'
    here = program()
    if os.access(here.parent, os.W_OK | os.X_OK):
        return ''
    if hosting.under_systemd():         # kept from its own program by the unit (hosting.service_unit); the account itself is not
        return ('As a system service, Geneseeer cannot replace its own program. Install the update on the server, as the account the service runs as:  '
                + ' '.join(shlex.quote(part) for part in hosting.as_typed()) + ' update')
    return (f'The account Geneseeer runs as cannot write to {here.parent}, so it cannot replace its own program. '
            'Replace the file manually, as an account that can write there (see Updating the binary in docs/install.md).')


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """An address may send a request on (GitHub sends every download on to where the file is kept), but not to
    anywhere that is not https."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith('https://'):
            raise Refused('The update address redirected to an address that is not HTTPS. Nothing was downloaded.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _certificates():
    """The certificate authorities this machine trusts. The Python inside the binary was built elsewhere, and does
    not always know where this system keeps them: the usual places are looked in as well. (Those that
    SSL_CERT_FILE or SSL_CERT_DIR name are trusted too, as OpenSSL does: that is how a stand-in for the update
    address, testing/github_like.py, is trusted for one run.)"""
    context = ssl.create_default_context()
    for bundle in ('/etc/ssl/certs/ca-certificates.crt', '/etc/pki/tls/certs/ca-bundle.crt', '/etc/ssl/ca-bundle.pem', '/etc/ssl/cert.pem'):
        if os.path.isfile(bundle):
            try:
                context.load_verify_locations(bundle)
            except (OSError, ssl.SSLError):
                continue
            break
    return context


def _opener():
    """What https requests are made with: certificates checked, and redirects followed only to https."""
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=_certificates()), _HttpsOnly)


def _open(address, path):
    """Something at the address, opened to be read: a file under a folder, or the answer to an https request."""
    if address.startswith('/'):
        try:
            return open(Path(address) / path, 'rb')
        except OSError as e:
            raise (Missing if isinstance(e, FileNotFoundError) else Refused)(f'{Path(address) / path} could not be read ({e.strerror or e}).') from None
    if not address.lower().startswith('https://'):
        raise Refused('The update address must be an https:// address or the full path of a folder on this server.')
    asked = urllib.request.Request(f'{address}/{path}')           # (it says nothing of who asks: not this copy's name, nor its version)
    try:
        return _opener().open(asked, timeout=PATIENCE)
    except Refused:
        raise
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise Missing(f'{address}/{path} was not found (404).') from None
        if str(e.msg).startswith(_HttpsOnly.inf_msg):            # (how urllib stops a loop, or more than max_redirections)
            raise Refused(f'{address} answered with too many redirects (a loop, or more than {_HttpsOnly.max_redirections}). Nothing was downloaded.') from None
        raise Refused(f'{address} returned an error ({e.code}).') from None
    except (*UNREACHABLE, ValueError) as e:
        why = getattr(e, 'reason', e)
        if isinstance(why, ssl.SSLCertVerificationError):
            raise Refused(f'{address} was not trusted: its certificate could not be verified ({why.verify_message}). Nothing was downloaded.') from None
        raise Refused(f'{address} could not be reached ({_why(why)}).') from None


def _plain(text, most=600):
    """Words from elsewhere, fit to be shown on a page or printed in a terminal: on one line, nothing but what prints."""
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in str(text)).split())[:most]


def _why(problem):
    """What went wrong with an address, in words: a wait given up on says how long it was (in the system's own
    words it can be "_ssl.c:1067: The handshake operation timed out")."""
    if isinstance(problem, TimeoutError):
        return f'no answer in {PATIENCE} seconds'
    return _plain(getattr(problem, 'strerror', None) or problem or type(problem).__name__)


def _span(seconds):
    """A length of time, in words."""
    return f'{seconds // 60} minutes' if seconds >= 120 and seconds % 60 == 0 else f'{seconds} seconds'


def _amount(part, whole):
    """How much of how much, in words: in MB, or in bytes where the two would read alike in MB."""
    if f'{part / 2 ** 20:.1f}' == f'{whole / 2 ** 20:.1f}':
        return f'{part:,} of {whole:,} bytes'
    return f'{part / 2 ** 20:.1f} of {whole / 2 ** 20:.1f} MB'


def _said(answer, most, began, address):
    """What an answer says, read as it comes, and no further than a byte past most (which is too long): refused if
    it has not all come LONGEST_SAID seconds after began."""
    got = bytearray()
    while len(got) <= most and (piece := answer.read1(most + 1 - len(got))):
        got += piece
        if time.monotonic() - began > LONGEST_SAID:
            raise Refused(f'{address} answered too slowly: what its latest release says of itself did not all come within {_span(LONGEST_SAID)}. '
                          'Nothing was downloaded.')
    return bytes(got)


def newest(address):
    """The latest release at the address, as far as this machine is concerned: {version, tag, released, notes, file,
    size, sha256, newer}. Refused, saying why, if there is none to be had."""
    if not address:
        raise Refused('No update address is set. Enter one under Updates on the Server page (Settings → Server).')
    began = time.monotonic()
    try:
        try:
            opened = _open(address, MANIFEST)
        except Missing:
            if not address.startswith('/'):
                raise Unpublished(f'Nothing is published at {re.sub(r"^https://", "", address, flags=re.I)} yet, or the address is not right: '
                                  'there is nothing to update to.') from None
            if not Path(address).is_dir():
                raise Refused(f'{address} is not a folder on this server. Check the update address.') from None
            raise Unpublished(f'No release has been published at {address} yet, so there is nothing to update to.') from None
        with opened as answer:
            text = _said(answer, MOST_SAID, began, address)
        try:
            with _open(address, SIGNATURE) as answer:
                signature = _said(answer, 64, began, address)
        except Missing:
            raise Refused(f'The latest release at {address} is not signed, so it cannot be trusted. Nothing was downloaded.') from None
    except UNREACHABLE as e:
        raise Refused(f'{address} stopped answering ({_why(e)}).') from None
    # Nothing a release says is believed, or even read, until it is known to be the publisher's.
    if not signing.trusted(text, signature):
        raise Refused(f'The latest release at {address} is not signed by the publisher of this program: its signature does not match. Nothing was downloaded.')
    try:
        if len(text) > MOST_SAID:
            raise ValueError
        said = json.loads(text.decode('utf-8'))
        mine = said['files'].get(MACHINE)
        if not re.fullmatch(A_VERSION, said['version']):
            raise ValueError
        if mine is None:
            raise Refused(f'The latest release at {address} ({said["version"]}) has no download for this platform ({MACHINE}).')
        released = str(said.get('released') or '')
        release = {'version': said['version'], 'tag': said['tag'], 'released': released if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', released) else '',
                   'notes': _plain(said.get('notes') or ''), 'file': mine['file'], 'size': mine['size'], 'sha256': mine['sha256'].lower()}
        fine = (re.fullmatch(A_NAME, release['tag']) and re.fullmatch(A_NAME, release['file'])
                and isinstance(release['size'], int) and not isinstance(release['size'], bool) and 0 < release['size'] <= MOST and re.fullmatch(r'[0-9a-f]{64}', release['sha256']))
        if not fine:
            raise ValueError
    except Refused:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise Refused(f'The latest release at {address} could not be read: its description (latest.json) is not in the expected format.') from None
    release['newer'] = order(release['version']) > order(VERSION)
    return release


# What the last look found, for the Server page to go on showing without asking the address again at every visit.
_seen = {'address': None, 'release': None}


def look(address):
    """Ask the address what its latest release is, and remember the answer (that there is none yet, too: {'none': True})."""
    try:
        release = newest(address)
    except Unpublished:
        _seen.update(address=address, release={'none': True})
        raise
    _seen.update(address=address, release=release)
    return release


def seen(address):
    """What the last look at this address found, if it has been looked at since the server started."""
    return _seen['release'] if _seen['address'] == address and address else None


@contextlib.contextmanager
def _alone(folder):
    """One update at a time in a program's folder, whoever asks (the page, the command, two admins at once): the
    folder itself is held while one is installed. Gives the folder, opened."""
    held = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('Another update is being installed right now. Wait a minute, then check again.') from None
        except OSError:
            pass                        # (a file system that cannot hold a folder, as some network shares cannot: it goes on without)
        yield held
    finally:
        os.close(held)


def _fetch(release, address, to):
    """The release's program, written to a file. Refused if what lies on disk afterward is not the file the
    release describes, if the download ended before the answer said it would, or if it is not all there LONGEST
    seconds after it was asked for."""
    size, began = 0, time.monotonic()
    try:
        opened = _open(address, f'releases/download/{release["tag"]}/{release["file"]}')
    except Refused as e:                # (said as the install's other refusals are: with what it changed, which is nothing)
        raise Refused(str(e) if 'Nothing was' in str(e) else f'{e} Nothing was changed.') from None
    with opened as coming, open(os.open(to, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW), 'wb') as out:
        try:
            while size <= release['size'] and (chunk := coming.read1(1 << 16)):     # (as it comes; no further than one piece past what it should be)
                size += len(chunk)
                out.write(chunk)
                if time.monotonic() - began > LONGEST:
                    raise Refused(f'The download was too slow: {_amount(size, release["size"])} came in {_span(LONGEST)}. '
                                  'Nothing was changed; try again.')
        except http.client.IncompleteRead:              # (a chunked answer cut short: the library says so, though not how much came)
            raise Refused(f'The download was interrupted (the connection closed after {_amount(size, release["size"])}). '
                          'Nothing was changed; try again.') from None
        except (http.client.HTTPException, TimeoutError, ConnectionError) as e:
            raise Refused(f'The download was interrupted ({_why(e)}). Nothing was changed; try again.') from None
        # A connection closed partway through is no error to the library: the reading just stops. The length the
        # answer gave tells that apart from a file that was shorter all along. A file in a folder gives none; nor
        # does a chunked answer (its chunks carry their own lengths, and the library says when one is cut short);
        # nor one whose length is not a plain number, which the library does not go by either.
        promised = str((getattr(coming, 'headers', None) or {}).get('Content-Length') or '').strip()
        if (size <= release['size'] and not getattr(coming, 'chunked', False) and re.fullmatch(r'[0-9]{1,15}', promised)
                and size < int(promised)):
            raise Refused(f'The download was interrupted (the connection closed after {_amount(size, int(promised))}). '
                          'Nothing was changed; try again.')
        out.flush()
        os.fsync(out.fileno())
    digest = hashlib.sha256()
    with open(to, 'rb') as written:             # judged as it lies on disk, which is what will be run
        while chunk := written.read(1 << 20):
            digest.update(chunk)
    if size != release['size'] or os.path.getsize(to) != release['size'] or digest.hexdigest() != release['sha256']:
        raise Refused('The downloaded file does not match the release: its size or SHA-256 checksum is different. Nothing was changed.')


def _made_new(program, what):
    """A file beside the program, made new to be written (never one that was there already, which a link left
    beside the program could be: it would be written through), under a name nobody can have prepared."""
    held, name = tempfile.mkstemp(dir=program.parent, prefix=f'.{program.name}.{what}-')
    os.close(held)
    return Path(name)


def install(release, address):
    """Put the release's program in place of the one in use (see the top of this file). Refused, with nothing
    changed, if any step up to the rename does not come out right. Returns '' or, when the new program is in
    place but the one before could not be kept as geneseeer.previous, a sentence saying so."""
    why = unable()
    if why:
        raise Refused(why)
    if order(release['version']) <= order(VERSION):
        raise Refused(f'Version {release["version"]} is not newer than the installed version ({VERSION}).')
    here = program()
    kept = here.with_name(here.name + '.previous')
    with _alone(here.parent) as folder:
        if _stamp(here) != _started_as:
            raise Refused('An update has already been installed and takes effect at the next restart. Restart the server, then check again.')
        for left in here.parent.glob(f'.{here.name}.new-*'):           # (a download cut short by the server's end, which may be what fills the disk: only one update is ever under way)
            left.unlink(missing_ok=True)
        if shutil.disk_usage(here.parent).free < release['size'] + here.stat().st_size + 16 * 1024 * 1024:
            raise Refused(f'There is not enough free disk space in {here.parent} to download the update and keep the current version.')
        new = setting_aside = None
        try:
            new = _made_new(here, 'new')
            _fetch(release, address, new)
            os.chmod(new, stat.S_IMODE(here.stat().st_mode) | stat.S_IXUSR)
            try:
                said = subprocess.run([str(new), 'version'], capture_output=True, text=True, errors='replace', timeout=180, stdin=subprocess.DEVNULL,
                                      env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'}).stdout.split()
            except (OSError, subprocess.SubprocessError) as e:
                raise Refused(f'The downloaded version does not run on this server ({_plain(e)}). Nothing was changed.') from None
            if said[:2] != ['Geneseeer', release['version']]:
                raise Refused(f'The downloaded file does not report version {release["version"]}, as its release says it should. Nothing was changed.')
            setting_aside = _made_new(here, 'previous')          # (only now: a download cut short leaves no copy of this one behind)
            with open(here, 'rb') as running, open(os.open(setting_aside, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW), 'wb') as copy:
                shutil.copyfileobj(running, copy, 1 << 20)          # the one in use, as it is: what `mv geneseeer.previous geneseeer` will go back to
            shutil.copystat(here, setting_aside)
            os.replace(new, here)
        except OSError as e:
            raise Refused(f'The update could not be installed ({e.strerror or e}). Nothing was changed.') from None
        finally:
            if new:
                new.unlink(missing_ok=True)
            if setting_aside and _stamp(here) == _started_as:          # (not installed after all: the copy of this one is not wanted)
                setting_aside.unlink(missing_ok=True)
        # The new program is in place. What follows cannot undo that, and is not allowed to say it failed.
        note = ''
        try:
            os.replace(setting_aside, kept)
        except OSError as e:
            note = f'The version before could not be kept as {kept.name} ({e.strerror or e}); it is beside it as {setting_aside.name}.'
        with contextlib.suppress(OSError):
            os.fsync(folder)                            # the renames themselves, safe from a power cut (where a folder can be asked that)
    _seen.update(address=None, release=None)
    return note
