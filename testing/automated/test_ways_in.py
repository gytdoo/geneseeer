"""Ways in: the setup link, who is believed about addresses and names, cookies, what the Server page asks the
password for, and who may install an update and what is believed of one."""
import io
import logging
import re
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.http.request import validate_host
from django.test import Client, SimpleTestCase, override_settings

from config import cli, hosting, signing, web

from .base import Base, cookie
from .test_public_links import LinksBase
from .test_update import UpdateBase

# ---------- the setup link ----------

class SetupLinkTests(Base):
    def setUp(self):
        super().setUp()
        get_user_model().objects.filter(is_staff=True).update(is_staff=False)       # a copy that has lost its admins (a restored backup)

    def test_the_logged_setup_link_is_this_machines_whoever_asks_first(self):
        # Nobody can log in and no link is waiting: the first visitor to the login page has one made, and the link
        # written to the log (and the terminal) is built from that visitor's Host header.
        with override_settings(ALLOWED_HOSTS=hosting.AllowedHosts()), self.assertLogs(hosting.SETUP_LOG, 'INFO') as logged:
            self.assertEqual(self.client.get('/accounts/login/', HTTP_HOST='localhost:31337').status_code, 200)
        line = ' '.join(logged.output)
        self.assertIn(f'/welcome/{hosting.awaiting_setup()}/', line)
        self.assertNotIn('localhost:31337', line, 'the secret link points at a port the visitor chose: ' + line)

    def test_the_setup_word_is_long_random_private_and_opens_only_with_itself_and_only_once(self):
        word = hosting.begin_setup()
        self.assertRegex(word, r'^[A-Za-z0-9_-]{32}$')                                  # secrets.token_urlsafe(24): 192 bits
        self.assertEqual(hosting.setup_file().stat().st_mode & 0o777, 0o600)
        self.assertEqual(hosting.begin_setup(), word)                                   # the same until used
        wrong = ('a' if word[0] != 'a' else 'b') + word[1:]
        self.assertEqual(self.client.get(f'/welcome/{wrong}/').status_code, 404)
        self.assertEqual(self.client.get(f'/welcome/{word}/').status_code, 200)
        get_user_model().objects.filter(username='it').update(is_staff=True)
        self.assertEqual(self.client.get(f'/welcome/{word}/').status_code, 404)        # an admin exists: it leads nowhere

    def test_the_link_is_kept_out_of_a_service_journal(self):
        record = logging.LogRecord(hosting.SETUP_LOG, logging.INFO, __file__, 1, 'open this link: %s', ('http://localhost:8000/welcome/SECRETWORD/',), None)
        self.assertNotIn('SECRETWORD', cli.Console(io.StringIO()).format(record))       # (not a terminal: only where the link is)

    def test_no_line_of_djangos_says_the_links_word_either(self):
        # A form sent to the link's page without its token or its cookie (a browser that blocks cookies) is a line of
        # Django's own, "Forbidden (CSRF cookie not set.): /welcome/WORD/", which would put the word, still good, in the
        # journal. Such a line is written with the word cut out; the server's own says it as ever.
        from django.test import Client
        from inventory import security
        hosting.begin_setup()
        word = hosting.awaiting_setup()
        with self.assertLogs('django.security.csrf', 'WARNING') as logged:
            self.assertEqual(Client(enforce_csrf_checks=True).post(f'/welcome/{word}/', {'username': 'first'}).status_code, 403)
        refused = logged.records[0]
        self.assertIn(word, refused.getMessage())                                       # (as Django says it)
        self.assertTrue(security.no_setup_word(refused))
        self.assertEqual(refused.getMessage(), 'Forbidden (CSRF cookie not set.): /welcome/…/')
        error = logging.LogRecord('django.request', logging.ERROR, __file__, 1, 'Internal Server Error: %s', (f'/welcome/{word}/',), None)
        security.no_setup_word(error)
        self.assertEqual(error.getMessage(), 'Internal Server Error: /welcome/…/')
        own = logging.LogRecord(hosting.SETUP_LOG, logging.INFO, __file__, 1, 'open this link: %s', (f'http://localhost:8000/welcome/{word}/',), None)
        security.no_setup_word(own)
        self.assertIn(word, own.getMessage())                                           # (the server's own line: the log in the data folder has the link)

    def test_the_server_cuts_the_word_out_before_a_line_is_written_anywhere(self):
        import inspect
        attached = inspect.getsource(cli.serve)
        self.assertIn('handler.addFilter(security.no_setup_word)', attached)
        self.assertLess(attached.index('handler.addFilter(security.no_setup_word)'), attached.index('handler.addFilter(sparing)'))


