"""Small security pieces: response headers (and the cookie a page's message waits in), what a request may send at
all (Limits), the activity log, the login page and its throttle, a new copy's setup link and Set up your account, the
password asked again before a change (confirm_it_is_you), a record of who is about, and pictures served only to logins
that may see them (but the logo, which anyone is sent: brand)."""
import codecs
import gzip
import hashlib
import ipaddress
import logging
import posixpath
import re
import secrets
import shutil
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from functools import partial

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.contrib.messages.storage.cookie import CookieStorage
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.messages.storage.session import SessionStorage
from django.core import signing
from django.core.cache import cache, caches
from django.core.exceptions import ValidationError
from django.db import transaction
from django.dispatch import receiver
from django.forms.utils import ErrorDict
from django.http import Http404, HttpResponse, HttpResponseNotFound, HttpResponseRedirect, JsonResponse
from django.middleware.csrf import rotate_token
from django.middleware.gzip import GZipMiddleware, re_accepts_gzip
from django.shortcuts import render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.crypto import constant_time_compare
from django.views.decorators.http import require_http_methods
from django.views.static import serve

from config import hosting, web

from . import access, pictures
from .models import Account

# Everything the pages load comes from this app itself: no outside scripts, styles, fonts or images.
# Leaflet positions things with inline styles, hence 'unsafe-inline' for styles only.
CSP = "; ".join([
    "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:",
    "object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'",
])


# The activity log. Each line is filed under a kind as it is written, so the Activity page need not guess from
# the wording: who logged in (logins), what was changed (changes), what the server did (log). Anything logged
# as a warning or worse, by this app or by Django, is a problem. Files downloaded (downloads: by a login, the guest
# among them, or by a link) go to a log of their own, downloads.log beside it (config/cli.py), which the Activity page
# reads with it: anyone can take a public file as often as they like, and anyone can be the guest, and however often
# they do, nothing is pushed out of the activity log, which keeps the logins, the changes and the pauses. What anyone
# can bring about in the activity log itself, without logging in, is held to so many lines a minute and an hour
# (by_anyone).
log = logging.getLogger('geneseeer')
setup_log = logging.getLogger(hosting.SETUP_LOG)        # what says a setup link: kept out of a service's journal (config/cli.py)
logins, changes, downloads = log.getChild('login'), log.getChild('change'), log.getChild('download')
downloads.propagate = False


def _one_line(record):
    """Names typed by people go into the log; a line break or control character in one must not start a new line."""
    if isinstance(record.args, tuple):
        record.args = tuple(re.sub(r'[\x00-\x1f\x7f\x85\u2028\u2029]+', ' ', a) if isinstance(a, str) else a for a in record.args)
    return True


for _logger in (log, logins, changes, downloads):          # a filter on a logger is not passed down to its children
    _logger.addFilter(_one_line)


def with_kind(record):
    """Give a log record its kind, for the line's "[kind]" tag: see cli.serve for the format."""
    record.kind = (record.name.rpartition('.')[2] if record.name in (logins.name, changes.name, downloads.name) else
                   'problem' if record.levelno >= logging.WARNING else 'server')
    return True


SETUP_WORD = re.compile(r'(/welcome/)[^/\s]+')
SETUP_LINK = re.compile(r'/welcome/([^/]+)/')           # the setup page's address, as config/urls.py has it, with its word


def no_setup_word(record):
    """A setup link's word is whoever-holds-it's way in. The server itself says the link, where it may be said
    (setup_log; cli.Console keeps it out of a service's journal). Any other line that names the link's page (Django's
    own: a form refused there, an error on it) has the word cut out of it, wherever the line is written: the journal
    is read by other accounts on the machine, and the word works until the first admin is made."""
    if record.name != hosting.SETUP_LOG:
        said = record.getMessage()
        if '/welcome/' in said:
            record.msg, record.args = SETUP_WORD.sub(r'\1…', said), ()
    return True


# How a line of the activity log is written (cli.serve), and what the Activity page reads a line back as
# (activity_page.log_lines): when, a space, the kind in brackets, what happened. Kept here, in one place, for both.
LINE, WHEN = '%(asctime)s [%(kind)s] %(message)s', '%Y-%m-%d %H:%M:%S'
READ = re.compile(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) +(?:\[(\w+)\] )?(.*)')


class OneLine(logging.Formatter):
    """The activity log has one line for each thing that happened. A line about an error ends with what went
    wrong; the rest of its details are for programmers and go to errors.log beside it (see cli.serve), where no
    amount of them can push what people did out of the log."""

    def format(self, record):
        error, drawn = record.exc_info, record.exc_text
        record.exc_info = record.exc_text = None
        try:
            line = super().format(record)
        finally:
            record.exc_info, record.exc_text = error, drawn
        if error and error[1] is not None:
            line += f' ({type(error[1]).__name__}: {error[1]})'
        return ' '.join(line.split())[:600]


class Sparing:
    """What decides whether a line goes into the log at all. The log is where an admin reads what happened, and it
    holds only so much, so it must not be something anyone can fill:

    - an ordinary refusal (a page that does not exist, a login that has run out, a page kept to admins) is not a
      problem with the server, and anybody can cause any number of them: left out;
    - what Django reports besides (an error inside the app, a request its security checks refuse: for a name
      this server does not answer to, from a form somewhere else, with far too much in it) is worth a line, but
      the same line is not written again for ten minutes, nor more than a few different ones of one sort in
      that time. Each sort has its own allowance, so a flood of one does not silence another. (An answer that the
      server is busy, to try again in a moment, is a sort of its own, and one line whatever was asked for: a folder
      of photos opened by many at once brings hundreds, and they said nothing of the error that came after them.)

    Everything the app itself writes is kept: logins, changes, what the server did."""
    WAIT, MOST = 600, 20

    def __init__(self):
        self.said = {}              # (its sort: which logger, and the status answered; the line) -> when it was last let through

    def __call__(self, record):
        if not hasattr(record, 'kept'):             # (asked once for each place the log is written to: decided once)
            record.kept = self.keep(record)
        return record.kept

    def keep(self, record):
        status = getattr(record, 'status_code', 500)
        if record.name == 'django.request' and status < 500:
            return False
        if not record.name.startswith('django'):
            return True
        now, sort = time.time(), (record.name, status)
        line = sort, '' if status == 503 else record.getMessage()
        self.said = {said: when for said, when in self.said.items() if now - when < self.WAIT}
        if line in self.said or sum(of == sort for of, _ in self.said) >= self.MOST:
            return False
        self.said[line] = now
        return True


AGAIN = 10 * 60                 # seconds: the same one doing the same thing is one line in so long (Together)
MOST_KEPT = 20_000              # the most remembered at once of one sort: past that, the oldest are let go of (a flood of addresses)


class Together:
    """Lines put together: the same one doing the same thing (a key) is one line in AGAIN, the next one after that saying
    how many more there were since that one (those after the last of them are said when one comes again). Remembered
    in memory: a restart starts afresh."""

    def __init__(self):
        self.said, self.lock = {}, threading.Lock()         # key -> (when its line was written, how many since)

    def __call__(self, key, write, line, *args):
        now = time.time()
        with self.lock:
            if len(self.said) >= MOST_KEPT:
                for old in [old for old, (at, _) in self.said.items() if now - at >= AGAIN]:
                    del self.said[old]
                if len(self.said) >= MOST_KEPT:
                    self.said.clear()
            at, more = self.said.get(key, (None, 0))
            if at is not None and now - at < AGAIN:
                self.said[key] = (at, more + 1)
                return
            self.said[key] = (now, 0)
        write(line + '%s', *args, f' ({more} more since {datetime.fromtimestamp(at):%H:%M})' if more else '')


taken, guests_seen = Together(), Together()         # files downloaded (took); the guest coming in or leaving, for a /64 (_logged_in)
refusals = Together()                               # a login's changes refused as unusable, for each kind of request (api.api)


def took(request, what, line, *args):
    """A line of the downloads log (downloads): line and its args, what was taken being what (a file's id), put together
    for the same one taking the same thing (Together): a login; someone not logged in, or the guest, whom anyone can be,
    by the address it comes from (counted_as)."""
    user = getattr(request, 'user', None)
    whose = ('login', user.pk) if getattr(user, 'is_authenticated', False) and not access.is_guest(user) else ('from', counted_as(request))
    taken((whose, what), downloads.info, line, *args)


