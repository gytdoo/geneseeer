"""Public links (inventory/links.py): a file's address is its link, and its access says who the link lets in (Public,
Password, Signed in or Admins only), of its own or by its collection's default (Settings → Users & permissions), and, public or with
a password, for the network alone or from anywhere. Someone not logged in is given a file only by its exact link, and
for anything else the login page, the same answer for all of it; a login that may not see a file is given what its
link gives anyone. Who may give a file which access; the owner's Share; the mark; what renaming a file with a link
says first; and what the activity log says."""
import contextlib
import io
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.handlers.wsgi import WSGIHandler
from django.core.signals import request_finished, request_started
from django.db import close_old_connections, connection
from django.http import HttpResponse
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext

from config import hosting, web
from inventory import access, downloads, links, paths, security
from inventory.models import Building, Device, Download, Folder, Person, Product, Role
from .base import Base, cookie

FETCH = {'X-Requested-With': 'fetch'}
OUTSIDE, INSIDE = '203.0.113.5', '10.1.2.3'


class Clock:
    """time.time() as a test says, from START on: for the caches' expiry, the counts kept and signing alike."""
    START = 1_000_000.0

    def __init__(self):
        self.now = self.START

    def on(self, seconds):
        self.now += seconds

    def __enter__(self):
        self.patch = mock.patch('time.time', side_effect=lambda: self.now)
        self.patch.start()
        return self

    def __exit__(self, *_):
        self.patch.stop()


OPENED = ('.pdf', '.txt', '.mp4', '.jpg', '.png')          # (what the files of these tests end in that a browser opens by itself: previews.OPENS)


def upload(name, body=b'the bytes of a file'):
    return SimpleUploadedFile(name, body, content_type='application/octet-stream')


class LinksBase(Base):
    """General's HR/Handbook.pdf (public, by default), a building's file and a hidden building's, a model's and a
    device's (signed in, by default), and a person's own (signed in: theirs and the admins')."""

    def setUp(self):
        super().setUp()
        self.hr = Folder.objects.create(name='HR')
        self.handbook = self.take('Handbook.pdf', folder=self.hr)
        self.north = self.floor.building
        self.trip = self.take('Trip.pdf', building=self.north)
        self.annex = Building.objects.create(name='Annex', hidden=True)
        self.vault = self.take('Vault.pdf', building=self.annex)
        self.model = Product.objects.create(maker='Aruba', name='AP-515', kind='Access point')
        self.ap1 = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', x=5, y=5, product=self.model)
        self.firmware = self.take('firmware.bin', product=self.model)
        self.config = self.take('config.txt', device=self.ap1)
        self.jane = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example')
        self.notes = self.take('notes.pdf', person=self.jane)

    def take(self, name, **tie):
        return downloads.take(upload(name, f'bytes of {name}'.encode()), self.it, **tie)

    def path(self, f):
        return paths.file_path(f, paths.Known())

    def outsider(self):
        """Nobody logged in, in a browser with nothing kept."""
        self.client.logout()
        self.client.cookies.clear()

    def got(self, r):
        return b''.join(r.streaming_content) if r.streaming else r.content

    def gave(self, r, f):
        """Whether an answer is the file itself: to be opened by the browser, where it can (OPENED), or else to be saved."""
        how = 'inline' if f.filename.endswith(OPENED) else 'attachment'
        return r.status_code == 200 and r.streaming and self.got(r) == f'bytes of {f.filename}'.encode() and r['Content-Disposition'].startswith(how + '; filename')

    def set(self, f, access='', password='', inside=None):
        Download.objects.filter(pk=f.pk).update(access=access, password=make_password(password) if password else '', inside=inside)
        f.refresh_from_db()

    def save(self, user, at, agree=False, **fields):
        """Downloads' Save at an address, as this login, Edit on: what it said. agree: what it asks first, the links it
        opens (links.ask_first), agreed to as the page does, and the save sent again."""
        self.client.cookies.clear()
        self.client.force_login(user)
        self.client.cookies[cookie('editing')] = '1'
        said = self.client.post(at, fields, headers=FETCH).json()
        if agree and said.get('ask'):
            said = self.client.post(at, {**fields, 'asked': said['ask']}, headers=FETCH).json()
        return said

    def ordinary(self, path):
        """The login page anyone not logged in is sent to for what is not theirs, as every page sends them."""
        return f'/accounts/login/?next={quote(path, safe="/")}'


class OutsidersTests(LinksBase):
    def test_a_general_file_is_public_by_default_and_its_link_downloads_it_for_anyone(self):
        self.outsider()
        r = self.client.get(self.path(self.handbook), REMOTE_ADDR=OUTSIDE)
        self.assertTrue(self.gave(r, self.handbook))
        self.assertEqual((r['Content-Type'], r['X-Content-Type-Options'], r['Cache-Control'], r['X-Robots-Tag']),
                         ('application/pdf', 'nosniff', 'private, no-store', 'noindex, nofollow'))
        self.assertEqual(self.client.head(self.path(self.handbook), REMOTE_ADDR=OUTSIDE).status_code, 200)
        self.assertTrue(self.gave(self.client.get(self.path(self.trip)), self.trip))            # (a building's too, as Buildings is public by default)
        self.assertTrue(self.gave(self.client.get(self.path(self.vault)), self.vault))          # (a hidden building's: its files follow the default, its directory stays hidden)
        self.assertEqual(self.client.get(paths.place_path('building', self.annex.pk, paths.Known())).status_code, 302)

    def test_everything_else_is_the_same_login_page_with_the_same_questions_asked(self):
        secret = self.take('Secret.pdf', folder=self.hr)
        self.set(secret, 'signed')
        admins = self.take('Keys.txt', folder=self.hr)
        self.set(admins, 'admins')
        kept = self.take('Kept.pdf', folder=self.hr)
        self.set(kept, 'public', inside=True)                 # (for the network alone, asked from outside it)
        self.outsider()
        known = paths.Known()
        missing = '/downloads/HR/Nothing.pdf'
        asked = [missing, self.path(secret), self.path(admins), self.path(kept), self.path(self.config), self.path(self.firmware), self.path(self.notes),
                 '/downloads/HR/', '/downloads/HR', '/downloads/', '/downloads/buildings/', '/downloads/models/', '/downloads/people/',
                 paths.file_page(self.handbook, known), '/downloads/hr/handbook.pdf', self.path(self.handbook) + '/', '/downloads/Nowhere/Handbook.pdf',
                 paths.place_path('person', self.jane.pk, known), '/downloads/devices/99999/config.txt']
        first = None
        for path in asked:
            r = self.client.get(path, REMOTE_ADDR=OUTSIDE)
            self.assertEqual((r.status_code, r['Location'], r.content), (302, self.ordinary(path), b''), path)
            plain = sorted((k, v) for k, v in r.headers.items() if k != 'Location')
            first = first or plain
            self.assertEqual(plain, first, path)
        def questions(path):            # (what the database is asked, its numbers and names aside)
            with CaptureQueriesContext(connection) as said:
                self.client.get(path, REMOTE_ADDR=OUTSIDE)
            return [re.sub(r"'[^']*'|\b\d+\b|%s", '?', q['sql']) for q in said]
        # (Of each kind of place an address can be of, by the word after /downloads/ that the asker chose: a file there
        # that is not theirs and an address of nothing.)
        # (And a public file's own name asked at another address, which works out that file's address and finds it is not
        # this one: a miss works out one too. Otherwise the near miss would take half a millisecond more.)
        for path, nothing in (('/downloads/Elsewhere/Handbook.pdf', missing), ('/downloads/hr/handbook.pdf', missing),
                              (self.path(secret), missing), (self.path(admins), missing), (self.path(kept), missing), (self.path(self.config), '/downloads/devices/99999/config.txt'),
                              (self.path(self.notes), '/downloads/people/No%20One/notes.pdf'), (self.path(self.vault).replace('Vault', 'Nothing'), '/downloads/buildings/Nowhere/Nothing.pdf')):
            self.assertEqual(questions(path), questions(nothing), path)

    def test_a_link_is_the_files_exact_address(self):
        self.outsider()
        for near in ('/downloads/hr/Handbook.pdf', '/downloads/HR/handbook.pdf', '/downloads/HR/Handbook.PDF', '/downloads/HR//Handbook.pdf', '/downloads/HR/./Handbook.pdf'):
            self.assertEqual(self.client.get(near).status_code, 302, near)
        self.assertTrue(self.gave(self.client.get('/downloads/H%52/Handbook%2Epdf'), self.handbook))       # (the same address, written with %-codes)

    def test_a_folder_and_the_pages_of_downloads_are_for_logins_alone(self):
        self.outsider()
        for path in ('/downloads/HR/', '/downloads/', paths.file_page(self.handbook, paths.Known())):
            self.assertEqual(self.client.get(path).status_code, 302, path)
            self.assertEqual(self.client.post(path, {'new-folder': 'X'}).status_code, 302, path)
        self.assertEqual(self.client.post(self.path(self.handbook)).status_code, 302)        # (nothing is sent to a public file)
        self.assertFalse(Folder.objects.filter(name='X').exists())

    def test_nothing_here_is_for_a_search_engine(self):
        self.outsider()
        r = self.client.get('/robots.txt')
        self.assertEqual((r.status_code, r['Content-Type'], r.content), (200, 'text/plain', b'User-agent: *\nDisallow: /\n'))
        for path in ('/accounts/login/', self.path(self.handbook), '/downloads/HR/Nothing.pdf'):
            self.assertEqual(self.client.get(path)['X-Robots-Tag'], 'noindex, nofollow', path)

    def test_an_outsider_reaches_nothing_but_the_files_that_are_public(self):
        """Every page, answer and address there is, asked by nobody: the bytes of a public file, and nothing else."""
        self.set(self.firmware, 'public')
        self.outsider()
        known, given = paths.Known(), set()
        urls = ['/', '/inventory/', '/people/', '/downloads/', '/downloads/buildings/', '/downloads/models/', '/downloads/people/', '/settings/buildings/', '/settings/',
                '/settings/server/', '/settings/activity/', '/api/search/?q=a', f'/api/devices/{self.ap1.pk}/', f'/api/floors/{self.floor.pk}/', '/mapfiles/',
                f'/inventory/models/{self.model.pk}/', f'/people/{self.jane.pk}/']
        urls += [address for f in Download.objects.all() for address in (paths.file_path(f, known), paths.file_page(f, known))]
        urls += [paths.place_path(kind, pk, known) for kind, pk in (('building', self.north.pk), ('building', self.annex.pk), ('model', self.model.pk), ('device', self.ap1.pk), ('person', self.jane.pk))]
        for url in urls:
            r = self.client.get(url, REMOTE_ADDR=OUTSIDE)
            if r.status_code == 200 and r.streaming:
                given.add(self.got(r))
            else:
                self.assertIn(r.status_code, (302, 401), url)          # (sent to log in; a script's question, answered so)
        self.assertEqual(given, {f'bytes of {f.filename}'.encode() for f in (self.handbook, self.trip, self.vault, self.firmware)})


