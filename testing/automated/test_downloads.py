"""Downloads: general files, a model's and a device's own, a person's, who may have which (by role alone: a file has
no Hidden switch of its own), how each is handed out at its address, and what keeps them (backups, map files) and lets
them go. (Where each is kept, its folders, its tags and its address: test_places.)"""
import hashlib
import json
import os
import re
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile

from config import hosting
from inventory import access, downloads, paths
from inventory.models import Building, Device, Download, Folder, Place, Product, Role, Tag
from .base import Base, cookie
from .test_public_links import INSIDE, OUTSIDE, LinksBase


def upload(name='driver.exe', body=b'MZ\x90\x00 a driver', kind='application/octet-stream'):
    return SimpleUploadedFile(name, body, content_type=kind)


class FilesBase(Base):
    def setUp(self):
        super().setUp()
        self.ap_model = Product.objects.create(maker='Aruba', name='AP-515', kind='Access point')
        self.ap1 = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', x=5, y=5, product=self.ap_model)

    def add(self, *files, at='/downloads/', **fields):
        """Files added on the Downloads page at an address (the top of General, to begin with), as an admin
        with Edit on. Returns what the page said."""
        self.client.force_login(self.it)
        r = self.client.post(at, {'new-file': list(files), **fields}, headers={'X-Requested-With': 'fetch'})
        return r.json()

    def for_model(self, model, *files, **fields):
        """A model's files added on the Devices & models list, as an admin with Edit on."""
        return self.add(*files, at='/downloads/models/', **{'new-for': 'model', 'new-model': model, **fields})

    def path(self, f):
        """A file's own address: where it is downloaded."""
        return paths.file_path(f, paths.Known())

    def put_on(self, device, *files, user=None, every=False):
        """Files put on a device from its panel on the map: its own, or (every) for every device of its model."""
        self.client.force_login(user or self.it)
        return self.client.post('/api/files/', {'device': device.pk, 'file': list(files), 'for': 'model' if every else 'device'})

    def kept(self, f):
        return Path(f.file.path)

    def as_(self, user):
        """Logged in as another, with nothing of the last login's carried over (what its Save said waits in a cookie)."""
        self.client.cookies.clear()
        self.client.force_login(user)


class TakingInTests(FilesBase):
    def test_a_file_is_kept_whole_under_a_name_of_its_own_with_its_size_and_checksum(self):
        body = b'\x00\x01firmware' * 1000
        said = self.add(upload('Setup_8.10.0.6.exe', body), **{'new-tag': 'Apps', 'new-notes': 'Current'})
        self.assertTrue(said['ok'], said)
        f = Download.objects.get()
        self.assertEqual((f.filename, f.size, f.sha256, [t.name for t in f.tags.all()], f.product, f.device, f.folder, f.notes, f.added_by),
                         ('Setup_8.10.0.6.exe', len(body), hashlib.sha256(body).hexdigest(), ['Apps'], None, None, None, 'Current', 'it'))
        self.assertEqual(self.kept(f).read_bytes(), body)
        self.assertEqual(self.kept(f).parent.name, 'files')                 # in the data folder's files/, not among the pictures
        self.assertRegex(f.file.name, r'^Setup_8\.10\.0\.6-[a-z2-9]{7}\.exe$')

    def test_a_models_files_are_added_on_the_devices_and_models_list(self):
        said = self.for_model('Aruba AP-515', upload('AP515_8.10.bin'), **{'new-tag': 'Ignored', 'new-notes': 'Current'})
        self.assertTrue(said['ok'], said)
        self.assertContains(self.client.get('/downloads/models/'), 'Added AP515_8.10.bin for every Aruba AP-515.')
        f = Download.objects.get()
        self.assertEqual((f.product, f.device, list(f.tags.all()), f.notes), (self.ap_model, None, [], 'Current'))      # (a model's files carry no tags: they have no folders either)
        said = self.for_model('', upload('x.bin'))
        self.assertEqual((said['ok'], 'Choose the model' in said['message']), (False, True))

    def test_several_go_up_at_once_and_none_that_is_empty_or_unnamed_badly_goes_wrong(self):
        self.assertTrue(self.add(upload('a.msi'), upload('b.zip'))['ok'])
        self.assertEqual(sorted(Download.objects.values_list('filename', flat=True)), ['a.msi', 'b.zip'])
        said = self.add(upload('empty.txt', b''))
        self.assertEqual((said['ok'], 'is empty' in said['message']), (False, True))
        self.assertEqual(downloads.called('C:\\Users\\it\\Desktop\\setup.exe'), 'setup.exe')
        self.assertEqual(downloads.called('../../etc/passwd'), 'passwd')
        self.assertEqual(downloads.called('\x00\n.'), 'file')

    def test_a_name_long_in_bytes_is_kept_all_the_same(self):
        from inventory.models import KEPT_NAME, name_refused
        # Eighty letters of three bytes with a long ending, sixty-two of four: names the app takes (252 bytes), which
        # were kept under more than the 255 a disk's names hold, cut as they were by the letter.
        for name in ('\u6f22' * 80 + '.numbers', '\U00020000' * 62 + '.pdf'):
            self.assertEqual(name_refused(name), '')
            self.assertTrue(self.add(upload(name, b'in ' + name.encode()))['ok'], ascii(name))
            f = Download.objects.get(filename=name)
            kept = self.kept(f)
            self.assertEqual((kept.read_bytes(), bool(KEPT_NAME.fullmatch(kept.name)), len(kept.name.encode()) <= 255), (b'in ' + name.encode(), True, True))
        # A request too large to keep in memory is written to uploads/ as it comes: under a name with nothing of the
        # upload's own in it, where Django's would end as the upload's does, in all 236 bytes after its last dot.
        name, body = 'Notes of Nov. ' + 'x' * 236, b'0' * (5 * 1024 * 1024 + 1)
        self.assertTrue(self.add(upload(name, body))['ok'])
        f = Download.objects.get(filename=name)
        self.assertEqual((f.size, f.sha256), (len(body), hashlib.sha256(body).hexdigest()))

    def test_a_name_keeps_the_dot_before_it_and_its_colon(self):
        for sent, kept in (('.gitignore', '.gitignore'), ('.mobileconfig', '.mobileconfig'), ('K:1 supply list.pdf', 'K:1 supply list.pdf'), ('9:3 minutes.docx', '9:3 minutes.docx'),
                           ('report.', 'report'), ('notes. .', 'notes'), ('...', 'file'), (' . ', 'file'), ('C:\\Users\\it\\Desktop\\setup.exe', 'setup.exe'), ('C:setup.exe', 'C:setup.exe')):
            self.assertEqual(downloads.called(sent), kept, sent)
        self.assertTrue(self.add(upload('.gitignore', b'ignored'), upload('K:1 supply list.pdf', b'supplies'))['ok'])         # (they were kept as gitignore and 1 supply list.pdf)
        self.assertEqual(sorted(Download.objects.values_list('filename', flat=True)), ['.gitignore', 'K:1 supply list.pdf'])
        for f in Download.objects.all():
            got = self.client.get(paths.file_path(f, paths.Known()))
            self.assertEqual((got.status_code, b''.join(got.streaming_content)), (200, self.kept(f).read_bytes()), f.filename)
        # One named as the words that begin the other places' addresses, at the top of General, is numbered, and why is said.
        self.assertTrue(self.add(upload('Buildings'))['ok'])
        self.assertEqual(Download.objects.filter(filename='Buildings (2)').count(), 1)
        self.assertContains(self.client.get('/downloads/'), 'begins the addresses of other places, so the new one is')

    def test_a_save_that_is_refused_keeps_no_file(self):
        said = self.for_model('No such model', upload('driver.exe'))
        self.assertEqual((said['ok'], 'not a model in the catalog' in said['message']), (False, True))
        self.assertFalse(Download.objects.exists())
        folder = hosting.DATA / 'files'
        self.assertEqual(list(folder.glob('*')) if folder.exists() else [], [])

    def test_the_list_is_changed_where_it_stands(self):
        self.add(upload('setup.exe'))
        f = Download.objects.get()
        said = self.add(**{f'f{f.pk}-name': 'Office suite', f'f{f.pk}-notes': 'Version 24'})
        self.assertTrue(said['ok'], said)
        f.refresh_from_db()
        self.assertEqual((f.filename, f.notes), ('Office suite.exe', 'Version 24'))      # (renamed, its ending kept)
        self.assertEqual(self.kept(f).name.endswith('.exe'), True)
        stored = self.kept(f)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.add(**{f'f{f.pk}-remove': 'on'})['ok'])
        self.assertEqual((Download.objects.exists(), stored.exists()), (False, False))
        self.for_model('Aruba AP-515', upload('fw.bin'))
        tied = Download.objects.get()
        self.assertTrue(self.add(**{f'f{tied.pk}-name': 'Firmware'})['ok'])
        tied.refresh_from_db()
        self.assertEqual(tied.filename, 'Firmware.bin')                     # (named in its row, wherever it was listed)


class HandingOutTests(FilesBase):
    def test_a_file_is_always_a_download_and_never_a_page(self):
        self.add(upload('report.html', b'<script>alert(1)</script>', 'text/html'))
        f = Download.objects.get()
        self.client.force_login(self.viewer)
        r = self.client.get(self.path(f))
        self.assertEqual(b''.join(r.streaming_content), b'<script>alert(1)</script>')
        self.assertEqual((r['Content-Type'], r['X-Content-Type-Options'], r['Cache-Control']), ('application/octet-stream', 'nosniff', 'private, no-store'))
        self.assertIn('attachment; filename="report.html"', r['Content-Disposition'])
        self.assertIn('sandbox', r['Content-Security-Policy'])

    def test_a_file_goes_out_in_pieces_of_the_size_the_server_sets(self):
        # (Django's own pieces are 4 KB: a download ran at a fifth of its speed, and many at once held up the pages.)
        from config import web
        self.add(upload('image.iso', b'0' * (2 * web.PIECE + 5)))
        self.client.force_login(self.viewer)
        pieces = [len(piece) for piece in self.client.get(self.path(Download.objects.get())).streaming_content]
        self.assertEqual(pieces, [web.PIECE, web.PIECE, 5])

    def test_taking_a_file_is_noted_with_who_took_it(self):
        from inventory import security
        self.add(upload('driver.exe'))
        f = Download.objects.get()
        self.client.force_login(self.viewer)
        with self.assertLogs(security.downloads, 'INFO') as logged:          # (in the downloads log, beside the activity log)
            b''.join(self.client.get(self.path(f)).streaming_content)
        self.assertIn('staff downloaded "driver.exe"', logged.output[-1])
        with self.assertNoLogs(security.downloads, 'INFO'):                   # (asked only what it is: nothing was taken)
            self.assertEqual(self.client.head(self.path(f)).status_code, 200)

    def test_a_general_file_is_for_every_login_given_them_a_guest_too(self):
        hosting.save({'access_general': 'signed'})          # (signed in: for the logins given them; public, its link gives it anyone: test_public_links)
        self.add(upload('setup.exe'), **{'new-tag': 'Apps'})
        f = Download.objects.get()
        self.as_(self.viewer)                                               # Staff: the general downloads
        self.assertEqual(self.client.get(self.path(f)).status_code, 200)
        self.assertEqual([x.filename for x in self.client.get('/downloads/').context['rows']], ['setup.exe'])
        _, clerk = self.role('Clerks', map='view', downloads='')            # a role without Downloads
        self.as_(clerk)
        self.assertEqual((self.client.get(self.path(f)).status_code, self.client.get('/downloads/').status_code), (403, 403))
        self.as_(access.set_guest(True))                                    # a guest, as guests start: none
        self.assertEqual((self.client.get(self.path(f)).status_code, self.client.get('/downloads/').status_code), (403, 403))
        self.assertEqual([r for r in self.client.get('/api/search/?q=setup').json()['results'] if r['kind'] == 'file'], [])
        Role.objects.filter(key='guest').update(downloads='view')           # given them, to download: what is public, and never what is for people signed in (test_link_rules: GuestsTests)
        self.assertEqual((self.client.get(self.path(f)).status_code, self.client.get('/downloads/').status_code), (404, 200))
        self.assertEqual(self.client.get('/downloads/').context['rows'], [])
        self.assertEqual([r for r in self.client.get('/api/search/?q=setup').json()['results'] if r['kind'] == 'file'], [])
        hosting.save({'access_general': 'public'})
        self.assertEqual((self.client.get(self.path(f)).status_code, self.client.get('/downloads/').status_code), (200, 200))
        self.assertEqual((self.client.get('/downloads/').context['page'].views, self.client.get('/downloads/').context['editable']), (['general'], False))
        self.assertEqual([r['name'] for r in self.client.get('/api/search/?q=setup').json()['results'] if r['kind'] == 'file'], ['setup.exe'])
        Role.objects.filter(key='guest').update(downloads='edit')           # but never to manage, whatever a copy holds: the guest has no files of its own
        self.assertFalse(self.client.get('/downloads/').context['editable'])
        self.assertEqual(self.client.post('/downloads/', {'new-file': [upload('a.exe')]}, headers={'X-Requested-With': 'fetch'}).status_code, 403)

    def test_who_adds_which_is_who_manages_which(self):
        _, librarian = self.role('Librarian', downloads='edit')
        _, network = self.role('Network', map='view', device_files='edit')
        post = lambda user, at='/downloads/', **fields: (self.client.force_login(user), self.client.post(at, {'new-file': [upload('a.exe')], **fields}, headers={'X-Requested-With': 'fetch'}))[1]
        self.assertTrue(post(librarian).json()['ok'])
        self.assertEqual(post(librarian, '/downloads/models/', **{'new-for': 'model', 'new-model': 'Aruba AP-515'}).status_code, 404)      # (no Devices & models to add to)
        self.assertTrue(post(network, '/downloads/models/', **{'new-for': 'model', 'new-model': 'Aruba AP-515'}).json()['ok'])
        self.assertEqual(post(network).status_code, 403)                     # (the general files: only to download)
        self.client.force_login(self.viewer)                # one who may only download, uploads nothing
        self.assertEqual(self.client.post('/downloads/', {'new-file': [upload('b.exe')]}).status_code, 403)
        self.assertEqual(sorted((f.filename, f.place.kind) for f in Download.objects.all()), [('a.exe', 'general'), ('a.exe', 'model')])       # (each in its own place)


