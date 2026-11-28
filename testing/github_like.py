"""GitHub's releases, stood in for on this machine: an update over https, tried from start to finish (the
redirects, the certificates, a download cut off) before a release is posted.

    python3 testing/github_like.py FOLDER [--certificates DIR] [--fault NAME ...] [--latest TAG]

FOLDER is the one deploy/release.py makes releases in (it holds releases/). It is served on this machine as
github.com serves a repository's releases:

    https://127.0.0.1:8443/owner/geneseeer/releases/latest/download/FILE   302 to the latest release's own address
    https://127.0.0.1:8443/owner/geneseeer/releases/download/TAG/FILE      302 to where GitHub keeps the file, a host
                                                                           of its own, by a signed address that runs out
    https://127.0.0.1:8444/...                                             the file

and anything else is 404, as there. The latest release is the one release.py's link names (or TAG, with --latest).
The certificates are made with the openssl command, by a certificate authority made for them; with --certificates
they are kept in DIR and used again the next time. A copy is pointed at the stand-in by trusting that authority
for its run, which the program does as OpenSSL does (config/update.py), and by its update address:

    SSL_CERT_FILE=DIR/authority.pem ./geneseeer serve            update address: https://127.0.0.1:8443/owner/geneseeer

Before a release is posted: make it (deploy/release.py), serve its folder, and update a copy of the version
before it from here, through the Server page (testing/update.py) and with `geneseeer update`. Then serve it
once with each fault, which the copy must refuse or report plainly, its program and the folder it is in left as
they were:

    --fault byte        the program with one byte changed           refused: not the file the release describes
    --fault size        the program one byte longer                 refused: not the file the release describes
    --fault signature   latest.json.sig with one bit changed        refused: not signed by the publisher
    --fault http        the second redirect to an http:// address   refused before anything is downloaded
    --fault missing     the program answers 404                     reported: not found (404)
    --fault loop        the program's address redirects to itself   refused: too many redirects
    --fault drop        the program's connection closed halfway     reported: the download was interrupted
    --fault stall       the program stops coming halfway            reported once the copy gives up (30 seconds)
    --fault trickle     the program a little at a time, each piece  reported once the copy gives up on it as a whole
                        well within the copy's patience             (30 minutes)
    --fault silent      nothing answered at all                     reported once the copy gives up (30 seconds)
    --latest TAG        an older release as the latest              nothing to install: it is not newer

Two more are no faults, but ways a server other than GitHub's file host may send a file: --fault chunked (in
chunks, with no length given) and --fault unsized (with no length at all: it ends where the connection does).
The copy installs the program sent either way. Cut short as well (--fault drop), the chunked one is reported
as interrupted; the unsized one, as nothing says it was cut short, as not the file the release describes.

Each request is printed as it is answered. It listens on this machine only; Ctrl+C stops it. The tests use it
too, on ports of their own (testing/automated/test_update.py).
"""
import argparse
import contextlib
import hashlib
import hmac
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPOSITORY = 'owner/geneseeer'
FAULTS = ('byte', 'size', 'signature', 'http', 'missing', 'loop', 'drop', 'stall', 'trickle', 'silent', 'chunked', 'unsized')
WHAT_A_RELEASE_SAYS = ('latest.json', 'latest.json.sig')         # (what the updater reads before the program itself)
TRICKLE = (16 * 1024, 10)               # with --fault trickle, the program comes this many bytes every so many seconds
CHECKEND = 24 * 3600                    # certificates kept in a folder are made again when they run out within this (seconds)

AUTHORITY = """[req]
distinguished_name = name
x509_extensions = authority
prompt = no
[name]
CN = github_like.py test authority
[authority]
basicConstraints = critical, CA:TRUE
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
"""
HOST = """[host]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = IP:127.0.0.1, DNS:localhost
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid, issuer
"""


