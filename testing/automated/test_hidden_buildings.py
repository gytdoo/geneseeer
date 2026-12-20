"""Hidden buildings: a building is hidden or not (Building.hidden, on Settings → Buildings, which takes the admin's
password), and a login's permissions show it the hidden ones or not (Role.hidden_buildings). A hidden building,
everything in it and the people based in it (as based in none) are invisible to a login without the permission,
everywhere; with it, and to the admins, all of it is shown; the guest never sees one, whatever its permissions say."""
import json
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from inventory import access, downloads, paths, people
from inventory.models import Building, Device, Floor, Person, Product, Role, Room
from .base import Base, PeopleBase, cookie

FETCH = {'HTTP_X_REQUESTED_WITH': 'fetch'}
SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]]


class World(PeopleBase):
    """Northgate shown (Big Bob and Garner in its lab), and the Annex hidden, with what each area shows of it: a floor,
    a room, a device of a model, someone based there who carries a laptop and has the device, and a file in its
    directory. Three logins with everything to look at but Settings: one without Hidden buildings, one with them, and
    the guest (given them too, which never gives a guest a hidden building)."""

    WHAT = dict(map='view', inventory='view', people='view', downloads='view', device_files='view', all_types=True, details=True, wiring=True,
                addresses=True, people_email=True, people_phone=True, equipment=True, exports=True)

    def setUp(self):
        super().setUp()
        self.annex = Building.objects.create(name='Annexbldg', hidden=True)
        self.vault = Floor.objects.create(building=self.annex, name='1st floor')
        self.safe = Room.objects.create(floor=self.vault, number='9', name='Saferoom', points=SQUARE)
        self.model = Product.objects.create(maker='Axis', name='Vaultcam-1', kind='Camera')
        self.hid = Person.objects.create(first_name='Hal', last_name='Hiddenson', email='hal@school.example')
        self.hid.rooms.add(self.safe)
        self.cam = Device.objects.create(floor=self.vault, room=self.safe, type=self.ap, name='Vaultdevice', x=2, y=2, product=self.model, person=self.hid)
        self.memo = downloads.take(SimpleUploadedFile('vaultmemo.pdf', b'memo'), self.it, building=self.annex)
        _, self.without = self.role('Desk', **self.WHAT)
        _, self.given = self.role('Auditor', hidden_buildings=True, **self.WHAT)
        Role.objects.filter(key='guest').update(hidden_buildings=True, **self.WHAT)
        self.guest = access.set_guest(True)

    def text(self, user, address):
        """A page or an answer as this login has it, as text, and its status."""
        self.client.force_login(user)
        r = self.client.get(address)
        body = b''.join(r.streaming_content) if r.streaming else r.content
        return r.status_code, body.decode('utf-8', 'replace')

    def told(self, address, *marks):
        """Which of the logins are told any of these marks at this address: (without, given, guest). (The address
        itself, which a guest's Log in holds to come back to, is what was asked and tells nothing: left out.)"""
        back = f'/accounts/login/?next={quote(address, safe="/")}'
        return tuple(any(mark in self.text(user, address)[1].replace(back, '') for mark in marks) for user in (self.without, self.given, self.guest))