class DeviceFilesTests(FilesBase):
    """A device's own files: added in its panel on the map, for the logins given device files, and only of the
    devices they see. Configurations can hold passwords: neither preset has them to begin with."""

    def test_a_device_file_is_for_device_files_and_not_for_downloads(self):
        self.assertEqual(self.put_on(self.ap1, upload('ap1-config.txt', b'enable secret hunter2')).status_code, 201)
        f = Download.objects.get()
        self.assertEqual((f.device, f.product, f.place), (self.ap1, None, Place('device', self.ap1)))
        self.client.force_login(self.viewer)                # Staff: the general downloads only
        self.assertEqual(self.client.get(self.path(f)).status_code, 404)
        told = self.client.get(f'/api/devices/{self.ap1.pk}/').json()
        self.assertEqual(told['files'], [])
        self.assertEqual(self.client.get('/downloads/models/').status_code, 404)
        self.assertEqual([r for r in self.client.get('/api/search/?q=config').json()['results'] if r['kind'] == 'file'], [])
        self.staff_may(device_files='view')
        self.assertEqual(self.client.get(f'/api/devices/{self.ap1.pk}/').json()['files'][0]['filename'], 'ap1-config.txt')
        self.assertEqual(b''.join(self.client.get(self.path(f)).streaming_content), b'enable secret hunter2')
        self.assertIn('ap1-config.txt', self.client.get('/downloads/models/').content.decode())
        self.assertEqual(self.client.post('/api/files/', {'device': self.ap1.pk, 'file': [upload('x.txt')]}).status_code, 403)     # to look at, not to add to
        self.assertEqual(self.client.delete(f'/api/files/{f.pk}/').status_code, 403)

    def test_a_device_kept_from_a_role_keeps_its_files_from_it_too(self):
        self.put_on(self.ap1, upload('ap1-config.txt'))
        f = Download.objects.get()
        _, auditor = self.role('Auditors', map='view', device_files='view')
        self.client.force_login(auditor)
        self.assertEqual(self.client.get(self.path(f)).status_code, 200)
        self.keep_types(auditor, self.ap)                   # access points are kept from it
        self.assertEqual(self.client.get(self.path(f)).status_code, 404)
        _, manager = self.role('Network', map='view', device_files='edit')
        self.keep_types(manager, self.ap)
        self.assertEqual(self.put_on(self.ap1, upload('more.txt'), user=manager).status_code, 404)

    def test_a_role_that_manages_device_files_and_not_the_map_adds_them_and_deletes_them(self):
        _, manager = self.role('Network', map='view', device_files='edit')
        answer = self.put_on(self.ap1, upload('a.cfg'), upload('b.cfg'), user=manager)
        self.assertEqual([f['filename'] for f in answer.json()['files']], ['a.cfg', 'b.cfg'])
        self.assertContains(self.client.get('/'), 'id="editmode"')              # the Edit switch, for the files on the map
        f = Download.objects.get(filename='a.cfg')
        stored = self.kept(f)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f'/api/files/{f.pk}/').status_code, 200)
        self.assertEqual((Download.objects.filter(pk=f.pk).exists(), stored.exists()), (False, False))
        self.assertEqual(self.client.patch(f'/api/devices/{self.ap1.pk}/', '{"name": "x"}', content_type='application/json').status_code, 403)

    def test_a_file_one_may_only_download_is_not_changed_by_managing_another_kind(self):
        self.put_on(self.ap1, upload('ap1-config.txt'))
        f = Download.objects.get()
        _, librarian = self.role('Library', map='view', downloads='edit', device_files='view')      # manages the general files only
        self.as_(librarian)
        self.client.cookies[cookie('editing')] = '1'
        for sent in ({f'f{f.pk}-remove': 'on'}, {f'f{f.pk}-name': 'Renamed'}):
            said = self.client.post('/downloads/', sent, headers={'X-Requested-With': 'fetch'}).json()
            self.assertEqual((said['ok'], list(Download.objects.values_list('filename', flat=True))), (False, [f.filename]))

    def test_files_are_not_added_from_downloads_to_a_device_the_login_is_not_shown(self):
        _, manager = self.role('Network', map='view', device_files='edit')
        self.keep_types(manager, self.ap)
        self.as_(manager)
        self.client.cookies[cookie('editing')] = '1'
        r = self.client.post(paths.place_path('device', self.ap1.pk, paths.Known()), {'new-file': [upload('x.cfg')]}, headers={'X-Requested-With': 'fetch'})
        self.assertEqual((r.status_code, Download.objects.exists()), (404, False))

    def test_a_device_deleted_takes_its_files_with_it(self):
        self.put_on(self.ap1, upload('ap1-config.txt'))
        stored = self.kept(Download.objects.get())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f'/api/devices/{self.ap1.pk}/').status_code, 200)
        self.assertEqual((Download.objects.exists(), stored.exists()), (False, False))

    def test_a_models_files_are_for_device_and_model_files_and_not_for_downloads(self):
        self.for_model('Aruba AP-515', upload('ap515-firmware.bin'))
        f = Download.objects.get()
        self.as_(self.viewer)                               # Staff: the general downloads, and no sign of the others
        self.assertEqual((self.client.get(f'/api/devices/{self.ap1.pk}/').json()['model_files'], self.client.get(self.path(f)).status_code), ([], 404))
        self.assertNotContains(self.client.get(f'/inventory/models/{self.ap_model.pk}/'), 'ap515-firmware')
        self.staff_may(device_files='view')
        self.assertEqual([x['filename'] for x in self.client.get(f'/api/devices/{self.ap1.pk}/').json()['model_files']], ['ap515-firmware.bin'])
        self.assertContains(self.client.get(f'/inventory/models/{self.ap_model.pk}/'), 'ap515-firmware.bin')
        self.assertEqual(self.client.get(self.path(f)).status_code, 200)

    def test_a_role_without_device_and_model_files_is_shown_no_sign_of_them(self):
        self.add(upload('setup.exe'), **{'new-tag': 'Apps'})
        self.for_model('Aruba AP-515', upload('ap515-firmware.bin'))
        self.put_on(self.ap1, upload('ap1-config.txt'))
        self.as_(self.viewer)
        said = self.client.get('/downloads/').content.decode()
        self.assertIn('setup.exe', said)
        for page in ('/downloads/', '/downloads/models/', paths.place_path('model', self.ap_model.pk, paths.Known()), paths.place_path('device', self.ap1.pk, paths.Known())):
            r = self.client.get(page)
            self.assertEqual(r.status_code, 200 if page == '/downloads/' else 404, page)       # (the others are not there at all)
            for sign in ('Devices &amp; models', 'ap515-firmware', 'ap1-config', 'For every', 'models and devices'):
                self.assertNotIn(sign, r.content.decode(), (page, sign))
        told = self.client.get(f'/api/devices/{self.ap1.pk}/').json()
        self.assertEqual((told['files'], told['model_files']), ([], []))
        self.assertEqual(self.client.get('/').context['config']['deviceFiles'], '')         # (and the map's panel says nothing of files)
        found = lambda q: [r['name'] for r in self.client.get(f'/api/search/?q={q}').json()['results'] if r['kind'] == 'file']
        self.assertEqual((found('ap515'), found('config'), found('setup')), ([], [], ['setup.exe']))

    def test_a_file_put_on_a_device_for_its_model_is_for_every_device_of_it(self):
        ap2 = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-2', x=6, y=6, product=self.ap_model)
        bare = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-9', x=7, y=7)
        answer = self.put_on(self.ap1, upload('ap515-fw.bin'), every=True).json()
        self.assertEqual((answer['files'], [x['filename'] for x in answer['model_files']]), ([], ['ap515-fw.bin']))
        f = Download.objects.get()
        self.assertEqual((f.device, f.product), (None, self.ap_model))
        self.assertEqual([x['filename'] for x in self.client.get(f'/api/devices/{ap2.pk}/').json()['model_files']], ['ap515-fw.bin'])
        refused = self.put_on(bare, upload('x.bin'), every=True)
        self.assertEqual((refused.status_code, 'has no model' in refused.json()['error']), (400, True))
        self.put_on(self.ap1, upload('ap1-config.txt'))                     # and its own, for it alone
        self.assertEqual(self.client.get(f'/api/devices/{ap2.pk}/').json()['files'], [])

    def test_a_models_file_is_deleted_from_a_devices_panel_for_every_device_of_it(self):
        ap2 = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-2', x=6, y=6, product=self.ap_model)
        self.put_on(self.ap1, upload('ap515-fw.bin'), every=True)
        self.put_on(ap2, upload('ap2-config.txt'))
        f = Download.objects.get(filename='ap515-fw.bin')
        stored = self.kept(f)
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.delete(f'/api/files/{f.pk}/?device={ap2.pk}')
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(([x['filename'] for x in answer.json()['files']], answer.json()['model_files']), (['ap2-config.txt'], []))       # what the panel of ap2 now lists
        self.assertEqual((Download.objects.filter(pk=f.pk).exists(), stored.exists()), (False, False))
        self.assertEqual(self.client.get(f'/api/devices/{self.ap1.pk}/').json()['model_files'], [])


