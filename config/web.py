"""The web server: what listens on the port and hands each request to the app.

It speaks plain http, or https when a certificate and its key are given on the Server page. https can also be
left to a proxy placed in front: the proxy passes each visitor on and says, in a few headers, who they are and
that they came over https. Only the proxy is believed about that (one on this machine, or the one address given
on the Server page); the same headers from anyone else are thrown away before the app sees them, so nobody can
claim another address (and so dodge the pause after wrong passwords) or claim https.

A certificate that cannot be used never puts the pages on the network in the clear: the server says so in the log
and answers on its own machine only, where whoever looks after it can get in and put it right.

The web server library is made to sit behind something sturdier. What it would otherwise allow anyone who can
reach the port is closed here: reading megabytes into memory that nobody asked for (Unread), tying up every worker
with connections that say nothing (wait_to_be_spoken_to) or that say it a byte at a time (InTime), or with
downloads of one large file (sending), and holding up everyone during one visitor's https handshake
(LateHandshake). Someone who keeps as many slow connections open as there are workers, opening each again as it
is closed, still keeps everyone else waiting up to InTime's deadline; where that matters, put a proxy in front.

The other way, a file on its way is given time: a browser that stops taking it (a laptop closed, Wi-Fi lost for a
moment, Pause pressed) has up to FILE_WAIT to take more before it is cut, where anything else written waits the web
server's usual ten seconds (Patience).
"""
import contextlib
import ctypes
import errno
import io
import ipaddress
import logging
import os
import re
import resource
import selectors
import socket
import ssl
import sys
import threading
import time
from datetime import datetime
from urllib.parse import quote

from cheroot import makefile as cheroot_makefile, server as cheroot_server, wsgi
from cheroot.ssl.builtin import BuiltinSSLAdapter

from . import hosting

log = logging.getLogger('geneseeer')
SAID_BY_A_PROXY = ('HTTP_X_FORWARDED_FOR', 'HTTP_X_FORWARDED_PROTO', 'HTTP_X_FORWARDED_HOST', 'HTTP_X_FORWARDED_PORT',
                   'HTTP_X_FORWARDED_BY', 'HTTP_FORWARDED', 'HTTP_X_REAL_IP')