class EverywhereTests(World):
    def test_the_map(self):
        self.assertEqual([self.text(user, f'/api/floors/{self.vault.pk}/')[0] for user in (self.without, self.given, self.guest)], [404, 200, 404])
        self.assertEqual(self.told('/', 'Annexbldg'), (False, True, False))
        self.assertEqual(self.told(f'/api/floors/{self.vault.pk}/', 'Saferoom'), (False, True, False))
        self.assertEqual(self.told(f'/api/devices/{self.cam.pk}/', 'Vaultdevice'), (False, True, False))

    def test_inventory_and_its_exports_and_a_models_page(self):
        for address in ('/inventory/', '/inventory/?view=list', '/inventory/?view=list&export=csv', f'/inventory/?building={self.annex.pk}&view=list'):
            self.assertEqual(self.told(address, 'Vaultdevice', 'Annexbldg'), (False, True, False), address)
        self.assertEqual(self.told(f'/inventory/models/{self.model.pk}/', 'Vaultdevice', 'Annexbldg'), (False, True, False))

    def test_people_shows_who_is_based_there_as_based_nowhere(self):
        self.assertEqual(self.told('/people/?rows=all', 'Hiddenson'), (True, True, False))           # (the guest: only those based in a building it is shown)
        self.assertEqual(self.told('/people/?rows=all', 'Annexbldg', 'Saferoom'), (False, True, False))
        self.assertEqual(self.told(f'/people/{self.hid.pk}/', 'Annexbldg', 'Saferoom'), (False, True, False))
        self.assertEqual([self.text(user, f'/people/{self.hid.pk}/')[0] for user in (self.without, self.given, self.guest)], [200, 200, 404])
        self.assertEqual(self.told(f'/people/?building={self.annex.pk}', 'Hiddenson'), (False, True, False))
        self.assertEqual(self.told('/people/?building=none', 'Hiddenson'), (True, False, False))
        for kind in ('csv', 'vcf', 'google', 'outlook'):              # (exports and contact exports: their building, and rooms, only where shown)
            self.assertEqual(self.told(f'/people/?export={kind}', 'Annexbldg', 'Saferoom'), (False, True, False), kind)
        self.assertEqual(people.building_of(self.hid, access.visible_to(self.without)), None)

    def test_downloads(self):
        known = paths.Known()
        directory = paths.place_path('building', self.annex.pk, known)
        self.assertEqual([self.text(user, directory)[0] for user in (self.without, self.given, self.guest)], [404, 200, 404])
        for address in ('/downloads/', '/downloads/buildings/', paths.file_page(self.memo, known)):
            self.assertEqual(self.told(address, 'vaultmemo', 'Annexbldg'), (False, True, False), address)
        downloads.take(SimpleUploadedFile('halnotes.txt', b'notes'), self.it, person=self.hid)           # (the Users index, for a login with Settings: Hal, as based nowhere)
        _, keeper = self.role('Keeper', settings=True)
        _, both = self.role('Keeper of all', settings=True, hidden_buildings=True)
        found = [(lambda text: ('halnotes' in text or 'Hiddenson' in text, 'Annexbldg' in text))(self.text(user, '/downloads/people/')[1]) for user in (keeper, both)]
        self.assertEqual(found, [(True, True), (True, True)])             # (Settings: an admin's power, which sees every building)

    def test_the_bars_search(self):
        for q in ('Annexbldg', 'Saferoom', 'Vaultdevice'):
            self.assertEqual(self.told(f'/api/search/?q={q}', q), (False, True, False), q)
        self.assertEqual(self.told('/api/search/?q=Hiddenson', 'Hiddenson'), (True, True, False))          # (someone based there: as based nowhere)

    def test_settings_is_shown_every_building_everywhere(self):
        """Settings is an admin's power: a login with it, Hidden buildings or not, is shown the hidden ones wherever an
        admin is (Settings → Buildings, where each has its map file, Downloads, the bar's search, the map)."""
        _, keeper = self.role('Keeper', settings=True, **self.WHAT)            # (Settings, without Hidden buildings)
        self.assertEqual(access.visible_to(keeper), [False, True])
        for address in ('/settings/buildings/', '/downloads/buildings/', '/api/search/?q=Annexbldg', '/inventory/?view=list'):
            self.assertIn('Annexbldg', self.text(keeper, address)[1], address)
        self.assertIn(f'href="{reverse("map_export", args=[self.annex.pk])}" title="Export Annexbldg as a map file"', self.text(keeper, '/settings/buildings/')[1])
        self.assertEqual([self.text(keeper, address)[0] for address in (reverse('map_export', args=[self.annex.pk]), f'/api/floors/{self.vault.pk}/')], [200, 200])

    def test_the_guest_preset_never_shows_a_hidden_building_nor_gives_settings_whoever_has_it(self):
        """The guest, and a local account given the Guest preset: whatever it holds (set by hand), neither is shown a
        hidden building, nor is either an admin."""
        Role.objects.filter(key='guest').update(settings=True)
        local = get_user_model().objects.create_user('frontdesk', password='x')
        from inventory.models import Account
        Account.objects.create(user=local, role=Role.objects.get(key='guest'))
        for user in (self.guest, local):
            self.assertEqual((access.visible_to(user), access.is_admin(user)), ([False], False), user.username)
            self.assertEqual([self.text(user, address)[0] for address in (f'/api/floors/{self.vault.pk}/', '/settings/buildings/')], [404, 403], user.username)