class HeadTests(LinksBase):
    """HEAD at a file's address, asked of the app as the web server asks it (Django's test client strips an answer's
    body; the web server sends what it is given): the headers a download has, and nothing of the file. (Otherwise the
    whole file would go out, and the activity log say nothing of it.)"""

    def wsgi(self, environ):
        request_started.disconnect(close_old_connections)           # (as Django's own test client does)
        request_finished.disconnect(close_old_connections)
        try:
            status, headers = [], {}
            answer = WSGIHandler()(environ, lambda said, given, exc_info=None: (status.append(said), headers.update(given)))
            try:
                return status[0], headers, b''.join(answer)
            finally:
                getattr(answer, 'close', lambda: None)()
        finally:
            request_started.connect(close_old_connections)
            request_finished.connect(close_old_connections)

    def test_head_is_the_headers_of_a_download_and_nothing_of_it(self):
        body = b'bytes of Handbook.pdf'
        self.outsider()
        environ = RequestFactory().head(self.path(self.handbook), REMOTE_ADDR=OUTSIDE).environ
        with self.assertNoLogs(security.log, 'INFO'), self.assertNoLogs(security.downloads, 'INFO'):
            status, headers, got = self.wsgi(environ)
        self.assertEqual((status, got, headers['Content-Length'], headers['Content-Type']), ('200 OK', b'', str(len(body)), 'application/pdf'))
        self.assertEqual(headers['Content-Disposition'], 'inline; filename="Handbook.pdf"')
        self.client.force_login(self.viewer)                    # (a login's download, the same)
        environ = RequestFactory().head(self.path(self.handbook), HTTP_COOKIE=f'{cookie("sessionid")}={self.client.cookies[cookie("sessionid")].value}').environ
        status, headers, got = self.wsgi(environ)
        self.assertEqual((status, got, headers['Content-Length']), ('200 OK', b'', str(len(body))))
        get = self.client.get(self.path(self.handbook))
        self.assertEqual((get['Content-Length'], get['Content-Disposition']), (headers['Content-Length'], headers['Content-Disposition']))       # (as a download says it)
        Path(self.handbook.file.path).unlink()                  # (its row here, and the file not: as for a download)
        self.assertEqual(self.wsgi(RequestFactory().head(self.path(self.handbook), REMOTE_ADDR=OUTSIDE).environ)[0], '404 Not Found')


class AccessTests(LinksBase):
    def test_a_default_is_live_and_a_files_own_access_wins_over_it(self):
        self.outsider()
        hosting.save({'access_general': 'signed'})
        self.assertEqual(self.client.get(self.path(self.handbook)).status_code, 302)
        self.set(self.handbook, 'public')
        self.assertTrue(self.gave(self.client.get(self.path(self.handbook)), self.handbook))
        hosting.save({'access_general': 'public'})
        self.set(self.handbook, 'signed')
        self.assertEqual(self.client.get(self.path(self.handbook)).status_code, 302)
        hosting.save({'access_gear': 'public'})                 # (Devices & models made public, by an admin: their links work too)
        self.assertTrue(self.gave(self.client.get(self.path(self.config)), self.config))
        self.assertTrue(self.gave(self.client.get(self.path(self.firmware)), self.firmware))

    def test_while_the_settings_file_cannot_be_read_no_file_is_public_by_default(self):
        self.set(self.trip, 'public')
        hosting.file().write_text('{ not json')
        self.outsider()
        with self.assertLogs('geneseeer', 'ERROR'):
            self.assertEqual(self.client.get(self.path(self.handbook)).status_code, 302)
        self.assertTrue(self.gave(self.client.get(self.path(self.trip)), self.trip))         # (one public of its own stays so)

    def test_a_login_that_may_not_see_a_file_is_given_what_its_link_gives_anyone(self):
        self.set(self.firmware, 'public')
        self.client.force_login(self.viewer)                    # (staff: General, and no Devices & models)
        self.assertTrue(self.gave(self.client.get(self.path(self.firmware)), self.firmware))
        self.assertEqual(self.client.get(paths.place_path('model', self.model.pk, paths.Known())).status_code, 404)       # (and still nothing else of them)
        self.assertEqual(self.client.get(self.path(self.config)).status_code, 404)             # (signed in: as before)
        guest = access.set_guest(True)                          # (a guest with no Downloads at all)
        self.client.force_login(guest)
        self.assertTrue(self.gave(self.client.get(self.path(self.handbook)), self.handbook))
        self.assertEqual(self.client.get(self.path(self.config)).status_code, 403)             # (as it was answered before)
        self.assertEqual(self.client.get('/downloads/HR/').status_code, 403)

    def test_admins_only_is_the_admins_alone(self):
        self.set(self.handbook, 'admins')
        self.outsider()
        r = self.client.get(self.path(self.handbook))
        self.assertEqual((r.status_code, r['Location']), (302, self.ordinary(self.path(self.handbook))))
        r = self.client.post('/accounts/login/', {'username': 'it', 'password': 'x', 'next': self.path(self.handbook)})
        self.assertEqual(r['Location'], self.path(self.handbook))
        self.assertTrue(self.gave(self.client.get(r['Location']), self.handbook))
        self.client.force_login(self.viewer)                    # (a login with General: not there for it, at its address nor in its folder's list)
        self.assertEqual(self.client.get(self.path(self.handbook)).status_code, 404)
        page = self.client.get('/downloads/HR/')
        self.assertEqual((page.context['found'], list(page.context['rows'])), (0, []))
        self.assertNotContains(page, 'as=save')

    def test_the_mark_says_where_a_file_is_not_as_its_directory_is(self):
        secret = self.take('Secret.pdf', folder=self.hr)
        self.set(secret, 'password', 'abcdef')
        self.set(self.notes, 'public')
        self.client.force_login(self.it)
        hr = self.client.get('/downloads/HR/')
        rows = {f.filename: f.marked for f in hr.context['rows']}
        self.assertEqual((rows['Handbook.pdf'], rows['Secret.pdf']['said']), (None, 'Password'))        # (one that follows its directory shows nothing)
        top = self.client.get('/downloads/')
        self.assertEqual(top.context['stack']['head']['reach']['said'], 'Public')                       # (General, at its heading)
        self.assertIn('data-open title="Anyone with the link can download it."', top.content.decode())
        theirs = self.client.get(paths.place_path('person', self.jane.pk, paths.Known()))
        self.assertEqual((theirs.context['stack']['head'].get('reach'), [f.marked['said'] for f in theirs.context['rows']]), (None, ['Public']))
        hosting.save({'inside_general': True})
        self.assertEqual(self.client.get('/downloads/').context['stack']['head']['reach']['said'], 'Public · in the network')
        level = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
        self.assertIn('Anyone in the network with the link can download it.', level)

    def test_a_files_link_is_copied_whole_saying_what_it_does(self):
        self.client.force_login(self.viewer)
        page = self.client.get('/downloads/HR/').content.decode()
        self.assertIn(f'data-copy="{self.path(self.handbook)}" data-link data-said="Link copied. Anyone with the link can download it."', page)
        self.set(self.handbook, 'signed')
        page = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
        self.assertIn('data-said="Link copied. People signed in who can see it can download it."', page)
        self.assertNotIn('data-share', page)                    # (not the viewer's to share: its link is copied)