def certificates(folder):
    """(the authority, the hosts' certificate, its key), as files in the folder: made with openssl, by a certificate
    authority made for them, unless the folder holds them already and they are good for a day yet (CHECKEND).
    RuntimeError if openssl cannot make them. (Python checks a chain strictly: the authority says it is one, and
    each certificate names the key it is from.)"""
    folder = Path(folder)
    made = folder / 'authority.pem', folder / 'host.pem', folder / 'host.key'
    good = lambda path: subprocess.run(['openssl', 'x509', '-checkend', str(CHECKEND), '-noout', '-in', str(path)], capture_output=True).returncode == 0
    if all(path.is_file() for path in made) and all(good(path) for path in made[:2]):
        return made
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'authority.cnf').write_text(AUTHORITY)
    (folder / 'host.cnf').write_text(HOST)
    run = lambda *args: subprocess.run(['openssl', *args], capture_output=True, cwd=folder)
    for unlocked in ('-nodes', '-noenc'):               # (the same thing, as older and newer versions of openssl call it)
        steps = [run('req', '-x509', '-config', 'authority.cnf', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', unlocked, '-days', '30',
                     '-keyout', 'authority.key', '-out', 'authority.pem')]
        if steps[-1].returncode == 0:
            steps.append(run('req', '-new', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', unlocked, '-subj', '/CN=127.0.0.1',
                             '-keyout', 'host.key', '-out', 'host.csr'))
        if steps[-1].returncode == 0:
            steps.append(run('x509', '-req', '-in', 'host.csr', '-CA', 'authority.pem', '-CAkey', 'authority.key', '-set_serial', str(secrets.randbits(63)),
                             '-days', '30', '-extfile', 'host.cnf', '-extensions', 'host', '-out', 'host.pem'))
        if steps[-1].returncode == 0:
            return made
    raise RuntimeError('openssl could not make the certificates: ' + steps[-1].stderr.decode(errors='replace').strip())


class Releases:
    """The folder's releases as GitHub has them, with the faults asked for."""

    def __init__(self, folder, faults=(), latest=None, repository=REPOSITORY, say=print):
        unknown = set(faults) - set(FAULTS)
        if unknown:
            raise ValueError(f'No such fault: {", ".join(sorted(unknown))}')
        self.root, self.faults, self.chosen, self.repository, self.say = Path(folder) / 'releases', set(faults), latest, repository.strip('/'), say or (lambda line: None)
        self.secret, self.kept = secrets.token_bytes(16), {}            # (what the second host keeps: a name of its own for each file)
        self.objects = ''                                               # its address, once it listens
        self.stopping = threading.Event()

    def latest(self):
        """The tag of the latest release: the one release.py's link names, unless another was chosen."""
        if self.chosen:
            return self.chosen
        link = self.root / 'latest' / 'download'
        return link.resolve().name if link.exists() else None

    def contents(self, tag, name):
        """The file as it is served, or None where the release has no such file."""
        if not all(part and '/' not in part and not part.startswith('.') for part in (tag, name)):
            return None                                         # (nothing outside a release is reached by its address)
        path = self.root / 'download' / tag / name
        if not path.is_file():
            return None
        data = path.read_bytes()
        program = name not in WHAT_A_RELEASE_SAYS and name != 'SHA256SUMS' and not name.endswith('-source.zip')
        if program and 'byte' in self.faults:
            data = data[:len(data) // 2] + bytes([data[len(data) // 2] ^ 1]) + data[len(data) // 2 + 1:]
        if program and 'size' in self.faults:
            data += b'\0'
        if name == 'latest.json.sig' and 'signature' in self.faults:
            data = bytes([data[0] ^ 1]) + data[1:]
        return data

    def signed(self, key, until):
        return hmac.new(self.secret, f'{key}:{until}'.encode(), hashlib.sha256).hexdigest()

    def kept_at(self, tag, name):
        """Where the second host keeps the file: an address of its own, signed, and good for five minutes (GitHub's
        are, as Azure's and S3's are)."""
        key = hmac.new(self.secret, f'{tag}/{name}'.encode(), hashlib.sha256).hexdigest()[:32]
        self.kept[key] = (tag, name)
        until = int(time.time()) + 300
        query = urllib.parse.urlencode({'sp': 'r', 'se': until, 'rscd': f'attachment; filename={name}', 'rsct': 'application/octet-stream',
                                        'sig': self.signed(key, until)})
        address = f'{self.objects}/github-production-release-asset/{key}?{query}'
        return address.replace('https://', 'http://', 1) if 'http' in self.faults else address


class Host(ThreadingHTTPServer):
    """One https host on this machine, its handshakes made in the thread that answers (a slow client holds up no one)."""
    daemon_threads = True

    def __init__(self, port, handler, releases, context):
        self.releases, self.context = releases, context
        super().__init__(('127.0.0.1', port), handler)

    def finish_request(self, request, client_address):
        if self.RequestHandlerClass is GitHub and 'silent' in self.releases.faults:
            self.releases.stopping.wait(120)                    # (it takes the connection and says nothing, not even hello)
            return
        request.settimeout(60)
        try:
            spoken = self.context.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError) as e:                   # a client that does not trust the certificate, say
            self.releases.say(f'  {self.server_address[1]}: no https with {client_address[0]}: {e}')
            return
        try:
            self.RequestHandlerClass(spoken, client_address, self)
        finally:
            with contextlib.suppress(OSError):
                spoken.close()


