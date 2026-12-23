"""Who may see what, and how it is sent: headers, compression and pictures, guests, and sections kept to admins."""
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from inventory.models import Building, Device, DeviceType, Drop, Person, Room, SwitchPort
from .base import Base, PeopleBase, cookie, picture


class SecurityTests(Base):
    def test_headers_and_private_images(self):
        r = self.client.get('/accounts/login/')
        self.assertIn("script-src 'self'", r['Content-Security-Policy'])
        self.assertEqual(r['X-Frame-Options'], 'DENY')
        self.assertEqual(self.client.get('/media/underlays/x.png').status_code, 302)      # sent to the login page
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/media/underlays/nope.png').status_code, 404)
        from inventory.models import Product
        folder = Path(settings.MEDIA_ROOT) / 'models'
        folder.mkdir(parents=True)
        (folder / 'x.png').write_bytes(b'png')
        Product.objects.create(name='AP-515', picture='models/x.png')
        # Kept by this browser only, and for good: a picture never changes under its address.
        self.assertEqual(self.client.get('/media/models/x.png')['Cache-Control'], 'private, max-age=31536000, immutable')
        self.assertIn(self.client.get('/media/../db.sqlite3').status_code, (400, 404))   # no climbing out of the folder
        self.assertEqual(self.client.get('/inventory/?building=x%27&kind=--&where=zz&switch=q').status_code, 200)   # junk filters are ignored

    def test_text_is_sent_compressed_and_files_to_download_are_not(self):
        self.client.force_login(self.it)
        Device.objects.create(floor=self.floor, type=self.ap, name='AP-1', x=1, y=1)
        asked = {'HTTP_ACCEPT_ENCODING': 'gzip'}
        for path in ('/', f'/api/floors/{self.floor.id}/', '/inventory/?view=list', '/static/inventory/map.js'):
            self.assertEqual(self.client.get(path, **asked).get('Content-Encoding'), 'gzip', path)
        self.assertIsNone(self.client.get('/inventory/?export=xlsx', **asked).get('Content-Encoding'))
        self.assertIsNone(self.client.get(f'/api/floors/{self.floor.id}/').get('Content-Encoding'))        # only when the browser can take it

    def test_the_drawing_library_is_sent_only_to_a_login_that_may_change_the_map(self):
        # (Nobody else draws or reshapes a room: 73 KB less in the map's first visit, of 287 KB of script to read.)
        library, its_styles, the_maps = b'vendor/leaflet-geoman.js', b'vendor/leaflet-geoman.css', b'vendor/leaflet.css'
        self.client.force_login(self.viewer)
        page = self.client.get('/').content
        self.assertNotIn(library, page)
        self.assertNotIn(its_styles, page)
        self.assertIn(the_maps, page)                       # (the map library's own styles are everyone's)
        self.staff_may(device_files='edit')                 # (Edit is offered on the map then, for a device's files: still no rooms to draw)
        page = self.client.get('/').content
        self.assertIn(b'id="editmode"', page)
        self.assertNotIn(library, page)
        self.staff_may(map='edit')
        page = self.client.get('/').content
        self.assertIn(library, page)
        self.assertIn(its_styles, page)
        self.client.force_login(self.it)
        self.assertIn(library, self.client.get('/').content)
        # Each stylesheet brought in is one the server has, at the address the page gives it.
        for address in re.findall(rb'@import url\("([^"]+)"\)', page):
            self.assertEqual(self.client.get(address.decode()).status_code, 200, address)

    def test_a_script_is_compressed_once_and_one_the_browser_has_is_not_sent_again(self):
        import gzip
        from unittest import mock

        from django.contrib.staticfiles import finders

        from inventory import security
        asked, path, as_it_is = {'HTTP_ACCEPT_ENCODING': 'gzip'}, '/static/ui/ui.js', Path(finders.find('ui/ui.js')).read_bytes()
        security.Compress.KEPT.clear()
        first = self.client.get(path, **asked)
        small = b''.join(first.streaming_content)
        self.assertEqual(gzip.decompress(small), as_it_is)
        self.assertEqual((first['Content-Encoding'], first['Content-Length']), ('gzip', str(len(small))))
        self.assertIn('Accept-Encoding', first['Vary'])
        self.assertEqual(len(security.Compress.KEPT), 1)
        with mock.patch.object(security.gzip, 'compress', side_effect=AssertionError('compressed a second time')):
            self.assertEqual(b''.join(self.client.get(path, **asked).streaming_content), small)
        # A browser that has it, and asks whether it is still the one, is told that it is and sent nothing: it asks
        # by the mark the compressed answer carried.
        self.assertTrue(first['ETag'].startswith('W/"'), first['ETag'])
        unchanged = self.client.get(path, HTTP_IF_NONE_MATCH=first['ETag'], **asked)
        self.assertEqual((unchanged.status_code, b''.join(unchanged.streaming_content)), (304, b''))
        # One that cannot take it compressed is sent it as it is, and nothing more is kept for that.
        plain = self.client.get(path)
        self.assertEqual((plain.get('Content-Encoding'), b''.join(plain.streaming_content)), (None, as_it_is))
        self.assertEqual(len(security.Compress.KEPT), 1)

    def test_only_a_script_sent_whole_is_kept_compressed(self):
        """What is kept goes to everyone who asks after, so nothing is kept but the whole file. An answer with no
        body (HEAD: what a monitoring tool asks with), asked before anyone had asked for the script, was kept as the
        script: 20 bytes that unpack to nothing, sent to every browser from then on, until the server was restarted.
        (Found before it was released.)"""
        import gzip

        from django.contrib.staticfiles import finders

        from inventory import security
        asked, path, as_it_is = {'HTTP_ACCEPT_ENCODING': 'gzip'}, '/static/ui/ui.js', Path(finders.find('ui/ui.js')).read_bytes()
        whole = lambda: gzip.decompress(b''.join(self.client.get(path, **asked).streaming_content))
        security.Compress.KEPT.clear()
        b''.join(self.client.head(path, **asked).streaming_content)
        self.assertEqual(security.Compress.KEPT, {})
        self.assertEqual(whole(), as_it_is)
        # Nor a part of it (a browser never asks for a part of a script; anything else may).
        security.Compress.KEPT.clear()
        part = self.client.get(path, HTTP_RANGE='bytes=0-9', **asked)
        b''.join(part.streaming_content)
        self.assertEqual(security.Compress.KEPT, {})
        self.assertEqual(whole(), as_it_is)
        # Nor an answer that is not as long as it says the file is, whatever made it so: it goes out as it came.
        from unittest import mock
        from whitenoise.responders import StaticFile
        really = StaticFile.get_response

        def cut_short(self, method, headers):
            response = really(self, method, headers)
            response.file = type('Cut', (), {'read': lambda self, n=-1: b'', 'close': lambda self: None})() if response.file else None
            return response
        security.Compress.KEPT.clear()
        with mock.patch.object(StaticFile, 'get_response', cut_short):
            short = self.client.get(path, **asked)
            self.assertEqual(gzip.decompress(b''.join(short.streaming_content)), b'')
        self.assertEqual(security.Compress.KEPT, {})
        # Nor anything where the files are being worked on (`geneseeer dev`): there each is compressed as it is asked for.
        with self.settings(WHITENOISE_AUTOREFRESH=True):
            self.assertEqual(whole(), as_it_is)
        self.assertEqual(security.Compress.KEPT, {})
        self.assertEqual(whole(), as_it_is)
        self.assertEqual(len(security.Compress.KEPT), 1)

    def test_a_part_of_a_script_goes_out_as_it_is_and_not_changed_carries_the_mark_it_was_asked_by(self):
        """A part of a file says which bytes of the file it is: compressed, it would be those bytes of nothing a
        browser could put together (1.1.0 sent it so). And the answer "not changed" says so of the copy the browser
        named: by the same mark, and for the same way of sending it."""
        from django.contrib.staticfiles import finders
        asked, path, as_it_is = {'HTTP_ACCEPT_ENCODING': 'gzip'}, '/static/ui/ui.js', Path(finders.find('ui/ui.js')).read_bytes()
        part = self.client.get(path, HTTP_RANGE='bytes=10-29', **asked)
        self.assertEqual((part.status_code, part.get('Content-Encoding'), part['Content-Range']), (206, None, f'bytes 10-29/{len(as_it_is)}'))
        self.assertEqual((b''.join(part.streaming_content), part['Content-Length']), (as_it_is[10:30], '20'))
        whole = self.client.get(path, **asked)
        unchanged = self.client.get(path, HTTP_IF_NONE_MATCH=whole['ETag'], **asked)
        self.assertEqual((unchanged.status_code, unchanged['ETag']), (304, whole['ETag']))
        self.assertIn('Accept-Encoding', unchanged['Vary'])
        # (Asked by the mark of the file as it is, it is answered by that one.)
        strong = whole['ETag'].removeprefix('W/')
        self.assertEqual(self.client.get(path, HTTP_IF_NONE_MATCH=strong, **asked)['ETag'], strong)

    def test_an_address_under_static_that_is_no_file_is_answered_at_once(self):
        """The app's scripts and styles wait for no turn (config/web.py: Turns), so nothing under their address may
        be work: an address there that is no file was a whole page (the frame, the login looked up, ten questions of
        the database), which anyone could have asked for a hundred at a time, past the turns. (Found in review, before
        it was released.)"""
        from config import web
        self.assertTrue(web.Turns(None).long({'PATH_INFO': '/static/nothing/here.js'}, 0))
        for who in (None, self.viewer, self.it):
            if who:
                self.client.force_login(who)
            for ask in (self.client.get, self.client.head, self.client.post):
                with self.assertNumQueries(0):
                    answer = ask('/static/nothing/here.js')
                self.assertEqual((answer.status_code, answer['Content-Type'], len(answer.content) < 100), (404, 'text/plain', True), answer.content[:200])
                self.assertIn("script-src 'self'", answer['Content-Security-Policy'])
                self.assertEqual(answer.cookies, {})
        self.assertEqual(self.client.get('/static/ui/ui.js').status_code, 200)             # (and a file there is still a file)
        self.assertEqual(self.client.get('/staticky/').status_code, 404)                   # (an address that only begins alike is the app's own to refuse, as ever)
        self.assertIn(b'<html', self.client.get('/staticky/').content)

    def test_nothing_in_the_head_is_text_so_all_of_it_stays_in_the_head(self):
        """Text in the head (a template comment carried over two lines is printed, not left out) ends the head where
        it stands: the browser draws it at the top of the page, and what follows falls into the page. The paint hold
        and the stylesheets after it are then no longer in the head, and the map's frame is laid out a row lower."""
        from html.parser import HTMLParser

        class Head(HTMLParser):
            def __init__(self):
                super().__init__()
                self.open, self.text, self.head, self.done = [], [], False, False

            def handle_starttag(self, tag, attrs):
                self.head = self.head or tag == 'head'
                if tag in ('title', 'script', 'style'):
                    self.open.append(tag)

            def handle_endtag(self, tag):
                self.done = self.done or tag == 'head'
                if self.open and self.open[-1] == tag:
                    self.open.pop()

            def handle_data(self, data):
                if self.head and not self.done and not self.open and data.strip():
                    self.text.append(data.strip()[:60])

        self.client.force_login(self.it)
        for address in ('/', '/inventory/', '/settings/buildings/', '/accounts/login/'):
            if address == '/accounts/login/':
                self.client.logout()
            page = self.client.get(address).content.decode()
            head = Head()
            head.feed(page)
            self.assertTrue(head.head and head.done, address)
            self.assertEqual(head.text, [], f'{address}: text in the head')
            self.assertIn('rel="expect"', page.partition('</head>')[0], address)

    def test_a_script_is_kept_for_a_year_under_an_address_that_changes_with_it(self):
        self.client.force_login(self.it)
        addresses = re.findall(r'(?:src|href)="(/static/[^"]+)"', self.client.get('/').content.decode())
        self.assertGreater(len(addresses), 8)
        for address in addresses:                       # every one carries a fingerprint of its contents
            if address.endswith('.woff2'):              # (but the typeface asked for at once, by the very address tokens.css gives it: it never changes)
                continue
            self.assertRegex(address, r'\?v=[0-9a-f]{10}$')
        script = self.client.get(next(a for a in addresses if 'map.js' in a))
        self.assertIn('max-age=31536000', script['Cache-Control'])
        self.assertIn('no-cache', self.client.get('/')['Cache-Control'])                # pages themselves are always asked for afresh

    def test_login_slows_down_guessing(self):
        from django.core.cache import cache
        cache.clear()
        for _ in range(8):
            self.assertContains(self.client.post('/accounts/login/', {'username': 'it', 'password': 'wrong'}), 'Incorrect username or password')
        blocked = self.client.post('/accounts/login/', {'username': 'it', 'password': 'x'})      # even the right one waits now
        self.assertContains(blocked, 'Too many failed attempts')
        self.assertNotIn('_auth_user_id', self.client.session)
        other = self.client.post('/accounts/login/', {'username': 'staff', 'password': 'x'})     # other logins are unaffected
        self.assertEqual(other.status_code, 302)
        cache.clear()

    def test_one_address_cannot_work_through_login_names_either(self):
        from django.core.cache import cache
        cache.clear()
        for n in range(40):                             # five times what one login is allowed, whatever the names
            self.assertContains(self.client.post('/accounts/login/', {'username': f'name{n}', 'password': 'wrong'}), 'Incorrect username or password')
        self.assertContains(self.client.post('/accounts/login/', {'username': 'staff', 'password': 'x'}), 'Too many failed attempts')
        elsewhere = self.client.post('/accounts/login/', {'username': 'staff', 'password': 'x'}, REMOTE_ADDR='10.20.0.9')
        self.assertEqual(elsewhere.status_code, 302)                                             # another machine is unaffected
        cache.clear()

    def test_the_pause_is_not_dodged_by_respelling_the_name_or_by_inventing_names(self):
        from django.core.cache import cache
        wrong = lambda name: self.client.post('/accounts/login/', {'username': name, 'password': 'wrong'})
        for _ in range(8):
            wrong('staff')
        self.assertContains(self.client.post('/accounts/login/', {'username': 'ｓtaff', 'password': 'x'}), 'Too many failed attempts')    # the same name in full-width letters
        self.assertContains(self.client.post('/accounts/login/', {'username': 'STAFF', 'password': 'x'}), 'Too many failed attempts')
        for n in range(40):
            wrong(f'made-up-{n}')
        counted = len(cache._cache)
        for n in range(50):                             # the address is out of tries: nothing more is counted on its account
            self.assertContains(wrong(f'another-{n}'), 'Too many failed attempts')
        self.assertEqual(len(cache._cache), counted)

    def test_one_login_name_guessed_at_from_many_addresses_is_paused_but_not_in_a_browser_it_has_used(self):
        from django.core.cache import cache
        cache.clear()
        mine = self.client_class()                      # the staff member's own browser, which has logged in before
        self.assertEqual(mine.post('/accounts/login/', {'username': 'staff', 'password': 'x'}, REMOTE_ADDR='10.1.0.1').status_code, 302)
        mine.post('/accounts/logout/')
        guess = lambda n, password='wrong', browser=None: (browser or self.client_class()).post('/accounts/login/', {'username': 'staff', 'password': password}, REMOTE_ADDR=f'198.51.100.{n}')
        with self.assertLogs('geneseeer.login', 'WARNING') as logged:
            for n in range(16):                         # twice what one address may get wrong, from as many addresses
                self.assertContains(guess(n), 'Incorrect username or password')
            self.assertContains(guess(16, 'x'), 'Too many failed attempts for this username')          # even the right password, from a browser it has not used
        self.assertIn('Paused logins as "staff"', ' '.join(logged.output))
        self.assertEqual(guess(17, 'x', mine).status_code, 302)                                         # its own still gets in, from anywhere
        forged = self.client_class()
        from inventory.security import known_as
        forged.cookies[known_as('staff')] = 'eyJuYW1lIjoic3RhZmYiLCJtYXJrIjoiMDAifQ:forged:signature'
        self.assertContains(guess(18, 'x', forged), 'Too many failed attempts for this username')             # (a mark it was not given counts for nothing)
        from django.test import RequestFactory
        from inventory.security import Login
        asked = RequestFactory().post('/accounts/login/')
        asked.COOKIES[known_as('it')] = mine.cookies[known_as('staff')].value                            # (nor does one given to another name)
        self.assertEqual((Login()._known(asked, 'it'), bool(Login()._known(type('R', (), {'COOKIES': mine.cookies and {known_as('staff'): mine.cookies[known_as('staff')].value}})(), 'staff'))), ('', True))
        cache.clear()

    def test_a_browser_is_known_only_with_the_password_it_got_in_with(self):
        """A password someone else had is changed: the browser they got in with is a new one again, counted with
        every other the name has not used."""
        from django.core.cache import cache

        from inventory.security import Login, known_as
        cache.clear()
        theirs = self.client_class()
        self.assertEqual(theirs.post('/accounts/login/', {'username': 'staff', 'password': 'x'}).status_code, 302)
        asked = type('R', (), {'COOKIES': {known_as('staff'): theirs.cookies[known_as('staff')].value}})()
        self.assertTrue(Login()._known(asked, 'staff'))
        staff = get_user_model().objects.get(username='staff')
        staff.set_password('Changed-After-It-Was-Known')
        staff.save()
        self.assertEqual(Login()._known(asked, 'staff'), '')
        cache.clear()

    def test_ones_own_password_changed_in_a_browser_keeps_that_one_known_and_no_other(self):
        """Every login with a password the app made changes it at once: the browser it did that in is still its own
        (else a guessing at its name from elsewhere would keep the owner out), and one that had the old one is not."""
        from django.core.cache import cache

        from inventory.security import Login, known_as
        cache.clear()
        mine, theirs = self.client_class(), self.client_class()
        for browser in (mine, theirs):
            self.assertEqual(browser.post('/accounts/login/', {'username': 'staff', 'password': 'x'}).status_code, 302)
        changed = mine.post('/accounts/password/', {'confirm-password': 'x', 'password1': 'Staff-Chose-This-26', 'password2': 'Staff-Chose-This-26'})
        self.assertEqual(changed.status_code, 302)
        self.assertEqual(changed.cookies[known_as('staff')]['path'], '/accounts/login/')
        known = lambda browser: Login()._known(type('R', (), {'COOKIES': {known_as('staff'): browser.cookies[known_as('staff')].value}})(), 'staff')
        self.assertTrue(known(mine))
        self.assertEqual(known(theirs), '')
        cache.clear()

    def test_a_mark_is_not_good_for_another_login_given_its_name_since(self):
        from django.core.cache import cache

        from inventory.security import Login, known_as
        cache.clear()
        theirs = self.client_class()
        self.assertEqual(theirs.post('/accounts/login/', {'username': 'staff', 'password': 'x'}).status_code, 302)
        asked = type('R', (), {'COOKIES': {known_as('staff'): theirs.cookies[known_as('staff')].value}})()
        get_user_model().objects.filter(username='staff').update(username='staff-before')
        get_user_model().objects.create_user('staff', password='Someone-Else-Now-26')
        self.assertEqual(Login()._known(asked, 'staff'), '')
        cache.clear()

    def test_a_browser_a_login_has_used_is_counted_by_itself_as_one_address_is(self):
        from django.core.cache import cache
        cache.clear()
        mine = self.client_class()
        self.assertEqual(mine.post('/accounts/login/', {'username': 'staff', 'password': 'x'}).status_code, 302)
        mine.post('/accounts/logout/')
        for n in range(8):                              # from a new address each time: still one browser
            self.assertContains(mine.post('/accounts/login/', {'username': 'staff', 'password': 'wrong'}, REMOTE_ADDR=f'203.0.113.{n}'), 'Incorrect username or password')
        self.assertContains(mine.post('/accounts/login/', {'username': 'staff', 'password': 'x'}, REMOTE_ADDR='203.0.113.99'), 'Too many failed attempts. Wait')
        cache.clear()

    def test_guests_from_one_address_are_counted_and_a_guest_already_in_is_not_let_in_again(self):
        from django.contrib.sessions.models import Session
        from inventory import access
        access.set_guest(True)
        guest = self.client_class()
        for _ in range(5):                              # pressing the button again, already in: the same session
            self.assertEqual(guest.post('/accounts/login/', {'guest': '1'}).status_code, 302)
        self.assertEqual(Session.objects.count(), 1)
        for _ in range(79):
            self.assertEqual(self.client_class().post('/accounts/login/', {'guest': '1'}).status_code, 302)
        self.assertContains(self.client_class().post('/accounts/login/', {'guest': '1'}), 'Too many failed attempts')
        self.assertEqual(Session.objects.count(), 80)
        self.assertEqual(self.client_class().post('/accounts/login/', {'guest': '1'}, REMOTE_ADDR='10.20.0.9').status_code, 302)

    def test_what_is_typed_as_a_name_is_logged_only_if_it_is_one_and_a_wrong_password_is_a_login_line(self):
        from inventory import security
        with self.assertLogs('geneseeer.login', 'WARNING') as logged:
            self.client.post('/accounts/login/', {'username': 'hunter2-my-password', 'password': 'it'})
            self.client.post('/accounts/login/', {'username': 'it', 'password': 'wrong'})
        self.assertNotIn('hunter2', ' '.join(logged.output))
        self.assertIn('for an unknown username', logged.output[0])
        self.assertIn('Wrong password for "it"', logged.output[1])
        security.with_kind(logged.records[1])
        self.assertEqual(logged.records[1].kind, 'login')               # it shows in the login history, not among the server's problems

    def test_a_form_claiming_to_be_in_some_other_encoding_is_refused(self):
        for claimed in ('zlib', 'rot13', 'hex', 'latin-1'):
            sent = self.client.generic('POST', '/accounts/login/', b'--x\r\nContent-Disposition: form-data; name="username"\r\n\r\nit\r\n--x--\r\n',
                                       content_type=f'multipart/form-data; boundary=x; charset={claimed}')
            self.assertEqual(sent.status_code, 400, claimed)
        self.assertEqual(self.client.generic('POST', '/accounts/login/', b'username=it&password=x',
                                             content_type='application/x-www-form-urlencoded; charset=UTF-8').status_code, 302)

    def test_getting_in_is_not_counted_as_a_wrong_try(self):
        from django.core.cache import cache
        cache.clear()
        for _ in range(50):
            self.assertEqual(self.client.post('/accounts/login/', {'username': 'staff', 'password': 'x'}).status_code, 302)
        cache.clear()

    def test_only_an_admin_may_send_anything_large(self):
        big = 'x' * (1024 * 1024 + 10)
        for who in (None, self.viewer):                 # nobody at all, and a login that only looks
            if who:
                self.client.force_login(who)
            else:
                self.client.logout()
            self.assertEqual(self.client.post('/accounts/login/', {'username': 'it', 'password': big}).status_code, 413)
            self.assertEqual(self.client.post('/settings/backups/', {'action': 'backup_upload', 'notes': big}).status_code, 413)
            self.assertEqual(self.client.generic('POST', '/accounts/login/', b'a=b', HTTP_TRANSFER_ENCODING='chunked').status_code, 413)
        self.assertNotEqual(self.client.post('/accounts/login/', {'username': 'it', 'password': 'wrong'}).status_code, 413)
        for odd in ('TRACE', 'PUT', 'CONNECT', 'PROPFIND'):                     # ways of asking that the app has no use for
            self.assertEqual(self.client.generic(odd, '/').status_code, 405, odd)
        self.client.force_login(self.it)
        self.assertEqual(self.client.post('/settings/buildings/', {'b1-notes': big}).status_code, 302)     # an admin's form goes through to be judged as a form

    def test_tracing_image_must_be_a_picture(self):
        from django.core.exceptions import ValidationError
        self.floor.underlay = SimpleUploadedFile('plan.svg', b'<svg onload="alert(1)"/>')
        with self.assertRaises(ValidationError):
            self.floor.full_clean()

    def test_a_picture_is_one_of_four_kinds_whatever_the_file_is_called(self):
        import io

        from django.core.exceptions import ValidationError
        from PIL import Image

        from inventory import pictures
        for kind in ('BMP', 'TIFF', 'PPM', 'ICO'):          # kinds the picture library reads, and this app does not
            out = io.BytesIO()
            Image.new('RGB', (32, 32), (9, 9, 9)).save(out, kind)
            with self.assertRaises(ValidationError, msg=kind):
                pictures.standard(SimpleUploadedFile('photo.png', out.getvalue()), 100)
            self.floor.underlay = SimpleUploadedFile('photo.png', out.getvalue())       # and as a form's check sees it
            with self.assertRaises(ValidationError, msg=kind):
                self.floor.full_clean()
        postscript = b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n%%EndComments\nshowpage\n'
        with self.assertRaises(ValidationError):            # (this one would have been handed to another program to draw)
            pictures.standard(SimpleUploadedFile('photo.png', postscript), 100)
        for kind in ('PNG', 'JPEG', 'WEBP', 'GIF'):
            out = io.BytesIO()
            Image.new('RGB', (32, 32), (9, 9, 9)).save(out, kind)
            self.assertTrue(pictures.standard(SimpleUploadedFile('photo.png', out.getvalue()), 100))