class FindingTests(FilesBase):
    def test_the_search_finds_files_by_name_and_tag_as_far_as_the_login_may_have_them(self):
        self.add(upload('UPD-7.1.exe'), **{'new-tag': 'Drivers'})
        self.put_on(self.ap1, upload('ap1-config.txt'))
        self.for_model('Aruba AP-515', upload('ap515-fw.bin'))
        self.client.force_login(self.viewer)
        found = lambda q: [(r['name'], r['url'], r['where']) for r in self.client.get(f'/api/search/?q={q}').json()['results'] if r['kind'] == 'file']
        self.assertEqual(found('upd'), [('UPD-7.1.exe', '/downloads/?file=UPD-7.1.exe', '')])     # (to the file itself: its folder's page, the file open)
        self.assertEqual(found('drivers'), [('UPD-7.1.exe', '/downloads/?file=UPD-7.1.exe', '')])
        self.assertEqual((found('config'), found('fw')), ([], []))
        self.client.force_login(self.it)
        # (each leads to Downloads opened on what it is for: the device, the model)
        self.assertEqual(found('config'), [('ap1-config.txt', f'/downloads/devices/{self.ap1.pk}/?file=ap1-config.txt', 'AP-1')])
        self.assertEqual(found('fw'), [('ap515-fw.bin', '/downloads/models/Aruba%20AP-515/?file=ap515-fw.bin', 'Aruba AP-515')])

    def test_the_page_opens_on_the_general_files_and_narrows_each_list_its_own_way(self):
        self.add(upload('a.exe'), **{'new-tag': 'Apps'})
        self.add(upload('b.iso'), **{'new-tag': 'OS images'})
        self.for_model('Aruba AP-515', upload('c.bin'))
        self.put_on(self.ap1, upload('d.cfg'))
        names = lambda address: [f.filename for f in self.client.get(address).context['rows']]
        apps = Tag.objects.get(name='Apps')
        self.assertEqual(names('/downloads/'), ['a.exe', 'b.iso'])                     # the general files alone
        self.assertEqual(names(f'/downloads/?tag={apps.pk}'), ['a.exe'])
        self.assertEqual(names('/downloads/?q=a.exe'), ['a.exe'])
        self.assertEqual(names('/downloads/models/'), ['c.bin', 'd.cfg'])         # a model's and a device's own
        self.assertEqual(names(paths.place_path('model', self.ap_model.pk, paths.Known())), ['c.bin', 'd.cfg'])            # the model's own, then its devices'
        self.assertEqual(names('/downloads/models/?sort=for'), ['c.bin', 'd.cfg'])            # (sorted within each group: the models' files, then the devices')
        page = self.client.get('/downloads/models/').context
        under = {r['title']: [(c['name'], c['n']) for c in r['rows']] for r in page['under']}
        self.assertEqual((under, [(c['name'], c['n']) for c in page['stack']['before']], [(c['name'], c['n']) for c in page['stack']['after']], page['stack']['head']['name']),
                         ({'Models': [('Aruba AP-515', 2)], 'Devices': [('AP-1', 1)]}, [('General', 2), ('Buildings', 0)], [], 'Devices & models'))      # (the collections about the one open; a model counts its own files and its devices')
        self.assertEqual([c['name'] for c in self.client.get(f'/downloads/?tag={apps.pk}').context['stack']['up']], ['General'])        # (a tag is a level down)

    def test_a_row_says_each_thing_once(self):
        """A row of the list says a file's size, the start of its SHA-256 (all of it copied by a press), the day it was
        added and by whom. What a model's file is for is said by the line over the model's files and, at the model's own
        level, by the heading: no column says it again in every row. For and Location are columns where a device has a
        file of its own."""
        self.for_model('Aruba AP-515', upload('c.bin'))
        model = paths.place_path('model', self.ap_model.pk, paths.Known())
        cols = lambda address: (lambda page: (page.context['for_column'], page.content.decode()))(self.client.get(address))
        for address, for_column in (('/downloads/models/', True), (model, False)):          # (the model's files alone)
            f, page = cols(address)
            self.assertEqual(f, for_column, address)
            for gone in ('Every one', 'data-label="Location"'):
                self.assertNotIn(gone, page, address)
            whole = Download.objects.get(filename='c.bin').sha256
            self.assertRegex(page, rf'<td class="n" data-label="Size"><div class="fields"><span>\d+\xa0bytes</span><button type="button" class="hash" data-copy="{whole}"[^>]*>SHA-256 {whole[:8]}…</button></div></td>\s*'
                             r'<td class="quiet" data-label="Added"><div class="fields"><span class="keep" title="Added [^"]+">[^<]+</span><small>by <b>it</b></small></div></td>')
        self.assertIn('For every device of this model', cols(model)[1])
        self.put_on(self.ap1, upload('d.cfg'))          # (one of its devices has a file of its own: whose each is, and where that one is)
        for address in ('/downloads/models/', model):
            f, page = cols(address)
            self.assertTrue(f, address)
            self.assertNotIn('data-label="Location"', page, address)
            self.assertRegex(page, r'<td class="for" data-label="For"><div class="chips place"><a class="ref ref-device"[^>]*>.*?</a><small>Northgate(, [^<]+)?</small></div></td>', address)          # (where a device is stands under its name, from the outside in)
        own = self.client.get(model).content.decode()
        self.assertIn('<td class="for" data-label="For"><div class="chips"></div></td>', own)          # (the model's file, at the model's level: nothing to say)
        self.assertIn('class="hash whole"', self.client.get(model + '?file=c.bin').content.decode())          # (whole, to copy, at the file's own level)


class KeepingTests(FilesBase):
    def test_a_backup_holds_the_files_and_a_restore_brings_back_one_that_is_gone(self):
        from inventory import backups
        import sqlite3
        self.add(upload('driver.exe', b'driver bytes'))
        f = Download.objects.get()

        def named(target):          # (a database that names the file, as General's: a backup holds the files its database names, each with its part)
            with sqlite3.connect(target) as db:
                db.execute('create table inventory_download (file text, product_id integer, device_id integer)')
                db.execute('insert into inventory_download values (?, null, null)', (f.file.name,))
        taken = backups.make(backups.folder(), backups.new_name('manual'), 'manual', ['downloads'], named)
        self.assertEqual((taken / 'files' / f.file.name).read_bytes(), b'driver bytes')
        self.assertIn('downloads', backups.told(taken)['holds'])
        again = backups.make(backups.folder(), backups.new_name('manual'), 'manual', ['downloads'], named)
        self.assertEqual((again / 'files' / f.file.name).stat().st_ino, (taken / 'files' / f.file.name).stat().st_ino)        # kept once, in both
        self.kept(f).unlink()
        self.assertEqual(backups.put_back(taken), (0, []))
        self.assertEqual(self.kept(f).read_bytes(), b'driver bytes')
        nothing = backups.make(backups.folder(), backups.new_name('manual'), 'manual', ['pictures', 'gear', 'settings'], named)
        self.assertFalse((nothing / 'files').exists())                      # left out with Downloads: a file of General is none of the others'

    def test_a_backup_brought_from_elsewhere_keeps_its_files(self):
        import io
        import zipfile
        from inventory import backups
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as z:
            z.writestr('db.sqlite3', b'')
            z.writestr('files/driver-abcdefg.exe', b'driver')
            z.writestr('files/../../escape.exe', b'no')
        with self.assertRaises(ValueError):             # (the database in it is no database: what matters here is what is taken out)
            backups.take_in([out.getvalue()])
        self.assertTrue(backups.FILE.match('files/driver-abcdefg.exe'))
        self.assertFalse(backups.FILE.match('files/../../escape.exe'))
        self.assertFalse(backups.FILE.match('files/sub/x.exe'))

    def test_a_map_file_names_the_devices_files_and_brings_them_back_where_they_are_kept(self):
        from inventory import mapfile
        self.put_on(self.ap1, upload('ap1-config.txt', b'config'))
        kept = Download.objects.get().file.name
        data = json.loads(json.dumps(mapfile.dump_building(self.floor.building)))
        said = data['floors'][0]['devices'][0]['files']
        self.assertEqual([(f['filename'], f['file']) for f in said], [('ap1-config.txt', kept)])
        with self.captureOnCommitCallbacks(execute=True):
            building = mapfile.load_building(data, replace=True)
        f = Download.objects.get()
        self.assertEqual((f.device.floor.building, f.filename, f.file.name, building.left_out), (building, 'ap1-config.txt', kept, []))
        self.assertEqual(self.kept(f).read_bytes(), b'config')              # the file itself was not let go of with the old device
        data['building']['name'] = 'Elsewhere'
        data['floors'][0]['devices'][0]['ip'] = None
        elsewhere = mapfile.load_building(data)                             # a second building cannot take the same file: it is said
        self.assertEqual(Download.objects.filter(device__floor__building=elsewhere).count(), 0)
        self.assertIn('not on this server', ' '.join(elsewhere.left_out))


class OutOfSightTests(FilesBase):
    """What a login may not have stays out of its sight and reach: a refused save, a large upload, the tags offered, a tag's
    box, a long name, and a map file's names."""

    def test_a_refused_save_names_no_file_the_login_may_not_have(self):
        self.put_on(self.ap1, upload('core running-config.txt'))
        self.for_model('Aruba AP-515', upload('vault-firmware.bin'))
        _, librarian = self.role('Librarian', downloads='edit')
        self.client.force_login(librarian)
        for f in Download.objects.all():
            said = self.client.post('/downloads/', {f'f{f.pk}-name': 'mine now'}, headers={'X-Requested-With': 'fetch'}).json()
            self.assertEqual((said['ok'], 'was deleted after this page was opened' in said['message'], f.filename in said['message']), (False, True, False), f.filename)
        self.assertEqual(set(Download.objects.values_list('filename', flat=True)), {'core running-config.txt', 'vault-firmware.bin'})

    def test_only_a_login_that_manages_files_sends_a_file_of_gigabytes(self):
        from unittest import mock
        from django.test import RequestFactory
        from inventory.security import Limits
        _, people_editor = self.role('Secretary', people='edit')
        _, librarian = self.role('Librarian', downloads='edit')

        def answer(user, size):
            request = RequestFactory().post('/downloads/', CONTENT_LENGTH=str(size))
            request.user = user
            with mock.patch('inventory.security.shutil.disk_usage', return_value=mock.Mock(free=10 * 1024 ** 3)):
                return Limits(lambda request: mock.Mock(status_code=200))(request).status_code
        self.assertEqual((answer(people_editor, 1500 * 1024 ** 2), answer(librarian, 1500 * 1024 ** 2)), (413, 200))

    def test_the_tags_offered_are_those_of_the_place_open(self):
        self.add(upload('a.exe'), **{'new-tag': 'Apps'})
        self.add(upload('b.iso'), **{'new-tag': ['OS images', 'apps']})            # (a tag of a name the place has is that one, in any capitalization)
        self.for_model('Aruba AP-515', upload('c.bin'), **{'new-tag': 'Vault keys'})
        self.assertEqual(self.client.get('/downloads/').context['place_tags'], ['Apps', 'OS images'])
        self.assertEqual(sorted(Tag.objects.values_list('name', 'color')), [('Apps', 'red'), ('OS images', 'orange')])       # (each new one in the next color)

    def test_a_tags_box_takes_one_tag_and_one_too_long_is_refused_with_its_file(self):
        """Each Tags box is one tag. Its example names one (it read "e.g. Apps, Licenses": typed so, that is one tag of
        that whole name), and a name over 40 characters is refused with its file, where it was cut without a word."""
        self.assertTrue(self.add(upload('a.exe'), **{'new-tag': 'Apps, Licenses'})['ok'])
        self.assertEqual(list(Tag.objects.values_list('name', flat=True)), ['Apps, Licenses'])
        self.assertContains(self.client.get('/downloads/'), 'name="new-tag" maxlength="40" list="filetags" placeholder="e.g. Apps" aria-label="Tag"')
        long = 'Curriculum and Instruction 2026-27 Forms B'
        said = self.add(upload('b.iso'), **{'new-tag': long})
        self.assertEqual((said['ok'], said['message']), (False, f'"{long[:40]}…" is too long: a tag\'s name can be up to 40 characters.'))
        self.assertEqual((Tag.objects.count(), Download.objects.filter(filename='b.iso').exists()), (1, False))

    def test_what_is_added_with_a_tag_open_goes_with_the_tag_however_the_same_save_names_it(self):
        """With a tag open, the forms that add hold its name (1.2). Found in review: renamed in the same Save, the tag
        was looked for by the old name once it had the new one, so what was added came with a new tag of the old name,
        and stood outside the list it was added to. One deleted in the same Save came back likewise."""
        self.add(upload('a.exe'), **{'new-tag': 'Forms'})
        tag = Tag.objects.get()
        self.assertTrue(self.add(upload('b.pdf'), **{f't{tag.pk}-name': 'Paperwork', 'new-tag': 'Forms'})['ok'])
        self.assertEqual([(t.pk, t.name, t.files.count()) for t in Tag.objects.all()], [(tag.pk, 'Paperwork', 2)])
        self.assertTrue(self.add(**{f't{tag.pk}-name': 'Office', 'adding': 'folder', 'new-folder': 'HR', 'new-folder-tag': 'Paperwork'})['ok'])
        self.assertEqual([(t.pk, t.name, t.files.count(), t.folders.count()) for t in Tag.objects.all()], [(tag.pk, 'Office', 2, 1)])
        self.assertTrue(self.add(upload('c.pdf'), **{f't{tag.pk}-remove': 'on', 'new-tag': ['Office', 'Plans']})['ok'])
        self.assertEqual([(t.name, t.files.count()) for t in Tag.objects.all()], [('Plans', 1)])

    def test_a_long_name_is_kept_whole(self):
        long = 'Very long driver package name ' * 8 + '.zip'
        self.assertTrue(self.add(upload(long))['ok'])
        self.assertEqual(Download.objects.get().filename, long)

    def test_a_map_file_names_nothing_but_a_file_kept_as_files_are(self):
        import os
        from inventory import mapfile
        self.put_on(self.ap1, upload('ap1.cfg', b'config'))
        kept = Download.objects.get()
        Download.objects.all().delete()                     # (the row gone and the file still there, as on a building replaced)
        folder = hosting.DATA / 'files'
        os.symlink(folder / kept.file.name, folder / 'linked-abcdefg.cfg')
        for name in ('.', '..', '', 'files', '../db.sqlite3', 'sub/x-abcdefg.cfg', 'ap1.cfg', 'linked-abcdefg.cfg', 'nothere-abcdefg.cfg'):
            self.assertEqual(mapfile.file_named(name), '', name)
        self.assertEqual(mapfile.file_named(kept.file.name), kept.file.name)


