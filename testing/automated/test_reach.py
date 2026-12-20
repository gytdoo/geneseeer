"""What each kind of login reaches: every page and answer swept for what it must not be told (people, gear and
files in buildings it is not shown, details it is not given), and the writes it must be refused."""
import json
import re
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from inventory import access, downloads, paths
from inventory.models import Account, Building, Device, DeviceType, Download, Floor, Item, Person, Product, Role, Room, SwitchPort
from .base import Base, cookie

SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]]
ALL_FLAGS = dict(details=True, wiring=True, addresses=True, people_email=True, people_phone=True, equipment=True, exports=True, own_files=True)


def upload(name, body=b'secret bytes'):
    return SimpleUploadedFile(name, body, content_type='application/octet-stream')


class World(Base):
    """Northgate and Midtown shown, Annex hidden; people, gear and files in each, and someone based nowhere, with marks to
    look for."""

    def setUp(self):
        super().setUp()
        self.annex = Floor.objects.create(building=Building.objects.create(name='Annexbldg', hidden=True), name='1st floor')
        self.mid = Floor.objects.create(building=Building.objects.create(name='Midtownbldg'), name='1st floor')
        self.vault = Room.objects.create(floor=self.annex, number='9', name='Vaultroom', points=SQUARE)
        self.office = Room.objects.create(floor=self.mid, number='5', name='Officeroom', points=SQUARE)
        self.pat = Person.objects.create(first_name='Pat', last_name='Publico', email='patmark@corp.example', phone='555-0101', notes='NOTEPAT', role='Teacher')
        self.pat.rooms.add(self.room)
        self.hilda = Person.objects.create(first_name='Hilda', last_name='Hiddenova', email='hildamark@corp.example', phone='555-0202')
        self.hilda.rooms.add(self.vault)
        self.ivan = Person.objects.create(first_name='Ivan', last_name='Insidero')
        self.ivan.rooms.add(self.office)
        self.nora = Person.objects.create(first_name='Nora', last_name='Nowherez')
        self.cam = DeviceType.objects.create(name='Camera')
        self.model = Product.objects.create(maker='Aruba', name='AP-515', kind='Access point')
        self.vsw = Device.objects.create(floor=self.annex, room=self.vault, type=self.sw, name='Vaultswitch', x=5, y=5, ip='10.9.9.9', port_count=8)
        self.port = SwitchPort.objects.create(switch=self.vsw, name='Gi1/0/7', vlan='VLANSECRET')
        self.pap = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Pubap', x=5, y=5, ip='10.7.7.7', mac='AA:BB:CC:00:77:77',
                                         serial='SERIALPUB', notes='NOTEPUBAP', person=self.hilda, product=self.model, switch_port=self.port)
        self.vap = Device.objects.create(floor=self.annex, room=self.vault, type=self.ap, name='Vaultap', x=3, y=3, product=self.model)
        self.pcam = Device.objects.create(floor=self.floor, room=self.room, type=self.cam, name='Pubcam', x=7, y=7)
        self.mprn = Device.objects.create(floor=self.mid, room=self.office, type=self.ap, name='Midprinter', x=2, y=2, person=self.ivan)
        Item.objects.create(person=self.hilda, name='HXQITEM laptop', quantity=1)
        Item.objects.create(person=self.pat, name='PXQITEM laptop', quantity=1, notes='ITEMNOTE')
        self.general = downloads.take(upload('generalguide.pdf'), self.it)
        self.vconf = downloads.take(upload('vaultconfig.txt'), self.it, device=self.vsw)
        self.pconf = downloads.take(upload('pubapconfig.txt'), self.it, device=self.pap)
        self.mfile = downloads.take(upload('modelfirmware.bin'), self.it, product=self.model)
        self.hdoc = downloads.take(upload('hildadoc.pdf'), self.it, person=self.hilda)
        self.pdoc = downloads.take(upload('patdoc.pdf'), self.it, person=self.pat)

    def custom(self, name, **what):
        made = Role(name='', **what)
        made.full_clean()
        made.save()
        user = get_user_model().objects.create_user(name, password='x')
        Account.objects.create(user=user, role=made)
        return user

    def urls(self):
        out = ['/', '/inventory/', '/inventory/?view=list', '/inventory/?view=list&export=csv', '/inventory/?export=csv', '/inventory/?show=all',
               '/people/', '/people/?view=cards', '/people/?export=csv', '/people/?sort=building', '/people/?sort=email', '/people/?sort=phone',
               '/downloads/', '/downloads/buildings/', '/downloads/models/', '/downloads/models/No%20model/', '/downloads/people/', '/api/models/',
               '/settings/buildings/', '/settings/', '/settings/activity/', '/settings/server/', '/design/', '/mapfiles/']
        out += [f'/inventory/models/{p.pk}/' for p in Product.objects.all()]
        out += [f'/people/{p.pk}/' for p in Person.objects.all()]
        known = paths.Known()           # (every place's address, its own files' and each file's page: as an admin would be given them)
        out += [paths.place_path(kind, thing.pk, known) for kind, things in (('device', Device), ('model', Product), ('person', Person), ('building', Building))
                for thing in things.objects.all()]
        out += [paths.place_path('account', a.pk, known) for a in paths.local_accounts()]
        out += [f'/downloads/people/?building={b.pk}' for b in Building.objects.all()]
        out += [address for f in Download.objects.all() for address in (paths.file_path(f, known), paths.file_page(f, known))]
        out += [f'/api/floors/{f.pk}/' for f in Floor.objects.all()]
        out += [f'/api/devices/{d.pk}/{e}' for d in Device.objects.all() for e in ('', '?edit=1')]
        out += [f'/inventory/?switch={d.pk}&view=list' for d in Device.objects.all()]
        out += [f'/api/search/?q={q}' for q in ('Hilda', 'Hiddenova', 'Vault', 'Annex', 'Ivan', 'Midtown', 'Midprinter', '10.7', '10.9', 'SERIAL', 'NOTE', 'config',
                                                'doc', 'Gi1', 'PXQITEM', 'HXQITEM', 'Nora', 'patmark', 'hildamark', '555', 'laptop', 'firmware', 'AP-515')]
        return out

    def sweep(self, user, forbidden):
        """Every page and answer, as this login: which of the marks it was told, where."""
        self.client.cookies.clear()
        self.client.cookies[cookie('editing')] = '1'
        self.client.force_login(user)
        found = []
        for url in self.urls():
            r = self.client.get(url)
            body = b''.join(r.streaming_content) if r.streaming else r.content
            # (A form's token is random letters and figures: now and then it spells a mark, "Nora" among them. And a
            # guest's Log in holds the address asked, to come back to: what was typed, which tells nothing.)
            text = re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', '', body.decode('utf-8', 'replace'))
            text = text.replace('/accounts/login/?next=' + quote(r.wsgi_request.get_full_path(), safe='/'), '')
            for mark in forbidden:
                if mark.lower() in text.lower():
                    found.append(f'{r.status_code} {url}: {mark}')
        return found