class WhatItIsNotShownTests(World):
    """What a save says, and what is kept for a login, never tells it of a hidden building it is not shown."""

    def test_a_taken_switch_port_does_not_name_a_jack_in_a_hidden_building(self):
        from inventory.models import DeviceType, Drop, SwitchPort
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Core', x=5, y=5, port_count=4)
        port = SwitchPort.objects.create(switch=switch, name='1')
        panel = Device.objects.create(floor=self.vault, room=self.safe, type=DeviceType.objects.create(name='Patch Panel', role='panel'), name='Vaultpanel', x=4, y=4, port_count=4)
        Drop.objects.create(floor=self.vault, room=self.safe, label='Vaultjack', x=3, y=3, panel=panel, panel_port='1', switch_port=port, live=True)          # (patched to the shown switch)
        ap = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Hall AP', x=3, y=3)
        said = {}
        for name, hidden in (('Wirer', False), ('Wirer of all', True)):
            _, wirer = self.role(name, hidden_buildings=hidden, **{**self.WHAT, 'map': 'edit'})
            self.client.force_login(wirer)
            r = self.send('patch', f'/api/devices/{ap.pk}/', {'connection': 'wired', 'wiring': {'switch': switch.pk, 'port': '1'}})
            said[name] = (r.status_code, r.json().get('error'))
        self.assertEqual(said, {'Wirer': (400, 'Core port 1 is already in use.'), 'Wirer of all': (400, 'Core port 1 is already used by "Vaultjack".')})

    def test_the_model_counts_kept_for_a_login_follow_what_it_is_shown(self):
        Role.objects.filter(accounts__user=self.given).update(map='edit')
        self.client.force_login(self.given)
        count = lambda: dict((row[0], row[-1]) for row in self.client.get(f'/api/models/?q={self.model.name}').json()['models'])[self.model.pk]
        self.assertEqual(count(), 1)                    # (the Annex's device: shown to it)
        Role.objects.filter(accounts__user=self.given).update(hidden_buildings=False)
        self.assertEqual(count(), 0)                    # (no longer: not counted to it from a minute before)

    def test_an_import_preview_kept_is_worked_out_again_once_another_building_is_hidden(self):
        from unittest import mock

        from inventory import contacts
        Role.objects.filter(accounts__user=self.without).update(people='edit')
        self.client.force_login(self.without)
        page = self.client.post('/people/import/', {'file': SimpleUploadedFile('c.vcf', b'BEGIN:VCARD\r\nVERSION:3.0\r\nN:Lee;Ann;;;\r\nEND:VCARD\r\n')}, follow=True)
        token = page.context['token']
        with mock.patch.object(contacts, 'plan', wraps=contacts.plan) as planned:
            self.client.get(f'/people/import/?file={token}')
            self.assertEqual(planned.call_count, 0)          # (drawn again as it was worked out)
            Building.objects.filter(pk=self.floor.building_id).update(hidden=True)
            self.client.get(f'/people/import/?file={token}')
            self.assertEqual(planned.call_count, 1)          # (worked out again: what it is shown has changed)


class MapFileTests(Base):
    """A map file carries whether its building is hidden (format version 2). One written before that (version 1, which
    said who a building was viewable by) is refused, with a word on what to do, rather than bring a building in shown
    that was not."""

    def test_a_file_from_before_is_refused_and_a_hidden_building_comes_back_hidden(self):
        from inventory import mapfile
        b = Building.objects.create(name='Vault', hidden=True)
        Floor.objects.create(building=b, name='1st floor')
        data = mapfile.dump_building(b)
        self.assertEqual((data['version'], data['building']['hidden']), (2, True))
        old = {**data, 'version': 1, 'building': {'name': 'Vault from before', 'notes': '', 'viewable_by': 'admin'}}         # (a map file of the version before: a building's viewable_by, no hidden)
        with self.assertRaisesMessage(ValueError, 'This map file was made by an older version of Geneseeer: export the building again, from an up-to-date one.'):
            mapfile.load_building(old)
        self.assertFalse(Building.objects.filter(name='Vault from before').exists())
        b.delete()
        self.assertTrue(mapfile.load_building(data).hidden)
        self.client.force_login(self.it)
        page = self.client.post('/mapfiles/', {'look': '1', 'file': SimpleUploadedFile('vault-map.json', json.dumps(old).encode())}, follow=True)
        self.assertContains(page, 'made by an older version of Geneseeer')


class GuestTests(Base):
    def test_the_guest_is_never_shown_a_hidden_building(self):
        hidden = Floor.objects.create(building=Building.objects.create(name='Vault', hidden=True))
        Role.objects.filter(key='guest').update(hidden_buildings=True, all_types=True)          # (not offered in its window; set all the same)
        guest = access.set_guest(True)
        self.assertEqual(access.visible_to(guest), [False])
        self.client.force_login(guest)
        self.assertEqual(self.client.get(f'/api/floors/{hidden.pk}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/floors/{self.floor.pk}/').status_code, 200)          # (one not hidden: at once, a new copy's too)

    def test_the_guest_is_told_names_only_when_given_people(self):
        from inventory.models import Person
        self.room.people.add(Person.objects.create(first_name='Quinn', last_name='Mercer', building=self.floor.building))
        guest = access.set_guest(True)
        self.client.force_login(guest)
        told = lambda: [o['name'] for r in self.client.get(f'/api/floors/{self.floor.pk}/').json()['rooms'] for o in r['occupants']]
        found = lambda: [(r['name'], r['who']) for r in self.client.get('/api/search/?q=Mercer').json()['results'] if r['kind'] == 'room']
        self.assertEqual((told(), found()), ([], []))           # (as it starts: no People, so nobody's name, on the map or found by it)
        Role.objects.filter(key='guest').update(people='view')
        access.forget(guest)
        self.assertEqual((told(), [said for _, said in found()]), (['Quinn Mercer'], ['Quinn Mercer']))