class ByAnyone:
    """Lines of the activity log that anyone can bring about, without logging in or as the guest, whom anyone can be:
    failed logins (and logins paused for a name that is no login's), the guest coming in and leaving, a file's wrong
    passwords, an address taken at Set up your account, and the right password of a login that waits for approval
    (whoever set it up may send it as often as they like: a kind of its own, so that it crowds no failed login out). Anyone can bring about any number of them, from as many networks as they have, and the log holds only
    so much: EACH of a kind in a minute are written as they come, and HOURLY in an hour, each kind with its own, so that
    a flood of one hides nothing of another. Past either, the rest of that minute, or of that hour, are counted, by sort,
    and one line says how many there were once it is over. So a flood of one kind that never stops writes some three
    hundred lines an hour, and the log holds a week of it. (What says which login or file is being guessed at, a name's
    logins paused and a file's password slowed, is a line or so an hour for each, and always written as it is.)
    Remembered in memory: a restart starts afresh."""
    EACH, HOURLY = 60, 300
    KINDS = {'paused username': 'failed login', 'guest logout': 'guest login'}        # (sorts counted with another's allowance)

    def __init__(self):
        self.lock, self.timer = threading.Lock(), None
        self.forget()

    def __call__(self, sort, write, line, *args):
        """Write a line (write: a logger's info or warning) of a sort, a few words, as it is counted ('failed login')."""
        now, kind = time.time(), self.KINDS.get(sort, sort)
        with self.lock:
            said = self.summed(now)
            minute, hour = int(now // 60), _hour(now)
            if self.minute != minute:
                self.minute, self.in_minute = minute, {}
            if self.hour != hour:
                self.hour, self.in_hour = hour, {}
            counted = self.later if self.in_hour.get(kind, 0) >= self.HOURLY else self.more if self.in_minute.get(kind, 0) >= self.EACH else None
            if counted is None:
                self.in_minute[kind], self.in_hour[kind] = self.in_minute.get(kind, 0) + 1, self.in_hour.get(kind, 0) + 1
            else:
                counted[sort] = counted.get(sort, 0) + 1
                self.wake(now)
        for summed in said:
            logins.warning(*summed)
        if counted is None:
            write(line, *args)

    def summed(self, now, stopping=False):
        """The lines for a minute or an hour before now's that had more than it wrote (what each says, and its args): that
        minute or hour is then done with. As the server stops, those so far. Under the lock."""
        said = []
        if self.more and (stopping or self.minute < now // 60):
            said.append(self.saying(self.more, f'minute from {datetime.fromtimestamp(self.minute * 60):%H:%M}'))
            self.more = {}
        if self.later and (stopping or self.hour < _hour(now)):
            said.append(self.saying(self.later, f'hour from {self.hour:%H:%M}'))
            self.later = {}
        if said and not (self.more or self.later) and self.timer is not None:
            self.timer.cancel()
            self.timer = None
        return said

    @staticmethod
    def saying(more, when):
        return 'And %s in the %s, too many to list each', ', '.join(f'{n:,} more {sort}{"" if n == 1 else "s"}' for sort, n in more.items()), when

    def wake(self, now):
        """A timer to say what was counted as its minute or hour ends, should nothing come after it. Under the lock."""
        due = min(([(self.minute + 1) * 60] if self.more else []) + ([(self.hour + timedelta(hours=1)).timestamp()] if self.later else []))
        if self.timer is not None and self.due == due:
            return
        if self.timer is not None:
            self.timer.cancel()
        self.timer, self.due = threading.Timer(due - now + 1, self.sum_up), due
        self.timer.daemon = True
        self.timer.start()

    def sum_up(self, stopping=False):
        """The lines for what was counted, once its minute or hour is over (its timer); or as the server stops, so far."""
        now = time.time()
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            said = self.summed(now, stopping)
            if self.more or self.later:             # (one still to come: an hour's)
                self.wake(now)
        for summed in said:
            logins.warning(*summed)

    def forget(self):
        """Start afresh, as a restart does (the tests, between them)."""
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
            self.minute, self.in_minute, self.more, self.hour, self.in_hour, self.later, self.timer, self.due = 0, {}, {}, None, {}, {}, None, 0


def _hour(now):
    """The hour a moment is in, by the clock here (by_anyone)."""
    return datetime.fromtimestamp(now).replace(minute=0, second=0, microsecond=0)


by_anyone = ByAnyone()


SEEN = {}         # browser session -> (login name, its role, whether a guest, address, when last active); kept in memory, so it starts empty
QUIET = 15 * 60   # seconds without a request after which a login is no longer "about"


def address(request):
    """The address a request came from. (Passed on by the https proxy, it is the visitor's own: the web server has
    already put it in place of the proxy's, and believes nobody else about it. See web.ProxyInFront.)"""
    return request.META.get('REMOTE_ADDR', '?')[:45]


def _where(request):
    """The address a request came from, written one way (an IPv4 address written as IPv6 is the IPv4 address), and its
    /64 if it is an IPv6 address (else None)."""
    said = address(request)
    try:
        at = ipaddress.ip_address(said.split('%')[0])
    except ValueError:
        return said, None
    if at.version == 6 and at.ipv4_mapped is None:
        return str(at), str(ipaddress.ip_network(f'{at}/64', strict=False))
    return str(at.ipv4_mapped if at.version == 6 else at), None


def counted_as(request):
    """The address a request is counted by where lines are put together for one (downloads, the guest coming in): its
    own, or an IPv6 address's /64, the network one home or one machine is given, which has 2^64 addresses to come from
    one after another. (An IPv4 address written as IPv6 is the IPv4 address.)"""
    one, wide = _where(request)
    return wide or one


WIDER = 4           # times an address's allowance that its /64 has, all of its addresses together (from_where)


def from_where(request):
    """What a try at a password is counted under for where it comes from (Login, Set up your account, a file's password:
    links.tried): [(what, how many times an address's allowance it has)]. The address; and an IPv6 address's /64 too, with WIDER times as many, so that one
    home's or one machine's, with 2^64 addresses to try from one after another, gets no further than that, while one
    school's network, many people's, is not held for one of them."""
    one, wide = _where(request)
    return [(one, 1)] + ([(wide, WIDER)] if wide else [])


def tried_from(request, kind, most, seconds):
    """Count a try of a kind (what its keys start with) for where it comes from (from_where), as it comes, for so many
    seconds; most: what one address may have. (The keys it was counted under, whether each is within what it may
    have.) Once one is not, the rest are not counted: an address out of tries crowds out no other count."""
    keys = []
    for where, times in from_where(request):
        keys.append(f'{kind}{"" if times == 1 else "-wide"}:{hashlib.sha256(where.encode()).hexdigest()}')
        if tried(keys[-1], seconds, by_address) > most * times:
            return keys, False
    return keys, True


_swept = [0.0]


def guest_in(request, guest):
    """Let this browser in as the guest (the login while guests are let in: access.guest), for the login page's Continue
    as guest and for a link into Downloads followed with no login (links.as_guest): whether it was. Counted for the
    address and its /64, both ways in together: each guest costs a session to keep, and an address that has brought in
    as many as it may within the pause (Login.GUESTS) brings in no more until it has passed."""
    limits = hosting.load()
    if not tried_from(request, 'guests', limits['throttle_tries'] * Login.GUESTS, limits['throttle_minutes'] * 60)[1]:
        return False
    login(request, guest, backend='inventory.logins.Backend')
    return True


def note(request, user):
    """Remember that this login has just used the app. Sessions that have gone quiet are dropped as the record
    grows (looked through once a minute at most), so it stays as small as the number of people about."""
    now = time.time()
    if len(SEEN) > 1000 and now - _swept[0] > 60:
        _swept[0] = now
        for key, seen in list(SEEN.items()):            # (a copy: other requests are adding to it meanwhile)
            if now - seen[-1] > QUIET:
                SEEN.pop(key, None)
    SEEN[request.session.session_key] = (user.username, access.role_name(user), access.is_guest(user), address(request), now)


def active():
    """Who has actually used the app in the last few minutes, newest first: [{name, role, guest, address, ago}]."""
    now = time.time()
    recent = sorted((int(now - when), name, role, guest, addr) for name, role, guest, addr, when in list(SEEN.values()) if now - when < QUIET)
    return [{'name': 'Guest' if guest else name, 'role': role, 'guest': guest, 'address': addr,
             'ago': 'just now' if ago < 60 else f'{ago // 60} min ago'} for ago, name, role, guest, addr in recent]


def people(active):
    """How many people that is: someone logged in from two browsers is one person; guests cannot be told apart, so each counts."""
    return len({a['name'] for a in active if not a['guest']}) + sum(a['guest'] for a in active)


@receiver(user_logged_in)
def _logged_in(sender, request, user, **kwargs):
    said = ('Logged in: %s (%s) from %s', user.username, access.role_name(user), address(request))
    if access.is_guest(user):           # (anyone can be the guest, as often as they like: put together for a /64, as downloads are)
        guests_seen(('in', counted_as(request)), partial(by_anyone, 'guest login', logins.info), *said)
    else:
        logins.info(*said)


@receiver(user_logged_out)
def _logged_out(sender, request, user, **kwargs):
    # A new form token, as logging in gives one: a page the browser kept whole, brought back by Back, sees at once that
    # whoever it was drawn for is gone, and is drawn again (the login page) before anything of it is seen (ui.js).
    rotate_token(request)
    if user:
        SEEN.pop(request.session.session_key, None)
        said = ('Logged out: %s from %s', user.username, address(request))
        if access.is_guest(user):
            guests_seen(('out', counted_as(request)), partial(by_anyone, 'guest logout', logins.info), *said)
        else:
            logins.info(*said)


@receiver(user_login_failed)
def _login_failed(sender, credentials, request=None, **kwargs):
    # What was typed as the name is written down only if it is a login's name: a password typed into the wrong
    # box is not a thing to keep in a log.
    name, sent_from = str(credentials.get('username', ''))[:150], address(request) if request else '?'
    if getattr(request, 'waits', False):            # (the right password, of a login that waits for approval: logins.Backend)
        by_anyone('waiting login', logins.info, 'Not let in: "%s" is waiting for approval, from %s', name, sent_from)          # (an allowance of its own: ByAnyone)
    elif get_user_model().objects.filter(username=name).exists():
        by_anyone('failed login', logins.warning, 'Wrong password for "%s" from %s', name, sent_from)
    else:
        by_anyone('failed login', logins.warning, 'Failed login for an unknown username, from %s', sent_from)


class Compress(GZipMiddleware):
    """Text goes out compressed: pages, JSON, scripts and styles shrink to a quarter of their size or less.
    Pictures, fonts and files to download are left as they are; they are already as small as they get.

    A page is compressed as it is made. The app's own scripts and styles do not change while it runs, so each is
    compressed once, the first time it is asked for, and kept (KEPT): compressing the map's script anew for every
    visitor who did not have it yet took 17 thousandths of a second each time, and handing over the kept one takes none."""
    TEXT = ('application/json', 'application/javascript', 'image/svg+xml')
    KEPT = {}               # {(a script's or style's address, when it was last changed, its size): it, compressed}
    MOST_KEPT = 256         # (far more than the app has)

    def process_request(self, request):
        # A browser asking whether a script it has is still the one names it by the mark a compressed answer carries
        # (W/"..."), and what serves the scripts knows only the mark it gave (WhiteNoise): the two never matched, so
        # the answer was never "it is", and the whole script went out again.
        asked = request.META.get('HTTP_IF_NONE_MATCH', '')
        if asked.startswith('W/') and request.path.startswith(settings.STATIC_URL):
            request.META['HTTP_IF_NONE_MATCH'], request.asked_by_that_mark = asked.removeprefix('W/'), True

    def process_response(self, request, response):
        # "It is still the one" is said of the copy the browser named: by the mark it asked by, and of the way that
        # copy was sent (an answer that says so otherwise is one a careful cache may not go by).
        if response.status_code == 304 and getattr(request, 'asked_by_that_mark', False):
            mark = response.get('ETag', '')
            if mark.startswith('"'):
                response.headers['ETag'] = 'W/' + mark
            patch_vary_headers(response, ('Accept-Encoding',))
            return response
        kind = response.get('Content-Type', '').split(';')[0].strip()
        if not (kind.startswith('text/') or kind in self.TEXT):
            return response
        # A part of a file goes out as it is: it says which bytes of the file it is, and compressed it would be
        # those bytes of nothing anyone has.
        if response.status_code == 206 or response.has_header('Content-Range'):
            patch_vary_headers(response, ('Accept-Encoding',))
            return response
        # (Only a file asked for whole, with GET, and answered whole: an answer with no body (HEAD) is nothing to
        # keep, and goes out as it always did. Nor is anything kept where the files are being worked on, under
        # `geneseeer dev`: one saved twice in a second, at the same size, would be kept as it first was.)
        if (request.method == 'GET' and response.status_code == 200 and response.streaming and request.path.startswith(settings.STATIC_URL)
                and not response.has_header('Content-Encoding') and response.has_header('Last-Modified') and response.has_header('Content-Length')
                and not settings.WHITENOISE_AUTOREFRESH and re_accepts_gzip.search(request.META.get('HTTP_ACCEPT_ENCODING', ''))):
            return self.kept(request, response)
        return super().process_response(request, response)

    def kept(self, request, response):
        """One of the app's own scripts or styles, answered with what it compressed to the first time it was asked for.
        What is kept is the file as this answer was about to send it, and only if that is all of it: as long as the
        answer says the file is. (Anything else is sent as it came, compressed as a page is, and nothing is kept: what
        is kept goes to everyone who asks after.)"""
        key = (request.path, response['Last-Modified'], response['Content-Length'])
        small = self.KEPT.get(key)
        if small is None:
            whole = b''.join(response.streaming_content)
            if str(len(whole)) != response['Content-Length']:
                response.streaming_content = [whole]
                return super().process_response(request, response)
            if len(self.KEPT) >= self.MOST_KEPT:
                self.KEPT.clear()
            small = self.KEPT[key] = gzip.compress(whole, 9, mtime=0)
        response.streaming_content = [small]            # (the file it was to be read from is closed with the answer, as ever)
        response.headers['Content-Encoding'], response.headers['Content-Length'] = 'gzip', str(len(small))
        patch_vary_headers(response, ('Accept-Encoding',))
        mark = response.get('ETag')
        if mark and mark.startswith('"'):               # (compressed, it is another run of bytes than the file: its mark says so, as Django's own does)
            response.headers['ETag'] = 'W/' + mark
        return response


class Headers:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Nothing under the address of the app's own scripts and styles is a page: what the server of those files,
        # just before this (WhiteNoise), did not have, nothing has, and that is said at once. Those addresses wait
        # for no turn (config/web.py: Turns), so none of them may be work: without this, one that is no file was a
        # whole page, with the login looked up for it.
        if request.path.startswith(settings.STATIC_URL):
            response = HttpResponseNotFound('Not found.\n', content_type='text/plain')
        else:
            response = self.get_response(request)
        user = getattr(request, 'user', None)
        logged_in = getattr(user, 'is_authenticated', False)
        if logged_in and request.session.session_key:
            note(request, user)
        if getattr(request, 'known_again', None):          # (its own password changed in this browser: see still_in)
            mark_known(response, request, request.known_again)
        if request.is_secure():                 # came over https (the proxy said so): what is handed out is for https only
            for cookie in response.cookies.values():
                cookie['secure'] = True
        if request.is_secure() and hosting.load()['hsts']:        # only where an admin has said every page under this name is https (the Server page)
            response.setdefault('Strict-Transport-Security', 'max-age=31536000')
        response.setdefault('Content-Security-Policy', CSP)
        response.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        response.setdefault('X-Robots-Tag', 'noindex, nofollow')         # nothing here is for a search engine, a file by its link least of all (robots)
        if logged_in:
            response.setdefault('Cache-Control', 'private, no-cache')     # pages with building data stay out of shared caches
        return response


class Messages(FallbackStorage):
    """What a page has to say on the next one ("Saved."), kept as Django keeps it: in a cookie, or in the session when
    it is too long for one. The cookie is named for this copy, as all of its cookies are (access.cookie_name)."""

    class Cookie(CookieStorage):
        cookie_name = access.cookie_name('messages')

    storage_classes = (Cookie, SessionStorage)


def manages(*parts):
    """A question to ask of a login: whether it manages any of these kinds of file (Limits.UPLOADS)."""
    return lambda user: any(access.can(user, part, 'edit') for part in parts)


def manages_files(user):
    """Whether a login manages files anywhere in Downloads: a kind of them, its own (My files), a building's."""
    from .downloads import manages_any
    return manages_any(user)


class Limits:
    """What may be sent at all, settled before any page looks at it.

    Only the ways of asking that the app uses are answered. And only a login that may change something ever sends
    anything large: a picture, a file for Downloads, a catalog, a backup to restore. From anyone else (a login
    that only looks, or nobody at all) more than a form's worth is turned away before any of it is read, but for a
    photo of one's own (PICTURE) and a backup sent to a new copy's setup link (restoring), so the server cannot be made
    to fill its memory or its disk by someone with no business sending. Files for Downloads may be the largest; nothing
    else is anywhere near. And nothing is taken in that would leave the disk all but full."""
    MOST = 1024 * 1024                      # from a login that changes nothing, or from nobody
    PICTURE = 32 * 1024 * 1024              # one's own photo, straight off a phone: on one's own page, or as one sets up one's account (own_picture)
    LARGE = 260 * 1024 * 1024               # a picture, a catalog, a map file: a backup to restore is the largest (250 MB: backups.MOST_SENT)
    FILES = 16 * 1024 ** 4                  # the most any one request may be (config/web.py too): files for Downloads, a model or a device, as each login's own room allows (downloads.room)
    # Where files are sent, and who may send them: whoever manages files on Downloads (a kind of them, one's own, a
    # building's: each sent to the address of where they go), a device's panel on the map and a model's page; an
    # admin, on a person's page.
    UPLOADS = [(re.compile(r'/downloads/.*'), manages_files), (re.compile(r'/api/files/'), manages('device_files')),
               (re.compile(r'/inventory/models/[0-9]+/'), manages('device_files')), (re.compile(r'/people/[0-9]+/'), access.is_admin)]
    SPARE = 256 * 1024 * 1024               # what an upload must leave free on the disk, for the database, the log and the backups
    PHOTOS = 12                             # photos on their way to Set up your account from one address at once (setting_up): room for a staff meeting's
    WAYS = ('GET', 'HEAD', 'POST', 'PATCH', 'DELETE', 'OPTIONS')

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def own_picture(request):
        """Whether what is sent may hold a photo of one's own, on one's own page (an email login's profile)."""
        own = access.own_person(request.user)
        return bool(own) and request.path == reverse('person', args=[own])

    @staticmethod
    def restoring(request):
        """What a backup sent to a new copy's setup page (welcome) by someone not logged in is let through as: None if it
        is not sent there; else whether the link is good (link_good), which only whoever has this copy's own files can
        know. Let through, it may be as large as Settings → Backups' Upload takes from an admin, and it keeps to the time the web
        server gives it (config/web.py, InTime), as a photo to Set up your account does."""
        found = SETUP_LINK.fullmatch(request.path)
        return link_good(found.group(1)) if found else None

    def setting_up(self, request):
        """A photo sent to Set up your account as the account is set up (more than a form's worth): only while an
        address has been taken there (SETTING_UP), PHOTOS at a time from one address (an IPv6 address's /64), and
        counted here as a try for the address it comes from, before anything of it is read; what is not let through is
        never read at all. (A form's CSRF token is checked before the page, and reads the form: a post turned away
        there would never reach the page to be counted.) Sent by someone not logged in, it keeps to the time the web
        server gives it (config/web.py, InTime): a few such, a byte at a time, hold a worker each, and no more than
        PHOTOS from one address. None if it may come in; else what turns it away: a page that says why (turned_back)."""
        if not request.session.get(SETTING_UP):
            return self.refuse(request, 'Too much was sent.', 413)
        where = counted_as(request)
        with _photos_lock:
            if _photos.get(where, 0) >= self.PHOTOS:
                return self.turned_back(request, PHOTOS_BUSY)
            _photos[where] = _photos.get(where, 0) + 1
        request.photo_from = where                  # (on its way, until it has been: __call__)
        if not setup_tried(request, True, 1):
            return self.turned_back(request, SETUPS_BUSY)
        request.setup_counted = True
        return None

    @staticmethod
    def turned_back(request, said):
        """A photo to Set up your account turned away for now (setting_up): a page in the login page's look that says why,
        with the way back to the page it was sent from, where the browser keeps what was typed (429)."""
        return render(request, 'registration/turned_back.html', {'said': said}, status=429)

    @staticmethod
    def refuse(request, said, status):
        """Turned away, in words the page's script can show (it asked for JSON) or plain ones."""
        if request.path.startswith('/api/'):
            return JsonResponse({'error': said}, status=status)
        if request.headers.get('X-Requested-With') == 'fetch':
            return JsonResponse({'ok': False, 'message': said}, status=status)
        return HttpResponse(said, status=status, content_type='text/plain')

    def __call__(self, request):
        try:
            return self.screened(request)
        finally:
            photo_arrived(request)                  # (a photo to Set up your account, dealt with or turned away: setting_up)

    def process_view(self, request, view, args, kwargs):
        """A file let go of as it arrived, the disk being all but full (uploads.OnDisk), is turned away here, whatever page
        it was sent to: before the page reads what is left of the request as all that was sent (a plan's picture saved as
        if none had been chosen, a backup to restore said not to have been). What was sent is read by now, by the check
        before this (CsrfViewMiddleware); a request that check passes over is read here."""
        if request.method == 'POST' and request.content_type == 'multipart/form-data':
            request.FILES                           # (read, if nothing has read it yet)
            if getattr(request, 'out_of_room', False):
                from .downloads import FILLED
                return self.refuse(request, FILLED, 507)
        return None

    def screened(self, request):
        if request.method not in self.WAYS:
            return HttpResponse(status=405, headers={'Allow': ', '.join(self.WAYS)})
        try:                                    # a form's text is UTF-8, as every browser sends it: not whatever else it claims to be
            if request.encoding and codecs.lookup(request.encoding).name != 'utf-8':
                return HttpResponse('Only UTF-8 is accepted.', status=400, content_type='text/plain')
        except LookupError:
            return HttpResponse('Only UTF-8 is accepted.', status=400, content_type='text/plain')
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            try:
                size = int(request.META.get('CONTENT_LENGTH') or 0)
            except ValueError:
                size = self.FILES + 1
            sender, files = access.changes_anything(request.user), next((may for path, may in self.UPLOADS if path.fullmatch(request.path)), None)
            if files and size > self.MOST and not request.user.is_authenticated:       # (a login that ran out, with files on their way: say so)
                return self.refuse(request, 'You have been logged out. Log in again in another tab, then try again.', 401)
            uploading = bool(files and files(request.user))
            most = self.FILES if uploading else self.LARGE if sender else self.PICTURE if self.own_picture(request) else self.MOST
            if not sender and size > self.MOST and request.path == reverse('setup_account'):
                turned = self.setting_up(request)
                if turned:
                    return turned
                most = self.PICTURE
            elif not sender and size > self.MOST and (good := self.restoring(request)) is not None:
                if not good:                # (a page left open while the admin account was made, as a rule)
                    return self.refuse(request, NO_LONGER, 413)
                most = self.LARGE
            if uploading and size > self.MOST:        # (more than its files may take in all: turned away before any of it is read)
                from .downloads import room, size_said
                left = room(request.user)
                if left['all'] is not None and size > max(left['all'] - left['used'], 0) + 2 * 1024 ** 2:
                    return self.refuse(request, f'These files total {size_said(size)}, and only {size_said(max(left["all"] - left["used"], 0))} of your '
                                                f'{size_said(left["all"])} storage quota is left. Delete files you no longer need, or ask an admin for a larger quota.', 413)
            if size > most or request.META.get('HTTP_TRANSFER_ENCODING'):      # (sent in pieces, its size is not known beforehand: from nobody, as the web server has it too, web.Unread)
                return self.refuse(request, 'These files are larger than the server accepts in one upload.' if uploading else 'Too much was sent.', 413)
            if size > self.MOST:
                try:
                    free = shutil.disk_usage(hosting.DATA).free
                except OSError:
                    free = size + self.SPARE
                if size > free - self.SPARE:
                    return self.refuse(request, f'There is not enough disk space on the server for this ({max(free, 0) / 1024 ** 3:.1f} GB free). '
                                                'Delete files or backups that are no longer needed, then try again.', 507)
                if request.user.is_authenticated:           # (an upload from a login that may send it: it takes its own time)
                    request.META.get(web.Unread.ARRIVED, lambda: None)()
        return self.get_response(request)


_photos, _photos_lock = {}, threading.Lock()          # photos on their way to Set up your account, by where they come from (Limits.setting_up)


def photo_arrived(request):
    """A photo sent to Set up your account (Limits.setting_up) has been dealt with, or turned away: one fewer on its way from there."""
    where = getattr(request, 'photo_from', None)
    if where is None:
        return
    with _photos_lock:
        if _photos.get(where, 0) > 1:
            _photos[where] -= 1
        else:
            _photos.pop(where, None)


class LoginForm(AuthenticationForm):
    """The login page's form. The right password of a login that waits for an admin's approval is told so, and is not
    let in (logins.Backend marks the request); a wrong one is told what any is."""
    error_messages = {**AuthenticationForm.error_messages,
                      'invalid_login': 'Incorrect username or password.',
                      'waiting': 'Your account is waiting for approval by your IT staff.'}

    def get_invalid_login_error(self):
        if getattr(self.request, 'waits', False):
            return ValidationError(self.error_messages['waiting'], code='waiting')
        return super().get_invalid_login_error()


def tried(key, seconds, kept=cache):
    """Count one more try under a key and say how many that makes. Counted as it is asked, in one step, so that
    tries sent all at once are each counted before any of them is looked at."""
    kept.add(key, 0, seconds)
    try:
        return kept.incr(key)
    except ValueError:              # the count ran out between those two lines
        kept.set(key, 1, seconds)
        return 1


by_address = caches['addresses']    # counts kept for an address, apart from those kept for a login name (settings.CACHES)


KNOWN = 'geneseeer.known-browser'         # what the mark of a browser a login has used is signed for (Login)


def known_as(name):
    """The cookie that marks a browser this login name has logged in with (named for this copy, as every cookie is:
    another copy's mark for the same name is another cookie)."""
    return access.cookie_name('known-' + hashlib.sha256(name.encode()).hexdigest()[:16])


def typed_as(user):
    """A login's name as the login form reads it when it is typed (Login._name)."""
    return unicodedata.normalize('NFKC', user.get_username()).casefold()[:150]


def mark_known(response, request, user, mark=''):
    """Mark this browser as one the login has got in with (Login): a signed cookie for the login page alone, good
    while the login keeps its name and the password it has now."""
    response.set_cookie(known_as(typed_as(user)), signing.dumps({'name': typed_as(user), 'mark': mark or secrets.token_hex(12), 'login': user.pk,
                                                                 'with': user.get_session_auth_hash()}, salt=KNOWN),
                        max_age=Login.KNOWN_DAYS * 86400, path=reverse('login'), secure=request.is_secure(), httponly=True, samesite='Lax')


def still_in(request, user):
    """One's own password changed in this browser: it stays logged in, and stays one the login has got in with (the
    mark held only for the password before; every other browser's is let go, as a changed password should)."""
    update_session_auth_hash(request, user)
    request.known_again = user


class Login(LoginView):
    """The login page, with a pause after repeated wrong passwords so a password cannot be guessed by brute force.

    Tries are counted for a login name as tried from one address, and, more generously, for the address whatever
    name it tries, and for an IPv6 address's /64 more generously still (from_where): the first stops guessing at one
    login, the others stop one machine working through names or keeping the server busy checking passwords. A login
    name is also counted across every address, so that many machines (or a proxy believed about addresses) cannot
    share out the guessing at one login. A browser the login has got in with is counted by itself instead, as one
    address is, whatever its address or anyone at it has done, so that nobody can keep a person out by guessing at
    their name, or by getting passwords wrong where they are: a browser that gets in is given a signed mark of that (a
    cookie for the login page alone). A count is forgotten once the pause has passed since its last wrong password (the
    one across addresses, six pauses); getting in clears the login's own. The right password of a login that waits for
    approval is told so (LoginForm), and counted for that login alone: it costs the address nothing, and sent over and
    over it is paused as wrong ones are. The address is asked about before any name is
    counted, so that an address which has used up its tries cannot crowd other counts out by inventing names. Coming in
    as a guest is counted for the address and its /64 too: each one costs a session to keep (guest_in)."""

    form_class = LoginForm
    FROM_ONE_ADDRESS = 5            # times the tries allowed for one login: what one address may get wrong, all names together (its /64: WIDER times that)
    GUESTS = 10                     # times the same: how many guests one address may bring in within the pause
    SETUPS = 25                     # times the same: how many accounts may be on their way to being set up from one address (setup_counts)
    ACROSS = 2                      # times the same: what one login name may get wrong from every address together, in browsers it has not used
    ACROSS_PAUSES = 6               # those are counted for this many pauses (an hour, as a copy starts)
    KNOWN_DAYS = 180                # a browser that logged in is known for this long, from its last login

    @staticmethod
    def _name(request):
        # The name as the login form itself will read it: "ｖiewer" in full-width letters is "viewer".
        return unicodedata.normalize('NFKC', request.POST.get('username', '').strip()).casefold()[:150]

    def _known(self, request, name):
        """The mark of this browser as one the login name has logged in with, if it has one and it is good: '' if not.
        It is good for the password it got in with: once that is changed (a password someone else had), it is not."""
        try:
            said = signing.loads(request.COOKIES.get(known_as(name), ''), salt=KNOWN, max_age=self.KNOWN_DAYS * 86400)
        except signing.BadSignature:
            return ''
        if not (isinstance(said, dict) and said.get('name') == name and isinstance(said.get('login'), int) and isinstance(said.get('with'), str)):
            return ''
        login = get_user_model().objects.filter(pk=said['login']).first()           # (and still called so: a name given since to another login is not its)
        return str(said.get('mark', '')) if login and typed_as(login) == name and constant_time_compare(said['with'], login.get_session_auth_hash()) else ''

    def get_context_data(self, **kwargs):
        # (A new copy has no admin yet, and nobody can log in: the page says how it is set up. While the people in
        # People may log in with their email addresses, the page asks for one, and says whether an admin approves a new account.)
        from .logins import approval, on
        return {**super().get_context_data(**kwargs), 'guest_on': access.guest_button() is not None, 'no_admin': needs_setup(), 'email_on': on(),
                'approval': on() and approval(), 'waits': getattr(self.request, 'waits', False)}          # (waits: the right password, of an account that waits for approval: LoginForm)

    def refuse(self, request, why):
        """The page again, saying why, with nothing looked at of what was typed."""
        form = self.form_class(request)
        form.cleaned_data = {}
        form._errors = ErrorDict()
        form.add_error(None, why)
        return self.form_invalid(form)

    def too_many(self, request, minutes, elsewhere=False):
        wait = f'{minutes} minute{"" if minutes == 1 else "s"}'
        return self.refuse(request, f'Too many failed attempts for this username. Wait {wait}, or log in from a browser you have logged in with before.' if elsewhere
                           else f'Too many failed attempts. Wait {wait} and try again.')

    def post(self, request, *args, **kwargs):
        limits = hosting.load()
        tries, minutes = limits['throttle_tries'], limits['throttle_minutes']
        pause, digest = minutes * 60, lambda text: hashlib.sha256(text.encode()).hexdigest()
        if 'guest' in request.POST:             # the "Continue as guest" button, whatever the boxes hold (a browser fills them in by itself)
            guest = access.guest_button()
            if guest is None:                   # (turned off since the page was opened)
                return self.refuse(request, 'Guest access is off. Log in with an account.')
            if not access.is_guest(request.user) and not guest_in(request, guest):       # (a guest who is already in keeps the session they have)
                return self.too_many(request, minutes)
            return HttpResponseRedirect(self.get_success_url())
        name = self._name(request)
        mark = self._known(request, name)
        if mark:                                  # a browser it has logged in with: counted by itself, as an address is
            own, shared = 'known-tries:' + mark, []
            if tried(own, pause) > tries:
                return self.too_many(request, minutes)
        else:
            keys, within = tried_from(request, 'tries', tries * self.FROM_ONE_ADDRESS, pause)
            own, shared = 'login-tries:' + digest(f'{_where(request)[0]}:{name}'), [(by_address, key, pause) for key in keys]
            if not within or tried(own, pause) > tries:
                return self.too_many(request, minutes)           # the password is not even looked at
            this_name, longer = 'name-tries:' + digest(name), pause * self.ACROSS_PAUSES
            shared.append((cache, this_name, longer))
            count = tried(this_name, longer)
            if count > tries * self.ACROSS:
                if count == tries * self.ACROSS + 1:          # (said once; and the name only if it is a login's: see _login_failed)
                    named = get_user_model().objects.filter(username__iexact=name).first()
                    said = ('Paused logins %s in new browsers: %s failed attempts from more than one address',
                            f'as "{named.username}"' if named else 'for an unknown username', count - 1)
                    if named:                                   # (a login's, always: which login is guessed at)
                        logins.warning(*said)
                    else:
                        by_anyone('paused username', logins.warning, *said)
                return self.too_many(request, minutes * self.ACROSS_PAUSES, elsewhere=True)
        response = super().post(request, *args, **kwargs)
        waits = getattr(request, 'waits', False)            # (the right password of a login that waits for approval: logins.Backend)
        if response.status_code == 200 and not waits:      # the form came back: wrong name or password. The pause runs from now.
            cache.touch(own, pause)
            for kept, key, seconds in shared:
                kept.touch(key, seconds)
        elif waits:                               # its own password proves its claimant: counted for that login alone, which, sent
            cache.touch(own, pause)               # over and over, is paused as wrong ones are; given back for the address (and the name
            for kept, key, _ in shared:           # elsewhere), so that a staff behind one router, each looking whether theirs is
                give_back(key, kept)              # approved yet, uses up none of that address's tries
        else:                                     # in: this login starts from nothing again, and the try was no wrong one
            cache.delete(own)
            for kept, key, _ in shared:
                give_back(key, kept)
            # (What the name got wrong from elsewhere stands: someone guessing at it goes on being counted, whoever gets in.)
            mark_known(response, request, request.user, mark)
        return response


def has_admin():
    return get_user_model().objects.filter(is_staff=True, is_active=True).exists()


def needs_setup():
    """True while nobody can log in, for want of an admin account. There is then a setup link, and if there was
    none (the server made one as it started, for a new copy; this is a copy that lost its admins while running: a
    backup from before it was set up, put back) one is made now and the log says what it is."""
    if has_admin():
        return False
    if not hosting.awaiting_setup():
        # (On this machine, at the port it runs on, as cli.first_run says it: not the address a request came by,
        # which whoever sent it chose.)
        setup_log.info('Nobody can log in: there is no admin account. To make one, open this link in a browser: %s',
                       f'http{"s" if hosting.HTTPS else ""}://localhost:{hosting.RUNNING["port"]}/welcome/{hosting.begin_setup()}/')
    return True


def new_username(name, renaming=None):
    """Refuse (ValidationError) a name that a new account cannot have: one that is not a username, is too long,
    is taken already (however it is capitalized), or is the one kept for guest access. renaming: the account that
    is to have it in place of its own (its own name, capitalized otherwise, is not taken by anyone else)."""
    User = get_user_model()
    User.username_validator(name)
    if len(name) > 150:
        raise ValidationError('Usernames can be up to 150 characters.')
    others = User.objects.exclude(pk=renaming.pk) if renaming else User.objects
    if name.lower() == access.GUEST or others.filter(username__iexact=name).exists():
        raise ValidationError(f'The username "{name}" is already taken ("guest" is reserved for guest access).')


def link_good(word):
    """Whether a setup link's word is this copy's (compared in constant time), while nobody can log in for want of an
    admin: what opens the setup page, for its form and its restore alike, and what lets a backup be sent to it at all
    (Limits.restoring)."""
    waiting = hosting.awaiting_setup()
    return bool(waiting) and secrets.compare_digest(word.encode(), waiting.encode()) and not has_admin()


NO_LONGER = 'This setup link is no longer valid. Reload the page.'          # (to a page left open, as its script asks)
JUST_MADE = 'The admin account has just been created. Log in with it.'
JUST_RESTORED = 'A backup has just been restored here. Log in with an account from it.'
# What finished a copy's setup (JUST_MADE, JUST_RESTORED), by its link's word: what whoever was a moment behind, with
# the link while it was still good, is told (welcome, restored_here).
SETUP_DONE = {}


def welcome(request, word):
    """A new copy's setup link: the page where its first admin account is made, or a backup restored in its place (an
    installation moved here from another server: restored_here). The link ends in a word that only this copy's own
    files hold (hosting.begin_setup), so whoever opens it has the server, not merely a way to reach it. It works until
    there is an admin, made here or with the command, or restored with a backup: then it leads nowhere."""
    from .pages import asked_by_script
    if not link_good(word):
        if request.method == 'POST' and asked_by_script(request):          # (the restore's script, on a page left open)
            return JsonResponse({'ok': False, 'message': NO_LONGER}, status=404)
        return render(request, 'registration/welcome.html', {'spent': True, 'set_up': has_admin()}, status=404)
    if request.method == 'POST' and request.POST.get('step') == 'restore':
        return restored_here(request, word)
    from . import backups
    User = get_user_model()
    name, error = User.normalize_username(request.POST.get('username', 'admin').strip()), ''
    if request.method == 'POST':
        try:
            new_username(name)
            if request.POST.get('password1', '') != request.POST.get('password2', ''):
                raise ValidationError('The passwords did not match.')
            user = User(username=name, is_staff=True, is_superuser=True)
            validate_password(request.POST.get('password1', ''), user)
            with backups.alone(), transaction.atomic():          # (not while a backup is being restored here: see restored_here)
                if has_admin():
                    raise ValidationError(SETUP_DONE.get(word, JUST_MADE))
                user.set_password(request.POST['password1'])
                user.save()
                SETUP_DONE[word] = JUST_MADE
        except ValidationError as e:
            error = ' '.join(e.messages)
        else:
            hosting.end_setup()
            log.info('The first admin account, "%s", was created with the setup link, from %s', name, address(request))
            login(request, user, backend='inventory.logins.Backend')
            return HttpResponseRedirect('/')
    return render(request, 'registration/welcome.html', welcoming(username=name, error=error))


def welcoming(**shown):
    """What the setup page shows besides what it is given: how large a backup it takes (backups.MOST_SENT)."""
    from . import backups
    return {'username': 'admin', 'most': backups.MOST_SENT, 'most_said': backups.MOST_SAID, 'too_large': backups.TOO_LARGE, **shown}


def restored_here(request, word):
    """The setup page's other way: a backup restored in place of making the first admin, an installation moved here
    from another server. It is taken in as Settings → Backups' Upload takes one, and restored at once (backups.restore_sent):
    the same checks, the data here backed up first, never its server settings, up to the same size. Its accounts are
    then this copy's: once one of them is an admin the link is spent, and whoever sent it is sent to log in with one; a
    backup with no admin leaves the page as it was, and says so. One at a time with making the admin here (backups.alone):
    neither goes ahead once the other has. Answered as the page's script asks (JSON: where to go next, or why not), or as
    a form is. (Who may send so much at all, before any of it is read: Limits.restoring.)"""
    from . import backups
    from .pages import asked_by_script
    try:
        with backups.alone():
            if has_admin():
                raise ValueError(SETUP_DONE.get(word, JUST_MADE))
            _, said, _ = backups.restore_sent(request.FILES.get('backup'))
            if has_admin():
                SETUP_DONE[word] = JUST_RESTORED
    except ValueError as e:
        if asked_by_script(request):
            return JsonResponse({'ok': False, 'message': str(e)})
        return render(request, 'registration/welcome.html', welcoming(restore_error=str(e)))
    admins = has_admin()
    if admins:
        hosting.end_setup()
    log.info('A backup was restored with the setup link, from %s%s', address(request), '' if admins else '. It has no admin account, so the link still works')
    messages.success(request, ' '.join(filter(None, ['Restored from the uploaded file.', said,
                                                     'Log in with an account from the backup.' if admins else 'The backup has no admin account: create one here.'])))
    go = reverse('login') if admins else request.path
    return JsonResponse({'ok': True, 'go': go}) if asked_by_script(request) else HttpResponseRedirect(go)


PASSWORD_CHANGED = 'password-changed'       # what a session holds from its password being changed until the page has said so


@login_required
def choose_password(request):
    """Changing one's own password, from the account menu, with the one in use typed to show it is them. Every other
    session of the login ends; this one goes on, and the page says both, once, with the way back to where the login
    starts. The guest has none to change."""
    user = request.user
    if access.is_guest(user):
        return HttpResponseRedirect('/')
    if request.method == 'GET' and request.session.pop(PASSWORD_CHANGED, False):
        return render(request, 'registration/password.html', {'changed': True, 'home': access.home(user)})
    error = ''
    if request.method == 'POST':
        try:
            confirm_it_is_you(request, 'Enter your current password.', 'Your password was not changed.')
            first, second = request.POST.get('password1', ''), request.POST.get('password2', '')
            if first != second:
                raise ValidationError('The passwords did not match.')
            validate_password(first, user)
            if user.check_password(first):
                raise ValidationError('Choose a password other than the one you have now.')
            user.set_password(first)
            user.save(update_fields=['password'])
        except ValidationError as e:
            error = ' '.join(e.messages)
        else:
            still_in(request, user)
            logins.info('%s chose a new password, from %s', user.username, address(request))
            request.session[PASSWORD_CHANGED] = True
            return HttpResponseRedirect(reverse('password'))
    return render(request, 'registration/password.html', {'error': error})


SETTING_UP = 'setting-up'           # what a session of Set up your account holds once an address was taken: whose login, the address, and its password's mark then
SET_UP_WAITS = 'set-up-waits'       # and once it was set up to wait for approval, the address to log in with once approved, until the page has said it


SETUPS_BUSY = 'Too many accounts are being set up from your network right now. Try again in a moment.'
PHOTOS_BUSY = 'Too many photos are being sent from your network right now. Go back and try again in a moment.'


def setup_counts(request, found=False):
    """What Set up your account's tries are counted under, for where they come from (from_where): [(key, the most it
    may have)]. An address that is nobody's to set up is counted as a wrong login is, with what one address may get
    wrong (Login.FROM_ONE_ADDRESS): the page says whether an address is in People. One it takes (found), and that
    account's second step, are counted apart, with room for a whole staff behind one router setting up their accounts
    at once (Login.SETUPS: two hundred, as a copy starts), and given back as each is set up."""
    kind, most = ('setup-found', Login.SETUPS) if found else ('setup', Login.FROM_ONE_ADDRESS)
    return [(f'{kind}{"" if times == 1 else "-wide"}:{where}', hosting.load()['throttle_tries'] * most * times) for where, times in from_where(request)]


def setup_tried(request, found=False, more=0):
    """Count a try at Set up your account (setup_counts), as it comes: whether each count is within what it may have
    (and more). Once one is not, the rest are not counted, nor is one used up counted on: what is given back brings
    it within again."""
    seconds = hosting.load()['throttle_minutes'] * 60
    return all(by_address.get(key, 0) < most + more and tried(key, seconds, by_address) <= most + more for key, most in setup_counts(request, found))


def setup_room(request):
    """Whether one more address taken at Set up your account could be counted for where it comes from (setup_counts):
    asked before anything typed is looked at, and counting nothing."""
    return all(by_address.get(key, 0) < most for key, most in setup_counts(request, True))


def give_back(key, kept=by_address):
    """One try given back, never below none (a try counted in a window since let go of is not there)."""
    if kept.get(key, 0) > 0:
        try:
            kept.decr(key)
        except ValueError:
            pass


def held_login(request):
    """The email login this session of Set up your account is setting up (its address was taken): still the login of
    that address and of that person, still one that may be set up (logins.claimable), with the same mark of no
    password it had then. None if not (renamed, given to another, set up, reset), and the session forgets it."""
    from . import logins as emails
    held = request.session.get(SETTING_UP)
    account = Account.objects.select_related('user', 'person').filter(user_id=held.get('login'), person__isnull=False).first() if isinstance(held, dict) else None
    if (account is None or account.person_id != held.get('person') or account.user.username != held.get('address')
            or not constant_time_compare(account.user.password, str(held.get('with', ''))) or emails.claimable(account.user.username)[0] is None):
        request.session.pop(SETTING_UP, None)
        return None
    return account


def setup_page(request, shown):
    """Set up your account's page, as it is answered: kept by no browser and nothing between (no-store). It says
    whose address was typed, and what else was typed with it, in a browser that may be a shared one."""
    response = render(request, 'registration/setup.html', shown)
    response['Cache-Control'] = 'no-store'
    return response


def setup_account(request):
    """Set up your account, from the login page while email logins are on: someone an admin entered in People sets up
    their own login, by their address, while it has no password (logins.claimable). One page, two steps: their
    address; then the password they choose and, if they like, their name, phone number, photo or address as People
    should have it. Nothing People has for them is shown before they have a password (nothing proves that whoever
    typed an address is its person): the boxes start empty, and one left empty keeps what People has. They are then
    logged in; or, while new accounts wait for approval, told that theirs waits and which address to log in with once
    it is approved, and not logged in (logins.hold). Every try is counted for the address it comes from, as wrong
    logins are: the first step says whether an address is in People, and each address it takes is a line of the log."""
    from . import logins as emails
    if request.user.is_authenticated and not access.is_guest(request.user):
        return HttpResponseRedirect('/')
    if not emails.on():
        return HttpResponseRedirect(reverse('login'))
    if 'again' in request.GET:
        request.session.pop(SETTING_UP, None)
        request.session.pop(SET_UP_WAITS, None)
        return HttpResponseRedirect(reverse('setup_account'))
    if request.method == 'GET' and SET_UP_WAITS in request.session:          # (said once: a browser others use does not go on saying whose it was)
        return setup_page(request, {'waits': request.session.pop(SET_UP_WAITS)})
    limits = hosting.load()
    error, typed, account, read = '', '', held_login(request), False
    if request.method == 'POST':
        # Every try is counted for the address it comes from, as it comes (a photo's as it arrives, and one over its
        # tries sends none: Limits.setting_up). The first step says whether an address is in People, so it is counted
        # as a wrong login is, and once an address has used those up, nothing it types is looked at until the pause is
        # over. An address taken is no wrong one: it, and its second step, are counted apart and more generously, and an
        # account set up gives back both of its steps, so that many coming from one address (a staff meeting behind
        # one router) all get in. Past that, it is busy for a moment, not paused: it says so.
        counts, minutes = setup_counts(request, True), limits['throttle_minutes']
        counted = getattr(request, 'setup_counted', False)          # (a photo's was counted as it came: Limits.setting_up)
        too_many = f'Too many attempts. Wait {minutes} minute{"" if minutes == 1 else "s"} and try again.'
        if request.POST.get('step') == 'email':
            typed = request.POST.get('email', '')[:254]
            if not setup_room(request):         # (as many on their way as may be: busy, whatever was typed, which is not looked
                found, error = None, SETUPS_BUSY            # up, nor counted: the answer tells no address taken from one nobody's)
            else:
                found, error = (None, too_many) if not setup_tried(request) else emails.claimable(typed)
            if found:
                for key, _ in setup_counts(request):
                    give_back(key)
                if not setup_tried(request, True):
                    found, error = None, SETUPS_BUSY
            if found:
                request.session[SETTING_UP] = {'login': found.user_id, 'person': found.person_id, 'address': found.user.username, 'with': found.user.password,
                                             'from': [key for key, _ in counts]}
                # (Whose account someone began to set up, and from where: said as it happens, whether or not it is finished.)
                by_anyone('account setup', logins.info, 'Account setup started for %s, from %s', found.user.username, address(request))
                return HttpResponseRedirect(reverse('setup_account'))
        elif account is not None:
            if not (counted or setup_tried(request, True, 1)):          # (one more than an address step: the account its last one found can still be set up)
                error = SETUPS_BUSY
            else:
                read = True
                try:
                    user = set_up(request, account)
                except ValidationError as e:
                    error = ' '.join(e.messages)
                else:
                    first = request.session.pop(SETTING_UP, {}).get('from') or []
                    for key in [*(key for key, _ in counts), *first]:       # (both of its steps given back: this one, and the
                        give_back(key)                                       # one that found the account, wherever it came from)
                    if account.waiting is not None:             # (set up to wait: nobody is let in by it until an admin approves it)
                        logins.info('%s set up their account, from %s, waiting for approval', user.username, address(request))
                        request.session[SET_UP_WAITS] = account.held.get('email') or user.username
                        return HttpResponseRedirect(reverse('setup_account'))
                    login(request, user, backend='inventory.logins.Backend')
                    logins.info('%s set up their account, from %s', user.username, address(request))
                    found = access.home(user)
                    response = HttpResponseRedirect(found['url'] if found else '/')
                    mark_known(response, request, user)
                    return response
        else:
            setup_tried(request)
            error = 'That took too long, or the account was set up meanwhile. Enter your email again.'
    if account is None:
        return setup_page(request, {'error': error, 'typed': typed})
    # (The second step: the address they typed, and what they typed into its boxes if it was refused. Nothing of what
    # People has for them: not their name, their phone number, their photo, nor whether they have one.)
    sent = request.POST if read else {}
    return setup_page(request, {
        'error': error, 'address': account.user.username, 'first': sent.get('first', ''), 'last': sent.get('last', ''), 'phone': sent.get('phone', ''),
        'email': sent.get('email', account.user.username), 'approval': emails.approval()})


def set_up(request, account):
    """Set up your account's second step, all or nothing: what they entered of their name, phone number and photo (a
    box left empty keeps what People has: none of it was shown to them), their address (how they log in:
    logins.own_address), and the password they chose. Their login, now set up. While new accounts wait for approval,
    what they changed is held with their login instead, out of People, and it waits for an admin (logins.hold):
    account.waiting then says since when."""
    from . import logins as emails, pictures
    from .pages import discard, text
    person, user = account.person, account.user
    for box, field in (('first', 'first_name'), ('last', 'last_name'), ('phone', 'phone')):
        if text(request, box):
            setattr(person, field, text(request, box))
    first, second = request.POST.get('password1', ''), request.POST.get('password2', '')
    if first != second:
        raise ValidationError('The passwords did not match.')
    validate_password(first, user)
    # (Checked and saved as one: the database lets one save in at a time, so an address two people take at once is
    # one person's. A photo replaced goes once this is saved, and stays if it is not: pages.discard; one written for
    # a save that does not go through goes with it: pictures.only_if_saved.)
    with pictures.only_if_saved(), transaction.atomic():
        if get_user_model().objects.filter(pk=user.pk).values_list('password', flat=True).first() != user.password:
            raise ValidationError('This account was set up a moment ago. Log in with it, or ask your IT staff to reset its password.')
        theirs = emails.own_address(person, request.POST.get('email'))
        if emails.approval():
            emails.hold(account, person, theirs, request.FILES.get('photo'), address(request))
        else:
            emails.keep_address(person, theirs)
            if request.FILES.get('photo'):
                discard(person.photo)
                person.photo = request.FILES['photo']
            person.full_clean()
            person.save()
        user.set_password(first)
        user.save(update_fields=['password'])
    user.refresh_from_db()              # (renamed as it was saved, if its address was changed: logins.sync)
    return user


class PasswordNeeded(ValidationError):
    """The admin's own password is wanted for what is being saved, and was not given, or not rightly: the page asks
    for it, in its dialog, and sends the save again with it (pages.save_from answers so; ui.js asks)."""


def confirm_it_is_you(request, asking='Enter your password to continue.', nothing_done='Nothing was changed.'):
    """Some things take the password of the admin doing them, given there and then: changing who can log in and what
    they may do, and anything to do with a backup (taking one away, bringing one in, putting one back), since a
    backup holds the accounts and a restored one brings its own. Accounts are the way in: whoever finds a browser
    an admin left logged in must not be able to make themselves a login by either road. PasswordNeeded if it is
    missing or wrong (the page asks for it as it saves); ValidationError while wrong tries are paused, as wrong
    logins are, which counts them."""
    limits = hosting.load()
    tries, pause, key = limits['throttle_tries'], limits['throttle_minutes'] * 60, f'confirm-tries:{request.user.pk}'
    typed = next((typed for typed in request.POST.getlist('confirm-password') if typed), '')
    if not typed:
        raise PasswordNeeded(asking)
    if tried(key, pause) > tries:
        raise ValidationError(f'Too many failed attempts. Wait {limits["throttle_minutes"]} minute{"" if limits["throttle_minutes"] == 1 else "s"} and try again.')
    if not request.user.check_password(typed):
        cache.touch(key, pause)
        logins.warning('Wrong password from %s when confirming a change, from %s', request.user.username, address(request))
        raise PasswordNeeded(f'Incorrect password. {nothing_done} Try again.')
    cache.delete(key)


def refused(request, reason=''):
    """In place of Django's own page when something sent in fails the check that it came from one of this site's
    pages. Behind an https proxy that leaves out what it must pass on, every form fails this way: the page says so."""
    said = 'This page has expired. Reload it and try again.'
    if request.path.startswith('/api/'):
        return JsonResponse({'error': said}, status=403)
    if request.headers.get('X-Requested-With') == 'fetch':
        return JsonResponse({'ok': False, 'message': said}, status=403)
    origin, here = request.headers.get('Origin', ''), f'{request.scheme}://{request.get_host()}'
    return render(request, 'inventory/refused.html', {
        'origin': origin, 'here': here, 'through_proxy': origin.startswith('https://') and origin != here}, status=403)


def robots(request):
    """What a search engine's crawler asks first: nothing here is to be crawled. (Every answer says so as well, in its
    headers: a file's link pasted somewhere public is not a page to index.)"""
    return HttpResponse('User-agent: *\nDisallow: /\n', content_type='text/plain')


@require_http_methods(['GET', 'HEAD'])
def brand(request, name):
    """The logo, for the bar at the top, the login page and the browser's tab: the picture this copy was given on
    Settings → Appearance, or the mark that comes with the program in this copy's colors. It is the one picture
    shown before anyone has logged in, so it has an address of its own, and nothing else is served from it. It is
    only asked for (GET, HEAD): anything else is answered 405, as for every picture (media)."""
    from . import appearance
    logo = appearance.logo_file()
    if logo and name == logo.name:
        response = HttpResponse(logo.read_bytes(), content_type='image/png')
    elif re.fullmatch(r'mark-[0-9a-f]{10}\.svg', name):
        response = HttpResponse(appearance.mark(), content_type='image/svg+xml')
    else:
        raise Http404
    if request.path == appearance.logo_address():           # (an address from before a change is answered, but not for keeping)
        response['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


@require_http_methods(['GET', 'HEAD'])         # (a picture is only asked for: anything else, from anyone, is answered 405)
@login_required
def media(request, path):
    # The address is tidied first, so that "//people/x" or "models/../people/x" is judged as what it really is.
    path = posixpath.normpath(path).lstrip('/')
    cut = path.startswith(f'{pictures.TRIMMED}/')           # (a model's picture as it is shown: a copy, cut to the product)
    name = path.replace(pictures.TRIMMED, 'models', 1) if cut else path
    if path.startswith('..') or not access.may_be_sent(request.user, name):
        raise Http404
    copy = pictures.trimmed(name) if cut else None
    response = serve(request, copy.name, document_root=copy.parent) if copy else serve(request, name, document_root=settings.MEDIA_ROOT)
    # A browser keeps a picture and does not ask again: no picture ever changes under its address (a new or
    # replaced one gets an address of its own: models.KeptIn), so a page of them is not a request for each. (One that
    # could not be cut this time is sent whole, and asked for again.)
    response['Cache-Control'] = 'private, no-cache' if cut and not copy else 'private, max-age=31536000, immutable'
    return response