class Answering(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'github_like'

    def log_message(self, form, *args):
        pass                                                    # (each answer is said once, by answer())

    def answer(self, code, said, headers=(), body=b''):
        self.send_response(code)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)
        self.server.releases.say(f'{self.server.server_address[1]} {self.command} {urllib.parse.urlsplit(self.path).path} -> {code} {said}')

    def do_HEAD(self):
        self.do_GET()


class GitHub(Answering):
    """github.com: a repository's releases, each file sent on to where it is kept."""

    def do_GET(self):
        releases = self.server.releases
        start = f'/{releases.repository}/releases/'
        path = urllib.parse.urlsplit(self.path).path
        rest = path[len(start):].split('/') if path.startswith(start) else []
        if len(rest) == 3 and rest[:2] == ['latest', 'download'] and releases.latest():
            tag, name = releases.latest(), rest[2]
            if releases.contents(tag, name) is not None:
                where = f'{start}download/{tag}/{name}'
                return self.answer(302, where, [('Location', f'https://{self.headers["Host"]}{where}')])
        elif len(rest) == 3 and rest[0] == 'download':
            tag, name = rest[1], rest[2]
            gone = 'missing' in releases.faults and name not in WHAT_A_RELEASE_SAYS
            if releases.contents(tag, name) is not None and not gone:
                if 'loop' in releases.faults and name not in WHAT_A_RELEASE_SAYS:
                    return self.answer(302, 'itself', [('Location', f'https://{self.headers["Host"]}{path}')])
                where = releases.kept_at(tag, name)
                return self.answer(302, where.split('?')[0] + '?...', [('Location', where)])
        self.answer(404, 'Not Found', [('Content-Type', 'text/plain; charset=utf-8')], b'Not Found')