class HeadersAlone:
    """Around everything: a request that asks only what a page is (HEAD) is answered with its headers and nothing of the page.
    The app answers one as it does a GET, and the web server sends on whatever it is handed: what came after the headers was
    then taken for the beginning of the next answer on the same connection, and that one was lost."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        answer = self.app(environ, start_response)
        if environ.get('REQUEST_METHOD') != 'HEAD':
            return answer
        getattr(answer, 'close', lambda: None)()
        return []


class ProxyInFront:
    """Around the app: takes the proxy's word for who a visitor is and whether they came over https, and nobody else's.
    The name they asked for is the Host header the proxy passes on, never X-Forwarded-Host: nginx passes a visitor's
    own on untouched, and neither proxy needs it. A visitor whose address is not known is marked so (geneseeer.unnamed),
    and is no sign of being inside the network (inventory/links.py): one the proxy passed on without saying who they are
    (their address is the proxy's), and one that came with a proxy's headers from anyone else (a proxy nobody entered
    on the Server page, whose word is thrown away, or someone claiming to be one)."""
    def __init__(self, app, proxy):
        self.app, self.proxy = app, proxy

    def __call__(self, environ, start_response):
        said = {key: environ.pop(key) for key in SAID_BY_A_PROXY if key in environ}
        if said and environ.get('REMOTE_ADDR') == self.proxy:
            last = lambda key: said.get(key, '').rpartition(',')[2].strip()         # the proxy's own word; anything before it is the visitor's
            try:
                environ['REMOTE_ADDR'] = str(ipaddress.ip_address(last('HTTP_X_FORWARDED_FOR')))
            except ValueError:
                environ['geneseeer.unnamed'] = True
            if last('HTTP_X_FORWARDED_PROTO').lower() in ('http', 'https'):
                environ['wsgi.url_scheme'] = last('HTTP_X_FORWARDED_PROTO').lower()
        elif said:
            environ['geneseeer.unnamed'] = True
        return self.app(environ, start_response)


class NoUnderscores(cheroot_server.HeaderReader):
    """Reads a request's headers, leaving out any whose name has an underscore in it. Header names reach the app
    with their dashes turned to underscores, so "X_Forwarded_For" would pass for the "X-Forwarded-For" a proxy
    sets, and could be put after it by a visitor. (The library has a reader meant for this; it fails on every
    request, comparing text with bytes.)"""

    def _allow_header(self, key_name):
        return super()._allow_header(key_name) and b'_' not in key_name


class InTime(cheroot_server.HTTPConnection):
    """A connection whose requests must arrive in time: each one's head within DEADLINE of when it began to come in
    (when a worker took it, as it had something to say: wait_to_be_spoken_to), and what it sends with it, its body,
    within DEADLINE more and a second for every RATE bytes of it (expect): a phone on a poor line is given the time its
    photo takes, and a sender who dawdles is not. The web server itself only asks that something come every ten
    seconds, so a byte every few seconds would hold a worker for as long as the sender liked, and as many such
    connections as there are workers would leave nobody answered. Past the deadline it is answered 408, and hung up on. An upload the app has
    taken in from a login that may send it (security.Limits, by way of Unread), and what is sent back, have none
    (arrived). A sender who opens a connection again each time one is closed still keeps workers busy: each
    newcomer then waits for a worker, up to the deadline."""
    DEADLINE = 15                               # seconds
    RATE = 16 * 1024                            # bytes a second a body must come at, after its first DEADLINE seconds
    heard = False                               # whether its first request has been looked at (plain_http)

    def __init__(self, server, sock, makefile=cheroot_makefile.MakeFile):
        def made(sock, mode, size):              # (and what it writes, through a writer that can be patient: Unhurried)
            return Hurried(sock, size, server.timeout) if 'r' in mode else Unhurried(sock, size, getattr(server, 'stopping', None))
        super().__init__(server, sock, made)

    def communicate(self):
        if not self.heard:                      # (its first request: plain http on the https port is answered here)
            self.heard = True
            if isinstance(self.socket, ssl.SSLSocket) and plain_http(self.socket):
                return False
        self.rfile.raw.until = time.monotonic() + self.DEADLINE
        try:
            return super().communicate()
        finally:
            self.rfile.raw.until = None

    def expect(self, size):
        """What the request sends with it, size bytes, is to come in time from now: DEADLINE, and a second for every RATE bytes."""
        self.rfile.raw.until = time.monotonic() + self.DEADLINE + size / self.RATE

    def arrived(self):
        """All of this request that must come in time is in: the rest of it, and the answer, take as long as they take."""
        self.rfile.raw.until = None

    def close(self):
        """The connection closed, which the web server always does in the end: a place for a file that it still holds is
        given back (as_usual). An answer whose head could not be written, its browser gone before anything was sent (an
        empty file, or one that failed before its first piece), is never closed, and its place was lost for good."""
        written = getattr(getattr(self, 'wfile', None), 'raw', None)
        if isinstance(written, Patient):
            as_usual(written)
        super().close()


class Deadline(socket.SocketIO):
    """A connection's socket as it is read (InTime): while it has a deadline, a read waits no longer than what is left
    of it, and past it fails as a read that waited too long does (which the web server answers with 408)."""
    until = None                                # (by time.monotonic)

    def __init__(self, sock, mode, usual):
        super().__init__(sock, mode)
        self.held, self.usual = sock, usual     # (usual: what the web server gives each read otherwise, HTTPServer.timeout)

    def readinto(self, b):
        if self.until is None:
            return super().readinto(b)
        left = self.until - time.monotonic()
        if left <= 0:
            raise TimeoutError('timed out')
        self.held.settimeout(min(left, self.usual))
        try:
            return super().readinto(b)
        finally:
            self.held.settimeout(self.usual)


class Hurried(cheroot_makefile.StreamReader):
    """The web server's own reader of a connection (cheroot.makefile.StreamReader: what its own two lines do), around a
    socket read with a deadline."""

    def __init__(self, sock, size, usual):
        super(cheroot_makefile.StreamReader, self).__init__(Deadline(sock, 'rb', usual), size)
        self.bytes_read = 0


class Patient(socket.SocketIO):
    """A connection's socket as it is written. A write that cannot go out in the web server's usual time fails, and the
    web server hangs up; but while a file is on its way (wait: Patience), a write waits up to that long for the browser
    to take more, unless the server is stopping (stopping: Server), which no browser keeps waiting longer than usual.
    Reads keep their own limits (Deadline): the socket's own timeout is never changed here.

    The limit is on a browser that takes nothing, not on one that takes it slowly. Plain http sees to that of itself:
    whatever went out is a write, and the next has its own time. Over https a write is done only when all of it has
    gone, so a whole script written at once had to be taken within one limit (the map's, 160 KB, in ten seconds: on a
    weak connection it never came, and the map never opened). So over https no more than a RECORD is written at a
    time: what https itself sends at once. (A file on its way has its pieces whole: the time it is given is ample, and
    each write is a turn at running Python: PIECE.)"""
    RECORD = 16 * 1024
    wait = None                                 # (seconds, while a file is on its way)
    place = None                                # (the place for a file it holds meanwhile, if it took one: patient)

    def __init__(self, sock, mode, stopping=None):
        super().__init__(sock, mode)
        self.stopping = stopping

    def write(self, b):
        if not self.wait and isinstance(self._sock, ssl.SSLSocket):
            b = b[:self.RECORD]                 # (the rest is written next: BufferedWriter asks again for what was not taken)
        until = self.wait and time.monotonic() + self.wait
        while True:
            try:
                return super().write(b)
            except TimeoutError:                # (nothing went out in the usual time: the browser is taking nothing)
                if not until or time.monotonic() >= until or (self.stopping is not None and self.stopping.is_set()):
                    raise


class Unhurried(cheroot_makefile.StreamWriter):
    """The web server's own writer of a connection (cheroot.makefile.StreamWriter: what its own two lines do), around a
    socket that is written patiently while a file is on its way (Patient)."""

    def __init__(self, sock, size, stopping=None):
        super(cheroot_makefile.StreamWriter, self).__init__(Patient(sock, 'wb', stopping), size)
        self.bytes_written = 0


class Unread:
    """Around the app: what a request sends along with it (its body) is never left for the web server to deal with.

    The web server reads whatever part of a body the app did not, all of it at once, before it answers: megabytes
    sent with a request for the login page would be held in memory for whoever sent them. So a large body on a
    request that has no use for one is refused outright (after that answer the web server hangs up instead of
    reading on), and anything else the app leaves unread is read here, a little at a time, and thrown away. A body
    the app turned away unread because of what it is (too large, from a login that ran out, with no room on the disk
    for it, or one too many on their way at once: security.Limits) is not read either: whoever sends it learns why at
    once, not when it has all gone up. The web server hangs up after such an answer of itself only for 413; for the
    others it is told to (its request, which the WSGI start_response is a method of), or it would read all that is
    left before answering, in one piece: gigabytes held in memory, sent by anyone at all.

    A body sent in pieces (Transfer-Encoding), its size not said beforehand, is refused whoever sends it: no browser
    sends a form or a file so, and the app reads none (answered all the same, its pieces would stay unread on the
    connection, and whatever came next on it would go unanswered).

    A body is to come in time (InTime.expect: the longer, the more time it has). One of a form's size (a megabyte at
    most) is read here, whole, before the app is asked anything, and the request holds no turn while it comes (Turns);
    once it is in, the rest of the request may take its time. A larger one, an upload, is read by the app as it needs
    it, and comes in time as well, unless the app has taken it in from a login that may send it: then it takes its
    own time, and the app says so (environ[ARRIVED]: security.Limits). Nobody else sends more than a form's worth
    but a photo to Set up your account and a backup to a new copy's setup link, which keep to their time."""
    MOST = 1024 * 1024
    REFUSED = ('413', '401', '507', '429')
    ARRIVED = 'geneseeer.arrived'               # what the app calls once it has taken in an upload (InTime.arrived)

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        try:
            size = int(environ.get('CONTENT_LENGTH') or 0)
        except ValueError:
            size = self.MOST + 1
        unasked = size > self.MOST and (environ.get('REQUEST_METHOD') not in ('POST', 'PATCH') or environ.get('PATH_INFO', '').startswith('/static/'))
        if unasked or 'HTTP_TRANSFER_ENCODING' in environ:
            start_response('413 Request Entity Too Large', [('Content-Type', 'text/plain'), ('Content-Length', '0')])
            return []
        request = getattr(getattr(start_response, '__self__', None), 'req', None)        # (the web server's: cheroot.wsgi.Gateway)
        conn, stream = getattr(request, 'conn', None), environ.get('wsgi.input')
        if size > 0:
            getattr(conn, 'expect', lambda size: None)(size)
        if 0 < size <= self.MOST and stream is not None:
            environ['wsgi.input'] = io.BytesIO(stream.read(size))
        if size <= self.MOST:
            getattr(conn, 'arrived', lambda: None)()
        else:
            environ[self.ARRIVED] = getattr(conn, 'arrived', lambda: None)
        hung_up = []

        def started(status, headers, exc_info=None):
            refused = status.startswith(self.REFUSED)
            hung_up.append(refused)
            if refused and request is not None:
                request.close_connection = True
            return start_response(status, headers, exc_info)

        answer = self.app(environ, started)
        while not any(hung_up) and getattr(stream, 'remaining', 0) > 0:
            if not stream.read(min(65536, stream.remaining)):
                break
        return answer