class GuestTests(Base):
    """Admin, staff and guest: what each may see, and getting in as a guest."""

    def setUp(self):
        super().setUp()
        from inventory import access
        self.access = access
        self.cam = DeviceType.objects.create(name='Camera')
        self.printer = DeviceType.objects.create(name='Printer')
        self.keep_from_staff(self.cam)              # cameras: for admins
        self.show_guests(self.printer)              # printers: guests too
        self.p = Device.objects.create(floor=self.floor, room=self.room, type=self.printer, name='Hall printer', x=5, y=5,
                                       ip='10.1.1.5', mac='aa:bb', serial='SN1', notes='toner in closet', route=[[5, 9]])
        self.c = Device.objects.create(floor=self.floor, room=self.room, type=self.cam, name='Door camera', x=6, y=6)
        self.a = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP', x=7, y=7, ip='10.1.1.7')      # staff by default
        self.jack = Drop.objects.create(floor=self.floor, room=self.room, label='J-22', x=3, y=3)
        Device.objects.filter(pk=self.a.pk).update(drop=self.jack)

    def floor_json(self):
        return self.client.get(f'/api/floors/{self.floor.id}/').json()

    def names(self):
        return sorted(d['name'] for d in self.floor_json()['devices'])

    def as_guest(self):
        """Guest access switched on, the building open to everyone, and this browser in as a guest."""
        self.access.set_guest(True)
        Building.objects.update(hidden=False)
        self.client.logout()
        self.assertRedirects(self.client.post('/accounts/login/', {'guest': '1'}), '/')

    # ---------- wall jacks ----------
    def test_an_admin_sees_wall_jacks_and_who_else_does_is_a_permission(self):
        self.client.force_login(self.it)
        self.assertEqual([j['label'] for j in self.floor_json()['jacks']], ['J-22'])
        self.assertContains(self.client.get('/settings/'), f'name="user{self.viewer.pk}-p-wiring"')

    def test_staff_are_not_sent_wall_jacks_nor_their_names_anywhere(self):
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='Switch', x=9, y=9)
        panel = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Patch Panel', role='panel'), name='Panel', x=9, y=8, port_count=2)
        Drop.objects.filter(pk=self.jack.pk).update(panel=panel, panel_port='1', switch_port=SwitchPort.objects.create(switch=switch, name='4'))
        self.keep_from_staff(self.cam)
        self.staff_may(wiring=False)
        self.client.force_login(self.viewer)
        self.assertEqual(self.floor_json()['jacks'], [])
        self.assertEqual(self.client.get(f'/api/jacks/{self.jack.id}/').status_code, 403)
        self.assertEqual(self.client.get(f'/api/devices/{self.a.id}/').json()['wiring']['jack'], '')     # nor named on what is plugged in
        port = self.client.get(f'/api/devices/{switch.id}/').json()
        self.assertEqual((port['ports'], port['feeds_jacks']), ([], []))           # (not shown the wiring: no table of ports at all)
        row = self.client.get(f'/api/devices/{panel.id}/').json()
        self.assertEqual((row['panel_ports'], row['feeds_jacks']), ([], []))
        self.assertEqual(self.client.get('/api/search/?q=J-2').json()['results'], [])
        self.staff_may(wiring=True)                     # shown the wiring, and the jacks with it
        self.assertEqual(self.client.get(f'/api/devices/{switch.id}/').json()['ports'][0]['jacks'], ['J-22'])

    def test_an_admin_opens_wall_jacks_to_staff_and_it_applies_at_once(self):
        self.staff_may(wiring=False)
        self.client.force_login(self.viewer)
        self.assertEqual(self.floor_json()['jacks'], [])
        self.client.force_login(self.it)
        self.client.post('/settings/', {f'user{self.viewer.pk}-role': 'custom', f'user{self.viewer.pk}-p-wiring': 'on', 'confirm-password': 'x'})
        self.client.force_login(self.viewer)
        self.assertEqual([j['label'] for j in self.floor_json()['jacks']], ['J-22'])
        self.assertEqual(self.client.get(f'/api/devices/{self.a.id}/').json()['wiring']['jack'], 'J-22')

    def test_a_jack_on_the_floor_says_nothing_of_gear_staff_may_not_see(self):
        hidden = DeviceType.objects.create(name='Core', role='switch')
        self.keep_from_staff(self.cam, hidden)
        switch = Device.objects.create(floor=self.floor, type=hidden, name='Core switch', x=9, y=9)
        Drop.objects.filter(pk=self.jack.pk).update(switch_port=SwitchPort.objects.create(switch=switch, name='4', vlan='30'), route=[[1, 1], [9, 9]], route_notes='up the riser')
        self.client.force_login(self.viewer)
        jack = self.floor_json()['jacks'][0]
        self.assertEqual((jack['switch'], jack['port'], jack['vlan'], jack['route'], jack['route_notes']), (None, '', '', [], ''))     # (nor its cable drawn to it)
        self.client.force_login(self.it)
        jack = self.floor_json()['jacks'][0]
        self.assertEqual((jack['switch'], jack['port'], jack['vlan'], jack['route'], jack['route_notes']), (switch.id, '4', '30', [[1, 1], [9, 9]], 'up the riser'))

    # ---------- admin and staff ----------
    def test_an_admin_sees_everything_with_its_addresses(self):
        self.client.force_login(self.it)
        self.assertEqual(self.names(), ['AP', 'Door camera', 'Hall printer'])
        seen = self.client.get(f'/api/devices/{self.p.id}/').json()
        self.assertEqual((seen['ip'], seen['mac']), ('10.1.1.5', 'aa:bb'))

    def test_staff_do_not_see_types_kept_to_admins(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.names(), ['AP', 'Hall printer'])
        self.assertEqual(self.client.get(f'/api/devices/{self.c.id}/').status_code, 404)
        self.assertNotContains(self.client.get('/inventory/?view=list'), 'Door camera')
        self.assertNotIn('Door camera', str(self.client.get('/api/search/?q=door').json()))

    def test_staff_get_no_network_addresses_anywhere(self):
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='Switch', x=9, y=9)
        Device.objects.filter(pk=self.p.pk).update(switch_port=SwitchPort.objects.create(switch=switch, name='4'))
        self.client.force_login(self.viewer)
        seen = self.client.get(f'/api/devices/{self.p.id}/').json()
        self.assertEqual((seen['ip'], seen['mac'], seen['serial'], seen['notes']), ('', '', 'SN1', 'toner in closet'))
        self.assertNotIn('10.1.1.5', str(self.floor_json()))
        on_the_switch = self.client.get(f'/api/devices/{switch.id}/').json()['ports'][0]['devices']
        self.assertEqual([(c['name'], c['ip']) for c in on_the_switch], [('Hall printer', '')])
        on_the_jack = self.client.get(f'/api/jacks/{self.jack.id}/').json()['devices']
        self.assertEqual([(c['name'], c['ip']) for c in on_the_jack], [('AP', '')])
        self.assertEqual(self.client.get('/api/search/?q=10.1.1').json()['results'], [])
        self.assertNotContains(self.client.get('/inventory/?view=list'), '10.1.1.5')
        export = self.client.get('/inventory/?export=csv').content
        self.assertNotIn(b'10.1.1.5', export)
        self.assertNotIn(b'aa:bb', export)

    def test_hidden_gear_is_not_named_in_the_ports_of_what_it_plugs_into(self):
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Switch', x=9, y=9)
        Device.objects.filter(pk=self.c.pk).update(switch_port=SwitchPort.objects.create(switch=switch, name='4'))
        self.client.force_login(self.viewer)
        seen = self.client.get(f'/api/devices/{switch.id}/').json()
        self.assertNotIn('Door camera', str(seen))
        self.assertEqual(seen['feeds'], [])
        self.client.force_login(self.it)
        self.assertIn('Door camera', str(self.client.get(f'/api/devices/{switch.id}/').json()))

    def test_a_building_kept_to_admins_is_gone_for_staff(self):
        Building.objects.update(hidden=True)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(f'/api/floors/{self.floor.id}/').status_code, 404)
        self.assertEqual(self.client.get('/api/search/?q=printer').json()['results'], [])
        self.assertNotContains(self.client.get('/inventory/?view=list'), 'Hall printer')
        self.client.force_login(self.it)
        self.assertEqual(len(self.names()), 3)

    # ---------- guests ----------
    def test_no_guest_button_until_an_admin_allows_it(self):
        self.assertNotContains(self.client.get('/accounts/login/'), 'Continue as guest')
        r = self.client.post('/accounts/login/', {'guest': '1'})
        self.assertContains(r, 'Guest access is off.')               # (the login form again, saying so: turned off since the page was opened)
        self.assertEqual(self.client.get('/').status_code, 302)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post('/settings/buildings/', {'guest': 'on', 'confirm-password': 'x'}).status_code, 403)
        self.assertFalse(self.access.guest_enabled())

    def test_an_admin_switches_guests_on_and_the_button_lets_them_in(self):
        self.client.force_login(self.it)
        self.client.post('/settings/buildings/', {'guest': 'on', 'confirm-password': 'x'})
        self.client.logout()
        page = self.client.get('/accounts/login/')
        self.assertContains(page, 'Continue as guest')
        self.assertContains(page, '<span>Log in</span></button>')            # (a button of its own, beside the one that logs in)
        # Nobody comes in as the guest but by that button: with nothing typed, Log in asks for a name and a password...
        self.assertContains(self.client.post('/accounts/login/', {'username': '', 'password': ''}), 'This field is required')
        self.assertEqual(self.client.get('/').status_code, 302)
        # ...and whoever presses it does, whatever the browser had filled in for them.
        self.assertRedirects(self.client.post('/accounts/login/', {'guest': '1', 'username': 'IT', 'password': 'not it', 'next': '/'}), '/')
        self.assertEqual(self.client.get(f'/api/floors/{self.floor.id}/').status_code, 200)      # a building that is not hidden is shown to the guest at once,
        Building.objects.filter(pk=self.floor.building_id).update(hidden=True)                     # and a hidden one never
        self.assertEqual(self.client.get(f'/api/floors/{self.floor.id}/').status_code, 404)
        page = self.client.get('/')
        self.assertContains(page, 'Guest')

    def test_a_guest_sees_what_is_for_everyone_and_nothing_about_it_but_what_and_where(self):
        Person.objects.create(first_name='Ann', last_name='Lee', role='Teacher', email='alee@example.org').rooms.add(self.room)
        Room.objects.filter(pk=self.room.pk).update(notes='key is in the office')
        Device.objects.filter(pk=self.p.pk).update(person=Person.objects.get())
        self.as_guest()
        floor = self.floor_json()
        self.assertEqual(([d['name'] for d in floor['devices']], floor['jacks'], [t['name'] for t in floor['types']], floor['people']),
                         (['Hall printer'], [], ['Printer'], []))
        on_floor, room = floor['devices'][0], floor['rooms'][0]
        self.assertEqual((on_floor['ip'], on_floor['mac'], on_floor['serial'], on_floor['notes'], on_floor['route'], on_floor['person']),
                         ('', '', '', '', [], None))
        self.assertEqual((room['notes'], room['occupants']), ('', []))          # (not given People, as it starts: nobody's name)
        d = self.client.get(f'/api/devices/{self.p.id}/').json()
        self.assertEqual((d['ip'], d['mac'], d['serial'], d['notes'], d['route'], d['wiring']['uplink'], d['person_name'], d['choices']),
                         ('', '', '', '', [], None, '', {}))
        self.assertEqual(self.client.get(f'/api/devices/{self.a.id}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/jacks/{self.jack.id}/').status_code, 403)

    def test_a_guest_searches_by_name_only(self):
        self.as_guest()
        self.assertEqual(self.client.get('/api/search/?q=SN1').json()['results'], [])        # no searching by serial
        self.assertEqual(self.client.get('/api/search/?q=J-2').json()['results'], [])        # nor for jacks
        self.assertEqual([r['name'] for r in self.client.get('/api/search/?q=hall').json()['results']], ['Hall printer'])

    def test_a_guest_opens_no_other_page_and_changes_nothing(self):
        self.as_guest()
        for url in ('/inventory/', '/inventory/?export=csv', '/people/', '/mapfiles/', '/settings/buildings/', '/settings/types/', '/settings/',
                    '/settings/backups/', '/settings/activity/', '/settings/server/'):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.send('patch', f'/api/devices/{self.p.id}/', {'name': 'x'}).status_code, 403)
        self.assertEqual(self.send('post', '/api/rooms/', {'floor': self.floor.id}).status_code, 403)
        self.assertEqual((Device.objects.get(pk=self.p.pk).name, Room.objects.count()), ('Hall printer', 1))

    def test_the_name_guest_is_kept_for_guest_access(self):
        self.access.set_guest(True)
        self.assertContains(self.client.post('/accounts/login/', {'username': 'guest', 'password': 'guest'}), 'Incorrect username or password')
        # With an admin there is nothing to say about making one; with none, the login page says how.
        self.assertNotContains(self.client.get('/accounts/login/'), 'geneseeer login admin')
        get_user_model().objects.filter(is_staff=True).update(is_active=False)
        self.assertContains(self.client.get('/accounts/login/'), './geneseeer login admin --admin')
        self.assertNotContains(self.client.get('/accounts/login/'), 'id="loginform"')           # (nobody could log in with it)
        self.assertNotContains(self.client.get('/accounts/login/'), 'Continue as guest')
        get_user_model().objects.filter(is_staff=True).update(is_active=True)
        self.client.force_login(self.it)
        r = self.client.post('/settings/buildings/', {'newlogin-username': 'Guest', 'newlogin-role': 'admin', 'confirm-password': 'x',
                                            'newlogin-password1': 'tape-measure-22', 'newlogin-password2': 'tape-measure-22'}, follow=True)
        self.assertContains(r, 'reserved for guest access')
        self.assertFalse(get_user_model().objects.filter(is_staff=True, username__iexact='guest').exists())
        self.assertNotContains(self.client.get('/settings/'), 'user%d-' % get_user_model().objects.get(username='guest').pk)       # (not an account to change)

    def test_one_guest_coming_in_does_not_put_another_out(self):
        self.access.set_guest(True)
        first, second = self.client_class(), self.client_class()
        first.post('/accounts/login/', {'guest': '1'})
        self.assertEqual(first.get('/').status_code, 200)
        second.post('/accounts/login/', {'guest': '1'})
        self.assertEqual(second.get('/').status_code, 200)
        self.assertEqual(first.get('/').status_code, 200)

    def test_switching_guests_off_logs_them_out_at_once(self):
        self.access.set_guest(True)
        guest = self.client_class()
        guest.post('/accounts/login/', {'guest': '1'})
        self.assertEqual(guest.get('/').status_code, 200)
        self.client.force_login(self.it)
        self.client.post('/settings/buildings/', {'guest': '', 'confirm-password': 'x'})                   # (the box, unticked)
        self.assertEqual(guest.get('/').status_code, 302)
        self.assertNotContains(guest.get('/accounts/login/'), 'Continue as guest')