class Objects(Answering):
    """Where GitHub keeps a release's files: one by its signed address, or nothing."""

    def do_GET(self):
        releases = self.server.releases
        split = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(split.query))
        key = split.path.rpartition('/')[2]
        until = query.get('se', '')
        good = (key in releases.kept and until.isdigit() and int(until) >= time.time()
                and hmac.compare_digest(query.get('sig', ''), releases.signed(key, until)))
        if not good:
            return self.answer(403, 'AuthenticationFailed', [('Content-Type', 'application/xml')],
                               b'<?xml version="1.0" encoding="utf-8"?><Error><Code>AuthenticationFailed</Code></Error>')
        tag, name = releases.kept[key]
        data = releases.contents(tag, name)
        program = name not in WHAT_A_RELEASE_SAYS
        chunked, unsized = program and 'chunked' in releases.faults, program and 'unsized' in releases.faults
        cut = program and releases.faults & {'drop', 'stall'}
        self.send_response(200)
        for header, value in (('Content-Type', 'application/octet-stream'), ('Content-Disposition', f'attachment; filename={name}'), ('Accept-Ranges', 'bytes'),
                              ('ETag', '"0x' + hashlib.sha256(data).hexdigest()[:16].upper() + '"'), ('Last-Modified', formatdate(usegmt=True))):
            self.send_header(header, value)
        if chunked:
            self.send_header('Transfer-Encoding', 'chunked')            # (its length is in its chunks)
        elif unsized:
            self.send_header('Connection', 'close')                     # (no length at all: it ends where the connection does)
        else:
            self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if self.command == 'HEAD':
            return releases.say(f'{self.server.server_address[1]} HEAD {name} -> 200')
        if name not in WHAT_A_RELEASE_SAYS and 'trickle' in releases.faults:
            piece, every = TRICKLE
            sent = 0
            with contextlib.suppress(OSError):              # (until the copy gives up, and closes its end)
                while sent < len(data) and not releases.stopping.wait(every):
                    self.wfile.write(data[sent:sent + piece])
                    self.wfile.flush()
                    sent += len(data[sent:sent + piece])
            self.close_connection = True
            return releases.say(f'{self.server.server_address[1]} GET {tag}/{name} -> 200, {sent:,} of {len(data):,} bytes, {piece:,} every {every} s')
        body = (b''.join(b'%x\r\n%s\r\n' % (len(data[at:at + 65536]), data[at:at + 65536]) for at in range(0, len(data), 65536)) + b'0\r\n\r\n'
                if chunked else data)
        how = ', in chunks' if chunked else ', with no length' if unsized else ''
        if not cut:
            self.wfile.write(body)
            self.close_connection = self.close_connection or unsized
            return releases.say(f'{self.server.server_address[1]} GET {tag}/{name} -> 200, {len(data):,} bytes{how}')
        self.wfile.write(body[:len(body) // 2])
        self.wfile.flush()
        if 'stall' in releases.faults:
            releases.say(f'{self.server.server_address[1]} GET {tag}/{name} -> 200, half of {len(data):,} bytes{how}, then nothing more')
            releases.stopping.wait(120)
        else:
            releases.say(f'{self.server.server_address[1]} GET {tag}/{name} -> 200, half of {len(data):,} bytes{how}, then the connection closed')
        self.close_connection = True
        with contextlib.suppress(OSError):
            self.connection.shutdown(2)


@contextlib.contextmanager
def serving(folder, faults=(), latest=None, ports=(0, 0), certificates_in=None, say=None):
    """The two hosts, listening on this machine until the block ends. Gives (the update address to set, the
    authority to trust). Ports 0: any that are free."""
    made_here = None if certificates_in else tempfile.mkdtemp(prefix='github_like-')
    try:
        authority, certificate, key = certificates(certificates_in or made_here)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        releases = Releases(folder, faults, latest, say=say)
        github = Host(ports[0], GitHub, releases, context)
        objects = Host(ports[1], Objects, releases, context)
        releases.objects = f'https://127.0.0.1:{objects.server_address[1]}'
        for host in (github, objects):
            threading.Thread(target=host.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True).start()
        try:
            yield f'https://127.0.0.1:{github.server_address[1]}/{releases.repository}', str(authority)
        finally:
            releases.stopping.set()
            for host in (github, objects):
                host.shutdown()
                host.server_close()
    finally:
        if made_here:
            shutil.rmtree(made_here, ignore_errors=True)


def main():
    asked = argparse.ArgumentParser(description='GitHub\'s releases, stood in for on this machine (see the top of this file).')
    asked.add_argument('folder', help='the folder deploy/release.py made the releases in (it holds releases/)')
    asked.add_argument('--certificates', help='a folder to keep the certificates in, and to use them from again')
    asked.add_argument('--fault', action='append', default=[], choices=FAULTS, help='what to get wrong (see the top of this file)')
    asked.add_argument('--latest', help='the tag to serve as the latest release, in place of the one release.py\'s link names')
    asked.add_argument('--port', type=int, default=8443, help='github.com\'s port (8443)')
    asked.add_argument('--objects-port', type=int, default=8444, help='the port of the host the files are kept on (8444)')
    a = asked.parse_args()
    if not (Path(a.folder) / 'releases').is_dir():
        sys.exit(f'{a.folder} holds no releases/ folder: give the folder deploy/release.py made the releases in.')
    signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(0))
    say = lambda line: print(line, flush=True)
    try:
        with serving(a.folder, a.fault, a.latest, (a.port, a.objects_port), a.certificates, say) as (address, authority):
            say(f'Serving {Path(a.folder).resolve()}/releases as GitHub serves a repository\'s releases' + (f', with: {", ".join(a.fault)}' if a.fault else ''))
            say(f'    update address:  {address}')
            say(f'    trusted with:    SSL_CERT_FILE={authority}')
            say(f'    latest release:  {Releases(a.folder, latest=a.latest).latest() or "none"}')
            while True:
                time.sleep(3600)
    except (OSError, RuntimeError, ValueError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