class Turns:
    """Around the app: a few requests are worked on at once, and the rest wait their turn, asleep. Python runs one
    thread at a time, and many threads that all want to run cost far more than the work itself (twenty floors drawn
    at once took four times as long as the same twenty one after another), and saves that all want the database at
    once wait on each other until one gives up ("database is locked").

    A turn is for work only. What a request sends has been read before it takes one (Unread: the most a turn's
    request may send is a megabyte): a sender's slowness, or one who stops halfway, keeps a thread for a while
    (InTime), and never a turn. What is sent back as it is read (a file, a backup) goes out after the turn is over.
    An upload, which arrives at the sender's pace, and the admins' pages, whose backups, restores, update checks and
    map files can take a minute, take no turn; a list taken away as a file, which can take as long, steps out of its
    turn once the app knows it is one, for a login that may take one (inventory/exports.py, out_of_turn). And a request
    that has waited its turn a long while goes ahead without one: three held that long is a stall, never to be waited
    out.

    A request steps out of its turn while it waits on what needs none (aside): a file's password being checked is a
    tenth of a second of the processor's work, done outside Python, and a class opening one link together would hold
    every turn with it while everyone else waited."""
    LONG = ('/settings/', '/mapfiles/')
    SMALL = ('/static/',)                       # the app's own scripts and styles: handed over as they are kept (security.Compress), no work to wait a turn for
    PATIENCE = 15                               # seconds
    KEY = 'geneseeer.turn'                      # where a request's turn is kept (aside)

    def __init__(self, app, most=3):
        self.app, self.gate = app, threading.BoundedSemaphore(most)

    def long(self, environ, size):
        """Whether a request takes no turn: an upload, an admins' page, or one of the app's own scripts and styles,
        which a page asks for ten at a time and which are no work to hand over: behind three slow turns they would
        wait with nothing to wait for. (Nothing else is under their address: one there that is no file is refused
        before any work is done for it, security.Headers.) (A list asked for as a file takes one, and steps out of
        it once it is known to be an export, by a login that may take one: were "export=" in an address enough to
        take none, anyone, the guest too, could go round the turns by adding it.)"""
        return size > Unread.MOST or environ.get('PATH_INFO', '').startswith(self.LONG + self.SMALL)

    def __call__(self, environ, start_response):
        try:
            size = int(environ.get('CONTENT_LENGTH') or 0)
        except ValueError:
            size = 0
        if self.long(environ, size):
            return self.app(environ, start_response)
        turn = environ[self.KEY] = Turn(self.gate, self.PATIENCE)
        try:
            return self.app(environ, start_response)
        finally:
            turn.over()