class WhatStaffAreNotToldTests(PeopleBase):
    """Staff are told nothing of what is kept to admins, by any side door."""

    def test_everything_the_map_is_told_has_been_given_someone_who_may_have_it(self):
        from inventory import access, map_page
        from inventory.models import Drop
        jack = Drop.objects.create(floor=self.floor, room=self.room, label='A', x=3, y=3)
        told = {'device': (map_page.device_detail_json(self.pad), access.DEVICE), 'jack': (map_page.jack_detail_json(jack), access.JACK),
                'room': (map_page.room_json(self.room), access.ROOM)}
        for what, (keys, table) in told.items():        # a new key is for admins only until it is listed, and this says to list it
            self.assertEqual(set(keys) - set(table), set(), f'{what}: say in access.py who may be sent these')
        guest = access.set_guest(True)
        seen = access.sent(map_page.device_detail_json(self.pad), guest, access.DEVICE)
        self.assertEqual({key: seen[key] for key in ('name', 'x', 'y', 'type')}, {'name': 'Bob iPad', 'x': 4.0, 'y': 4.0, 'type': self.ap.pk})      # what and where
        for key, (need, blank) in access.DEVICE.items():                                    # and of everything else, only what says nothing
            if need != access.ANYONE and key in seen:                                       # (some are written and never sent: a panel port typed in)
                self.assertEqual(seen[key], blank, key)
        self.assertEqual((seen['ip'], seen['person'], seen['connection'], seen['spread'], seen['reach']), ('', None, 'none', 60, 130))
        something_new = access.sent({'name': 'x', 'a_new_secret': 'only for admins'}, self.viewer, access.DEVICE)
        self.assertIsNone(something_new['a_new_secret'])

    def test_a_cable_is_not_drawn_to_gear_the_login_may_not_see_and_port_tables_name_no_jack_they_may_not(self):
        from inventory.models import Building, Drop, Floor, SwitchPort
        core_type = DeviceType.objects.create(name='Core switch', role='switch')
        self.keep_from_staff(core_type)
        core = Device.objects.create(floor=self.floor, type=core_type, name='Core', x=18, y=18)
        port = SwitchPort.objects.create(switch=core, name='1')
        ap = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP', x=5, y=5, switch_port=port, route=[[5, 18], [18, 18]], route_notes='to the closet')
        vault = Floor.objects.create(building=Building.objects.create(name='District office', hidden=True))
        seen_switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=2, y=2)
        shared = SwitchPort.objects.create(switch=seen_switch, name='7')
        Drop.objects.create(floor=vault, label='VAULT-A', x=1, y=1, switch_port=shared)                   # a jack in a building staff may not see
        Drop.objects.create(floor=self.floor, label='Secret camera', panel=None, switch_port=SwitchPort.objects.create(switch=seen_switch, name='8'))      # a cable record: no jack at all
        self.client.force_login(self.viewer)
        on_floor = next(d for d in self.client.get(f'/api/floors/{self.floor.id}/').json()['devices'] if d['id'] == ap.pk)
        alone = self.client.get(f'/api/devices/{ap.pk}/').json()
        self.assertEqual((on_floor['route'], on_floor['route_notes'], alone['route'], alone['route_notes']), ([], '', [], ''))
        ports = self.client.get(f'/api/devices/{seen_switch.pk}/').content.decode()
        self.assertNotIn('VAULT-A', ports)
        self.assertNotIn('Secret camera', ports)
        self.client.force_login(self.it)
        self.assertEqual(self.client.get(f'/api/devices/{ap.pk}/').json()['route'], [[5, 18], [18, 18]])
        self.assertIn('VAULT-A', self.client.get(f'/api/devices/{seen_switch.pk}/').content.decode())

    def test_a_picture_nothing_shows_is_sent_to_nobody_and_a_photo_stays_with_the_people_pages(self):
        from pathlib import Path

        from django.conf import settings
        stray = Path(settings.MEDIA_ROOT) / 'models' / 'left-behind.webp'
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_bytes(b'RIFF')
        self.bob.photo = picture('bob.png')
        self.bob.save()
        self.client.force_login(self.it)
        self.assertEqual(self.client.get('/media/models/left-behind.webp').status_code, 404)             # a file no model shows
        self.assertEqual(self.client.get(self.bob.photo.url).status_code, 200)
        self.staff_may(people='')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.bob.photo.url).status_code, 404)
        self.assertNotIn('/media/people/', self.client.get('/inventory/?view=list').content.decode())    # nor its address, in his chip beside his iPad

    def test_asking_for_a_building_kept_to_admins_names_nobody_based_there(self):
        from inventory.models import Building, Floor, Item, Room
        vault = Building.objects.create(name='District office', hidden=True)
        room = Room.objects.create(floor=Floor.objects.create(building=vault), name='Payroll', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        jane = Person.objects.create(first_name='Jane', last_name='Doe')
        jane.rooms.add(room)
        Item.objects.create(person=jane, name='MacBook', quantity=1)
        self.client.force_login(self.viewer)
        for url in (f'/inventory/?view=list&building={vault.pk}', f'/inventory/?building={vault.pk}', f'/people/?building={vault.pk}'):
            self.assertNotContains(self.client.get(url), 'Jane')
        self.client.force_login(self.it)
        self.assertContains(self.client.get(f'/inventory/?view=list&building={vault.pk}'), 'Jane')


class WhatIsKeptFromStaffOnTheListsTests(PeopleBase):
    """The People and Inventory pages, a model's page and what feeds them: nothing of a building or a type of device
    that is kept to admins reaches staff there, in a name, a count, a filter or an order."""

    def setUp(self):
        super().setUp()
        from inventory.models import Building, Floor, Item, Product, Room
        self.vault = Building.objects.create(name='District office', hidden=True)
        payroll = Room.objects.create(floor=Floor.objects.create(building=self.vault), name='Payroll', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        kept = DeviceType.objects.create(name='Core gear', role='cart')
        self.keep_from_staff(kept)
        self.tablet = Product.objects.create(maker='Acme', name='Slate 9', kind='Tablet')
        # A cart of a kind kept to admins, in a building staff do see; a device in the building they do not; and
        # Bob, who is based there now and has one of each.
        hidden_cart = Device.objects.create(floor=self.floor, room=self.room, type=kept, name='Vault cart', x=7, y=7, person=self.bob)
        Item.objects.create(device=hidden_cart, product=self.tablet, name='Acme Slate 9', quantity=37)
        Device.objects.create(floor=payroll.floor, room=payroll, type=self.ap, name='Payroll AP', x=2, y=2, product=self.tablet, person=self.bob, ip='10.9.9.9')
        from inventory import people
        people.move(self.bob, self.vault)
        self.bob.rooms.add(payroll)
        Item.objects.create(person=self.bob, product=self.tablet, name='Acme Slate 9', quantity=1)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Zed AP', x=8, y=8, ip='10.1.1.1')        # last by name, first by address
        self.hidden = ('Vault cart', 'Payroll', 'District office', 'Core gear', '10.9.9.9')

    def test_the_lists_their_filters_and_their_exports_say_nothing_of_it(self):
        self.client.force_login(self.viewer)
        for url in ('/inventory/', '/inventory/?show=all', '/inventory/?view=list&rows=500', '/inventory/?export=csv', '/people/', '/people/?view=cards',
                    '/people/?export=csv', f'/people/{self.bob.pk}/', f'/inventory/models/{self.tablet.pk}/'):
            page = self.client.get(url).content.decode()
            for word in self.hidden:
                self.assertNotIn(word, page, url)
        # What is counted is what they may see: the one Bob carries, not the 37 in the cart or the one in the vault.
        self.assertIn('<b>1</b> item</p>', self.client.get(f'/inventory/models/{self.tablet.pk}/').content.decode())
        cards = self.client.get('/inventory/?kind=Tablet').content.decode()
        self.assertIn('title="Number recorded">1</span>', cards)
        for count in ('37', '38', '39'):
            self.assertNotIn(f'title="Number recorded">{count}</span>', cards)
        self.client.force_login(self.it)                # (an admin is told all of it)
        everything = self.client.get('/inventory/?view=list&rows=500').content.decode() + self.client.get(f'/people/{self.bob.pk}/').content.decode()
        for word in ('Vault cart', 'Payroll', 'District office'):
            self.assertIn(word, everything)
        self.assertIn('<b>39</b> items</p>', self.client.get(f'/inventory/models/{self.tablet.pk}/').content.decode())

    def test_staff_can_neither_search_nor_sort_the_list_by_an_address(self):
        names = lambda page: re.findall(r'title="Show on the map">([^<]+)</a>', page.content.decode())
        self.client.cookies[cookie('editing')] = '0'            # (read, a row names its device as a link)
        self.client.force_login(self.it)
        self.assertEqual(names(self.client.get('/inventory/?view=list&q=10.1.1.1')), ['Zed AP'])
        by_address = names(self.client.get('/inventory/?view=list&sort=ip'))
        self.assertEqual(by_address[0], 'Zed AP')
        self.client.force_login(self.viewer)
        self.assertEqual(names(self.client.get('/inventory/?view=list&q=10.1.1.1')), [])
        asked, usual = names(self.client.get('/inventory/?view=list&sort=ip')), names(self.client.get('/inventory/?view=list'))
        self.assertEqual(asked, usual)                  # the order it has anyway,
        self.assertNotEqual(asked[0], 'Zed AP')         # which is not the order of the addresses

    def test_what_only_admins_use_is_not_served_to_staff(self):
        self.client.force_login(self.it)
        self.assertEqual((self.client.get('/api/models/').status_code, self.client.get('/design/').status_code), (200, 200))
        self.client.force_login(self.viewer)
        self.assertNotEqual(self.client.get('/api/models/').status_code, 200)           # the catalog as the model picker reads it
        self.assertNotEqual(self.client.get('/design/').status_code, 200)               # the reference of the interface's pieces


class SectionsKeptToAdminsTests(PeopleBase):
    """An admin can take the People pages or the Inventory pages from an account; it then loses the pages, the header
    links, the search results that lead there, and (with people's addresses and numbers) what rooms say of people."""

    def keep_to_admins(self):
        self.client.force_login(self.it)
        v = f'user{self.viewer.pk}-'
        return self.client.post('/settings/', {f'{v}role': 'custom', f'{v}p-people': '', f'{v}p-inventory': '', f'{v}p-people_email': '',
                                                     f'{v}p-people_phone': '', 'confirm-password': 'x'}, follow=True)

    def test_staff_open_both_sections_until_an_admin_keeps_them(self):
        self.assertContains(self.as_staff('/'), 'href="/people/"')
        self.assertEqual(self.as_staff(f'/people/{self.bob.pk}/').status_code, 200)
        self.assertEqual(self.as_staff('/inventory/').status_code, 200)

    def test_kept_to_admins_staff_lose_the_pages_and_the_links_to_them(self):
        # Four changes: how many, on the page, where a notice is read in passing; each of them in the activity log.
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            self.assertContains(self.keep_to_admins(), '&quot;staff&quot; had its permissions changed (4 changes, listed in Activity).')
        self.assertIn('"staff" had its permissions changed: Inventory View → None, People View → None, Email addresses Yes → No, Phone numbers Yes → No.', ' '.join(log.output))
        self.assertNotContains(self.as_staff('/'), 'href="/people/"')
        for path in ('/people/', f'/people/{self.bob.pk}/', '/people/?export=csv', '/inventory/', '/inventory/?view=list', f'/inventory/models/{self.air.pk}/'):
            self.assertEqual(self.as_staff(path).status_code, 403, path)
        self.client.force_login(self.it)
        self.assertEqual(self.client.get('/people/').status_code, 200)             # admins always can

    def test_kept_to_admins_search_and_rooms_give_staff_no_way_round(self):
        self.give_bob_a_laptop()
        self.keep_to_admins()
        kinds = {r['kind'] for q in ('bob', 'macbook') for r in self.as_staff(f'/api/search/?q={q}').json()['results']}
        self.assertFalse(kinds & {'person', 'model'}, kinds)
        who = [o for r in self.as_staff(f'/api/floors/{self.floor.id}/').json()['rooms'] for o in r['occupants'] if o['name'] == 'Big Bob'][0]
        self.assertEqual(who, {'id': self.bob.pk, 'name': 'Big Bob', 'initials': 'BB', 'note': '', 'email': '', 'phone': '', 'photo': ''})      # the name: no job title, email, phone or photo

    def test_a_choice_is_one_there_is_and_can_be_put_back(self):
        self.keep_to_admins()
        v = f'user{self.viewer.pk}-'
        said = self.client.post('/settings/', {f'{v}p-people': 'everyone', 'confirm-password': 'x'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((said['ok'], 'choose one of the options' in said['message']), (False, True))
        self.client.post('/settings/', {f'{v}p-people': 'view', f'{v}p-inventory': 'view', 'confirm-password': 'x'})
        self.assertEqual(self.as_staff('/people/').status_code, 200)


class ErrorPageTests(Base):
    """What is shown when there is nothing to show is the app's own page, not a bare line from the web framework."""

    def test_an_address_with_nothing_at_it_gets_the_apps_own_page(self):
        self.client.force_login(self.viewer)
        for url in ('/nothing-here/', '/people/99999/', '/inventory/models/99999/'):
            page = self.client.get(url)
            self.assertEqual(page.status_code, 404, url)
            self.assertIn('Page not found', page.content.decode())
            self.assertIn('Back to the map', page.content.decode())

    def test_a_login_without_the_map_is_led_back_where_it_starts(self):
        from django.template.loader import render_to_string
        _, reader = self.role('Readers', map='', downloads='view')
        self.client.force_login(reader)
        page = self.client.get('/nothing-here/').content.decode()
        self.assertIn('Back to Downloads', page)
        self.assertNotIn('Back to the map', page)
        self.assertNotIn('Back to the map', render_to_string('500.html'))           # ("/" leads each login where it starts: the map for some alone)
        self.client.logout()
        self.assertIn('Back to the map', self.client.get('/nothing-here/').content.decode())          # (nobody logged in: the map, which asks them to)

    def test_a_guest_turned_away_is_given_the_way_to_log_in(self):
        from inventory import access
        guest = access.set_guest(True)
        self.client.force_login(guest)
        page = self.client.get('/people/')
        self.assertEqual(page.status_code, 403)
        self.assertContains(page, 'needs an account. Log in to see it.', status_code=403)
        self.assertContains(page, '<input type="hidden" name="next" value="/people/">', status_code=403)
        self.assertContains(page, 'Log in</button>', status_code=403)
        out = self.client.post('/accounts/logout/', {'next': '/people/'})
        self.assertEqual(out.url, '/people/')                           # (and once logged in, back here)
        self.assertIn('/accounts/login/', self.client.get('/people/').url)

    def test_an_error_inside_the_app_and_a_request_that_cannot_be_used_get_pages_that_stand_alone(self):
        from django.template.loader import render_to_string
        page = render_to_string('500.html')             # with nothing to go on: no request, no login
        self.assertIn('Something went wrong', page)
        self.assertIn('ui/core.css', page)
        refused = self.client.get('/', HTTP_HOST='evil.example')            # a name this server does not answer to
        self.assertEqual(refused.status_code, 400)
        self.assertIn('This request was not accepted', refused.content.decode())
        self.client.raise_request_exception = False
        from unittest import mock
        with mock.patch('inventory.map_page.Building.with_several_floors', side_effect=RuntimeError('broken')):
            self.client.force_login(self.it)
            page = self.client.get('/')
        self.assertEqual(page.status_code, 500)
        self.assertIn('Something went wrong', page.content.decode())
        self.assertNotIn('broken', page.content.decode())                       # what went wrong is for the log, not the page