class SweepTests(World):
    HIDDEN = ['Vaultswitch', 'Vaultroom', 'Vaultap', 'Annexbldg', 'vaultconfig', 'Gi1/0/7', 'VLANSECRET', '10.9.9.9']          # (the hidden building's)
    UNSEEN = ['Hilda', 'Hiddenova', 'hildadoc', 'HXQITEM', 'hildamark', '555-0202', 'Nora', 'Nowherez']          # (who is based in it, or nowhere: not the guest's)

    def test_a_login_without_hidden_buildings_with_everything_else(self):
        """Shown everyone in People, Hilda as based nowhere: nothing of the hidden building, nor anyone's own files."""
        user = self.custom('nohidden', map='view', inventory='view', people='view', downloads='view', device_files='view', all_types=True, **ALL_FLAGS)
        self.assertEqual(self.sweep(user, self.HIDDEN + ['hildadoc', 'patdoc']), [])

    def test_guest_with_unusual_powers(self):
        """Given Hidden buildings too, it is never shown one; nor anyone not based in a building it is shown."""
        Role.objects.filter(key='guest').update(inventory='view', people='view', downloads='view', device_files='view', all_types=True, hidden_buildings=True, **ALL_FLAGS)
        guest = access.set_guest(True)
        self.assertEqual(self.sweep(guest, self.HIDDEN + self.UNSEEN + ['patdoc']), [])

    def test_map_only_login_sees_no_details(self):
        user = self.custom('maponly', map='view', inventory='', people='', downloads='', device_files='', hidden_buildings=True, all_types=True,
                           **{k: False for k in ALL_FLAGS})
        marks = ['10.7.7.7', '10.9.9.9', 'AA:BB:CC', 'SERIALPUB', 'NOTEPUBAP', '555-0101', 'patmark', 'NOTEPAT', 'Gi1/0/7', 'VLANSECRET', 'vaultconfig', 'pubapconfig',
                 'hildadoc', 'patdoc', 'generalguide', 'modelfirmware', 'HXQITEM', 'PXQITEM', 'ITEMNOTE']
        self.assertEqual(self.sweep(user, marks), [])

    def test_people_only_login(self):
        user = self.custom('peeps', map='', inventory='', people='view', downloads='', device_files='', hidden_buildings=True, all_types=True,
                           **{k: False for k in ALL_FLAGS})
        marks = ['patmark', 'hildamark', '555-0101', '555-0202', 'NOTEPAT', 'HXQITEM', 'PXQITEM', 'Pubap', 'Midprinter', 'hildadoc', 'patdoc', 'generalguide',
                 'modelfirmware', '10.7.7.7', 'SERIALPUB']
        self.assertEqual(self.sweep(user, marks), [])

    def test_inventory_only_login(self):
        user = self.custom('invent', map='', inventory='view', people='', downloads='', device_files='', hidden_buildings=True, all_types=True,
                           **{k: False for k in ALL_FLAGS})
        marks = ['10.7.7.7', '10.9.9.9', 'AA:BB:CC', 'SERIALPUB', 'NOTEPUBAP', 'Hilda', 'Ivan', 'Publico', 'ITEMNOTE', 'Gi1/0/7', 'VLANSECRET', 'patmark', '555-0101',
                 'vaultconfig', 'pubapconfig', 'modelfirmware', 'hildadoc', 'patdoc', 'generalguide']
        self.assertEqual(self.sweep(user, marks), [])

    def test_email_login_default_preset(self):
        user = self.email_login(self.pat)
        Role.objects.filter(key='email').update(all_types=True)
        marks = ['555-0101', 'NOTEPAT', '10.7.7.7', 'SERIALPUB', 'NOTEPUBAP', 'vaultconfig', 'pubapconfig', 'modelfirmware', 'hildadoc', 'HXQITEM', 'PXQITEM',
                 'Gi1/0/7', 'VLANSECRET', 'Vaultswitch', 'Vaultroom', 'Annexbldg']
        self.assertEqual(self.sweep(user, marks), [f'200 /people/{self.pat.pk}/: 555-0101'])          # (their own number, on their own page: their profile)

    def test_some_types_only(self):
        """A login shown access points alone: no camera, no switch, nothing of them."""
        user = self.custom('apsonly', map='view', inventory='view', people='view', downloads='view', device_files='view', hidden_buildings=True, all_types=False, **ALL_FLAGS)
        Role.objects.get(accounts__user=user).types.set([self.ap])
        self.assertEqual(self.sweep(user, ['Pubcam', 'Vaultswitch', 'vaultconfig', 'Gi1/0/7', 'VLANSECRET', '10.9.9.9']), [])