# ---------- the proxy in front, and the names the server answers to ----------

class ProxyTests(SimpleTestCase):
    def seen(self, proxy, remote, **headers):
        """What the app is handed for a request from `remote`, the proxy being `proxy`."""
        got = {}

        def app(environ, start_response):
            got.update(environ)
            return []
        web.ProxyInFront(app, proxy)({'REMOTE_ADDR': remote, 'wsgi.url_scheme': 'http', 'HTTP_HOST': 'maps.example.org', **headers}, None)
        return got

    def test_only_the_proxy_is_believed_about_address_and_scheme_and_only_its_own_last_word(self):
        told = {'HTTP_X_FORWARDED_FOR': '198.51.100.7', 'HTTP_X_FORWARDED_PROTO': 'https', 'HTTP_X_FORWARDED_HOST': 'localhost',
                'HTTP_FORWARDED': 'for=198.51.100.7;proto=https', 'HTTP_X_REAL_IP': '198.51.100.7'}
        stranger = self.seen('127.0.0.1', '10.0.0.9', **told)
        self.assertEqual((stranger['REMOTE_ADDR'], stranger['wsgi.url_scheme'], stranger['HTTP_HOST']), ('10.0.0.9', 'http', 'maps.example.org'))
        self.assertEqual([key for key in stranger if key in web.SAID_BY_A_PROXY], [])
        proxied = self.seen('127.0.0.1', '127.0.0.1', HTTP_X_FORWARDED_FOR='1.2.3.4, 198.51.100.7', HTTP_X_FORWARDED_PROTO='http, https')
        self.assertEqual((proxied['REMOTE_ADDR'], proxied['wsgi.url_scheme']), ('198.51.100.7', 'https'))
        self.assertEqual(self.seen('10.20.0.5', '127.0.0.1', **told)['REMOTE_ADDR'], '127.0.0.1')     # a proxy elsewhere: this machine is no longer believed
        self.assertEqual(self.seen('127.0.0.1', '127.0.0.1', HTTP_X_FORWARDED_FOR='not-an-address')['REMOTE_ADDR'], '127.0.0.1')

    def test_the_name_asked_for_is_the_host_the_proxy_passes_on_never_x_forwarded_host(self):
        # (nginx passes a visitor's own X-Forwarded-Host on untouched: taken, it let them choose which of the server's
        # names it was asked for. The Host the proxy passes on is the browser's, port and all: proxy_set_header Host $http_host.)
        proxied = self.seen('127.0.0.1', '127.0.0.1', HTTP_HOST='maps.example.org:8443', HTTP_X_FORWARDED_HOST='localhost',
                            HTTP_X_FORWARDED_FOR='198.51.100.7', HTTP_X_FORWARDED_PROTO='https')
        self.assertEqual((proxied['HTTP_HOST'], proxied['REMOTE_ADDR'], proxied['wsgi.url_scheme']), ('maps.example.org:8443', '198.51.100.7', 'https'))
        self.assertNotIn('HTTP_X_FORWARDED_HOST', proxied)

    def test_a_header_spelled_with_underscores_never_reaches_the_app(self):
        read = web.NoUnderscores()(io.BytesIO(b'X_Forwarded_For: 198.51.100.7\r\nX-Forwarded_Proto: https\r\nHost: maps.example.org\r\n\r\n'))
        self.assertEqual(set(read), {b'Host'})


class HostTests(Base):
    def test_the_server_answers_only_to_its_own_names_and_the_saved_extra_ones(self):
        allowed = hosting.AllowedHosts()
        self.assertTrue(validate_host('localhost', allowed))
        for name in ('evil.example', 'localhost.evil.example', '127.0.0.1.nip.io', ''):
            self.assertFalse(validate_host(name, allowed), name)
        hosting.save({'hosts': 'maps.example.org'})
        self.assertTrue(validate_host('maps.example.org', allowed))
        self.assertFalse(validate_host('x.maps.example.org', allowed))
        with override_settings(ALLOWED_HOSTS=hosting.AllowedHosts()), self.assertLogs('django.security', 'ERROR'):
            self.assertEqual(self.client.get('/accounts/login/', HTTP_HOST='rebound.evil.example').status_code, 400)     # (DNS rebinding)