class Turn:
    """One request's turn (Turns): waited for as long as patience allows, held while it works, given up at the end."""
    working = set()                             # those at work at this moment (beside)

    def __init__(self, gate, patience):
        self.gate, self.patience = gate, patience
        self.held = gate.acquire(timeout=patience)
        self.working.add(self)

    def over(self):
        self.working.discard(self)
        if self.held:
            self.held = False
            self.gate.release()

    @contextlib.contextmanager
    def aside(self):
        had = self.held
        self.over()
        try:
            yield
        finally:
            if had:
                self.held = self.gate.acquire(timeout=self.patience)
                self.working.add(self)


def aside(environ):
    """Out of a request's turn (Turns) for what is done within, and back in it after (environ: request.META): for a
    wait on others, or work done outside Python. A request that took no turn has none to step out of."""
    turn = environ.get(Turns.KEY)
    return turn.aside() if turn else contextlib.nullcontext()


def beside():
    """For a long stretch of computing done out of a turn (a whole district's list written as a PDF): what this returns
    is called again and again from within it, and stands aside for half as long as it has just worked (its own thread's
    time at the processor: waiting is not work) whenever a page is being made. With nobody else there it costs nothing.

    Python's lock is one thread's at a time, who keeps it for 5 ms if nothing makes them let go. A page lets go of it at
    every row it reads from the database, and has to wait for it again: beside work without a pause that is 5 ms a row,
    and a floor of 2,400 rows, drawn in a seventh of a second, took twelve."""
    since = time.thread_time()

    def give_way():
        nonlocal since
        worked = time.thread_time() - since
        if worked > 0.025:
            if Turn.working:
                time.sleep(min(worked / 2, 0.05))
            since = time.thread_time()
    return give_way


# ---------- a certificate of our own ----------