FETCH = {'X-Requested-With': 'fetch'}


class LoginsTakenAwayTests(World):
    """Every change to who can log in takes the password of whoever makes it (security.confirm_it_is_you), except
    these: a login that edits People (no Settings, no password asked) deletes, renames or parks email logins."""

    def powerful_login(self, person=None):
        """An email login given Settings by an admin (as an admin would give an IT technician): Pat's, or this person's."""
        user = self.email_login(person or self.pat)
        Account.objects.filter(user=user).update(role=Role.objects.create(key=None, name='', settings=True, people='edit', map='edit'))
        return user

    def test_a_people_editor_deletes_an_email_login_without_any_password(self):
        Person.objects.filter(pk=self.ivan.pk).update(email='ivanmark@corp.example')
        ivan = self.powerful_login(self.ivan)
        clerk = self.custom('clerk', map='', people='edit', hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        said = self.client.post('/people/', {f'p{self.ivan.pk}-remove': '1'}, headers=FETCH).json()        # (no confirm-password sent)
        self.assertTrue(get_user_model().objects.filter(pk=ivan.pk).exists(), f'Ivan login (with Settings) was deleted, no password asked: {said}')

    def test_a_people_editor_parks_someone_elses_login_by_giving_another_person_their_address(self):
        pat = self.powerful_login()
        clerk = self.custom('clerk', map='', people='edit', people_email=True, hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        said = self.client.post('/people/', {'new-first': 'Pam', 'new-last': 'Copycat', 'new-email': 'patmark@corp.example'}, headers=FETCH).json()
        pat.refresh_from_db()
        self.assertFalse(pat.username.startswith('~'), f'Pat can no longer log in: her login was parked as {pat.username} ({said})')


class HiddenPhotoTests(World):
    def test_a_hidden_persons_photo_is_served_to_the_guest(self):
        from .base import picture
        self.client.force_login(self.it)
        self.client.post(f'/people/{self.hilda.pk}/', {f'p{self.hilda.pk}-photo': picture(), f'p{self.hilda.pk}-last': self.hilda.last_name,
                                                        f'p{self.hilda.pk}-first': self.hilda.first_name}, headers=FETCH)
        self.hilda.refresh_from_db()
        self.assertTrue(self.hilda.photo.name)
        Role.objects.filter(key='guest').update(people='view', all_types=True, details=True)
        self.client.force_login(access.set_guest(True))
        self.assertEqual(self.client.get(f'/people/{self.hilda.pk}/').status_code, 404)          # her page: not there, to this login
        r = self.client.get('/media/' + self.hilda.photo.name)
        self.assertEqual(r.status_code, 404, 'her photo is served all the same')


class ConfirmCoverageTests(World):
    def test_showing_a_hidden_building_takes_the_password(self):
        """Whether a building is hidden says who is shown it, as a permission does: it is not changed without the password."""
        self.client.force_login(self.it)
        annex = self.annex.building
        said = self.client.post('/settings/buildings/', {f'b{annex.pk}-hidden': ''}, headers=FETCH).json()
        annex.refresh_from_db()
        self.assertEqual((annex.hidden, said.get('password')), (True, True), 'shown to everyone with no password asked')


class SweepWithDomainTests(World):
    """The same sweeps with an email domain set: default addresses (iinsidero@corp.example) are contact details too."""

    def setUp(self):
        super().setUp()
        from config import hosting
        hosting.save({'email_domain': 'corp.example'})

    def test_people_and_map_without_email_addresses(self):
        user = self.custom('nomail', map='view', inventory='view', people='view', downloads='', device_files='', hidden_buildings=True, all_types=True,
                           **{**{k: False for k in ALL_FLAGS}, 'details': True, 'equipment': True, 'exports': True})
        self.assertEqual(self.sweep(user, ['iinsidero@', 'hhiddenova@', 'ppublico@', 'patmark@', 'hildamark@', 'nnowherez@']), [])

    def test_the_guests_default_addresses(self):
        Role.objects.filter(key='guest').update(inventory='view', people='view', downloads='view', device_files='view', all_types=True, **ALL_FLAGS)
        self.assertEqual(self.sweep(access.set_guest(True), ['hhiddenova@', 'nnowherez@', 'hildamark@']), [])


class ModelFilesTests(World):
    def test_an_inventory_editor_without_device_files_deletes_them_with_their_model(self):
        """Deleting a model takes its files with it (Download.product CASCADE). A login that may not so much as see
        Devices & models, let alone manage them, deletes them by deleting the model in Inventory."""
        clerk = self.custom('stockroom', map='', inventory='edit', downloads='', device_files='', hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        page = self.client.get(f'/inventory/models/{self.model.pk}/').content.decode()
        self.assertNotIn('modelfirmware', page)                     # it is shown no sign of them
        said = self.client.post(f'/inventory/models/{self.model.pk}/', {f'm{self.model.pk}-remove': '1'}, headers=FETCH).json()
        self.assertTrue(Download.objects.filter(pk=self.mfile.pk).exists(), f'the model\'s firmware file went with it: {said}')

    def test_a_map_editor_without_device_files_deletes_a_devices_configuration_with_it(self):
        tech = self.custom('mapper', map='edit', device_files='', hidden_buildings=True, all_types=True)
        self.client.force_login(tech)
        told = self.client.get(f'/api/devices/{self.pap.pk}/').json()
        self.assertEqual(told['files'], [])                         # it is shown no sign of the switch's configuration
        r = self.client.delete(f'/api/devices/{self.pap.pk}/')
        self.assertTrue(Download.objects.filter(pk=self.pconf.pk).exists(), f'its configuration file went with it ({r.status_code})')


class WritesTests(World):
    """Saves that reach for what the login is not shown: each must change nothing (these pass when all is well)."""

    def pub(self, **more):
        """The guest, given everything to change but Settings: of the people, it is shown only those based in a building
        it is shown."""
        Role.objects.filter(key='guest').update(**{**dict(map='edit', inventory='edit', people='edit', downloads='edit', device_files='edit', all_types=True), **ALL_FLAGS, **more})
        return access.set_guest(True)

    def test_people_merges_and_rooms(self):
        self.client.force_login(self.pub())
        self.client.post('/people/', {f'p{self.pat.pk}-merge': str(self.hilda.pk), f'p{self.pat.pk}-room': ['9 – Vaultroom (Annexbldg)']}, headers=FETCH)
        self.assertTrue(Person.objects.filter(pk=self.hilda.pk).exists())
        self.assertEqual(list(self.pat.rooms.values_list('pk', flat=True)), [self.room.pk])
        said = self.client.post('/people/', {f'p{self.hilda.pk}-first': 'X'}, headers=FETCH).json()
        self.assertFalse(said['ok'])
        self.assertNotIn('Hilda', said['message'])

    def test_assigning_gear_to_someone_hidden(self):
        self.client.force_login(self.pub())
        r = self.client.patch(f'/api/devices/{self.pcam.pk}/', json.dumps({'person': self.hilda.pk}), content_type='application/json')
        self.assertEqual(r.status_code, 404)
        said = self.client.post('/inventory/', {f'd{self.pcam.pk}-person': 'Hilda Hiddenova'}, headers=FETCH).json()
        self.assertFalse(said['ok'])
        self.assertIsNone(Device.objects.get(pk=self.pcam.pk).person_id)
        self.typed('rooms', self.room.pk, {'occupants': [{'id': self.pat.pk}, {'id': self.hilda.pk}]})
        self.assertFalse(self.hilda.rooms.filter(pk=self.room.pk).exists())

    def test_files_for_what_is_hidden(self):
        user = self.pub()
        self.client.force_login(user)
        r = self.client.post('/api/files/', {'device': self.vsw.pk, 'file': [upload('x.txt')]})
        self.assertIn(r.status_code, (403, 404))        # (the guest manages no files at all: refused before the device is looked for)
        r = self.client.post(paths.place_path('device', self.vsw.pk, paths.Known()), {'new-file': [upload('y.txt')]}, headers=FETCH)
        self.assertIn(r.status_code, (403, 404))        # (nor is a device it is not shown there to it)
        r = self.client.post('/downloads/', {f'f{self.vconf.pk}-remove': '1', f'f{self.hdoc.pk}-remove': '1'}, headers=FETCH)
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Download.objects.filter(pk__in=[self.vconf.pk, self.hdoc.pk]).count() == 2)
        r = self.client.delete(f'/api/files/{self.vconf.pk}/')
        self.assertIn(r.status_code, (403, 404))
        self.assertFalse(Download.objects.filter(filename__in=['x.txt', 'y.txt']).exists())
        # A login that does manage files, the guest's permissions but its own: what it is not shown is not there.
        _, keeper = self.role('Keeper', map='edit', inventory='edit', downloads='edit', device_files='edit', all_types=True)
        self.client.force_login(keeper)
        self.assertEqual(self.client.post('/api/files/', {'device': self.vsw.pk, 'file': [upload('x.txt')]}).status_code, 404)
        self.assertEqual(self.client.post(paths.place_path('device', self.vsw.pk, paths.Known()), {'new-file': [upload('y.txt')]}, headers=FETCH).status_code, 404)
        said = self.client.post('/downloads/', {f'f{self.vconf.pk}-remove': '1', f'f{self.hdoc.pk}-remove': '1'}, headers=FETCH).json()
        self.assertFalse(said['ok'])
        self.assertEqual(self.client.delete(f'/api/files/{self.vconf.pk}/').status_code, 404)
        self.assertEqual((Download.objects.filter(pk__in=[self.vconf.pk, self.hdoc.pk]).count(), Download.objects.filter(filename__in=['x.txt', 'y.txt']).exists()), (2, False))

    def test_an_email_login_and_others_files(self):
        user = self.email_login(self.pat)
        Role.objects.filter(key='email').update(own_files=True)
        self.client.force_login(user)
        mine = paths.place_path('person', self.pat.pk, paths.Known())
        said = self.client.post(mine, {f'f{self.general.pk}-remove': '1'}, headers=FETCH).json()
        self.assertFalse(said['ok'])
        said = self.client.post(mine, {f'f{self.hdoc.pk}-remove': '1'}, headers=FETCH).json()
        self.assertFalse(said['ok'])
        said = self.client.post(mine, {'new-for': 'person', 'new-person-id': self.hilda.pk, 'new-file': [upload('mine.txt')]}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(Download.objects.get(filename='mine.txt').person_id, self.pat.pk)          # (its own, whoever the form names: the address says)
        for address in ('/downloads/', paths.place_path('device', self.pap.pk, paths.Known()), paths.place_path('model', self.model.pk, paths.Known()), '/downloads/models/'):
            r = self.client.post(address, {'new-for': 'model', 'new-model-id': self.model.pk, 'new-file': [upload('x.txt')]}, headers=FETCH)
            self.assertIn(r.status_code, (403, 404), address)
        self.assertFalse(Download.objects.filter(filename='x.txt').exists())

    def test_types_restricted_files_manager_and_a_hidden_types_model(self):
        user = self.custom('apsonly', map='edit', inventory='view', device_files='edit', hidden_buildings=True, all_types=False)
        Role.objects.get(accounts__user=user).types.set([self.cam])          # cameras only: the AP-515 is none of its business
        self.client.force_login(user)
        said = self.client.post('/downloads/models/', {'new-for': 'model', 'new-model-id': self.model.pk, 'new-file': [upload('fw.bin')]}, headers=FETCH).json()
        self.assertFalse(said['ok'])
        r = self.client.get(paths.file_path(self.mfile, paths.Known()))
        self.assertEqual(r.status_code, 404)

    def test_a_guest_given_map_edit_makes_no_hidden_type(self):
        Role.objects.filter(key='guest').update(map='edit')
        guest = access.set_guest(True)
        self.client.force_login(guest)
        r = self.client.post('/api/devices/', json.dumps({'floor': self.floor.pk, 'type': self.sw.pk, 'x': 1, 'y': 1, 'name': 'G'}), content_type='application/json')
        self.assertEqual(r.status_code, 404)
        r = self.client.post('/api/devices/', json.dumps({'floor': self.annex.pk, 'type': self.sw.pk, 'x': 1, 'y': 1, 'name': 'G'}), content_type='application/json')
        self.assertEqual(r.status_code, 404)


class WhoAddedTests(World):
    """Who added a file is said by their name (Download.added_by: an email login's person's name), to every login
    shown the file and details, whether or not that login is shown the person."""

    def test_the_guest_is_told_the_name_of_someone_it_is_not_shown(self):
        Person.objects.filter(pk=self.hilda.pk).update(email='hildamark@corp.example')
        hilda = self.email_login(self.hilda)                    # Hilda works in the Annex (hidden) and looks after files
        Account.objects.filter(user=hilda).update(role=Role.objects.create(key=None, name='', map='view', downloads='edit', device_files='edit', hidden_buildings=True))
        self.client.force_login(hilda)
        self.assertTrue(self.client.post('/downloads/', {'new-file': [upload('district-wifi-guide.pdf')], 'new-tag': 'Guides'}, headers=FETCH).json()['ok'])
        self.assertEqual(self.client.post('/api/files/', {'device': self.pap.pk, 'file': [upload('pubap-backup.cfg')]}).status_code, 201)
        Role.objects.filter(key='guest').update(map='view', downloads='view', device_files='view', all_types=True, details=True)
        self.client.force_login(access.set_guest(True))
        self.assertEqual(self.client.get(f'/people/{self.hilda.pk}/').status_code, 403)      # (no People at all; and she is no one it is shown)
        page = self.client.get('/downloads/').content.decode()
        panel = self.client.get(f'/api/devices/{self.pap.pk}/').content.decode()
        told = [where for where, said in (('Downloads', page), ('the device panel', panel)) if 'Hiddenova' in said]
        self.assertEqual(told, [], 'the name of someone this login is not shown')