class CookieTests(Base):
    def test_cookies_over_https_are_secure_httponly_and_lax_and_hsts_waits_for_its_setting(self):
        answer = self.client.post('/accounts/login/', {'username': 'it', 'password': 'x'}, secure=True)
        session = answer.cookies[cookie('sessionid')]
        self.assertEqual((bool(session['secure']), bool(session['httponly']), session['samesite'], session['max-age']), (True, True, 'Lax', 14 * 86400))
        self.assertNotIn('Strict-Transport-Security', answer)
        token = self.client.get('/accounts/login/', secure=True).cookies.get(cookie('csrftoken'))
        self.assertTrue(token is None or (bool(token['secure']), token['samesite']) == (True, 'Lax'), token)
        hosting.save({'hsts': True})
        self.assertIn('max-age=31536000', self.client.get('/accounts/login/', secure=True).get('Strict-Transport-Security', ''))
        self.assertNotIn('Strict-Transport-Security', self.client.get('/accounts/login/'))       # never over plain http
        self.client.logout()
        self.assertFalse(self.client.post('/accounts/login/', {'username': 'it', 'password': 'x'}).cookies[cookie('sessionid')]['secure'])


class OwnCookiesTests(SimpleTestCase):
    """Two copies on one machine share a browser's cookies (they are kept by the server's name or address, not its
    port): each copy names every one of its own for itself, from its installation's identifier, and keeps the names."""

    def test_two_copies_name_their_cookies_apart_and_each_keeps_its_names(self):
        import json
        import os
        import subprocess
        import sys
        ask = ('import django, json; django.setup(); from django.conf import settings; from inventory import access, security;'
               ' print(json.dumps([settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME, security.Messages.Cookie.cookie_name, access.cookie_name("editing")]))')

        def named(folder):
            ran = subprocess.run([sys.executable, '-c', ask], capture_output=True, text=True, timeout=120, cwd=Path(__file__).resolve().parents[2],
                                 env={**os.environ, 'GENESEEER_DATA': folder, 'DJANGO_SETTINGS_MODULE': 'config.settings'})
            self.assertEqual(ran.returncode, 0, ran.stderr[-2000:])
            return json.loads(ran.stdout.splitlines()[-1])
        one, other = (tempfile.TemporaryDirectory() for _ in range(2))
        self.addCleanup(one.cleanup)
        self.addCleanup(other.cleanup)
        first, second = named(one.name), named(other.name)
        prefix = lambda folder: hosting.cookie_prefix((Path(folder) / 'installation').read_text().strip())
        self.assertEqual(first, [prefix(one.name) + n for n in ('sessionid', 'csrftoken', 'messages', 'editing')])
        self.assertEqual(second, [prefix(other.name) + n for n in ('sessionid', 'csrftoken', 'messages', 'editing')])
        self.assertFalse(set(first) & set(second))
        self.assertEqual(named(one.name), first)                # (started again: the same names, so nobody is logged out by a restart)

    def test_a_prefix_is_a_cookie_names_own_and_another_for_every_copy(self):
        made = {hosting.cookie_prefix(f'{n:016x}') for n in range(2000)}
        self.assertEqual(len(made), 2000)
        self.assertEqual({bool(re.fullmatch(r'g[0-9a-f]{8}-', p)) for p in made}, {True})
        self.assertEqual(hosting.cookie_prefix('0123456789abcdef'), hosting.cookie_prefix('0123456789abcdef'))

    def test_the_scripts_name_no_cookie_of_their_own(self):
        """A script reads and keeps this copy's cookies only through ui.js's cookie and setCookie, which name them as the
        page says (data-cookies): nothing else touches document.cookie, and no script writes a cookie's name out."""
        scripts = [p for p in (Path(__file__).resolve().parents[2] / 'inventory' / 'static').rglob('*.js') if 'vendor' not in p.parts]
        self.assertGreater(len(scripts), 5)
        asked = set()
        for script in scripts:
            text = script.read_text()
            self.assertEqual(text.count('document.cookie'), 2 if script.name == 'ui.js' else 0, script.name)
            self.assertIsNone(re.search(r'\b(sessionid|csrftoken|messages|editing|switched|help|kept|theme|mapfloors?|known-[0-9a-f]*|file-\d*|folder-\d*)=', text), script.name)
            asked.update(re.findall(r"\b(?:cookie|setCookie)\('([^']+)'", text))
        self.assertEqual(asked, {'csrftoken', 'help', 'kept', 'editing', 'switched', 'mapfloor', 'mapfloors', 'made', 'theme'})          # (theme: light or dark, where the browser chose; access.theme reads it)