class LateHandshake(BuiltinSSLAdapter):
    """Speaks https, leaving the opening exchange with each visitor to the worker that takes their request. The
    web server would otherwise hold it where connections are accepted, one at a time: a single connection that
    says nothing would keep everyone else waiting."""

    def wrap(self, sock):
        return self.context.wrap_socket(sock, do_handshake_on_connect=False, server_side=True), {'wsgi.url_scheme': 'https', 'HTTPS': 'on'}


_plain_said = [0.0]                             # (when the log last said so: plain_http)
HOST = re.compile(r'(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::(\d{1,5}))?')


def answers_to(name):
    """Whether a name (a Host's, without its port) is one this server answers to: its own (hosting.own_names) or an
    extra one saved. Capitals or not, as Django takes them: a machine may be named with capitals."""
    return name.lower() in {known.lower() for known in hosting.own_names() + hosting.load()['hosts']}


def plain_http(sock):
    """A connection to the https port that speaks plain http (an address typed without https://, which a browser
    sends in the clear): answered at once, in plain http, with the same address over https, or for a name this
    server does not answer to (to_https) with a sentence saying what to type; then it is closed. True if it was;
    False for anything else, which goes on as https. Asked before anything is read from it: the opening exchange
    of https begins with a byte (22) that no request in plain http begins with, a method's capital letter. Left to
    the web server, the request was taken for a broken https exchange and answered through it, which waited ten
    seconds on a browser that never understood it, and then closed with nothing said."""
    raw = socket.socket                         # (the socket underneath, as it is: below what https makes of it)
    try:
        first = raw.recv(sock, 1, socket.MSG_PEEK)
    except OSError:
        return False
    if not first or not b'A' <= first <= b'Z':
        return False
    try:
        peer = sock.getpeername()[0]            # (asked now: once the answer has gone, the other end may be gone too)
    except OSError:
        peer = 'somewhere'
    head, until = b'', time.monotonic() + 5     # its request's head: the address asked for, and the name it was asked of
    while b'\r\n\r\n' not in head and len(head) < 16384 and time.monotonic() < until:
        try:
            sock.settimeout(max(until - time.monotonic(), 0.01))
            got = raw.recv(sock, 4096)
        except OSError:
            break
        if not got:
            break
        head += got
    lines = head.split(b'\r\n')
    asked = lines[0].split(b' ')
    target = asked[1] if len(asked) == 3 and asked[1].startswith(b'/') and all(0x21 <= c < 0x7f for c in asked[1]) else b'/'
    host = next((line.partition(b':')[2].strip() for line in lines[1:] if line.lower().startswith(b'host:')), b'').decode('latin-1')
    name = HOST.fullmatch(host)
    moved = bool(name) and answers_to(name.group(1))
    if moved:                                   # (302, not 301, which a browser keeps for good: were https taken off this port, it would still be sent there)
        answer = (b'HTTP/1.1 302 Found\r\nLocation: https://' + host.encode('latin-1') + target
                  + b'\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
    else:
        words = b'This port speaks HTTPS only: type https:// at the start of the address.\n'
        answer = (b'HTTP/1.1 400 Bad Request\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: '
                  + str(len(words)).encode() + b'\r\nConnection: close\r\n\r\n' + words)
    if time.monotonic() - _plain_said[0] > 60:  # (said once a minute at most: a scanner may send it all day)
        _plain_said[0] = time.monotonic()
        log.info('Plain http sent to the HTTPS port, from %s: %s.', peer, 'sent on to the same address over https' if moved else 'told to use https://')
    try:
        sock.settimeout(2)
        raw.sendall(sock, answer)
        raw.shutdown(sock, socket.SHUT_WR)
        until = time.monotonic() + 1            # (what else it sent is read and let go, so that closing does not cut the answer off)
        while time.monotonic() < until and raw.recv(sock, 65536):
            pass
    except OSError:
        pass
    return True


def certificate_problem(certificate, key):
    """Why this certificate and key cannot be used, in a few words, or '' if they can."""
    if not certificate or not key:
        return 'both a certificate file and a private key file are required'
    for what, path in (('the certificate file', certificate), ('the private key', key)):
        try:
            os.close(os.open(path, os.O_RDONLY | os.O_NONBLOCK))        # (not held up by something that is no file)
        except OSError:                 # (one answer whether it is not there or may not be read: this is not for finding out what is on the machine)
            return f'{what} {path} cannot be read by {hosting.account()}, the account Geneseeer runs as'
    try:
        ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(certificate, key)
    except (ssl.SSLError, OSError, ValueError) as e:
        return ('the private key does not match the certificate' if 'KEY_VALUES_MISMATCH' in str(e)
                else 'the files are not a certificate and private key in PEM format (text beginning with -----BEGIN)')
    return ''


def certificate_facts(certificate):
    """What a certificate says of itself: {'names': the names it is for, 'until': when it runs out, 'days': how
    many days are left}, or {} if that cannot be read."""
    try:
        told = ssl._ssl._test_decode_cert(certificate)          # (Python's own reader; there is no public one for a file)
        until = datetime.fromtimestamp(ssl.cert_time_to_seconds(told['notAfter']))
        names = [value for kind, value in told.get('subjectAltName', ()) if kind in ('DNS', 'IP Address')]
        names = names or [value for part in told.get('subject', ()) for kind, value in part if kind == 'commonName']
        return {'names': names, 'until': until, 'days': (until - datetime.now()).days}
    except Exception:
        return {}


# ---------- the server ----------

# The connections served at a time. Answering one takes a few thousandths of a second (and only a few are worked on
# at once: Turns), but a connection that is slow to send its request (InTime), a class of a hundred whose file
# passwords are being checked, or a file on its way to a phone on poor Wi-Fi keeps one for as long as it takes: a
# worker waiting costs next to nothing, so there are many. Sending is another matter: the files on their way take
# turns at running Python with everything else, and the more of them at once, the longer everyone else's pages take
# (48 at full speed: the login page 50 ms in place of 3; 112: 140, and up to a second). So only FILES of them may
# be sending files at once (downloads.handed_out): a class fetching a video, or anyone taking one large file over
# and over, never leaves the rest unanswered. Past that, a download is told the server is busy, to try again. Only
# Downloads' files are counted: a backup, the logs as a zip and a list taken away as a file (exports) go out
# uncounted, as they are taken now and then, by an admin or a login given Exports, never by a class at once.
WORKERS = 128
FILES = 48
# A file on its way whose browser has stopped taking it (a laptop closed, Wi-Fi lost for a moment, Pause pressed)
# keeps its worker, and a download its place, up to FILE_WAIT before it is cut, where anything else written waits ten
# seconds. As many stalled browsers as there are places hold every place that long: other downloads are told the
# server is busy, and pages are answered as ever.
FILE_WAIT = 300                                 # seconds
# A file goes out a piece at a time, and each piece is a turn at running Python. Django's own pieces are 4 KB, a size
# from when memory was dear: with them one download ran at a fifth of what the disk allows, and 48 downloads at 10 MB
# a second each got half their speed while a page took 27 ms in place of 5. At 64 KB that is gone. Larger sends no
# faster and holds Python longer at a time (at 1 MB, with 48 files going as fast as they can, a page took over a
# second). It is every file's size, whatever sends it: a download, a backup, a picture, a script (inventory/apps.py).
PIECE = 64 * 1024
# A video is played from the file itself, a part at a time as the player asks for more (downloads.handed_out). Each part is
# soon gone, so these have places of their own, waited for by nobody: a class watching one takes none from a download.
playing = threading.BoundedSemaphore(FILES)
_asking = threading.local()                     # (the connection whose request this thread is answering: Patience)


def patient():
    """What the request at hand answers with is a file (a backup, the logs, the catalog, a map file, a list or contacts
    taken away): its connection waits for a browser that stops taking it, up to FILE_WAIT (Patience), if one of the
    places for files on their way is free, which it then holds until its answer has gone. If none is, it keeps the usual
    limit: so no more than FILES connections ever wait so long, whatever sends them. It takes no place for a connection
    that waits already: a file of Downloads, which holds a place of its own (Sending.acquire)."""
    written = getattr(_asking, 'written', None)
    if written is None or written.wait:
        return
    places = getattr(sending, 'gate', sending)
    if places.acquire(blocking=False):          # (never waited for, never refused: none free is the usual limit)
        written.wait, written.place = FILE_WAIT, places


class Sending:
    """The places for files on their way, taken and given back as a semaphore's are (downloads.handed_out). A request
    that takes one has its connection written patiently until its answer has gone (Patience); the place is the
    download's own, given back as its file is closed (downloads.Sent)."""

    def __init__(self, most):
        self.gate = threading.BoundedSemaphore(most)

    def acquire(self, blocking=True):
        taken = self.gate.acquire(blocking)
        written = getattr(_asking, 'written', None)
        if taken and written is not None:
            written.wait = FILE_WAIT
        return taken

    def release(self):
        self.gate.release()


sending = Sending(FILES)


class Patience:
    """Around the app: a request whose answer is a file (patient) has its connection written patiently (Patient) until
    its answer has gone, or its browser has left; every other answer keeps the web server's usual limit. It stands
    outside Unread, so that it is handed the web server's own start_response, whose request names the connection."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        request = getattr(getattr(start_response, '__self__', None), 'req', None)        # (the web server's: cheroot.wsgi.Gateway)
        written = getattr(getattr(getattr(request, 'conn', None), 'wfile', None), 'raw', None)
        if not isinstance(written, Patient):
            return self.app(environ, start_response)
        as_usual(written)                       # (as a connection is between requests: nothing held)
        _asking.written = written
        try:
            answer = self.app(environ, start_response)
        except BaseException:
            as_usual(written)
            raise
        finally:
            _asking.written = None
        return Gone(answer, written) if written.wait else answer


def as_usual(written):
    """A connection's file has gone, or never went: it is written as usual again, and the place it held for that, if
    any, is given back (patient), once however often this is asked (as the answer closes, and as the connection does:
    InTime.close). It never raises: the web server calls it where an error would end the worker."""
    written.wait = None
    place = written.__dict__.pop('place', None)         # (taken by one caller only, whichever asks first)
    if place is not None:
        place.release()


class Gone:
    """The answer of a request whose answer is a file (Patience), as the web server is handed it: once it has gone, or
    its browser has left, its connection is written as usual again, and a place it held is given back (as_usual)."""

    def __init__(self, answer, written):
        self.answer, self.written = answer, written

    def __iter__(self):
        return iter(self.answer)

    def close(self):
        try:
            getattr(self.answer, 'close', lambda: None)()
        finally:
            as_usual(self.written)


_reported = {}


def quietly(msg='', level=logging.INFO, traceback=False):
    """What the web server itself has to say. A visitor hanging up early, or a scanner sending nonsense, is none
    of the log's business; anything else is a problem, said once a minute at most however often it happens (out
    of connections, it would say so thousands of times a second)."""
    said = str(msg).strip().splitlines()[-1][:300] if str(msg).strip() else 'an error'
    if level < logging.ERROR or 'Bad file descriptor' in said or 'SSL' in said or 'Connection reset' in said:
        return
    now = time.time()
    if len(_reported) > 50:
        _reported.clear()
    if now - _reported.get(said, 0) > 60:
        _reported[said] = now
        log.error('The web server reported: %s', said)


def to_https(environ, start_response):
    """What answers on plain http's usual port when https is on its own: go to the same place over https."""
    name = environ.get('HTTP_HOST', '').rpartition(':')[0] or environ.get('HTTP_HOST', '')
    if not answers_to(name):
        start_response('400 Bad Request', [('Content-Length', '0')])
        return []
    # The address arrives with its %-codes undone, so it is put back into them before it goes into a header: a
    # line break in it must stay a %0A, never become a line of the answer.
    path, query = quote(environ.get('PATH_INFO') or '/', safe="/:@!$&'()*+,;=-._~"), environ.get('QUERY_STRING', '')
    if any(ord(c) < 0x21 or ord(c) == 0x7f for c in query):
        start_response('400 Bad Request', [('Content-Length', '0')])
        return []
    start_response('301 Moved Permanently', [('Location', f'https://{name}{path}{"?" + query if query else ""}'), ('Content-Length', '0')])
    return []