class FilesByRoleTests(FilesBase):
    """Files by role: a model's go with it, a checksum is worked out as a file arrives, a full disk is said, models are
    chosen by who manages their files, and a device's files stay out of sight of a login not shown it."""

    def test_a_model_deleted_takes_its_files_with_it_and_none_becomes_general(self):
        self.for_model('Aruba AP-515', upload('ap515-fw.bin'))
        stored = self.kept(Download.objects.get())
        with self.captureOnCommitCallbacks(execute=True):
            said = self.client.post(f'/inventory/models/{self.ap_model.pk}/', {f'm{self.ap_model.pk}-remove': 'on'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual((Download.objects.exists(), stored.exists(), list(downloads.general())), (False, False, []))
        self.ap1.refresh_from_db()
        self.assertIsNone(self.ap1.product)                                 # (its devices stay, without a model)

    def test_a_files_checksum_is_worked_out_as_it_arrives_and_not_read_again_in_the_save(self):
        from unittest import mock
        body = b'an installer ' * 5000
        with mock.patch('inventory.downloads.hashlib') as hashing:          # (the save would read it again with this)
            self.assertTrue(self.add(upload('setup.exe', body))['ok'])
        self.assertFalse(hashing.sha256.called)
        self.assertEqual(Download.objects.get().sha256, hashlib.sha256(body).hexdigest())
        made = SimpleUploadedFile('kept.exe', b'MZ')                        # (one not uploaded by a browser is read for it)
        self.assertEqual(downloads.take(made, self.it).sha256, hashlib.sha256(b'MZ').hexdigest())

    def test_files_on_their_way_when_the_disk_fills_are_let_go_of_and_the_save_says_why(self):
        from unittest import mock
        from django.test import override_settings
        with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0), mock.patch('inventory.uploads.EVERY', 1), \
                mock.patch('inventory.uploads.shutil.disk_usage', return_value=mock.Mock(free=0)):
            said = self.add(upload('os.iso', b'image' * 1000))
            answer = self.put_on(self.ap1, upload('ap1.cfg', b'config' * 100))
            logo = self.client.post('/settings/', {'logo': upload('logo.png', b'\x89PNG' + b'0' * 100)}, headers={'X-Requested-With': 'fetch'})
            plain = self.client.post('/settings/', {'logo': upload('logo.png', b'\x89PNG' + b'0' * 100)})
        self.assertEqual((said['ok'], 'disk filled up' in said['message']), (False, True))
        self.assertEqual((answer.status_code, 'disk filled up' in answer.json()['error']), (507, True))
        # (Any page: Settings' logo, which said "Saved." with the picture missing, found in the review of 1.3.2.)
        self.assertEqual((logo.status_code, logo.json()['ok'], 'disk filled up' in logo.json()['message']), (507, False, True))
        self.assertEqual((plain.status_code, b'disk filled up' in plain.content), (507, True))
        self.assertFalse(Download.objects.exists())
        self.assertEqual([p.name for p in (hosting.DATA / 'uploads').glob('*')], [])          # (nothing of them left on the disk)

    def test_a_role_that_manages_device_and_model_files_chooses_models_and_one_that_manages_downloads_need_not(self):
        _, network = self.role('Network', map='view', device_files='edit')
        _, librarian = self.role('Librarian', downloads='edit')
        self.client.force_login(network)
        self.assertEqual(self.client.get('/api/models/').status_code, 200)
        self.client.force_login(librarian)
        self.assertEqual(self.client.get('/api/models/').status_code, 403)

    def test_a_guest_who_could_open_nothing_is_not_offered_the_button(self):
        access.set_guest(True)
        self.client.logout()
        self.assertContains(self.client.get('/accounts/login/'), 'Continue as guest')
        Role.objects.filter(key='guest').update(map='')
        self.assertNotContains(self.client.get('/accounts/login/'), 'Continue as guest')
        self.client.post('/accounts/login/', {'guest': '1'})
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_a_restricted_devices_files_are_out_of_every_list_search_and_delete_for_a_role_not_shown_it(self):
        self.put_on(self.ap1, upload('ap1-config.txt'))
        f = Download.objects.get()
        _, network = self.role('Network', map='view', device_files='edit')
        self.keep_types(network, self.ap)                                   # access points are kept from it
        self.as_(network)
        self.assertEqual([x.filename for x in self.client.get('/downloads/models/').context['rows']], [])
        self.assertEqual([r for r in self.client.get('/api/search/?q=ap1').json()['results'] if r['kind'] == 'file'], [])
        self.assertEqual(self.client.delete(f'/api/files/{f.pk}/').status_code, 404)
        self.assertTrue(Download.objects.filter(pk=f.pk).exists())

    def test_a_delete_sends_back_only_the_lists_of_a_device_the_login_sees(self):
        self.put_on(self.ap1, upload('ap1-config.txt', b'secret'))
        self.for_model('Aruba AP-515', upload('ap515-fw.bin'))
        _, network = self.role('Network', map='view', device_files='edit')          # shown every type, and the buildings that are not hidden:
        Building.objects.filter(pk=self.floor.building_id).update(hidden=True)      # AP-1's is hidden
        self.as_(network)
        model_file = Download.objects.get(filename='ap515-fw.bin')
        answer = self.client.delete(f'/api/files/{model_file.pk}/?device={self.ap1.pk}').json()
        self.assertEqual(answer, {'files': [], 'model_files': []})                  # (not AP-1's, which this role is not shown)


class RefusedUploadTests(Base):
    """An upload turned away unread (from nobody logged in, or with no room for it) is not read by the web server
    either: it is told to hang up, as it does by itself only for 413 (see config/web.py, Unread)."""

    def test_the_web_server_is_told_to_hang_up_after_a_refusal(self):
        import io
        import types
        from config import web

        class Gateway:                                  # as cheroot's: start_response is its method, and it holds the request
            def __init__(self):
                self.req, self.said = types.SimpleNamespace(close_connection=False), []

            def start_response(self, status, headers, exc_info=None):
                self.said.append(status)

        for status in ('401 Unauthorized', '507 Insufficient Storage', '200 OK'):
            gateway, stream = Gateway(), io.BytesIO(b'x' * 10)
            stream.remaining = 10

            def app(environ, start_response, status=status):
                start_response(status, [])
                return [b'']
            list(web.Unread(app)({'REQUEST_METHOD': 'POST', 'PATH_INFO': '/downloads/', 'CONTENT_LENGTH': str(50 * 1024 ** 3), 'wsgi.input': stream}, gateway.start_response))
            self.assertEqual(gateway.req.close_connection, status != '200 OK', status)



class FilesOfARequestTests(FilesBase):
    """Every file of a request looked at, a model deleted with files said in the log, and the guest let in to nothing
    told so."""

    def test_every_file_of_a_request_is_looked_at_and_none_after_one_let_go_of_is_kept(self):
        import errno
        from unittest import mock
        from django.core.files.uploadhandler import TemporaryFileUploadHandler
        from django.test import override_settings
        with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0), mock.patch('inventory.uploads.shutil.disk_usage', return_value=mock.Mock(free=0)):
            said = self.add(upload('a.msi', b'small'), upload('b.msi', b'small'), upload('c.msi', b'small'))       # (each far under a look's worth)
        self.assertEqual((said['ok'], 'disk filled up' in said['message']), (False, True))
        # The disk filling between two looks, or a quota on it: said, not a server error. What was waiting to be written is
        # refused again as the file closes (found in 1.3.1: a quota on the data folder's disk, and "Something went wrong").
        for why in (errno.ENOSPC, errno.EDQUOT):
            def full(handler, raw, start):
                real = handler.file.close

                def close():
                    if not handler.file.closed:
                        real()
                        raise OSError(why, os.strerror(why))
                handler.file.close = close
                raise OSError(why, os.strerror(why))
            for broken in (mock.patch.object(TemporaryFileUploadHandler, 'receive_data_chunk', autospec=True, side_effect=full),
                           mock.patch.object(TemporaryFileUploadHandler, 'file_complete', side_effect=OSError(why, os.strerror(why)))):
                with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0), broken:
                    said = self.add(upload('d.msi', b'small'), upload('e.msi', b'small'))
                self.assertEqual((said['ok'], 'disk filled up' in said['message']), (False, True), why)
        self.assertFalse(Download.objects.exists())
        self.assertEqual([p.name for p in (hosting.DATA / 'uploads').glob('*')], [])          # (nothing of them left on the disk)
        with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0), mock.patch.object(TemporaryFileUploadHandler, 'receive_data_chunk', side_effect=OSError(errno.EIO, 'I/O error')), \
                self.assertRaises(OSError):
            self.add(upload('f.msi', b'small'))                             # (any other failing write is the fault it is, and is not passed over)

    def test_a_model_deleted_with_files_says_which_in_the_log(self):
        from inventory import security
        self.for_model('Aruba AP-515', upload('ap515-fw.bin'))
        with self.assertLogs(security.changes, 'INFO') as logged:
            self.client.post(f'/inventory/models/{self.ap_model.pk}/', {f'm{self.ap_model.pk}-remove': 'on'}, headers={'X-Requested-With': 'fetch'})
        self.assertTrue(any('deleted the model "Aruba AP-515", and with it its files: ap515-fw.bin' in line for line in logged.output), logged.output)

    def test_the_users_page_says_when_guests_are_let_in_to_nothing(self):
        access.set_guest(True)
        self.client.force_login(self.it)
        self.assertNotContains(self.client.get('/settings/'), 'No access: the button is hidden')
        Role.objects.filter(key='guest').update(map='')
        self.assertContains(self.client.get('/settings/'), 'No access: the button is hidden')