class WindowTests(Base):
    """The permissions window: Hidden buildings, a box under Can see, for every login and for the Email logins preset;
    none in the guest's, and none given it by a Save."""

    def rows(self, address, prefix):
        self.client.force_login(self.it)
        page = self.client.get(address).content.decode()
        return f'name="{prefix}hidden_buildings"' in page

    def test_a_logins_window_has_the_box_and_the_guests_has_none(self):
        self.assertEqual((self.rows('/settings/', f'user{self.viewer.pk}-p-'), self.rows('/settings/', 'email-p-'), self.rows('/settings/', 'guest-p-')),
                         (True, True, False))
        page = self.client.get('/settings/').content.decode()
        self.assertIn('Hidden buildings', page)
        self.assertIn('Buildings set to hidden on Settings → Buildings. A login with Settings sees them anyway.', page)
        self.assertEqual([f'name="guest-p-{field}"' in page for field in ('settings', 'own_files', 'hidden_buildings')], [False] * 3)          # (none of what anyone could then have)
        import re
        visibilities = re.sub(r'<section class="card" id="fileaccess".*?</section>|<dt>File access</dt>.*?</dd>|<dt>In the network only</dt>.*?</dd>', '', page, flags=re.S)
        for word in ('Public', 'Internal', 'Restricted'):           # (no building's: Public is a file's link, File access)
            self.assertNotIn(word, visibilities)

    def test_a_save_gives_a_login_the_permission_and_never_the_guest(self):
        self.client.force_login(self.it)
        with self.assertLogs('geneseeer.change', 'INFO') as logged:
            said = self.client.post('/settings/', {f'user{self.viewer.pk}-role': 'custom', f'user{self.viewer.pk}-p-hidden_buildings': 'on',
                                                         'guest-p-hidden_buildings': 'on', 'confirm-password': 'x'}, follow=True)
        self.assertIn('Hidden buildings No → Yes', ' '.join(str(m) for m in said.context['messages']))
        self.assertIn('Hidden buildings No → Yes', ' '.join(logged.output))
        self.assertEqual((access.role(get_user_model().objects.get(pk=self.viewer.pk)).hidden_buildings, Role.objects.get(key='guest').hidden_buildings), (True, False))
        self.assertEqual(access.visible_to(get_user_model().objects.get(pk=self.viewer.pk)), [False, True])


class HidingTests(Base):
    """Settings → Buildings: a Hidden box in each row while editing, a quiet tag on a hidden one while reading, a
    heading that sorts by it; hiding or showing one takes the admin's password."""

    def test_hiding_and_showing_a_building_takes_the_password(self):
        self.client.force_login(self.it)
        b = self.floor.building
        said = self.client.post('/settings/buildings/', {f'b{b.pk}-hidden': 'on'}, **FETCH).json()
        self.assertEqual((said['ok'], said.get('password'), Building.objects.get(pk=b.pk).hidden), (False, True, False))
        said = self.client.post('/settings/buildings/', {f'b{b.pk}-hidden': 'on', 'confirm-password': 'x'}, **FETCH).json()
        self.assertEqual((said['ok'], Building.objects.get(pk=b.pk).hidden), (True, True))
        said = self.client.post('/settings/buildings/', {f'b{b.pk}-hidden': ''}, **FETCH).json()          # (cleared: shown again, which takes it too)
        self.assertEqual((said.get('password'), Building.objects.get(pk=b.pk).hidden), (True, True))
        said = self.client.post('/settings/buildings/', {f'b{b.pk}-hidden': '', 'confirm-password': 'x'}, **FETCH).json()
        self.assertEqual((said['ok'], Building.objects.get(pk=b.pk).hidden), (True, False))
        said = self.client.post('/settings/buildings/', {f'b{b.pk}-notes': 'Two wings'}, **FETCH).json()          # (anything else of it: no password)
        self.assertEqual((said['ok'], Building.objects.get(pk=b.pk).notes), (True, 'Two wings'))

    def test_the_list_says_which_are_hidden_and_sorts_by_it(self):
        Building.objects.create(name='Annex', hidden=True)
        Building.objects.create(name='Library')
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/settings/buildings/').content.decode()
        self.assertEqual(page.count('<span class="tag">Hidden</span>'), 1)
        self.assertNotIn('Visibility', page)
        names = lambda address: [b.name for b in self.client.get(address).context['rows']]
        self.assertEqual(names('/settings/buildings/?sort=hidden'), ['Annex', 'Library', 'Northgate'])         # (the hidden ones first, then by name)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/settings/buildings/').content.decode()
        self.assertEqual(page.count('-hidden" checked'), 1)
        self.assertEqual(page.count('-hidden"'), 3)