def hush(told=sys.unraisablehook):
    """A visitor who has hung up leaves a buffer behind that Python grumbles about on the terminal when it lets it
    go. That one grumble is dropped; anything else is still said."""
    def unraisable(info):
        if not (isinstance(info.exc_value, OSError) and info.exc_value.errno == errno.EBADF):
            told(info)
    sys.unraisablehook = unraisable


def wait_to_be_spoken_to(server):
    """A connection is given to a worker once it has something to say, not the moment it is made. Left to itself
    the web server hands every new connection straight to a worker, which then waits on it: as many silent
    connections as there are workers, and nobody else is answered. Kept among the idle ones instead, a silent
    connection costs nothing and is closed when its time is up. (This reaches into the web server's workings:
    the version is pinned, and a test says so if they change.)"""
    manager = server._connections
    make = manager._from_server_socket

    def keep_until_readable(sock):
        conn = make(sock)
        if conn is not None:
            conn.last_used = time.time()
            manager._selector.register(conn.socket.fileno(), selectors.EVENT_READ, data=conn)
        return None                             # (nothing to hand to a worker yet)
    manager._from_server_socket = keep_until_readable


class Server(wsgi.Server):
    """The web server library's own, but as it stops (or restarts), a file on its way stops waiting for a browser that
    takes nothing at the usual limit (Patient), as anything else written does: stopping then waits for it no longer than
    it would have before files were waited for. And what was started beside it (beside: the server on plain http's
    usual port that sends people over to https) stops with it, first, however it stops: that server's workers are
    threads the process waits for as it ends, so left running they kept it from ever ending, with only the redirect
    answering (until systemd gave up waiting, a minute and a half on, and killed it)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stopping = threading.Event()
        self.beside = []

    def stop(self):
        self.stopping.set()
        try:
            while self.beside:
                self.beside.pop().stop()
        finally:
            super().stop()


# The usual ports of https and of plain http: with https on its own at the first, the second sends people over (build).
HTTPS_PORT, HTTP_PORT = 443, 80


# The C library keeps pools of memory for the threads that ask for some, up to eight for each processor core, and a pool
# holds on to most of what it was ever large enough for. With one for nearly each of the WORKERS that came to half a
# gigabyte after a few hundred pages, of which a quarter was needed. Python runs one thread at a time: with two pools the
# pages come as fast.
POOLS = 2


def few_pools():
    """Hold the C library to POOLS of memory: asked before the workers start, as a pool once made stays. Only glibc has
    them, and its own setting for how many (MALLOC_ARENA_MAX) is left to say otherwise."""
    if 'MALLOC_ARENA_MAX' not in os.environ:
        with contextlib.suppress(OSError, AttributeError):
            ctypes.CDLL(None).mallopt(-8, POOLS)                # (-8: M_ARENA_MAX)


def build(application, port):
    """The server for this app, listening and ready to run: (server, whether it speaks https). OSError if the
    port cannot be had."""
    hush()
    few_pools()
    using = hosting.RUNNING
    address = hosting.LISTEN[using['listen']]
    https = False
    if using['certificate'] or using['certificate_key']:
        problem = certificate_problem(using['certificate'], using['certificate_key'])
        https = not problem
        if problem:
            # A server set up for https does not hand its pages out in the clear because its certificate went
            # missing: it keeps to this machine, where whoever looks after it can still get in and put it right.
            address = hosting.LISTEN['local']
            hosting.RUNNING['listen'] = 'local'
            log.error('The certificate cannot be used (%s). Until it is fixed, Geneseeer answers only on this machine, at '
                      'http://localhost:%s/, and not on the network.', problem, port)
    try:                                        # room for a few thousand connections at once, where the system allows
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, min(8192, hard if hard != resource.RLIM_INFINITY else 8192)), hard))
    except (ValueError, OSError):
        pass
    cheroot_server.HTTPRequest.header_reader = NoUnderscores()
    server = Server((address, port), HeadersAlone(ProxyInFront(Patience(Unread(Turns(application))), using['proxy'] or '127.0.0.1')), numthreads=WORKERS, server_name='Geneseeer',
                         request_queue_size=64, shutdown_timeout=2, accepted_queue_size=256, accepted_queue_timeout=2)
    server.ConnectionClass = InTime
    from inventory.security import Limits                     # (Django is set up by now: the application is in hand)
    server.max_request_body_size = Limits.FILES                # the largest thing sent: files for Downloads, as large as a login's room (downloads.room). Who may send what is security.Limits
    server.max_request_header_size = 64 * 1024                # (a browser's are a kilobyte or two)
    server.error_log = quietly
    if https:
        server.ssl_adapter = LateHandshake(using['certificate'], using['certificate_key'])
    try:
        server.prepare()
    except Exception as e:                      # cheroot wraps what went wrong; the port is the usual reason
        raise OSError(hosting.port_problem(port, using['listen']) or str(e)) from e
    try:
        try:
            wait_to_be_spoken_to(server)
        except AttributeError:
            log.warning('This version of the web server library is not the one Geneseeer was made for: idle connections are not set aside.')
        if https and port == HTTPS_PORT:        # with https on its usual port, plain http's usual port sends people over
            try:
                aside = wsgi.Server((address, HTTP_PORT), to_https, numthreads=2, server_name='Geneseeer', shutdown_timeout=1)
                aside.ConnectionClass = InTime
                aside.error_log = quietly
                server.beside.append(aside)     # (stopped with the server, whatever stops it: Server.stop)
                aside.prepare()
                with contextlib.suppress(AttributeError):          # (said once already, of the server itself)
                    wait_to_be_spoken_to(aside)     # (here too: silent connections held its two workers, and the redirect and a stop waited on them)
                threading.Thread(target=aside.serve, daemon=True).start()
            except Exception:
                log.info('Port %s is not available, so http:// addresses are not redirected to HTTPS. Only https:// addresses work.', HTTP_PORT)
    except BaseException:                       # (asked to stop as it starts, say): what was started stops, or the process could never end
        server.stop()
        raise
    return server, https