class StaffFilesTests(FilesBase):
    """A person's own files: kept for them, added on their page or in Downloads, for them and the logins with Settings."""

    def setUp(self):
        super().setUp()
        from inventory.models import Person
        self.teacher = Person.objects.create(first_name='Avery', last_name='Collins', role='5th grade')
        self.teacher.rooms.add(self.room)
        self.save_as = lambda user, url, **fields: (self.as_(user), self.client.post(url, fields, headers={'X-Requested-With': 'fetch'}).json())[1]

    def test_they_are_added_on_the_persons_page_and_in_downloads_by_name_and_go_with_them(self):
        said = self.save_as(self.it, f'/people/{self.teacher.pk}/', **{'new-file': [upload('Lesson plans.docx')], 'new-for': 'person', 'new-person-id': self.teacher.pk})
        self.assertTrue(said['ok'], said)
        said = self.save_as(self.it, '/downloads/people/', **{'new-file': [upload('Field trip.mp4')], 'new-for': 'person', 'new-person': 'Avery Collins'})
        self.assertTrue(said['ok'], said)
        self.assertEqual(sorted(self.teacher.downloads.values_list('filename', flat=True)), ['Field trip.mp4', 'Lesson plans.docx'])
        self.assertEqual(set(Download.objects.values_list('product', 'device', 'account', 'building')), {(None, None, None, None)})       # (theirs alone)
        said = self.save_as(self.it, '/downloads/people/', **{'new-file': [upload('x.pdf')], 'new-for': 'person', 'new-person': 'Nobody Here'})
        self.assertEqual((said['ok'], 'Nobody here is called' in said['message']), (False, True))
        page = self.client.get(paths.place_path('person', self.teacher.pk, paths.Known())).context
        self.assertEqual(([f.filename for f in page['rows']], page['level'], page['stack']['head']['name']), (['Field trip.mp4', 'Lesson plans.docx'], 'person', 'Avery Collins'))
        from inventory.models import Person
        other = Person.objects.create(first_name='Avery', last_name='Collins-Reyes')
        from inventory import people
        people.merge(other, self.teacher)                   # merged into another entry: the files are the one kept's
        self.assertEqual(other.downloads.count(), 2)
        with self.captureOnCommitCallbacks(execute=True):
            other.delete()                                  # and deleted with them
        self.assertFalse(Download.objects.exists())


    def test_added_at_the_front_of_users_they_carry_the_tags_typed(self):
        """The Add form at Users' front has a Tags box, as the one on a person's own files has: the tags typed are that
        person's own. With a tag of the front chosen (every user's tag of one name), its name stands in the first box,
        so that what is added there is listed there."""
        self.save_as(self.it, f'/people/{self.teacher.pk}/', **{'new-file': [upload('Lesson plans.docx')], 'new-for': 'person', 'new-person-id': self.teacher.pk})      # (Users is there once anything is kept for someone)
        said = self.save_as(self.it, '/downloads/people/', **{'new-file': [upload('Field trip.mp4')], 'new-for': 'person', 'new-person': 'Avery Collins', 'new-tag': ['Trips', '']})
        self.assertTrue(said['ok'], said)
        self.assertEqual(list(self.teacher.downloads.get(filename='Field trip.mp4').tags.values_list('name', 'person')), [('Trips', self.teacher.pk)])
        page = self.client.get('/downloads/people/?tagged=trips')
        self.assertEqual((page.context['adds'], [f.filename for f in page.context['rows']]), (True, ['Field trip.mp4']))
        self.assertContains(page, 'name="new-tag" maxlength="40" list="filetags" value="Trips"')
        self.assertContains(self.client.get('/downloads/people/'), 'name="new-tag" maxlength="40" list="filetags" placeholder')

    def test_they_are_theirs_and_the_admins_and_shown_to_nobody_else(self):
        self.save_as(self.it, f'/people/{self.teacher.pk}/', **{'new-file': [upload('Gradebook.xlsx')], 'new-for': 'person', 'new-person-id': self.teacher.pk})
        f = Download.objects.get()
        _, office = self.role('Office', people='edit', downloads='edit')          # People to change, and the general files: not anyone's own
        self.as_(office)
        self.assertEqual(self.client.get(self.path(f)).status_code, 404)
        self.assertEqual(self.client.get('/downloads/people/').status_code, 404)
        self.assertNotContains(self.client.get(f'/people/{self.teacher.pk}/'), 'Gradebook')
        self.assertEqual([r for r in self.client.get('/api/search/?q=gradebook').json()['results'] if r['kind'] == 'file'], [])
        said = self.save_as(office, f'/people/{self.teacher.pk}/', **{'new-file': [upload('x.pdf')], 'new-for': 'person', 'new-person-id': self.teacher.pk})
        self.assertEqual((said['ok'], 'cannot add or change files for this person' in said['message']), (False, True))
        self.as_(office)
        self.assertEqual(self.client.post('/downloads/people/', {'new-file': [upload('x.pdf')], 'new-for': 'person', 'new-person': 'Avery Collins'}).status_code, 404)
        Role.objects.filter(key='guest').update(own_files=True, downloads='view')        # (a guest is anyone: no files are its own)
        self.as_(access.set_guest(True))
        self.assertEqual(self.client.get(self.path(f)).status_code, 404)
        self.assertEqual(self.client.get('/downloads/').context['page'].views, ['general'])

    def test_an_email_login_manages_its_own_in_my_files_and_sees_nobody_elses(self):
        from inventory.models import Person
        self.teacher.email = 'acollins@school.example'
        self.teacher.save()
        other = Person.objects.create(first_name='Morgan', last_name='Lee', email='mlee@school.example')
        avery = self.email_login(self.teacher)
        Role.objects.filter(key='email').update(own_files=True)             # (email logins with My files: Users is there, to add theirs in)
        theirs = self.save_as(self.it, '/downloads/people/', **{'new-file': [upload('Lesson plans.docx')], 'new-for': 'person', 'new-person': 'Avery Collins'})
        self.assertTrue(theirs['ok'], theirs)
        self.save_as(self.it, '/downloads/people/', **{'new-file': [upload('Other.pdf')], 'new-for': 'person', 'new-person': 'Morgan Lee'})
        mine, not_mine = self.teacher.downloads.get(), other.downloads.get()
        self.as_(avery)
        home = paths.place_path('person', self.teacher.pk, paths.Known())
        self.assertEqual(downloads.first_page(avery), home)        # Downloads opens on their own files, not the general ones
        page = self.client.get(home)
        self.assertEqual((page.context['collection'], page.context['stack']['head']['name'], [f.filename for f in page.context['rows']]),
                         ('mine', 'My files', ['Lesson plans.docx']))
        self.assertEqual(page.context['page'].views, ['mine', 'general'])
        self.assertEqual((self.client.get(self.path(mine)).status_code, self.client.get(self.path(not_mine)).status_code), (200, 404))
        self.assertEqual(self.client.get(paths.place_path('person', other.pk, paths.Known())).status_code, 404)       # (another person is not there)
        self.client.cookies[cookie('editing')] = '1'
        said = self.client.post(home, {'new-file': [upload('Seating chart.pdf')], 'new-for': 'person', 'new-person-id': other.pk,
                                       f'f{mine.pk}-name': 'Plans'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(sorted(self.teacher.downloads.values_list('filename', flat=True)), ['Plans.docx', 'Seating chart.pdf'])      # theirs, whoever the form named
        self.assertEqual(other.downloads.count(), 1)
        said = self.client.post(home, {f'f{not_mine.pk}-remove': 'on'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((said['ok'], other.downloads.count()), (False, 1))              # another's is, to them, not there
        self.assertEqual([r['url'] for r in self.client.get('/api/search/?q=seating').json()['results'] if r['kind'] == 'file'],
                         [f'{home}?file=Seating%20chart.pdf'])
        self.assertEqual([r for r in self.client.get('/api/search/?q=other').json()['results'] if r['kind'] == 'file'], [])
        self.assertNotContains(self.client.get(f'/people/{self.teacher.pk}/'), 'id="files"')          # (their own page shows no files: those are in My files)

    def test_an_email_login_without_its_own_files_is_not_handed_them(self):
        self.teacher.email = 'acollins@school.example'
        self.teacher.save()
        said = self.save_as(self.it, f'/people/{self.teacher.pk}/', **{'new-file': [upload('Lesson plans.docx')], 'new-for': 'person', 'new-person-id': self.teacher.pk})
        self.assertTrue(said['ok'], said)
        mine = self.teacher.downloads.get()
        avery = self.email_login(self.teacher)
        Role.objects.filter(key='email').update(own_files=False)
        self.as_(avery)
        self.assertEqual(self.client.get(self.path(mine)).status_code, 404)

    def test_a_large_upload_is_let_through_to_a_page_only_for_the_role_that_manages_its_files(self):
        from unittest import mock
        from django.test import RequestFactory
        from inventory.security import Limits
        self.teacher.email = 'acollins@school.example'
        self.teacher.save()
        avery = self.email_login(self.teacher)
        Role.objects.filter(key='email').update(own_files=True)
        _, office = self.role('Office', people='edit')
        _, network = self.role('Network', inventory='view', device_files='edit')

        def answer(user, path, size=1500 * 1024 ** 2):
            request = RequestFactory().post(path, CONTENT_LENGTH=str(size))
            request.user = user
            with mock.patch('inventory.security.shutil.disk_usage', return_value=mock.Mock(free=10 * 1024 ** 3)):
                return Limits(lambda request: mock.Mock(status_code=200))(request).status_code
        person, model = f'/people/{self.teacher.pk}/', f'/inventory/models/{self.ap_model.pk}/'
        self.assertEqual([answer(self.it, person), answer(avery, person), answer(office, person), answer(avery, paths.place_path('person', self.teacher.pk, paths.Known())),
                          answer(network, model), answer(avery, model), answer(self.it, '/people/')],
                         [200, 413, 413, 200, 200, 413, 413])          # (a person's files on their page are an admin's; their own, in Downloads)


class ModelPageFilesTests(FilesBase):
    def test_a_models_files_stand_with_what_is_known_of_it_over_the_buildings_it_is_in(self):
        """On a model's page its files follow what is known of it, in the stack's own part of the panel (drawn again in
        place with it), and the buildings it is in come after them: the list of those is as long as the buildings are
        many, and nothing of the model itself waits under it."""
        from inventory.models import Floor
        annex = Floor.objects.create(building=Building.objects.create(name='Annex'), name='1')
        Device.objects.create(floor=annex, type=self.ap, name='AP-2', x=5, y=5, product=self.ap_model)          # (in two buildings: the list of them is offered)
        self.for_model(self.ap_model.label, upload('ap515-manual.pdf'))
        html = self.client.get(f'/inventory/models/{self.ap_model.pk}/').content.decode()
        stack = html.split('<div id="stack" class="flow" data-swap>', 1)[1].split('<div class="foot">', 1)[0]
        self.assertLess(stack.index('<span>Category</span>'), stack.index('<section class="files" id="files">'))
        self.assertLess(stack.index('ap515-manual.pdf'), stack.index('popovertarget="narrow"'))
        self.assertLess(stack.index('popovertarget="narrow"'), stack.index('aria-label="Buildings"'))
        self.assertEqual(html.count('id="files"'), 1)

    def test_a_save_that_merges_the_model_away_takes_along_the_files_added_and_renamed_in_it(self):
        from django.contrib.messages import get_messages
        url, kept = f'/inventory/models/{self.ap_model.pk}/', Product.objects.create(maker='Aruba', name='AP-515 Campus')
        self.as_(self.it)
        for model, name in ((self.ap_model, 'old.txt'), (kept, 'renamed.txt')):
            self.assertTrue(self.client.post(f'/inventory/models/{model.pk}/', {'new-file': [upload(name)], 'new-for': 'model', 'new-model-id': model.pk}, headers={'X-Requested-With': 'fetch'}).json()['ok'])
        old = Download.objects.get(product=self.ap_model)
        r = self.client.post(url, {f'm{self.ap_model.pk}-name': self.ap_model.name, f'm{self.ap_model.pk}-merge': [kept.label, str(kept.pk)], f'f{old.pk}-name': 'renamed',
                                   'new-file': [upload('added-with-merge.txt')], 'new-for': 'model', 'new-model-id': self.ap_model.pk}, headers={'X-Requested-With': 'fetch'})
        self.assertEqual(r.json(), {'ok': True, 'go': f'/inventory/models/{kept.pk}/'})
        self.assertEqual(sorted(Download.objects.filter(product=kept).values_list('filename', flat=True)), ['added-with-merge.txt', 'renamed (2).txt', 'renamed.txt'])
        self.assertFalse(Product.objects.filter(pk=self.ap_model.pk).exists())
        told = str(list(get_messages(r.wsgi_request))[-1])
        self.assertIn('Merged Aruba AP-515 into Aruba AP-515 Campus: ', told)
        self.assertIn('2 files, files renamed: renamed (2).txt', told)          # (as the files stand now)

    def test_a_save_that_deletes_the_model_says_its_files_went_with_it(self):
        from django.contrib.messages import get_messages
        self.as_(self.it)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f'/inventory/models/{self.ap_model.pk}/', {f'm{self.ap_model.pk}-remove': 'on', 'new-file': [upload('with-delete.txt')], 'new-for': 'model',
                                                                            'new-model-id': self.ap_model.pk}, headers={'X-Requested-With': 'fetch'})
        self.assertTrue(r.json()['ok'], r.json())
        self.assertIn('Deleted Aruba AP-515, and with it its 1 file.', str(list(get_messages(r.wsgi_request))[-1]))
        self.assertFalse(Download.objects.exists())

    def test_files_for_a_model_go_to_the_one_picked_and_none_goes_for_one_gone_since(self):
        self.as_(self.it)
        front = '/downloads/models/'
        send = lambda address, **fields: self.client.post(address, {'new-file': [upload('x.bin')], 'new-for': 'model', **fields}, headers={'X-Requested-With': 'fetch'}).json()
        said = send(front, **{'new-model': '', 'new-model-id': self.ap_model.pk})          # (a box sent empty is no model, whatever number came with it: models.picks)
        self.assertEqual((said['ok'], 'Choose the model the files are for.' in said['message']), (False, True), said)
        gone = Product.objects.create(maker='Aruba', name='AP-505')
        pk = gone.pk
        gone.delete()
        Product.objects.create(maker='Aruba', name='AP-505')              # (another of its name since: not the one picked)
        for address, fields in ((front, {'new-model': 'Aruba AP-505', 'new-model-id': pk}), (f'/inventory/models/{self.ap_model.pk}/', {'new-model-id': pk})):
            said = send(address, **fields)
            self.assertEqual((said['ok'], 'no longer in the catalog' in said['message']), (False, True), said)
        self.assertFalse(Download.objects.exists())
        said = send(front, **{'new-model': self.ap_model.label, 'new-model-id': self.ap_model.pk})
        self.assertTrue(said['ok'], said)
        self.assertEqual(Download.objects.get().product, self.ap_model)

    def test_a_models_files_are_added_and_deleted_on_its_page_by_whoever_manages_them(self):
        url = f'/inventory/models/{self.ap_model.pk}/'
        post = lambda user, **fields: (self.as_(user), self.client.post(url, fields, headers={'X-Requested-With': 'fetch'}).json())[1]
        _, network = self.role('Network', inventory='view', device_files='edit')
        said = post(network, **{'new-file': [upload('ap515-fw.bin')], 'new-for': 'model', 'new-model-id': self.ap_model.pk})
        self.assertTrue(said['ok'], said)
        f = Download.objects.get()
        self.assertEqual((f.product, f.device, f.person), (self.ap_model, None, None))
        said = post(network, **{f'm{self.ap_model.pk}-name': 'AP-999'})
        self.assertEqual((said['ok'], 'only its files' in said['message']), (False, True))
        _, stock = self.role('Stock', inventory='edit')                         # the model theirs to change, its files not even theirs to see
        said = post(stock, **{'new-file': [upload('x.bin')], 'new-for': 'model', 'new-model-id': self.ap_model.pk})
        self.assertEqual((said['ok'], 'cannot add files for every Aruba AP-515' in said['message']), (False, True), said)
        self.client.cookies[cookie('editing')] = '1'
        self.assertNotContains(self.client.get(url), 'ap515-fw')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(post(network, **{f'f{f.pk}-remove': 'on'})['ok'])
        self.assertFalse(Download.objects.exists())


class StackTests(FilesBase):
    """Downloads' panel is a stack (stack.py): what an address opens is opened only as far as the login may see it."""

    def test_a_level_opens_only_what_the_login_sees_and_the_front_switches_between_what_it_has(self):
        self.put_on(self.ap1, upload('ap1.cfg'))
        hidden = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='CORE-1', x=9, y=9)
        self.put_on(hidden, upload('core.cfg'))
        _, network = self.role('Network', map='view', device_files='view')
        self.keep_types(network, self.sw)
        self.as_(network)
        self.assertEqual(self.client.get(paths.place_path('device', hidden.pk, paths.Known())).status_code, 404)      # a device it is not shown: not there
        page = self.client.get(paths.place_path('device', self.ap1.pk, paths.Known())).context
        self.assertEqual((page['level'], [layer['key'] for layer in page['stack']['up']], page['stack']['head']['key'], page['stack']['before'] + page['stack']['after']),
                         ('device', ['files:device', f'model:{self.ap_model.pk}'], f'device:{self.ap1.pk}', []))        # (under its model)
        self.as_(self.it)
        page = self.client.get('/downloads/').context['stack']
        self.assertEqual(([c['name'] for c in page['before']], page['head']['name'], [c['name'] for c in page['after']]), ([], 'General', ['Buildings', 'Devices & models']))


    def test_the_heading_has_the_link_of_what_is_open_with_the_tag_chosen_there(self):
        Folder.objects.create(name='Field trip')
        self.add(upload('a.exe'), **{'new-tag': 'Apps'})
        apps = Tag.objects.get(name='Apps')
        link = lambda address: re.findall(r'<span class="headlink">.*?data-copy="([^"]*)"', self.client.get(address).content.decode(), re.S)
        self.client.cookies[cookie('editing')] = '0'
        self.assertEqual(link('/downloads/'), ['/downloads/'])
        self.assertEqual(link(f'/downloads/?tag={apps.pk}&sort=-name'), [f'/downloads/?tag={apps.pk}'])         # (the tag chosen, not how the list is sorted)
        self.assertEqual(link('/downloads/Field%20trip/'), ['/downloads/Field%20trip/'])                         # (a folder's: its own Copy link)
        self.assertEqual(link(paths.place_path('model', self.ap_model.pk, paths.Known())), [paths.place_path('model', self.ap_model.pk, paths.Known())])
        self.assertEqual(link('/downloads/?file=a.exe'), [])                # (a file open has its own Copy link, by its preview)
        self.client.cookies[cookie('editing')] = '1'
        self.assertEqual(link('/downloads/'), [])                           # (nor while editing, its name a box)

class RoomForUploadsTests(FilesBase):
    """How much a login may upload: the largest one file may be, and how much the files it has added may take in all
    (its permissions; an admin's, Settings → Users & permissions). Who added each file is kept, and counted."""

    def test_a_file_larger_than_the_login_may_add_is_refused(self):
        _, librarian = self.role('Librarian', downloads='edit', file_each=0)
        self.as_(librarian)
        said = self.client.post('/downloads/', {'new-file': [upload('setup.exe')], 'new-tag': 'Apps'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((said['ok'], 'your max file size is 0\xa0bytes' in said['message']), (False, True), said)
        self.assertFalse(Download.objects.exists())

    def test_files_in_all_count_what_the_login_has_added(self):
        _, librarian = self.role('Librarian', downloads='edit', files_all=0)
        self.as_(librarian)
        said = self.client.post('/downloads/', {'new-file': [upload('setup.exe')], 'new-tag': 'Apps'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((said['ok'], 'of your 0\xa0bytes storage quota is left' in said['message']), (False, True), said)
        Role.objects.filter(accounts__user=librarian).update(files_all=1)
        self.assertTrue(self.client.post('/downloads/', {'new-file': [upload('setup.exe')], 'new-tag': 'Apps'}, headers={'X-Requested-With': 'fetch'}).json()['ok'])
        f = Download.objects.get()
        self.assertEqual(f.uploader, librarian)
        from inventory import downloads
        access.forget(librarian)                    # (this object's permissions were read as it logged in, before they changed)
        self.assertEqual((downloads.room(librarian)['used'], downloads.room(librarian)['all']), (f.size, 1024 ** 3))
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/').content.decode()
        self.assertIn('data-left="', page)                                  # (the box that chooses files knows what is left)

    def test_an_admins_room_is_set_on_the_users_page(self):
        from config import hosting
        from inventory import downloads
        self.assertEqual((downloads.room(self.it)['each'], downloads.room(self.it)['all']), (100 * 1024 ** 3, None))       # as a copy starts
        self.client.force_login(self.it)
        self.client.post('/settings/', {'admin_file_each': '250', 'admin_files_all': '500'})
        self.assertEqual((hosting.load()['admin_file_each'], hosting.load()['admin_files_all']), (250, 500))
        self.assertEqual(downloads.room(self.it)['all'], 500 * 1024 ** 3)
        self.client.post('/settings/', {'admin_files_all': ''})             # (empty: no limit)
        self.assertIsNone(hosting.load()['admin_files_all'])

    def test_staff_members_are_listed_by_building_and_all_together_and_each_stands_under_their_own(self):
        from inventory.models import Building, Floor, Person, Room
        office = Room.objects.create(floor=self.floor, number='9', name='Office', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        other = Room.objects.create(floor=Floor.objects.create(building=Building.objects.create(name='Annex')), number='1', points=[[0, 0], [9, 0], [9, 9], [0, 9]])
        teacher = Person.objects.create(first_name='Avery', last_name='Collins')
        teacher.rooms.add(office)
        annexed = Person.objects.create(first_name='Blake', last_name='Two')          # (based in the other building: one each)
        annexed.rooms.add(other)
        nowhere = Person.objects.create(first_name='Drew', last_name='Nobody')
        for person in (teacher, annexed, nowhere):              # (kept for them, as their pages keep them: Users is there once anything is)
            downloads.take(upload(f'{person.last_name}.pdf'), self.it, person=person)
        self.client.force_login(self.it)
        page = self.client.get('/downloads/people/').context
        self.assertEqual([(r['title'], [c['name'] for c in r['rows']]) for r in page['under']],
                         [('Buildings', ['Annex', 'Northgate']), ('People', ['Avery Collins', 'Blake Two', 'Drew Nobody'])])
        page = self.client.get(f'/downloads/people/?building={self.floor.building_id}').context
        self.assertEqual((page['stack']['head']['name'], [c['name'] for c in page['under'][0]['rows']], sorted(f.filename for f in page['rows'])),
                         ('Northgate', ['Avery Collins'], ['Collins.pdf']))
        address = lambda person, more='': paths.place_path('person', person.pk, paths.Known()) + more
        up = lambda person, more='': [line['name'] for line in self.client.get(address(person, more)).context['stack']['up']]
        self.assertEqual(up(teacher), ['Users', 'Northgate'])          # picked from everyone: under their one building
        self.assertEqual((up(annexed), self.client.get(address(annexed)).context['under']), (['Users', 'Annex'], []))
        self.assertEqual(up(annexed, f'?building={self.floor.building_id}'), ['Users', 'Annex'])       # (under their own, whichever building they were picked in)
        self.assertEqual((up(nowhere), self.client.get(address(nowhere)).context['under']), (['Users'], []))

    def test_devices_and_models_is_a_tree_of_models_and_their_devices_and_no_model_for_those_without(self):
        from inventory.models import Building, Floor
        annex = Floor.objects.create(building=Building.objects.create(name='Annex'))
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='SW-1', x=7, y=7)          # no model
        self.for_model('Aruba AP-515', upload('ap515-fw.bin'))
        self.put_on(self.ap1, upload('ap1-config.txt'))
        self.put_on(switch, upload('sw1-config.txt'))
        self.client.force_login(self.it)
        known = paths.Known()
        model, none = paths.place_path('model', self.ap_model.pk, known), '/downloads/models/No%20model/'
        device = lambda d: paths.place_path('device', d.pk, known)
        context = lambda address: self.client.get(address).context
        path = lambda address: [line['name'] for line in context(address)['stack']['up']] + [context(address)['stack']['head']['name']]
        under = lambda address: [(r['title'], [(c['name'], c['n']) for c in r['rows']]) for r in context(address)['under']]
        # The front: the models with files, and No model for the devices without one; then every device with its own.
        self.assertEqual(under('/downloads/models/'), [('Models', [(self.ap_model.label, 2), ('No model', 1)]), ('Devices', [('AP-1', 1), ('SW-1', 1)])])
        # A model: its devices a level down; a device, under its model, or under No model.
        self.assertEqual((path(model), under(model)), (['Devices & models', self.ap_model.label], [('Devices', [('AP-1', 1)])]))
        self.assertEqual(path(device(self.ap1)), ['Devices & models', self.ap_model.label, 'AP-1'])
        self.assertEqual(path(device(switch)), ['Devices & models', 'No model', 'SW-1'])
        page = context(none)
        self.assertEqual((path(none), under(none), [f.filename for f in page['rows']], page['adds'], page['model_page']),
                         (['Devices & models', 'No model'], [('Devices', [('SW-1', 1)])], ['sw1-config.txt'], False, None))    # (no one model: nothing to add for it, no page)
        self.assertEqual((context(model)['adds'], context(model)['model_page']), (True, self.ap_model.pk))
        self.assertTrue(context(device(switch))['adds'])                                                 # (a device with no model has its own)
        # A model's devices, wherever they stand; its files: its own first, then each device's own, each under a heading.
        other = Device.objects.create(floor=annex, type=self.ap, name='AP-9', x=1, y=1, product=self.ap_model)
        self.put_on(other, upload('ap9-config.txt'))
        self.assertEqual(under(model), [('Devices', [('AP-1', 1), ('AP-9', 1)])])
        self.assertEqual([(f.filename, getattr(f, 'group', '')) for f in context(model)['rows']],
                         [('ap515-fw.bin', 'For every device of this model'), ('ap1-config.txt', "Each device's own"), ('ap9-config.txt', '')])
        # Each line leads back the way it came: to its address, swapped in place.
        self.assertEqual([(line['url'], line['go']) for line in context(device(other))['stack']['up'][1:]], [(model, True)])
        self.assertEqual([(line['url'], line['go']) for line in context(device(switch))['stack']['up'][1:]], [(none, True)])

    def test_the_disk_is_shown_to_admins_only(self):
        self.client.force_login(self.it)
        page = self.client.get('/downloads/')
        disk = page.context['disk']
        self.assertEqual([p['key'] for p in disk['parts']], ['general', 'device', 'people', 'backups', 'pictures', 'database', 'other', 'system'])
        # (In the panel's foot, over the page's help: it is about the whole installation, and the list's bar holds only what is about
        # the list. The foot is drawn again in place as the stack is, and is the same at every level: a file's own too.)
        html = page.content.decode()
        self.assertLess(html.index('id="stack"'), html.index('<div class="foot"><div id="footing" class="flow" data-swap>'))
        self.assertLess(html.index('<div class="foot">'), html.index('<details class="usage" id="usage"'))
        self.assertLess(html.index('<details class="usage" id="usage"'), html.index('id="help"'))
        self.assertLess(html.index('id="help"'), html.index('<main'))
        self.assertNotIn('usage', re.search(r'<header class="listbar">.*?</header>', html, re.S).group(0))
        self.add(upload('a.txt'))
        self.assertContains(self.client.get('/downloads/?file=a.txt'), '<details class="usage" id="usage"', 1)
        self.staff_may(downloads='view')
        self.as_(self.viewer)
        self.assertNotContains(self.client.get('/downloads/'), 'class="usage')


class OneNameTests(FilesBase):
    """A file has one name, its own: renamed in place, its ending kept, no two alike in one place."""

    def rename(self, f, typed, **more):
        return self.add(**{f'f{f.pk}-name': typed}, **more)

    def test_a_second_file_of_a_name_in_the_same_place_is_numbered(self):
        self.add(upload('Guide.pdf'))
        self.add(upload('guide.PDF'), upload('Guide.pdf'))
        Folder.objects.create(name='Other')
        self.add(upload('Guide.pdf'), at='/downloads/Other/')               # (another folder: another place for a name)
        self.assertEqual(sorted(Download.objects.filter(folder=None).values_list('filename', flat=True)), ['Guide (3).pdf', 'Guide.pdf', 'guide (2).PDF'])
        self.assertEqual(Download.objects.exclude(folder=None).get().filename, 'Guide.pdf')
        self.assertIn('so the new one is', ' '.join(str(m) for m in self.client.get('/downloads/').context['messages']))

    def test_a_rename_keeps_the_ending_and_is_refused_where_the_name_is_taken(self):
        self.add(upload('a.pdf'), upload('b.pdf'))
        a, b = Download.objects.order_by('filename')
        said = self.rename(b, 'A')
        self.assertEqual((said['ok'], 'already a file or folder named "A.pdf" in General' in said['message']), (False, True), said)
        self.assertTrue(self.rename(b, 'Bell schedule.txt')['ok'])         # (the dot typed is part of the name: the ending stays)
        b.refresh_from_db()
        self.assertEqual(b.filename, 'Bell schedule.txt.pdf')
        self.assertTrue(self.rename(a, '  a  ')['ok'])                       # (unchanged once its ends are trimmed: nothing saved)
        a.refresh_from_db()
        self.assertEqual(a.filename, 'a.pdf')

    def test_what_a_name_may_not_be(self):
        self.add(upload('a.pdf'), upload('README', b'text'))
        a, readme = Download.objects.get(filename='a.pdf'), Download.objects.get(filename='README')
        for f, typed, says in ((a, '', 'needs a name'), (a, 'x/y', 'slash'), (a, 'x\\y', 'slash'), (a, 'é' * 130, 'up to 255 bytes'), (readme, '..', 'more than dots'),
                               (a, 'line\u2028break', 'control characters'), (a, 'gpj.\u202eexe', 'control characters'), (readme, 'People', 'top of General')):
            said = self.rename(f, typed)
            self.assertEqual((said['ok'], says in said['message']), (False, True), (typed, said))
        self.assertEqual(self.rename(a, '')['message'], 'A file needs a name.')          # (said once, in the app's own words: "This field cannot be blank." stood before it)
        said = self.rename(readme, 'README.txt')
        self.assertEqual((said['ok'], 'has no ending' in said['message']), (False, True), said)
        self.assertTrue(self.rename(readme, 'Read me first')['ok'])
        self.assertTrue(self.rename(a, 'Q4 plan: draft? #1 & 100%')['ok'])        # (anything else the disk allows)
        self.assertEqual(sorted(Download.objects.values_list('filename', flat=True)), ['Q4 plan: draft? #1 & 100%.pdf', 'Read me first'])
        self.assertEqual(self.client.get('/downloads/Q4%20plan:%20draft%3F%20%231%20&%20100%25.pdf').status_code, 200)       # (its address, each sign in it as it is written there)

    def test_choosing_a_tag_lists_every_file_and_folder_that_carries_it_here_and_in_the_folders_under(self):
        hr = Folder.objects.create(name='HR')
        forms = Folder.objects.create(name='Forms', parent=hr)
        Folder.objects.create(name='Plain', parent=hr)
        self.add(upload('loose.txt'), **{'new-tag': 'Policy'})
        self.add(upload('handbook.pdf'), at='/downloads/HR/', **{'new-tag': 'Policy'})
        self.add(upload('leave.pdf'), at='/downloads/HR/Forms/', **{'new-tag': ['Policy', 'Forms']})
        self.add(upload('plain.pdf'), at='/downloads/HR/Forms/')
        policy = Tag.objects.get(name='Policy')
        listed = lambda address: ([(o.name, o.held) for o in self.client.get(address).context['folder_rows']], [f.filename for f in self.client.get(address).context['rows']])
        self.assertEqual((listed('/downloads/'), listed('/downloads/HR/'), listed('/downloads/HR/Forms/')),
                         (([('HR', '3 files')], ['loose.txt']), ([('Forms', '2 files'), ('Plain', '0 files')], ['handbook.pdf']), ([], ['leave.pdf', 'plain.pdf'])))
        # (A tag chosen: every file that carries it, here and however deep under, in one list, each saying where it is.
        # A folder is listed only if it carries the tag itself: none here does, whatever it holds.)
        tagged = lambda address: [(f.filename, f.folder_said) for f in self.client.get(address).context['rows']]
        self.assertEqual((listed(f'/downloads/?tag={policy.pk}'), tagged(f'/downloads/?tag={policy.pk}')), (([], ['handbook.pdf', 'leave.pdf', 'loose.txt']), [('handbook.pdf', 'HR'), ('leave.pdf', 'HR / Forms'), ('loose.txt', '')]))
        self.assertEqual((listed(f'/downloads/HR/?tag={policy.pk}'), tagged(f'/downloads/HR/?tag={policy.pk}')), (([], ['handbook.pdf', 'leave.pdf']), [('handbook.pdf', ''), ('leave.pdf', 'HR / Forms')]))
        self.assertEqual(listed(f'/downloads/HR/Forms/?tag={policy.pk}'), ([], ['leave.pdf']))
        forms.tags.add(policy)                  # (a folder given the tag is one of what carries it: listed, with all it holds, and opened plainly)
        opened = self.client.get(f'/downloads/?tag={policy.pk}').context
        self.assertEqual([(o.name, o.held, o.url) for o in opened['folder_rows']], [('Forms', 'In HR · 2 files', '/downloads/HR/Forms/')])
        self.assertEqual([f.filename for f in opened['rows']], ['handbook.pdf', 'leave.pdf', 'loose.txt'])          # (plain.pdf, in it and untagged, is not: a folder's tag is not passed to what is in it)
        forms.tags.remove(policy)
        page = self.client.get('/downloads/HR/').context
        self.assertEqual([(r['title'], [(c['name'], c['n']) for c in r['rows']]) for r in page['under']],
                         [('Tags', [('Forms', 1), ('Policy', 2)])])          # (each counts what is in it and under it)
        rows = self.client.get('/downloads/?q=pdf').context['rows']                   # (a search: every match in and under what is open, flat)
        self.assertEqual([(f.filename, f.folder_said) for f in rows], [('handbook.pdf', 'HR'), ('leave.pdf', 'HR / Forms'), ('plain.pdf', 'HR / Forms')])        # (and where each is)
        self.assertEqual((forms.files.count(), hr.files.count()), (2, 1))

    def test_tags_and_notes_are_columns_where_a_row_has_any(self):
        """A column in which no row drawn says anything is not drawn. While editing, a box for it is something to fill in."""
        self.add(upload('plain.txt'))
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/downloads/')
        self.assertEqual((page.context['tags_column'], page.context['notes_column'], page.context['columns']), (False, False, 5))          # (the last, for its Delete, kept for who may edit)
        for gone in ('<th>Tags</th>', '<th>Notes</th>', 'data-label="Tags"', 'data-label="Notes"'):
            self.assertNotContains(page, gone)
        self.add(upload('tagged.txt'), **{'new-tag': 'Policy'})
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/downloads/')
        self.assertEqual((page.context['tags_column'], page.context['notes_column'], page.context['columns']), (True, False, 6))
        self.assertContains(page, '<th>Tags</th>')
        self.add(upload('noted.txt'), **{'new-notes': 'Read first.'})
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/downloads/')
        self.assertEqual((page.context['notes_column'], page.context['columns']), (True, 7))
        self.assertContains(page, '<span class="clamp" title="Read first.">Read first.</span>')
        # Narrowed to the one file that has neither, neither is a column; with Edit on both are boxes.
        Download.objects.exclude(filename='plain.txt').delete()
        Tag.objects.all().delete()
        self.assertEqual(self.client.get('/downloads/').context['columns'], 5)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/')
        self.assertEqual((page.context['tags_column'], page.context['notes_column'], page.context['columns']), (True, True, 7))

    def test_the_list_keeps_its_bar_under_a_tag_and_over_nothing(self):
        """The bar over the list is the same bar wherever the list is. Add and Sort stay with a tag chosen: what is
        added there carries the tag, whose name stands in the first Tags box of each form. They stay over a list of
        one, and Sort over a list of none, which says how many it lists all the same."""
        self.add(upload('loose.txt'), **{'new-tag': 'Policy'})
        policy = Tag.objects.get(name='Policy')
        at = f'/downloads/?tag={policy.pk}'
        page = self.client.get(at)
        self.assertEqual((page.context['adds'], page.context['adds_folder'], page.context['listed']), (True, True, 1))
        for seen in ('name="new-tag" maxlength="40" list="filetags" value="Policy"', 'name="new-folder-tag" maxlength="40" list="filetags" value="Policy"', '<details class="menu sorts">'):
            self.assertContains(page, seen)
        self.assertNotContains(self.client.get('/downloads/'), 'list="filetags" value=')         # (no tag chosen: nothing is typed for anyone)
        # Added there as the forms send it: a file and a folder that carry the tag, and so are listed under it at once.
        self.add(upload('rules.pdf'), at=at, **{'new-tag': ['Policy', '']})
        said = self.client.post(at, {'new-folder': 'Board', 'new-folder-tag': ['Policy', 'Minutes'], 'adding': 'folder'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(sorted(Folder.objects.get(name='Board').tags.values_list('name', flat=True)), ['Minutes', 'Policy'])
        page = self.client.get(at)
        for seen in ('Added the folder Board.', 'Made the tag Minutes.'):          # (said on the page drawn next, as every save is)
            self.assertContains(page, seen)
        self.assertEqual(([o.name for o in page.context['folder_rows']], [f.filename for f in page.context['rows']]), (['Board'], ['loose.txt', 'rules.pdf']))
        said = self.client.post('/downloads/', {'new-folder': 'Plain', 'new-folder-tag': '', 'adding': 'folder'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((said['ok'], Folder.objects.get(name='Plain').tags.count()), (True, 0), said)          # (none typed, none carried)
        # Over nothing: it says so, and keeps its Sort. Nothing is added at Buildings' front, a tag of the front chosen or not.
        empty = self.client.get('/downloads/buildings/')
        self.assertEqual((empty.context['listed'], empty.context['adds']), (0, False))
        for seen in ('<b>0</b> files', '<details class="menu sorts">'):
            self.assertContains(empty, seen)
        self.assertFalse(self.client.get('/downloads/buildings/?tagged=policy').context['adds'])

    def test_a_file_opens_on_its_own_level_under_where_it_is(self):
        self.add(upload('one.pdf'), upload('two.pdf'))
        one = Download.objects.get(filename='one.pdf')
        page = self.client.get('/downloads/?file=one.pdf')
        self.assertEqual((page.context['level'], [layer['name'] for layer in page.context['stack']['up']]), ('file', ['General']))
        self.assertEqual([(c['name'], c['on']) for c in page.context['under'][0]['rows']], [('one.pdf', True), ('two.pdf', False)])
        self.assertContains(page, 'href="/downloads/one.pdf?as=save"')          # (Download, over what it shows of itself)
        self.client.cookies.pop(cookie('editing'), None)                    # (reading: its name a link, not a box)
        self.assertContains(self.client.get('/downloads/'), 'href="/downloads/?file=one.pdf"')       # (its name leads there)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.client.post('/downloads/?file=one.pdf', {f'f{one.pk}-remove': 'on'}, headers={'X-Requested-With': 'fetch'}).json()['ok'])
        self.assertEqual(self.client.get('/downloads/?file=one.pdf').context['level'], 'general')       # (deleted: the same address opens where it was)



class FileLevelTests(LinksBase):
    """What Downloads' pages say of a file and draw round it: a file's own level on a phone and from outside the network,
    the Add forms' examples, a row with no tags, and each collection's front named for it."""

    def level(self, f, at=INSIDE):
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '0'
        return self.client.get(paths.file_page(f, paths.Known()), REMOTE_ADDR=at).content.decode()

    def test_what_can_be_done_with_it_stands_over_what_it_shows_and_what_is_known_of_it_after(self):
        """On a phone the page is read from its top: the file's name, its Download, what it shows of itself, and then what is
        known of it, in the panel's foot (which a computer draws right under the heading)."""
        level = self.level(self.handbook)
        bar = re.search(r'<header class="listbar">.*?</header>', level, re.S).group(0)
        self.assertTrue(f'href="{self.path(self.handbook)}?as=save"' in bar and 'data-link' in bar)
        panel, foot = level.index('<div class="panel">'), level.index('<div class="foot">')
        self.assertTrue(panel < level.index('<h2>Handbook.pdf</h2>') < foot < level.index('<span>SHA-256</span>') < level.index('<main class="stage'))

    def test_kept_in_the_network_it_is_said_once_from_outside(self):
        self.set(self.handbook, 'public', inside=True)
        level = self.level(self.handbook, OUTSIDE)
        self.assertIn('<span>Public · in the network</span>', level)          # (its one mark: who its link lets in)
        self.assertNotIn('data-away', level)                                  # (no second mark saying the same)
        self.assertEqual(level.count('Available inside the network only.'), 1)        # (in the place of what it would show)
        self.assertNotIn(f'href="{self.path(self.handbook)}" download', level)
        self.assertNotIn('Available inside the network only.', self.level(self.handbook))           # (inside it: nothing of the sort)

    def test_the_add_forms_show_one_tag_and_one_folder_as_their_examples(self):
        self.client.force_login(self.it)
        page = self.client.get('/downloads/HR/').content.decode()
        self.assertIn('placeholder="e.g. Apps"', page)
        self.assertIn('placeholder="e.g. Forms"', page)
        self.assertNotIn('e.g. Apps, Licenses', page)
        self.assertIn('<label class="filepick">', page[page.index('name="new-file"') - 400:page.index('name="new-file"')])       # (the files chosen with the app's own picker)

    def test_a_row_with_no_tags_has_no_line_for_them(self):
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        row = next(r for r in re.findall(r'<tr class="removable[^"]*".*?</tr>', self.client.get('/downloads/HR/').content.decode(), re.S) if 'Handbook' in r)
        self.assertIn('<div class="chips"></div>', row)                       # (empty, so the stylesheet leaves it out: the box that adds one stands by its label)

    def test_a_row_being_edited_stands_as_it_is_read(self):
        """With Edit on a file's row keeps the shape it is read in: its name in a box the size of its words, and under it,
        side by side, the folder it is in (a box marked with a folder) and who its link lets in. The place to add a tag
        stands under its tags as a place to add a mention; at the file's own level it is a box on a line of the panel."""
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        row = next(r for r in re.findall(r'<tr class="removable[^"]*".*?</tr>', self.client.get('/downloads/HR/').content.decode(), re.S) if 'Handbook' in r)
        name, _, pair = row.partition('</td>')[0].partition('<div class="fields beside">')
        self.assertRegex(name, rf'<textarea name="f{self.handbook.pk}-name" rows="1" cols="12"[^>]* data-one[^>]*>\nHandbook</textarea>')       # (never smaller than a short name needs; a long one folds)
        self.assertRegex(pair, rf'^<label class="iconbox" title="The folder it is in" style="--letters:4"><span class="ico".*?</span><input type="text" name="f{self.handbook.pk}-in" value="HR" list="folderpaths"')          # (the room of what it says, and so beside the other only where both are whole)
        self.assertIn(f'<select name="f{self.handbook.pk}-access"', pair)
        self.assertIn(f'<span class="fields" data-more><input type="text" class="addchip" size="9" name="f{self.handbook.pk}-tag"', row)
        self.handbook.notes = 'Read before the first day: what the district expects, and whom to ask.'
        self.handbook.save()
        row = next(r for r in re.findall(r'<tr class="removable[^"]*".*?</tr>', self.client.get('/downloads/HR/').content.decode(), re.S) if 'Handbook' in r)
        self.assertIn(f'<textarea name="f{self.handbook.pk}-notes" rows="1" cols="64"', row)       # (nor larger than sixty-four letters: the list shares its room out)
        level = self.client.get(paths.file_page(self.handbook, paths.Known())).content.decode()
        self.assertIn(f'<span class="fields" data-more><input type="text" name="f{self.handbook.pk}-tag"', level)
        self.assertNotIn('class="iconbox"', level.partition('<section class="stage')[0])          # (in the panel the folder's box has its label, In)

    def test_who_added_it_is_drawn_as_a_name_and_its_sha_in_groups(self):
        """Found in the 1.2 look: an account named it read "Nov 19, 2026 by it"; and the SHA-256 left four letters on a
        line of their own, where its groups of eight can be compared a group at a time."""
        level = self.level(self.handbook)
        self.assertRegex(level, r'<span>Added</span><div class="v">\w+ \d+, \d+ by <b>it</b></div>')
        self.assertRegex(level, rf'data-copy="{self.handbook.sha256}"[^>]*><span>(?:[0-9a-f]{{8}}<wbr>){{7}}[0-9a-f]{{8}}</span></button>')          # (what is copied is the whole of it; in a piece of its own: straight in the button, a Firefox set its letters far apart)
        folder = self.client.get('/downloads/HR/').content.decode()
        self.assertRegex(folder, r'<span>Added</span><div class="v">\w+ \d+, \d+( by <b>it</b>)?</div>')

    def test_the_button_to_what_is_listed_wears_its_mark(self):
        """On a phone what is a level down waits behind a button: a funnel where it filters what is open (its tags), the
        mark of the places it leads to where it does not."""
        from inventory.icons import ICONS
        self.client.force_login(self.it)
        mark = lambda at: re.search(r'<button type="button" class="sheetbtn"[^>]*><span class="ico"[^>]*><svg[^>]*>(.*?)</svg></span> <span class="grow">(.*?)</span>', self.client.get(at).content.decode()).groups()
        self.assertEqual(mark('/downloads/buildings/'), (ICONS['building'], 'All buildings'))
        self.assertEqual(mark('/downloads/models/'), (ICONS['box'], 'Models and devices'))
        self.handbook.tags.create(name='Policies', color='#1f6feb')
        self.assertEqual(mark('/downloads/HR/'), (ICONS['filter'], 'Tags'))

    def test_each_collections_front_is_named_for_it(self):
        self.client.force_login(self.it)
        titles = [re.search(r'<title>(.*?)</title>', self.client.get(at).content.decode()).group(1) for at in ('/downloads/', '/downloads/buildings/', '/downloads/models/', '/downloads/HR/')]
        self.assertEqual(titles, ['General – Downloads – Geneseeer', 'Buildings – Downloads – Geneseeer', 'Devices &amp; models – Downloads – Geneseeer', 'HR – Downloads – Geneseeer'])