class WhoSetsTests(LinksBase):
    def test_an_admin_gives_any_access_and_a_place_manager_any_but_admins_only(self):
        said = self.save(self.it, '/downloads/HR/', **{f'f{self.handbook.pk}-access': 'admins'})
        self.assertTrue(said['ok'], said)
        self.handbook.refresh_from_db()
        self.assertEqual(self.handbook.access, 'admins')
        _, keeper = self.role('Keepers', downloads='edit')
        said = self.save(keeper, '/downloads/HR/', **{f'f{self.handbook.pk}-access': 'public'})          # (admins only: to the manager, not there at all)
        self.assertEqual((said['ok'], said['message']), (False, 'A file you changed was deleted after this page was opened. Reload the page, then make your other changes again.'))
        other = self.take('Other.pdf', folder=self.hr)
        for at in ('public', 'password', 'signed', ''):
            fields = {f'f{other.pk}-access': at, **({f'f{other.pk}-password': 'secret-66'} if at == 'password' else {})}
            self.assertTrue(self.save(keeper, '/downloads/HR/', agree=True, **fields)['ok'], at)
            other.refresh_from_db()
            self.assertEqual(other.access, at)
        said = self.save(keeper, '/downloads/HR/', **{f'f{other.pk}-access': 'admins'})
        self.assertEqual((said['ok'], said['message']), (False, 'Only an admin can make "Other.pdf" admins only.'))
        hosting.save({'access_general': 'admins'})              # (admins only by default: none of it is the manager's to open)
        said = self.save(keeper, '/downloads/HR/', **{f'f{other.pk}-access': 'public'})
        self.assertEqual(said['ok'], False)
        self.set(other, 'public')                               # (one an admin opened: the manager may change it, but not to its default, admins only)
        said = self.save(keeper, '/downloads/HR/', **{f'f{other.pk}-access': ''})
        self.assertEqual((said['ok'], said['message']), (False, 'Only an admin can make "Other.pdf" follow its default: it is admins only.'))
        other.refresh_from_db()
        self.assertEqual(links.Rules().of(other)[0], 'public')
        self.client.cookies[cookie('editing')] = '1'
        box = re.search(rf'<select name="f{other.pk}-access".*?</select>', self.client.get(paths.file_page(other, paths.Known())).content.decode(), re.S).group(0)
        self.assertEqual(re.findall(r'<option value="([^"]*)"', box), ['public', 'password', 'signed'])
        hosting.save({'access_general': 'public'})
        self.client.force_login(self.viewer)                    # (one that may only download: changes nothing)
        self.assertEqual(self.client.post('/downloads/HR/', {f'f{other.pk}-access': 'signed'}, headers=FETCH).status_code, 403)

    def test_a_buildings_managers_open_its_files_and_no_others(self):
        _, office = self.role('Office', downloads='')
        self.north.manager_accounts.add(office)
        at = paths.place_path('building', self.north.pk, paths.Known())
        self.assertTrue(self.save(office, at, **{f'f{self.trip.pk}-access': 'password', f'f{self.trip.pk}-password': 'field-trip'})['ok'])
        self.trip.refresh_from_db()
        self.assertEqual((self.trip.access, self.trip.password.startswith('md5$'), 'field-trip' in self.trip.password), ('password', True, False))
        self.client.force_login(office)
        self.assertEqual(self.client.post('/downloads/HR/', {f'f{self.handbook.pk}-access': 'signed'}, headers=FETCH).status_code, 404)       # (General is not theirs: not there)

    def test_the_owner_of_my_files_opens_their_own_and_the_guest_nothing(self):
        user = self.email_login(self.jane)
        Role.objects.filter(key='email').update(own_files=True)
        at = paths.place_path('person', self.jane.pk, paths.Known())
        said = self.save(user, at, agree=True, **{f'f{self.notes.pk}-access': 'public'})
        self.assertTrue(said['ok'], said)
        self.notes.refresh_from_db()
        self.assertEqual(self.notes.access, 'public')
        Role.objects.filter(key='guest').update(downloads='edit')           # (as a copy might hold it: a guest manages nothing still)
        guest = access.set_guest(True)
        self.client.force_login(guest)
        self.client.post('/downloads/HR/', {f'f{self.handbook.pk}-access': 'signed'}, headers={'X-Requested-With': 'fetch'})
        self.handbook.refresh_from_db()
        self.assertEqual(self.handbook.access, '')

    def test_each_login_is_offered_what_it_may_give(self):
        _, keeper = self.role('Keepers', downloads='edit')
        for user, choices in ((self.it, ['', 'public', 'password', 'signed', 'admins']), (keeper, ['', 'public', 'password', 'signed'])):
            self.client.force_login(user)
            self.client.cookies[cookie('editing')] = '1'
            page = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
            box = re.search(rf'<select name="f{self.handbook.pk}-access".*?</select>', page, re.S).group(0)
            self.assertEqual(re.findall(r'<option value="([^"]*)"', box), choices, user.username)
            self.assertIn('<option value="" data-open selected>Default (Public)</option>', box)
        self.set(self.handbook, 'admins')
        page = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
        self.assertNotIn(f'name="f{self.handbook.pk}-access"', page)           # (the manager is shown its mark, and nothing to change)
        self.assertIn('Admins only', page)

    def test_the_network_is_a_files_own_say_and_default_lets_go_of_both(self):
        at = '/downloads/HR/'
        self.assertTrue(self.save(self.it, at, **{f'f{self.handbook.pk}-inside': 'on'})['ok'])
        self.handbook.refresh_from_db()
        self.assertEqual((self.handbook.access, self.handbook.inside), ('', True))
        self.assertTrue(self.save(self.it, at, **{f'f{self.handbook.pk}-access': 'public'})['ok'])
        self.handbook.refresh_from_db()
        self.assertEqual((self.handbook.access, self.handbook.inside), ('public', True))
        said = self.save(self.it, at, **{f'f{self.handbook.pk}-access': ''})               # (out of the network again: asked first)
        self.assertEqual(said['message'], 'This makes 1 file open to anyone with its link.')
        self.assertTrue(self.save(self.it, at, agree=True, **{f'f{self.handbook.pk}-access': ''})['ok'])
        self.handbook.refresh_from_db()
        self.assertEqual((self.handbook.access, self.handbook.inside), ('', None))

    def test_a_password_needs_typing_is_long_enough_and_is_kept_hashed(self):
        at = '/downloads/HR/'
        said = self.save(self.it, at, **{f'f{self.handbook.pk}-access': 'password'})
        self.assertEqual((said['ok'], said['message']), (False, 'Type a password for "Handbook.pdf", or choose another access.'))
        said = self.save(self.it, at, **{f'f{self.handbook.pk}-access': 'password', f'f{self.handbook.pk}-password': 'abcdefg'})          # (seven)
        self.assertEqual((said['ok'], said['message']), (False, 'The password for "Handbook.pdf" is too short: a file\'s password needs at least 8 characters.'))
        with self.assertLogs(security.log, 'INFO') as logged:
            said = self.save(self.it, at, **{f'f{self.handbook.pk}-access': 'password', f'f{self.handbook.pk}-password': 'tulips-77'})
        self.assertTrue(said['ok'])
        self.handbook.refresh_from_db()
        self.assertTrue(self.handbook.password.startswith('md5$'))
        self.assertNotIn('tulips-77', ' '.join(logged.output) + str(said) + self.handbook.password)
        self.assertIn('it changed downloads: Changed who can download Handbook.pdf: Password.', logged.output[-1])
        page = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
        self.assertNotIn('tulips', page)
        self.assertIn('placeholder="New password"', page)
        kept = self.handbook.password
        self.assertTrue(self.save(self.it, at, **{f'f{self.handbook.pk}-notes': 'v2'})['ok'])       # (another change: the password stays)
        self.handbook.refresh_from_db()
        self.assertEqual(self.handbook.password, kept)
        self.assertTrue(self.save(self.it, at, **{f'f{self.handbook.pk}-access': 'public'})['ok'])
        self.handbook.refresh_from_db()
        self.assertEqual((self.handbook.access, self.handbook.password), ('public', ''))           # (let go of with Password)