class EveryCookieTests(LinksBase):
    def test_every_cookie_handed_out_on_a_walk_through_the_pages_is_named_for_this_copy(self):
        from django.conf import settings
        from django.contrib.auth.hashers import make_password

        from inventory import paths
        from inventory.models import Download, Folder
        handed = []
        keep = lambda answer: handed.extend(answer.cookies) or answer
        visitor = Client()
        keep(visitor.get('/accounts/login/'))
        keep(visitor.post('/accounts/login/', {'username': 'it', 'password': 'x', 'next': '/'}))        # the session, its token, the browser's mark
        for path in ('/', '/inventory/', '/people/', '/downloads/', '/mapfiles/', '/settings/', '/settings/roomtypes/', '/settings/types/', '/settings/users/',
                     '/settings/appearance/', '/settings/backups/', '/settings/activity/', '/settings/server/', '/accounts/password/'):
            self.assertIn(keep(visitor.get(path)).status_code, (200, 302), path)
        keep(visitor.post('/settings/server/', {'action': 'db_check'}))                    # (a page's Save without its script: what it said waits in a cookie)
        keep(visitor.post('/accounts/logout/'))
        Download.objects.filter(pk=self.handbook.pk).update(access='password', password=make_password('tulips-77'))
        keep(Client().post(paths.file_path(self.handbook, paths.Known()), {'password': 'tulips-77'}))          # (a file with a password, and a folder: each one's grant)
        Folder.objects.filter(pk=self.hr.pk).update(access='password', password=make_password('tulips-88'))
        keep(Client().post(paths.folder_path(self.hr, paths.Known()), {'password': 'tulips-88'}))
        kinds = {re.sub(r'\d+$|[0-9a-f]{16}$', '…', name.removeprefix(settings.COOKIE_PREFIX)) for name in handed}
        self.assertEqual(kinds, {'csrftoken', 'sessionid', 'known-…', 'messages', 'file-…', 'folder-…'})
        self.assertEqual([name for name in handed if not name.startswith(settings.COOKIE_PREFIX)], [])


# ---------- the Server page: who, with what, and the page's token ----------

class ServerPageTests(Base):
    def test_every_post_to_the_server_page_needs_the_pages_csrf_token(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.it)
        for sent in ({'action': 'settings_save', 'update_source': '/srv/elsewhere', 'confirm-password': 'x'}, {'action': 'update_install:99.0.0', 'confirm-password': 'x'},
                     {'action': 'update_check'}, {'action': 'restart'}, {'action': 'settings_save', 'proxy': '203.0.113.9'}):
            refused = browser.post('/settings/server/', sent)
            self.assertEqual((refused.status_code, b'Request not accepted' in refused.content), (403, True), sent)       # (the CSRF failure page)
        self.assertEqual((hosting.load()['update_source'], hosting.load()['proxy']), (hosting.FIELDS['update_source'][0], ''))      # (as a new copy has them)

    def test_the_activity_page_shows_a_logged_setup_link_to_settings_logins_only(self):
        (hosting.DATA / 'geneseeer.log').write_text('2026-11-19 02:00:00 [server] To set it up, open this link in a browser: http://localhost:8000/welcome/SECRETWORD/\n')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/settings/activity/').status_code, 403)
        self.client.force_login(self.it)
        self.assertIn('SECRETWORD', self.client.get('/settings/activity/').content.decode())       # (dead once an admin exists; Settings logins can make admins anyway)

    def test_who_is_believed_about_addresses_and_https_is_changed_with_the_password_only(self):
        # Changing the update address takes the admin's password, "so that a browser left logged in is not enough".
        # The proxy address decides whose X-Forwarded-For is believed: from it, any address can be claimed, and the
        # pause after wrong passwords (counted per address, and per address and name) no longer holds. Restart, which
        # applies it, takes no password either.
        # What a believed X-Forwarded-For amounts to (it becomes REMOTE_ADDR): a new address for each try is paused
        # only by what the login name may get wrong from every address together (twice what one address may).
        guess = lambda address: self.client.post('/accounts/login/', {'username': 'it', 'password': 'wrong'}, REMOTE_ADDR=address).content.decode()
        with self.assertLogs('geneseeer', 'WARNING'):
            self.assertEqual(['Too many failed attempts' in guess(f'198.51.100.{n}') for n in range(1, 18)], [False] * 16 + [True])
            self.assertIn('Too many failed attempts', [guess('192.0.2.1') for _ in range(10)][-1])          # (from one address, sooner)
        self.client.force_login(self.it)
        self.client.post('/settings/server/', {'action': 'settings_save', 'proxy': '203.0.113.9'}, follow=True)
        self.assertEqual(hosting.load()['proxy'], '', 'the trusted proxy was changed with no password asked for')

    def test_a_new_place_backups_are_copied_to_takes_the_password_a_download_does(self):
        kept = hosting.DATA / 'backups' / 'geneseeer-20261101-120000-manual'
        kept.mkdir(parents=True)
        (kept / 'db.sqlite3').write_bytes(b'accounts and their password hashes')
        self.client.force_login(self.it)
        said = lambda r: ' '.join(str(m) for m in r.context['messages'])
        self.assertIn('password', said(self.client.post('/settings/backups/', {'action': f'backup_download:{kept.name}'}, follow=True)).lower())
        scratch = tempfile.TemporaryDirectory()                                         # (outside the data folder, as a backup location must be)
        self.addCleanup(scratch.cleanup)
        elsewhere = Path(scratch.name) / 'elsewhere'
        self.client.post('/settings/backups/', {'action': 'settings_save', 'places-shown': '1', 'place-new': str(elsewhere), 'holds': ['pictures', 'settings']}, follow=True)
        self.assertFalse((elsewhere / kept.name / 'db.sqlite3').exists(), 'every backup was copied to a folder of the visitor\'s choosing, with no password asked for')


class WhoTests(UpdateBase):
    def test_any_login_with_settings_checks_installs_and_moves_the_update_address_with_its_own_password(self):
        _, helper = self.role('Help desk', settings=True)                  # not an admin (is_staff): a login given Settings
        self.client.force_login(helper)
        said = lambda r: ' '.join(str(m) for m in r.context['messages'])
        self.assertIn('Enter your password', said(self.client.post('/settings/server/', {'action': 'settings_save', 'update_source': str(self.repo)}, follow=True)))
        self.assertIn('Saved', said(self.client.post('/settings/server/', {'action': 'settings_save', 'update_source': str(self.repo), 'confirm-password': 'x'}, follow=True)))
        self.publish('99.0.0')
        self.assertIn('Version 99.0.0 is available', said(self.client.post('/settings/server/', {'action': 'update_check'}, follow=True)))
        with mock.patch.object(hosting, 'MODE', 'server'), mock.patch.object(hosting, 'ask', lambda what: None):
            self.assertIn('password', said(self.client.post('/settings/server/', {'action': 'update_install:99.0.0'}, follow=True)).lower())
            self.assertUntouched()
            self.client.post('/settings/server/', {'action': 'update_install:99.0.0', 'confirm-password': 'x'})
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.client.force_login(self.viewer)                                # a login without Settings: kept out
        self.assertEqual(self.client.post('/settings/server/', {'action': 'update_check'}).status_code, 403)


# ---------- updates ----------

class SignedTests(UpdateBase):
    def test_what_is_believed_is_the_signed_description_only(self):
        self.publish('99.0.0')
        signed = self.manifest.read_bytes()
        self.manifest.write_bytes(signed.replace(b'99.0.0', b'99.0.1'))                 # one byte changed after signing
        self.assertIn('not signed by the publisher', self.refused(self.found))
        self.manifest.write_bytes(signed)
        self.manifest.with_name('latest.json.sig').write_bytes(signing.sign(bytes(32), signed))   # someone else's key
        self.assertIn('not signed by the publisher', self.refused(self.found))
        self.manifest.with_name('latest.json.sig').unlink()
        self.assertIn('not signed', self.refused(self.found))
        self.say(signed)
        self.describe(version='0.0.1')                                                  # signed, but older than this one
        self.assertIn('not newer', self.not_installed())
        self.assertUntouched()