class PasswordTests(LinksBase):
    def setUp(self):
        super().setUp()
        self.set(self.handbook, 'password', 'tulips-77')

    def test_its_page_then_the_download_granted_for_that_file_and_a_short_while(self):
        self.outsider()
        path = self.path(self.handbook)
        page = self.client.get(path)
        self.assertEqual((page.status_code, page.streaming, page['Cache-Control']), (200, False, 'no-store'))
        self.assertContains(page, '<b>Handbook.pdf</b> needs a password.')
        self.assertNotContains(page, 'class="topbar"')            # (nothing else of the app)
        r = self.client.post(path, {'password': 'tulips-77'})
        self.assertEqual((r.status_code, r['Location']), (303, path))
        grant = r.cookies[cookie(f'file-{self.handbook.pk}')]
        self.assertEqual((grant['path'], grant['max-age'], bool(grant['httponly']), grant['samesite']), ('/downloads/', links.PLAYS, True, 'Lax'))          # (kept that long for a video or a recording that plays: how long it holds for a file is the server's to say, below)
        self.assertTrue(self.gave(self.client.get(path), self.handbook))
        other = self.take('Other.pdf', folder=self.hr)
        self.set(other, 'password', 'tulips-77')
        self.assertEqual(self.client.get(self.path(other)).streaming, False)          # (the grant is that file's alone)
        later = time.time() + links.GRANT + 5
        with mock.patch('django.core.signing.time.time', return_value=later):
            self.assertEqual(self.client.get(path).streaming, False)                  # (a short while)
        self.assertTrue(self.gave(self.client.get(path), self.handbook))
        self.set(self.handbook, 'password', 'roses-88')                               # (a new password ends the grant)
        self.assertEqual(self.client.get(path).streaming, False)

    def test_a_list_of_files_with_passwords_asks_the_database_no_more_for_many_than_for_one(self):
        """Each row says that its file asks a password, or that it was given here: told from the row itself."""
        self.client.force_login(self.it)
        place = paths.folder_path(self.hr, paths.Known())
        def asked():
            with CaptureQueriesContext(connection) as said:
                page = self.client.get(place, {'view': 'list'})
            return page.content.decode().count('needs a password'), len(said)
        self.client.get(place)
        one = asked()
        for n in range(12):
            self.set(self.take(f'Secret {n}.pdf', folder=self.hr), 'password', f'tulips-{n}')
        many = asked()
        self.assertEqual(many[1], one[1])
        self.assertGreaterEqual(many[0], one[0])

    def test_everyone_is_asked_admins_too_and_a_wrong_one_is_said_and_logged_without_it(self):
        self.client.force_login(self.it)
        path = self.path(self.handbook)
        self.assertContains(self.client.get(path), 'needs a password')
        with self.assertLogs(security.logins, 'WARNING') as logged:
            page = self.client.post(path, {'password': 'daisies-1'}, REMOTE_ADDR=OUTSIDE)
        self.assertContains(page, 'Incorrect password.')
        self.assertEqual(logged.output, [f'WARNING:geneseeer.login:Wrong password for the file "Handbook.pdf" (General / HR) from {OUTSIDE}'])
        self.assertNotContains(page, 'daisies')

    def guess(self, n, browser=None):
        """A wrong password for the handbook from a network of its own, n's (in this browser, or another)."""
        return (browser or self.client).post(self.path(self.handbook), {'password': f'guess-{n}'}, REMOTE_ADDR=f'198.51.{n // 250}.{n % 250 + 1}')

    def newcomer(self, at=INSIDE):
        """The right password, from a browser with nothing kept."""
        self.client.cookies.clear()
        return self.client.post(self.path(self.handbook), {'password': 'tulips-77'}, REMOTE_ADDR=at)

    def test_a_class_given_the_wrong_one_is_let_in_with_the_right_one_and_its_address_is_counted_apart_from_logins(self):
        # (Counted for one file, eight wrong ones from one address, a class's behind its school's router, would shut
        # that address out of the file for ten minutes, the right password too, while anyone elsewhere got in within two
        # seconds. An address is counted for all files together, as for all login names.)
        self.outsider()
        path, tries = self.path(self.handbook), hosting.load()['throttle_tries']
        with Clock() as clock:
            with self.assertLogs(security.logins, 'WARNING'):
                for _ in range(tries):
                    self.assertContains(self.client.post(path, {'password': 'wrong-one'}, REMOTE_ADDR=OUTSIDE), 'Incorrect password.')
            self.assertContains(self.client.post(path, {'password': 'tulips-77'}, REMOTE_ADDR=OUTSIDE), 'try again in 2 seconds.')       # (the file's slowing, everyone's alike)
            clock.on(2)
            self.assertEqual(self.client.post(path, {'password': 'tulips-77'}, REMOTE_ADDR=OUTSIDE).status_code, 303)                # (from the class's address)
            self.assertEqual(self.client.post(path, {'password': 'tulips-77'}, REMOTE_ADDR='198.51.100.9').status_code, 303)           # (and from elsewhere)
            with self.assertLogs(security.logins, 'WARNING'):          # (an address's wrong logins are no wrong passwords for its files)
                for n in range(tries * security.Login.FROM_ONE_ADDRESS + 1):
                    self.client.post('/accounts/login/', {'username': f'nobody{n}', 'password': 'x'}, REMOTE_ADDR='192.0.2.8')
            self.assertEqual(self.client.post(path, {'password': 'tulips-77'}, REMOTE_ADDR='192.0.2.8').status_code, 303)

    def test_past_its_tries_each_one_waits_longer_after_the_last_wrong_one_up_to_a_minute(self):
        # (One rule for everyone, rather than a pause that holds some and not others: a wait that grows with each wrong
        # password and is never more than a minute.)
        self.outsider()
        tries = hosting.load()['throttle_tries']
        with Clock() as clock, self.assertLogs(security.logins, 'WARNING'):
            for n in range(tries):                                                     # (as many at one moment, from as many networks)
                self.assertContains(self.guess(n), 'Incorrect password.')
            for n, wait in enumerate((2, 4, 8, 16, 32, 60, 60, 60), tries):
                clock.on(wait - 0.5)
                self.assertContains(self.guess(n), 'Too many wrong passwords for this file: try again in 1 second.', msg_prefix=str(wait))      # (not looked at)
                self.assertContains(self.newcomer(), 'try again in 1 second.')                                                             # (the right one neither)
                clock.on(0.5)
                self.assertContains(self.guess(n), 'Incorrect password.', msg_prefix=str(wait))
            self.assertContains(self.newcomer(), 'try again in 60 seconds.')
            clock.on(60)
            self.assertEqual(self.newcomer().status_code, 303)                         # (a minute on from the last wrong one, at the most)

    def test_its_slowing_is_said_once_and_ends_an_hour_after_the_last_wrong_one_or_with_a_new_password(self):
        self.outsider()
        tries = hosting.load()['throttle_tries']
        with Clock() as clock:
            with self.assertLogs(security.logins, 'WARNING') as logged:
                for n in range(tries + 4):
                    self.assertContains(self.guess(n), 'Incorrect password.')
                    clock.on(60)
                clock.on(59 * 60 - 1)                                                      # (an hour, less a second, after the last wrong one)
                self.assertContains(self.guess(50), 'Incorrect password.')
            self.assertEqual([line for line in logged.output if 'Slowed' in line], [
                'WARNING:geneseeer.login:Slowed tries at the password of the file "Handbook.pdf" (General / HR) after 8 wrong ones within an hour: '
                'each now waits up to a minute after the last wrong one'])
            self.assertContains(self.newcomer(), 'try again in 60 seconds.')           # (still counted)
            clock.on(60 * 60)
            with self.assertLogs(security.logins, 'WARNING') as logged:
                for n in range(tries):                                                 # (counted afresh: as many at once as at first)
                    self.assertContains(self.guess(100 + n), 'Incorrect password.')
            self.assertEqual(sum('Slowed' in line for line in logged.output), 1)          # (said again, as it begins again)
            self.assertContains(self.guess(200), 'try again in 2 seconds.')
            self.set(self.handbook, 'password', 'roses-888')                               # (a new password: counted afresh)
            with self.assertLogs(security.logins, 'WARNING'):
                self.assertContains(self.guess(201), 'Incorrect password.')

    def test_everyone_is_slowed_alike_admins_logins_the_guest_and_a_browser_given_it_before(self):
        # (Otherwise those the pause did not hold, the guest among them, whom anyone can be, could guess from many
        # networks, or keep it shut to everyone else.)
        Role.objects.filter(key='guest').update(downloads='view')
        guest = access.set_guest(True)
        self.outsider()
        tries = hosting.load()['throttle_tries']
        with Clock() as clock:
            self.assertEqual(self.newcomer(OUTSIDE).status_code, 303)
            given = dict(self.client.cookies)
            clock.on(links.GRANT + 1)                                                  # (its grant over)
            with self.assertLogs(security.logins, 'WARNING'):
                for n in range(tries):
                    self.guess(n, self.client_class())
            browsers = {'a browser given it before': lambda: self.client.cookies.update(given), 'an admin': lambda: self.client.force_login(self.it),
                        'a login that may see it': lambda: self.client.force_login(self.viewer), 'the guest': lambda: self.client.force_login(guest)}
            for who, browser in browsers.items():
                self.client.cookies.clear()
                browser()
                self.assertContains(self.client.post(self.path(self.handbook), {'password': 'tulips-77'}, REMOTE_ADDR=OUTSIDE), 'try again in 2 seconds.', msg_prefix=who)
            clock.on(2)
            for who, browser in browsers.items():                                      # (each let in, one after another: a right one holds nobody back)
                self.client.cookies.clear()
                browser()
                self.assertEqual(self.client.post(self.path(self.handbook), {'password': 'tulips-77'}, REMOTE_ADDR=OUTSIDE).status_code, 303, who)

    def test_the_guest_and_a_browser_given_it_before_guess_no_faster_than_anyone(self):
        # (Otherwise the guest, and a browser with a long-lived mark of having been given the file, could guess past its
        # pause from every network. There is no such mark: a grant is ten minutes.)
        Role.objects.filter(key='guest').update(downloads='view')
        guest = access.set_guest(True)
        self.outsider()
        tries = hosting.load()['throttle_tries']
        with Clock() as clock:
            self.assertEqual(self.newcomer().status_code, 303)
            clock.on(links.GRANT + 1)
            self.assertContains(self.client.get(self.path(self.handbook)), 'needs a password')        # (its grant is over, and nothing else is kept)
            with self.assertLogs(security.logins, 'WARNING'):
                answers = [self.guess(n) for n in range(tries * 6)]
            self.assertEqual(sum(b'Incorrect password.' in r.content for r in answers), tries)
            clock.on(60 * 60)
            self.client.force_login(guest)
            with self.assertLogs(security.logins, 'WARNING'):
                answers = [self.guess(n) for n in range(tries * 6)]
            self.assertEqual(sum(b'Incorrect password.' in r.content for r in answers), tries)

    def test_nobody_shuts_it_one_network_over_hours_nor_one_guessing_now_and_then(self):
        # (Otherwise one network's tries, hour after hour, could add up to a pause for everyone; or one the pause did not
        # hold keep it up, a wrong password an hour.)
        Role.objects.filter(key='guest').update(downloads='view')
        guest = access.set_guest(True)
        self.outsider()
        with Clock() as clock, self.assertLogs(security.logins, 'WARNING'):
            for minute in (*range(8), *range(61, 69), 122):                            # (one address, as much as it may in each hour)
                clock.now = Clock.START + minute * 60
                self.assertContains(self.guess(1), 'Incorrect password.', msg_prefix=str(minute))
            clock.on(60)
            self.assertEqual(self.newcomer().status_code, 303)
            start = clock.now
            for second in range(0, 20 * 60, 15):                                       # (two networks, a guess each every 15 seconds, as many
                clock.now = start + second                                             # looked at as the waits let through)
                self.guess(3 + second // 15 % 2)
            clock.on(60)
            self.assertEqual(self.newcomer().status_code, 303)
            self.client.force_login(guest)
            for hour in range(1, 6):                                                   # (then a wrong one an hour, as the guest, from one network)
                clock.on(55 * 60)
                self.assertContains(self.guess(2), 'Incorrect password.', msg_prefix=str(hour))
            clock.on(60)
            self.assertEqual(self.newcomer().status_code, 303)

    def test_how_it_stands_is_not_let_go_of_to_make_room_for_counts_anyone_can_add_to(self):
        from django.core.cache import caches
        self.outsider()
        tries = hosting.load()['throttle_tries']
        with Clock(), self.assertLogs(security.logins, 'WARNING'):
            for n in range(tries):
                self.guess(n)
            with mock.patch.object(caches['default'], '_max_entries', 5), mock.patch.object(caches['addresses'], '_max_entries', 5):
                for n in range(50):                                                    # (wrong logins, from as many addresses)
                    self.client_class().post('/accounts/login/', {'username': f'nobody{n}', 'password': 'x'}, REMOTE_ADDR=f'192.0.2.{n + 1}')
            self.assertContains(self.newcomer(), 'try again in 2 seconds.')

    def together(self, passwords, checking_at_once, base=0):
        """Tries at the handbook's password that come together, from a network each (links.tried, a thread each), checked
        once the test has seen how many are being checked at once (checking_at_once, and no more): what each was told."""
        let_go, lock, inside = threading.Event(), threading.Lock(), [0]
        real, answers = links.check_password, [None] * len(passwords)

        def checking(typed, hashed):
            with lock:
                inside[0] += 1
            let_go.wait(10)
            with lock:
                inside[0] -= 1
            return real(typed, hashed)

        def send(n, password):
            request = RequestFactory().post('/', {'password': password}, REMOTE_ADDR=f'198.51.{100 + (base + n) // 250}.{(base + n) % 250 + 1}')
            request.user = AnonymousUser()
            answer = links.tried(request, self.handbook, '/', self.handbook)
            answers[n] = 'let in' if answer.status_code == 303 else answer.content.decode()
        with mock.patch('inventory.links.check_password', side_effect=checking), mock.patch('inventory.links.asking', side_effect=lambda request, f, said, level: HttpResponse(said)), \
                mock.patch('inventory.links.where_said', return_value='General / HR'), mock.patch('inventory.links.paths.file_path', return_value='/'):
            threads = [threading.Thread(target=send, args=(n, password)) for n, password in enumerate(passwords)]
            for thread in threads:
                thread.start()
            until = time.monotonic() + 5
            while inside[0] < checking_at_once and time.monotonic() < until:
                threading.Event().wait(0.01)
            threading.Event().wait(0.3)                                                # (the rest come to wait, or are answered)
            self.assertEqual(inside[0], checking_at_once)
            let_go.set()
            for thread in threads:
                thread.join(15)
        return answers

    def test_tries_that_come_together_are_checked_as_they_come_and_only_a_wrong_one_counts(self):
        # (Otherwise a right password being checked would count as a wrong one for everyone else until it was done, and a
        # class typing it together after a few typos would be kept waiting, up to a minute.)
        self.outsider()
        tries = hosting.load()['throttle_tries']
        with Clock() as clock, self.assertLogs(security.logins, 'WARNING'):
            for n in range(tries - 1):                                                 # (seven typos)
                self.guess(n)
            self.assertEqual(self.together(['tulips-77'] * 10, 1), ['let in'] * 10)    # (ten together: one checked at a time, the last a wrong one away)
            answers = self.together([f'guess-{n}' for n in range(20)], 1, 100)
            self.assertEqual(answers.count('Incorrect password.'), 1)                   # (the one that was left: then slowed)
            self.assertEqual(answers.count('Too many wrong passwords for this file: try again in 2 seconds.'), 19)
            clock.on(2)
            self.assertEqual(self.together(['tulips-77'] * 10, 1), ['let in'] * 10)    # (slowed, the wait over: one at a time, every one let in)
            answers = self.together([f'guess-{n}' for n in range(20)], 1, 200)
            self.assertEqual((answers.count('Incorrect password.'), answers.count('Too many wrong passwords for this file: try again in 4 seconds.')), (1, 19))
        links._slowed.clear()
        with Clock(), self.assertLogs(security.logins, 'WARNING'):
            answers = self.together([f'guess-{n}' for n in range(20)], tries, 300)     # (from nothing: as many at once as are left, and no more)
        self.assertEqual((answers.count('Incorrect password.'), answers.count('Too many wrong passwords for this file: try again in 2 seconds.')), (tries, 20 - tries))

    def test_a_class_behind_one_address_waiting_to_be_checked_or_to_go_on_is_not_counted_against_it(self):
        # (With the checks out of the turn, a class of sixty behind one address can all come to wait at once: counted for
        # the address as each came, or kept counted until it had its turn again to go on, past forty the rest would be
        # told to wait ten minutes, none of them wrong.)
        self.outsider()
        smaller = mock.patch.object(links, 'FROM_ONE_ADDRESS', 5)                     # (an address's allowance as it was then, forty, so
        smaller.start()                                                                # that sixty are past it)
        self.addCleanup(smaller.stop)
        self.assertGreater(60, hosting.load()['throttle_tries'] * links.FROM_ONE_ADDRESS)
        go, checked, lock, answers, real = threading.Event(), [0], threading.Lock(), [None] * 60, links.check_password

        class Taken:                                                                   # (no turn to be had until the test says)
            def acquire(self, timeout=None):
                return go.wait(timeout)

            def release(self):
                pass

        def checking(typed, hashed):
            with lock:
                checked[0] += 1
            return real(typed, hashed)

        def send(n):
            request = RequestFactory().post('/', {'password': 'tulips-77'}, REMOTE_ADDR=OUTSIDE)
            request.user = AnonymousUser()
            turn = request.META[web.Turns.KEY] = web.Turn(threading.BoundedSemaphore(1), 10)
            turn.gate = Taken()
            answers[n] = links.tried(request, self.handbook, '/', self.handbook).status_code
        with mock.patch('inventory.links.check_password', side_effect=checking), mock.patch('inventory.links.asking', side_effect=lambda request, f, said, level: HttpResponse(said)):
            threads = [threading.Thread(target=send, args=(n,)) for n in range(60)]
            for thread in threads:
                thread.start()
            until = time.monotonic() + 10
            while checked[0] < 60 and time.monotonic() < until:                       # (every one checked, waiting for a turn to go on)
                threading.Event().wait(0.01)
            go.set()
            for thread in threads:
                thread.join(10)
        self.assertEqual((checked[0], answers), (60, [303] * 60))

    def test_a_password_is_checked_out_of_the_requests_turn(self):
        # (Checked within the turn, a class of a hundred opening one password link together would hold every turn while
        # the passwords were checked, and everyone else's pages would wait up to 4.5 s.)
        self.outsider()
        gate, free, real = threading.BoundedSemaphore(1), [], links.check_password

        def checking(typed, hashed):
            free.append(gate.acquire(blocking=False))                                  # (another request could have the turn meanwhile)
            if free[-1]:
                gate.release()
            return real(typed, hashed)
        for password, status in (('tulips-77', 303), ('daisies-1', 200)):
            request = RequestFactory().post('/', {'password': password}, REMOTE_ADDR=f'198.51.100.{status % 250}')
            request.user = AnonymousUser()
            turn = request.META[web.Turns.KEY] = web.Turn(gate, 1)
            with mock.patch('inventory.links.check_password', side_effect=checking), mock.patch('inventory.links.where_said', return_value='General / HR'), \
                    mock.patch('inventory.links.asking', side_effect=lambda request, f, said, level: HttpResponse(said)), \
                    self.assertLogs(security.logins, 'WARNING') if status == 200 else contextlib.nullcontext():
                answer = links.tried(request, self.handbook, '/', self.handbook)
            self.assertEqual((answer.status_code, free.pop(), turn.held), (status, True, True), password)      # (and in it again for the rest)
            turn.over()

    def test_a_link_sent_to_many_is_opened_by_many(self):
        self.outsider()
        path, tries = self.path(self.handbook), hosting.load()['throttle_tries']
        for n in range(tries * security.Login.ACROSS * 2):                             # (right ones are no wrong ones, from however many)
            self.assertEqual(self.client.post(path, {'password': 'tulips-77'}, REMOTE_ADDR=f'198.51.100.{n + 1}').status_code, 303, n)


class IPv6Tests(LinksBase):
    """An IPv6 address is counted by its /64 where a file's password tries are counted for the address, or lines put
    together for one: one home or machine is given a /64, and has 2^64 addresses to try from. A login's tries are
    counted for the address itself, and for its /64 four times as generously (security.from_where), so that one
    school's network is not held for one person on it; and a browser the login has got in with is counted by itself,
    past both."""

    def login(self, at, name='staff', password='x', browser=None):
        return (browser or self.client_class()).post('/accounts/login/', {'username': name, 'password': password}, REMOTE_ADDR=at)

    def test_a_files_password_is_counted_for_the_address_and_for_its_64_more_generously(self):
        # (Counted by its /64 alone, one address's wrong ones would shut the file to every other address of it for ten
        # minutes, the right password too; counted for one file at one address, a class's wrong ones would shut its
        # address out of that file. So an address is counted for all files together.)
        self.outsider()
        smaller = mock.patch.object(links, 'FROM_ONE_ADDRESS', 1)                     # (an address's allowance made a login's, to keep this
        smaller.start()                                                                # short: what is counted, and for whom, is the same)
        self.addCleanup(smaller.stop)
        tries = hosting.load()['throttle_tries']
        each = tries * links.FROM_ONE_ADDRESS                                          # (what one address may get wrong, all files together)
        files = [self.take(f'Form-{n}.pdf', folder=self.hr) for n in range(each * security.WIDER // tries + 1)]
        for f in files:
            self.set(f, 'password', 'tulips-77')
        post = lambda f, at, password: self.client.post(self.path(f), {'password': password}, REMOTE_ADDR=at)
        with Clock(), self.assertLogs(security.logins, 'WARNING'):
            self.assertContains(post(files[0], '2001:db8:5:5::1', 'wrong'), 'Incorrect password.')
            self.assertEqual(post(files[0], '2001:db8:5:5::1', 'tulips-77').status_code, 303)       # (a student's typo costs nothing more)
            for n in range(1, each * security.WIDER):                                  # (all the /64 may have, from four of its addresses, each within its
                self.assertContains(post(files[n // tries], f'2001:db8:5:5::{n // each + 1:x}', f'wrong-{n}'), 'Incorrect password.', msg_prefix=str(n))   # own, and each file within its tries)
            self.assertContains(post(files[-1], '2001:db8:5:5::99', 'tulips-77'), 'Too many failed attempts')       # (a fifth address of it)
            self.assertEqual(post(files[-1], '2001:db8:5:6::1', 'tulips-77').status_code, 303)                       # (another /64)

    def test_one_address_out_of_tries_at_files_leaves_the_rest_of_its_64_theirs(self):
        # (Forty, as for a login's names, would shut a school's address out of every file's password once a few classes
        # behind its router had mistyped at once. 120, as a copy starts.)
        self.outsider()
        tries = hosting.load()['throttle_tries']
        self.assertEqual(tries * links.FROM_ONE_ADDRESS, 120)
        files = [self.take(f'Form-{n}.pdf', folder=self.hr) for n in range(links.FROM_ONE_ADDRESS + 1)]
        for f in files:
            self.set(f, 'password', 'tulips-77')
        with Clock(), self.assertLogs(security.logins, 'WARNING'):
            for k, f in enumerate(files[:-1]):                                         # (all that one address may get wrong, all files together)
                for n in range(tries):
                    self.assertContains(self.client.post(self.path(f), {'password': f'wrong-{n}'}, REMOTE_ADDR='2001:db8:5:5::1'), 'Incorrect password.')
                if k == 4:                                                             # (five classes' wrong ones, which was past it once)
                    self.assertEqual(self.client.post(self.path(files[-1]), {'password': 'tulips-77'}, REMOTE_ADDR='2001:db8:5:5::1').status_code, 303)
            self.assertContains(self.client.post(self.path(files[-1]), {'password': 'tulips-77'}, REMOTE_ADDR='2001:db8:5:5::1'), 'Too many failed attempts')
            self.assertEqual(self.client.post(self.path(files[-1]), {'password': 'tulips-77'}, REMOTE_ADDR='2001:db8:5:5::99').status_code, 303)

    def test_a_login_is_counted_for_its_address_and_for_its_64_more_generously(self):
        tries = hosting.load()['throttle_tries']
        with self.assertLogs(security.logins, 'WARNING'):
            for _ in range(tries):
                self.login('2001:db8:7::1', password='wrong')
            self.assertContains(self.login('2001:db8:7::1'), 'Too many failed attempts')
            self.assertEqual(self.login('2001:db8:7::2').status_code, 302)                     # (another address of the /64: in)
            each = tries * security.Login.FROM_ONE_ADDRESS
            for n in range(each * security.WIDER - tries - 1):                                 # (up to what the /64 may have, each address within its own)
                self.login(f'2001:db8:7::{n // each + 100:x}', f'nobody{n}')
            self.assertContains(self.login('2001:db8:7::ffff'), 'Too many failed attempts')
        self.assertEqual(self.login('2001:db8:8::1').status_code, 302)                         # (another /64)
        asked = lambda at: RequestFactory().get('/', REMOTE_ADDR=at)
        self.assertEqual([security.counted_as(asked(at)) for at in ('2001:db8:7::1', '2001:db8:7:0:ffff::1', '::ffff:10.0.0.7', '10.0.0.7', 'fe80::1%eth0')],
                         ['2001:db8:7::/64', '2001:db8:7::/64', '10.0.0.7', '10.0.0.7', 'fe80::/64'])
        self.assertEqual((security.setup_counts(asked('2001:db8:7::1')), security.setup_counts(asked('::ffff:10.0.0.7'))),
                         ([('setup:2001:db8:7::1', each), ('setup-wide:2001:db8:7::/64', each * security.WIDER)], [('setup:10.0.0.7', each)]))   # (Set up your account's tries too)

    def test_a_browser_a_login_has_got_in_with_is_let_past_what_others_got_wrong_where_it_is(self):
        # (Counted by its /64, and asked about before the browser's mark, one student's wrong logins on a school's network
        # would keep every teacher on it out, in the browsers they had logged in with too.)
        teacher, student, tries = '2001:db8:5:5::99', '2001:db8:5:5::1', hosting.load()['throttle_tries']
        mine = self.client_class()
        self.assertEqual(self.login(teacher, browser=mine).status_code, 302)
        mine.post('/accounts/logout/')
        with self.assertLogs(security.logins, 'WARNING'):
            for n in range(tries * security.Login.FROM_ONE_ADDRESS + 1):
                self.login(student, f'nobody{n}')
            for _ in range(tries + 1):                                                         # (and at the teacher's name, from the teacher's address)
                self.login(teacher, password='wrong')
        self.assertContains(self.login(student), 'Too many failed attempts')
        self.assertContains(self.login(teacher), 'Too many failed attempts')                   # (a new browser there)
        self.assertEqual(self.login(teacher, browser=mine).status_code, 302)                   # (the teacher's own)
        self.assertEqual(self.login('2001:db8:5:5::98').status_code, 302)                      # (and another address of the network, in a new browser)
        school = '192.0.2.40'                                                                  # (one address for a whole school, as IPv4 behind its router)
        mine = self.client_class()
        self.assertEqual(self.login(school, browser=mine).status_code, 302)
        mine.post('/accounts/logout/')
        with self.assertLogs(security.logins, 'WARNING'):
            for n in range(tries * security.Login.FROM_ONE_ADDRESS + 1):
                self.login(school, f'nobody{n}')
        self.assertContains(self.login(school), 'Too many failed attempts')
        self.assertEqual(self.login(school, browser=mine).status_code, 302)

    def test_guests_are_counted_for_the_address_and_for_its_64_more_generously(self):
        access.set_guest(True)
        each = hosting.load()['throttle_tries'] * security.Login.GUESTS
        come = lambda at: self.client_class().post('/accounts/login/', {'guest': '1'}, REMOTE_ADDR=at)
        with self.assertLogs(security.logins, 'INFO'):
            for _ in range(each):
                self.assertEqual(come('2001:db8:9::1').status_code, 302)
            self.assertContains(come('2001:db8:9::1'), 'Too many failed attempts')
            for n in range(each * (security.WIDER - 1)):
                self.assertEqual(come(f'2001:db8:9::{n // each + 2:x}').status_code, 302, n)
            self.assertContains(come('2001:db8:9::ffff'), 'Too many failed attempts')
            self.assertEqual(come('2001:db8:a::1').status_code, 302)

    def test_downloads_by_a_link_from_one_64_are_one_line(self):
        self.outsider()
        with self.assertLogs(security.downloads, 'INFO') as logged:
            for n in range(20):
                self.got(self.client.get(self.path(self.handbook), REMOTE_ADDR=f'2001:db8:9::{n + 1:x}'))
        self.assertEqual(len(logged.output), 1)


class MainLogTests(LinksBase):
    """What anyone can bring about in the activity log without logging in: the guest's coming in and leaving put
    together for a /64, as downloads are, and past sixty lines a minute or three hundred an hour (failed logins, the
    guest, a file's wrong passwords), the rest of that minute or hour counted and said in one line. (Otherwise 85,000
    guests from as many networks would push every other line out of the log.)"""

    def come(self, at, browser=None):
        return (browser or self.client_class()).post('/accounts/login/', {'guest': '1'}, REMOTE_ADDR=at)

    def test_the_guest_from_one_64_is_one_line_in_ten_minutes_coming_in_and_one_leaving(self):
        access.set_guest(True)
        with Clock() as clock, self.assertLogs(security.logins, 'INFO') as logged:
            for n in range(20):
                browser = self.client_class()
                self.come(f'2001:db8:3::{n + 1:x}', browser)
                browser.post('/accounts/logout/', REMOTE_ADDR=f'2001:db8:3::{n + 1:x}')
            clock.on(10 * 60)
            self.come('2001:db8:3::99')
        self.assertEqual(logged.output, ['INFO:geneseeer.login:Logged in: guest (Guest) from 2001:db8:3::1',
                                         'INFO:geneseeer.login:Logged out: guest from 2001:db8:3::1',
                                         f'INFO:geneseeer.login:Logged in: guest (Guest) from 2001:db8:3::99 (19 more since {datetime.fromtimestamp(Clock.START):%H:%M})'])

    def test_past_sixty_a_minute_the_rest_are_counted_and_said_in_one_line(self):
        access.set_guest(True)
        self.set(self.handbook, 'password', 'tulips-77')
        minute = lambda clock: f'{datetime.fromtimestamp(clock.now // 60 * 60):%H:%M}'
        with Clock() as clock, self.assertLogs(security.logins, 'INFO') as logged:
            for n in range(200):                                                       # (the guest, from as many networks)
                self.come(f'2001:db8:{n + 1:x}::1')
            for n in range(80):
                self.client_class().post('/accounts/login/', {'username': f'nobody{n}', 'password': 'x'}, REMOTE_ADDR=f'198.51.100.{n + 1}')
            for n in range(5):
                self.client_class().post(self.path(self.handbook), {'password': f'guess-{n}'}, REMOTE_ADDR=f'198.51.101.{n + 1}')
            self.assertEqual(self.client_class().post('/accounts/login/', {'username': 'staff', 'password': 'x'}, REMOTE_ADDR='192.0.2.7').status_code, 302)
            first = minute(clock)
            clock.on(60)
            self.client_class().post('/accounts/login/', {'username': 'nobody', 'password': 'x'}, REMOTE_ADDR='198.51.102.1')     # (the next one says it)
            for n in range(70):
                self.come(f'2001:db9:{n + 1:x}::1')
            self.assertIsNotNone(security.by_anyone.timer)
            then = minute(clock)
            clock.on(60)
            security.by_anyone.sum_up()                                                # (as that minute ends, should nothing come after it)
        self.assertIsNone(security.by_anyone.timer)
        lines = [line.split(':', 2)[2] for line in logged.output]
        self.assertEqual(sum(line.startswith('Logged in: guest') for line in lines), 60 + 60)
        self.assertEqual(sum(line.startswith('Failed login') for line in lines), 60 + 1)
        self.assertEqual(sum(line.startswith('Wrong password for the file') for line in lines), 5)     # (each kind its own: the rest hide none of them)
        self.assertIn('Logged in: staff (Custom) from 192.0.2.7', lines)              # (a login's own, as it is)
        self.assertEqual([line for line in lines if line.startswith('And ')], [
            f'And 140 more guest logins, 20 more failed logins in the minute from {first}, too many to list each',
            f'And 10 more guest logins in the minute from {then}, too many to list each'])
        self.assertEqual(lines[lines.index(f'And 140 more guest logins, 20 more failed logins in the minute from {first}, too many to list each') + 1],
                         'Failed login for an unknown username, from 198.51.102.1')

    def test_which_login_or_file_is_guessed_at_is_always_written(self):
        # (With one allowance for every kind, spent by the guest coming in, the pause of a login name would be only a
        # count in a summary, without the name.)
        access.set_guest(True)
        self.set(self.handbook, 'password', 'tulips-77')
        tries = hosting.load()['throttle_tries']
        with Clock() as clock, self.assertLogs(security.logins, 'INFO') as logged:
            for n in range(300):                                                       # (the guest's hour, spent)
                clock.on(1)
                self.come(f'2001:db8:{n + 1:x}::1')
            for n in range(tries * security.Login.ACROSS + 1):                        # (then someone guesses at staff from many networks)
                clock.on(1)
                self.client_class().post('/accounts/login/', {'username': 'staff', 'password': f'guess-{n}'}, REMOTE_ADDR=f'198.51.100.{n + 1}')
        lines = [line.split(':', 2)[2] for line in logged.output]
        self.assertEqual((sum(line.startswith('Logged in: guest') for line in lines), sum(line.startswith('Wrong password for "staff"') for line in lines)), (300, 16))
        self.assertIn('Paused logins as "staff" in new browsers: 16 failed attempts from more than one address', lines)
        with mock.patch.object(security.ByAnyone, 'HOURLY', 0), self.assertLogs(security.logins, 'WARNING') as logged:      # (and with no allowance at all)
            for n in range(tries):
                self.client_class().post(self.path(self.handbook), {'password': f'guess-{n}'}, REMOTE_ADDR=f'198.51.101.{n + 1}')
            for n in range(tries * security.Login.ACROSS + 1):
                self.client_class().post('/accounts/login/', {'username': 'it', 'password': f'guess-{n}'}, REMOTE_ADDR=f'198.51.102.{n + 1}')
        self.assertEqual([line.split(':', 2)[2] for line in logged.output], [
            'Slowed tries at the password of the file "Handbook.pdf" (General / HR) after 8 wrong ones within an hour: each now waits up to a minute after the last wrong one',
            'Paused logins as "it" in new browsers: 16 failed attempts from more than one address'])

    def test_past_three_hundred_an_hour_the_rest_of_the_hour_is_one_line(self):
        access.set_guest(True)
        start = security._hour(Clock.START).timestamp() + 3600                       # (as an hour begins, by the clock here)
        at = lambda seconds: f'{datetime.fromtimestamp(start + seconds):%H:%M}'
        with Clock() as clock, self.assertLogs(security.logins, 'INFO') as logged:
            for n in range(10 * 70):                                                   # (seventy guests a minute for ten minutes, from as many networks)
                clock.now = start + n // 70 * 60
                self.come(f'2001:db8:{n + 1:x}::1')
            self.assertEqual(security.by_anyone.due, start + 3600)                     # (said as the hour ends, should nothing come after it)
            clock.now = start + 3600 + 5
            security.by_anyone.sum_up()
            self.assertIsNone(security.by_anyone.timer)
            for n in range(301):                                                       # (the next hour, a minute at a time: and the server stops)
                clock.now = start + 3600 + n // 60 * 60
                self.come(f'2001:db9:{n + 1:x}::1')
            security.by_anyone.sum_up(stopping=True)
        lines = [line.split(':', 2)[2] for line in logged.output]
        self.assertEqual(sum(line.startswith('Logged in: guest') for line in lines), 600)
        self.assertEqual([line for line in lines if line.startswith('And ')],
                         [f'And 10 more guest logins in the minute from {at(m * 60)}, too many to list each' for m in range(4)]
                         + [f'And 360 more guest logins in the hour from {at(0)}, too many to list each',
                            f'And 1 more guest login in the hour from {at(3600)}, too many to list each'])


class NetworkTests(LinksBase):
    def setUp(self):
        super().setUp()
        self.set(self.handbook, 'public', inside=True)

    def test_in_the_network_only_from_inside_it(self):
        self.outsider()
        path = self.path(self.handbook)
        self.assertEqual(self.client.get(path, REMOTE_ADDR=OUTSIDE)['Location'], self.ordinary(path))
        for at in (INSIDE, '172.20.0.4', '192.168.1.9', '127.0.0.1', '::1', 'fd00::5', 'fe80::1', '::ffff:10.0.0.7'):
            self.assertTrue(self.gave(self.client.get(path, REMOTE_ADDR=at), self.handbook), at)
        for at in ('198.51.100.7', '2001:db8::7', '100.64.0.9'):           # (a public range, whatever network the machine is on, and a provider's shared one)
            self.assertEqual(self.client.get(path, REMOTE_ADDR=at).status_code, 302, at)
        self.set(self.handbook, 'password', 'tulips-77', inside=True)
        self.assertEqual(self.client.get(path, REMOTE_ADDR=OUTSIDE).status_code, 302)
        self.assertContains(self.client.get(path, REMOTE_ADDR=INSIDE), 'needs a password')
        self.client.force_login(self.viewer)                      # (a login that may see it: from inside, as anyone; from outside, why not)
        self.set(self.handbook, 'public', inside=True)
        self.assertTrue(self.gave(self.client.get(path, REMOTE_ADDR=INSIDE), self.handbook))
        r = self.client.get(path, REMOTE_ADDR=OUTSIDE)
        self.assertEqual((r.status_code, r.streaming), (404, False))
        self.assertContains(r, '<b>Handbook.pdf</b> is available inside the network only.', status_code=404)

    def test_a_collections_default_and_a_files_own_say(self):
        self.set(self.handbook, '')
        hosting.save({'inside_general': True})
        self.outsider()
        path = self.path(self.handbook)
        self.assertEqual(self.client.get(path, REMOTE_ADDR=OUTSIDE).status_code, 302)
        self.set(self.handbook, '', inside=False)
        self.assertTrue(self.gave(self.client.get(path, REMOTE_ADDR=OUTSIDE), self.handbook))

    def test_a_visitor_a_proxy_passed_on_without_saying_who_is_not_inside(self):
        got = {}
        web.ProxyInFront(lambda environ, start: got.update(environ) or [], '127.0.0.1')({'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_FORWARDED_PROTO': 'https'}, None)
        self.assertEqual((got['REMOTE_ADDR'], got.get('geneseeer.unnamed')), ('127.0.0.1', True))
        got.clear()
        web.ProxyInFront(lambda environ, start: got.update(environ) or [], '127.0.0.1')({'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_FORWARDED_FOR': OUTSIDE}, None)
        self.assertEqual((got['REMOTE_ADDR'], got.get('geneseeer.unnamed')), (OUTSIDE, None))
        self.outsider()
        r = self.client.get(self.path(self.handbook), REMOTE_ADDR='127.0.0.1', **{'geneseeer.unnamed': True})
        self.assertEqual(r.status_code, 302)

    def test_a_proxys_headers_from_one_not_entered_are_no_sign_of_being_inside(self):
        # (A proxy on another machine, not entered as the Proxy address, has its X-Forwarded-For thrown away, rightly:
        # every visitor it passes on is then outside, not taken for the proxy, inside.)
        got = {}
        web.ProxyInFront(lambda environ, start: got.update(environ) or [], '127.0.0.1')({'REMOTE_ADDR': '10.0.0.5', 'HTTP_X_FORWARDED_FOR': OUTSIDE, 'HTTP_X_FORWARDED_PROTO': 'http'}, None)
        self.assertEqual((got['REMOTE_ADDR'], got.get('geneseeer.unnamed'), 'HTTP_X_FORWARDED_FOR' in got), ('10.0.0.5', True, False))
        self.outsider()
        self.assertEqual(self.client.get(self.path(self.handbook), REMOTE_ADDR=got['REMOTE_ADDR'], **{'geneseeer.unnamed': True}).status_code, 302)
        got.clear()
        web.ProxyInFront(lambda environ, start: got.update(environ) or [], '127.0.0.1')({'REMOTE_ADDR': '10.0.0.5'}, None)        # (a browser in the network, no proxy)
        self.assertEqual((got['REMOTE_ADDR'], got.get('geneseeer.unnamed')), ('10.0.0.5', None))

    def test_settings_says_where_this_browser_is(self):
        self.client.force_login(self.it)
        page = self.client.get('/settings/', REMOTE_ADDR=OUTSIDE).content.decode()
        self.assertIn('<span class="tag">You are outside</span>', page)
        self.assertIn(f'<span class="mono">{OUTSIDE}</span></p>', page)
        self.assertIn('<span class="tag good">You are inside</span>', self.client.get('/settings/', REMOTE_ADDR=INSIDE).content.decode())


class ShareTests(LinksBase):
    def setUp(self):
        super().setUp()
        self.jane_login = self.email_login(self.jane)
        Role.objects.filter(key='email').update(own_files=True)

    def share(self, f, user=None):
        self.client.force_login(user or self.jane_login)
        return self.client.post(f'/api/files/{f.pk}/share/', headers=FETCH)

    def test_the_owner_shares_one_of_their_own_in_one_step(self):
        self.client.force_login(self.jane_login)
        page = self.client.get(paths.place_path('person', self.jane.pk, paths.Known())).content.decode()
        self.assertIn(f'data-share="/api/files/{self.notes.pk}/share/"', page)
        with self.assertLogs(security.changes, 'INFO') as logged:
            r = self.share(self.notes)
        self.assertEqual(r.json(), {'ok': True, 'said': 'Link copied. Anyone with the link can download it.'})
        self.assertEqual(logged.output, ['INFO:geneseeer.change:jdoe@school.example shared "notes.pdf" (Jane Doe): Anyone with the link can download it.'])
        self.assertContains(self.client.get(paths.place_path('person', self.jane.pk, paths.Known())), 'Shared notes.pdf. Anyone with the link can download it.')       # (the page drawn again says it)
        self.outsider()
        self.assertTrue(self.gave(self.client.get(self.path(self.notes)), self.notes))
        self.client.force_login(self.jane_login)
        page = self.client.get(paths.place_path('person', self.jane.pk, paths.Known())).content.decode()
        self.assertNotIn('data-share', page)                       # (public now: its link is copied)
        self.assertEqual(self.share(self.notes).status_code, 404)

    def test_nobody_shares_what_is_not_their_own(self):
        _, keeper = self.role('Keepers', downloads='edit')
        self.set(self.handbook, 'signed')
        for user, f in ((keeper, self.handbook), (self.it, self.notes), (self.jane_login, self.handbook)):
            r = self.share(f, user)
            self.assertEqual((r.status_code, r.json()['ok']), (404, False), (user.username, f.filename))
        self.notes.refresh_from_db()
        self.assertEqual(self.notes.access, '')
        self.outsider()
        self.assertEqual(self.client.post(f'/api/files/{self.notes.pk}/share/').status_code, 302)


class ActivityTests(LinksBase):
    def test_a_download_by_a_link_says_the_file_its_place_and_the_address_in_a_log_of_its_own(self):
        self.outsider()
        with self.assertLogs(security.downloads, 'INFO') as logged, self.assertNoLogs(security.log, 'INFO'):          # (never the activity log's own: see below)
            self.got(self.client.get(self.path(self.handbook), REMOTE_ADDR=OUTSIDE))
            self.got(self.client.get(self.path(self.trip), REMOTE_ADDR=OUTSIDE))
        self.assertEqual(logged.output, [f'INFO:geneseeer.download:Someone not logged in downloaded "Handbook.pdf" (General / HR) by its link, from {OUTSIDE}',
                                         f'INFO:geneseeer.download:Someone not logged in downloaded "Trip.pdf" (Northgate) by its link, from {OUTSIDE}'])
        with self.assertNoLogs(security.downloads, 'INFO'):
            self.client.head(self.path(self.handbook))
        self.client.force_login(self.viewer)
        with self.assertLogs(security.downloads, 'INFO') as logged, self.assertNoLogs(security.log, 'INFO'):
            self.got(self.client.get(self.path(self.handbook)))
        self.assertEqual(logged.output, ['INFO:geneseeer.download:staff downloaded "Handbook.pdf"'])          # (a login's, in the same log)

    def test_downloads_as_a_login_or_as_the_guest_never_push_out_the_activity_log(self):
        # (Otherwise eighty thousand downloads as the guest, whom anyone can be, would roll every login, pause and change
        # out of the activity log.)
        Role.objects.filter(key='guest').update(downloads='view')
        self.client.force_login(access.set_guest(True))
        with self.assertLogs(security.downloads, 'INFO') as logged, self.assertNoLogs(security.log, 'INFO'):
            for n in range(30):
                self.got(self.client.get(self.path(self.handbook), REMOTE_ADDR=OUTSIDE))          # (the guest: counted by the address it comes from)
            self.got(self.client.get(self.path(self.handbook), REMOTE_ADDR=INSIDE))
        self.assertEqual(logged.output, ['INFO:geneseeer.download:A guest downloaded "Handbook.pdf"'] * 2)
        self.client.force_login(self.viewer)
        with self.assertLogs(security.downloads, 'INFO') as logged:
            for at in (OUTSIDE, INSIDE, '198.51.100.3'):                                  # (a login: counted as itself, wherever it is)
                self.got(self.client.get(self.path(self.handbook), REMOTE_ADDR=at))
        self.assertEqual(len(logged.output), 1)

    def test_the_same_file_from_the_same_address_is_one_line_in_ten_minutes_with_how_many_more(self):
        # (Otherwise one public link, taken over and over, would fill the activity log and push out every login and
        # change in it.)
        self.outsider()
        path, now = self.path(self.handbook), time.time()
        with mock.patch('inventory.security.time.time', return_value=now), self.assertLogs(security.downloads, 'INFO') as logged:
            for _ in range(50):
                self.got(self.client.get(path, REMOTE_ADDR=OUTSIDE))
            self.got(self.client.get(path, REMOTE_ADDR=INSIDE))                       # (another address: a line of its own)
        self.assertEqual(len(logged.output), 2)
        with mock.patch('inventory.security.time.time', return_value=now + security.AGAIN), self.assertLogs(security.downloads, 'INFO') as logged:
            self.got(self.client.get(path, REMOTE_ADDR=OUTSIDE))
        from datetime import datetime
        self.assertEqual(logged.output, [f'INFO:geneseeer.download:Someone not logged in downloaded "Handbook.pdf" (General / HR) by its link, from {OUTSIDE} '
                                         f'(49 more since {datetime.fromtimestamp(now):%H:%M})'])

    def test_activity_lists_the_downloads_log_with_the_activity_log_and_apart_by_its_type(self):
        (hosting.DATA / 'geneseeer.log').write_text('2026-11-22 10:00:00 [login] Logged in: it (Admin) from 10.0.0.2\n2026-11-22 10:02:00 [change] it changed downloads: x\n')
        (hosting.DATA / 'downloads.log').write_text('2026-11-22 10:01:00 [download] Someone not logged in downloaded "Handbook.pdf" (General / HR) by its link, from 203.0.113.5\n')
        (hosting.DATA / 'downloads.log.1').write_text('2026-11-22 09:59:00 [download] Someone not logged in downloaded "Trip.pdf" (Northgate) by its link, from 203.0.113.6\n')
        self.client.force_login(self.it)
        page = self.client.get('/settings/activity/')
        self.assertEqual([(l['kind'], l['text'][:20]) for l in page.context['lines']],
                         [('change', 'it changed downloads'), ('download', 'Someone not logged i'), ('login', 'Logged in: it (Admin'), ('download', 'Someone not logged i')])
        self.assertContains(page, '>Downloads</a>')                                      # (an event type of its own)
        self.assertEqual([l['text'][-11:] for l in self.client.get('/settings/activity/?kind=download').context['lines']], ['203.0.113.5', '203.0.113.6'])
        import zipfile
        with zipfile.ZipFile(io.BytesIO(b''.join(self.client.get('/settings/activity/?download').streaming_content))) as z:
            self.assertEqual(sorted(z.namelist()), ['downloads.log', 'downloads.log.1', 'geneseeer.log'])

    def test_a_change_of_access_says_who_what_and_what_it_is_now(self):
        with self.assertLogs(security.changes, 'INFO') as logged:
            self.save(self.it, '/downloads/HR/', **{f'f{self.handbook.pk}-access': 'signed'})
        self.assertEqual(logged.output, ['INFO:geneseeer.change:it changed downloads: Changed who can download Handbook.pdf: Signed in.'])


class DefaultsTests(LinksBase):
    def users(self, **fields):
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        return self.client.post('/settings/', fields, headers=FETCH).json()

    def test_settings_shows_each_default_and_how_many_follow_it(self):
        self.set(self.trip, 'signed')
        self.client.force_login(self.it)
        rows = {d['key']: d for d in self.client.get('/settings/').context['file_access']}
        self.assertEqual({key: (d['value'], d['inside'], d['follow'], d['own']) for key, d in rows.items()},
                         {'access_general': ('public', False, 1, 0), 'access_buildings': ('public', False, 1, 1), 'access_gear': ('signed', False, 2, 0), 'access_own': ('signed', False, 1, 0)})
        self.assertEqual([at for at, *_ in rows['access_own']['choices']], ['public', 'signed'])          # (one's own files are never the admins' alone by default)

    def test_a_change_says_how_many_files_it_changes_and_takes_the_password(self):
        self.take('Second.pdf', folder=self.hr)
        said = self.users(access_general='signed')
        self.assertEqual(said, {'ok': False, 'password': True, 'message': 'Enter your password to change who can download files by default: General files, Signed in (2 files change).'})
        self.assertEqual(hosting.load()['access_general'], 'public')
        with self.assertLogs(security.changes, 'INFO') as logged:
            self.assertTrue(self.users(access_general='signed', **{'confirm-password': 'x'})['ok'])
        self.assertEqual(hosting.load()['access_general'], 'signed')
        self.assertIn('Changed who can download files by default: General files, Signed in (2 files change).', logged.output[-1])
        said = self.users(access_buildings='public', inside_buildings='on', **{'confirm-password': 'x'})
        self.assertTrue(said['ok'])
        self.assertEqual(hosting.load()['inside_buildings'], True)
        self.assertFalse(self.users(access_own='admins', **{'confirm-password': 'x'})['ok'])            # (never offered, and refused)

    def test_a_managers_page_offers_the_default_as_it_now_is(self):
        hosting.save({'access_general': 'signed'})
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
        self.assertIn('<option value="" selected>Default (Signed in)</option>', page)


class RenamingTests(LinksBase):
    def test_renaming_or_moving_one_anyone_may_open_by_its_link_is_said_first(self):
        signed = self.take('Signed.pdf', folder=self.hr)
        self.set(signed, 'signed')
        Folder.objects.create(name='Forms', parent=self.hr)          # (a folder in it that holds no file with a link)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/HR/').content.decode()
        warns = 'Handbook.pdf can be downloaded by its link: renamed or moved, it has a new link, and the old one stops working.'
        self.assertEqual(page.count(f'data-warns="{warns}"'), 2)          # (its name and its In box)
        self.assertNotIn('Signed.pdf can be downloaded', page)
        self.assertIn('data-warns-title="Change links?"', page)
        top = self.client.get('/downloads/').content.decode()
        self.assertEqual(top.count('data-warns="HR holds 1 file that can be downloaded by its link: renamed or moved, it has a new link, and the old one stops working."'), 2)
        self.assertNotIn('Forms holds', top)
        level = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
        self.assertEqual(level.count(f'data-warns="{warns}"'), 2)
        old = self.path(self.handbook)
        self.assertTrue(self.save(self.it, '/downloads/HR/', **{f'f{self.handbook.pk}-name': 'Staff handbook', f'f{self.handbook.pk}-in': 'HR / Forms'})['ok'])
        self.handbook.refresh_from_db()
        self.outsider()
        self.assertEqual((self.client.get(old).status_code, self.path(self.handbook)), (302, '/downloads/HR/Forms/Staff%20handbook.pdf'))
        r = self.client.get(self.path(self.handbook))
        self.assertEqual((r.status_code, self.got(r)), (200, b'bytes of Handbook.pdf'))
