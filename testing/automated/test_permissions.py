"""Permissions: what each login may open, change and be shown, part by part, enforced on the server for every
request. A login has Admin (everything), one of the two presets (Email logins, Guest), or permissions of its own
(Custom). (What each kind of thing sends to whom is in test_access; the Users page and its windows in test_settings;
email logins themselves in test_logins.)"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import RequestFactory

from inventory import access, people
from inventory.models import Account, Building, Device, DeviceType, Floor, Item, Person, Role, Room
from .base import Base, PeopleBase, cookie


class PresetsTests(Base):
    """The two presets every copy has, and what a login with none of its own is given."""

    def test_a_copy_starts_with_the_two_presets_and_no_other(self):
        self.assertEqual(sorted(Role.objects.exclude(key=None).values_list('key', flat=True)), ['email', 'guest'])
        email, guest = Role.objects.get(key='email'), Role.objects.get(key='guest')
        fields = ('map', 'inventory', 'people', 'downloads', 'device_files', 'hidden_buildings', 'all_types', *Role.FLAGS)
        self.assertEqual({f: getattr(email, f) for f in fields}, {
            'map': 'view', 'inventory': '', 'people': 'view', 'downloads': 'view', 'device_files': '', 'hidden_buildings': False, 'all_types': False,
            'details': False, 'wiring': False, 'addresses': False, 'people_email': True, 'people_phone': False, 'equipment': False,
            'own_files': False, 'exports': False, 'settings': False})
        self.assertEqual({f: getattr(guest, f) for f in fields}, {
            'map': 'view', 'inventory': '', 'people': '', 'downloads': '', 'device_files': '', 'hidden_buildings': False, 'all_types': False,
            **{flag: False for flag in Role.FLAGS}})

    def test_a_login_with_no_permissions_of_its_own_has_the_email_logins(self):
        made_by_hand = get_user_model().objects.create_user('made-by-hand', password='x')
        self.assertEqual((access.role(made_by_hand).key, access.kind(made_by_hand), access.role_name(made_by_hand)), ('email', 'email', 'Email logins'))
        self.assertIs(access.role(self.it), access.EVERYTHING)
        self.assertEqual((access.kind(self.viewer), access.role_name(self.viewer), access.role_name(self.it)), ('custom', 'Custom', 'Admin'))

    def test_a_type_made_later_is_shown_to_a_preset_once_it_is_ticked(self):
        local = get_user_model().objects.create_user('desk', password='x')
        Account.objects.create(user=local, role=Role.objects.get(key='email'))
        printer = DeviceType.objects.create(name='Printer')
        Role.objects.get(key='email').types.set([printer])
        Device.objects.create(floor=self.floor, type=printer, name='PR-1', x=1, y=1)
        reader = DeviceType.objects.create(name='Badge reader')
        Device.objects.create(floor=self.floor, type=reader, name='BR-1', x=2, y=2)
        self.client.force_login(local)
        names = lambda: sorted(d['name'] for d in self.client.get(f'/api/floors/{self.floor.id}/').json()['devices'])
        self.assertEqual(names(), ['PR-1'])
        Role.objects.get(key='email').types.add(reader)
        self.assertEqual(names(), ['BR-1', 'PR-1'])

    def test_guests_are_given_whatever_they_are_given(self):
        """What guests may do is the admins' to say, all of it: on a copy for a few people, guests may as well be admins.
        Only a hidden building is never theirs."""
        Role.objects.filter(key='guest').update(inventory='view', people='view', addresses=True, details=True, hidden_buildings=True, all_types=True, exports=True)
        Device.objects.create(floor=self.floor, type=self.ap, name='AP-1', x=1, y=1, ip='10.4.4.4', serial='SN-1')
        guest = access.set_guest(True)
        self.assertEqual((access.visible_to(guest), access.sees_details(guest), access.sees_addresses(guest)), ([False], True, True))          # (but a hidden building: anyone can be the guest)
        self.client.force_login(guest)
        self.assertEqual((self.client.get('/inventory/').status_code, self.client.get('/people/').status_code), (200, 200))
        told = self.client.get(f'/api/devices/{Device.objects.get().pk}/').json()
        self.assertEqual((told['ip'], told['serial']), ('10.4.4.4', 'SN-1'))


class PartsTests(PeopleBase):
    """A login opens the parts of the app it is given, and nothing else: the page, its link in the bar, its search
    results, and its data on the map."""

    def front_office(self):
        """The case the user named: the map, people and the general downloads, and not the inventory."""
        return self.role('Front office', map='view', people='view', downloads='view', inventory='')

    def test_a_login_opens_its_parts_and_the_bar_says_so(self):
        _, account = self.front_office()
        self.client.force_login(account)
        bar = self.client.get('/').content.decode()
        for link, shown in (('href="/people/"', True), ('href="/downloads/"', True), ('href="/inventory/"', False), ('href="/settings/"', False)):
            self.assertEqual(link in bar, shown, link)
        self.assertNotIn('<small>', bar.split('class="menu who"')[1].split('</summary>')[0])        # (the account button: a tag for an admin alone)
        for path, status in (('/people/', 200), (f'/people/{self.bob.pk}/', 200), ('/downloads/', 200), ('/inventory/', 403),
                             (f'/inventory/models/{self.air.pk}/', 403), ('/settings/buildings/', 403), ('/settings/', 403)):
            self.assertEqual(self.client.get(path).status_code, status, path)
        kinds = {r['kind'] for q in ('bob', 'macbook', 'lab') for r in self.client.get(f'/api/search/?q={q}').json()['results']}
        self.assertEqual(kinds, {'person', 'room', 'device'})    # no models: those are the inventory's

    def test_a_login_without_the_map_starts_where_it_may_go_and_is_sent_nothing_of_the_map(self):
        _, account = self.role('Drivers only', map='', downloads='view')
        self.client.force_login(account)
        self.assertRedirects(self.client.get('/'), '/downloads/')
        self.assertNotContains(self.client.get('/downloads/'), 'aria-label="Map"')
        for path in (f'/api/floors/{self.floor.pk}/', f'/api/devices/{self.pad.pk}/'):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.get('/api/search/?q=lab').json()['results'], [])      # no rooms, buildings or devices
        _, nobody = self.role('Nothing yet', map='', downloads='')
        self.client.force_login(nobody)
        self.assertContains(self.client.get('/'), 'does not include', status_code=403)

    def test_a_part_to_look_at_is_not_a_part_to_change(self):
        _, account = self.front_office()
        self.client.force_login(account)
        self.assertEqual(self.client.post('/people/', {f'p{self.bob.pk}-role': 'Principal'}).status_code, 403)
        for path in ('/api/roomnames/', f'/api/people/{self.bob.pk}/others/', '/api/peoplenames/'):          # (what only editing People, or assigning, offers)
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.patch(self.pad, name='Renamed').status_code, 403)
        self.assertEqual(self.send('post', '/api/rooms/', {'floor': self.floor.pk}).status_code, 403)
        self.assertEqual((Person.objects.get(pk=self.bob.pk).role, Device.objects.get(pk=self.pad.pk).name), ('5th grade', 'Bob iPad'))
        self.assertNotContains(self.client.get('/people/'), 'id="editmode"')          # no Edit switch where nothing can be changed

    def test_a_login_that_edits_people_changes_people_and_nothing_else(self):
        _, account = self.role('Secretary', map='view', people='edit')
        self.client.force_login(account)
        self.assertContains(self.client.get('/people/'), 'id="editmode"')             # the Edit switch, where it can change something
        self.assertNotContains(self.client.get('/'), 'id="editmode"')                 # and not on the map, where it cannot
        r = self.client.post('/people/', {f'p{self.bob.pk}-role': 'Principal'}, follow=True)
        self.assertIn('Saved', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(Person.objects.get(pk=self.bob.pk).role, 'Principal')
        self.assertEqual(self.patch(self.pad, name='Renamed').status_code, 403)
        self.assertEqual(self.client.post('/inventory/', {f'd{self.pad.pk}-name': 'Renamed'}).status_code, 403)
        self.assertEqual(self.client.post('/settings/buildings/', {'newbuilding': 'Annex'}).status_code, 403)

    def test_a_login_that_edits_the_inventory_without_addresses_cannot_set_one(self):
        _, account = self.role('Inventory clerk', map='view', inventory='edit', details=True)
        self.client.force_login(account)
        listed = self.client.get('/inventory/?view=list').content.decode()
        self.assertNotIn('10.1.1.8', listed)
        self.assertNotIn(f'name="d{self.pad.pk}-ip"', listed)
        self.client.post('/inventory/', {f'd{self.pad.pk}-ip': '10.9.9.9', f'd{self.pad.pk}-notes': 'charging cart B'}, follow=True)
        self.pad.refresh_from_db()
        self.assertEqual((self.pad.ip, self.pad.notes), ('10.1.1.8', 'charging cart B'))          # the notes, and not the address
        self.assertEqual(self.client.get('/inventory/?view=list&q=10.1.1.8').content.decode().count('Bob iPad'), 0)       # nor is it found by one

    def test_a_login_that_edits_the_map_changes_what_it_is_shown_and_nothing_else(self):
        """No permission brings another with it: editing the map does not show addresses, hidden buildings or
        every device type. What it is not shown, its saves leave as they were: they do not clear it."""
        Device.objects.filter(pk=self.pad.pk).update(mac='AA:BB:CC:00:11:22', serial='C02XYZ')
        _, mapper = self.role('Technicians', map='edit')
        vault = Floor.objects.create(building=Building.objects.create(name='District office', hidden=True))
        hidden = Device.objects.create(floor=vault, type=self.ap, name='Vault AP', x=1, y=1, ip='10.2.2.2')
        self.client.force_login(mapper)
        self.assertEqual(self.client.get(f'/api/devices/{hidden.pk}/?edit=1').status_code, 404)
        told = self.client.get(f'/api/devices/{self.pad.pk}/?edit=1').json()
        self.assertEqual((told['ip'], told['mac'], told['serial']), ('', '', ''))
        self.assertEqual(self.patch(self.pad, name='Cart iPad', ip='', mac='', serial='', notes='').status_code, 200)         # its form, saved as it was shown
        pad = Device.objects.get(pk=self.pad.pk)
        self.assertEqual((pad.name, pad.ip, pad.mac, pad.serial), ('Cart iPad', '10.1.1.8', 'AA:BB:CC:00:11:22', 'C02XYZ'))
        self.assertContains(self.client.get('/'), 'id="editmode"')
        self.assertEqual(self.client.get('/settings/buildings/').status_code, 403)             # Settings stays the admins'
        # A type it is not shown, it does not place.
        self.keep_types(mapper, self.sw)
        made = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.sw.pk, 'name': 'SW-9', 'x': 3, 'y': 3})
        self.assertEqual((made.status_code, Device.objects.filter(name='SW-9').exists()), (404, False))          # (no such type, to it)

    def test_buildings_and_addresses_are_each_a_permission(self):
        vault = Floor.objects.create(building=Building.objects.create(name='District office', hidden=True))
        Device.objects.create(floor=vault, type=self.ap, name='Vault AP', x=1, y=1)
        _, cleared = self.role('Auditors', map='view', hidden_buildings=True)
        _, shown = self.role('Network', map='view', addresses=True)
        self.client.force_login(cleared)
        self.assertEqual(self.client.get(f'/api/floors/{vault.pk}/').status_code, 200)
        self.assertEqual(self.client.get(f'/api/devices/{self.pad.pk}/').json()['ip'], '')
        self.client.force_login(shown)
        self.assertEqual(self.client.get(f'/api/floors/{vault.pk}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/devices/{self.pad.pk}/').json()['ip'], '10.1.1.8')
        self.assertEqual([r['name'] for r in self.client.get('/api/search/?q=10.1.1').json()['results']], ['Bob iPad'])

    def test_exports_are_a_permission(self):
        _, account = self.role('Lookers', map='view', inventory='view', people='view', exports=False)
        self.client.force_login(account)
        for path in ('/inventory/?view=list', '/people/'):
            page = self.client.get(path)
            self.assertNotContains(page, 'title="Export"')
            self.assertEqual(self.client.get(path + ('&' if '?' in path else '?') + 'export=csv')['Content-Type'].split(';')[0], 'text/html', path)        # the page, not a file
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/people/?export=csv')['Content-Type'].split(';')[0], 'text/csv')

    def test_a_change_applies_at_the_next_request(self):
        role, account = self.role('Front desk', map='view')
        self.client.force_login(account)
        self.assertEqual(self.client.get('/people/').status_code, 403)
        Role.objects.filter(pk=role.pk).update(people='view')
        self.assertEqual(self.client.get('/people/').status_code, 200)

    def test_people_are_shown_by_where_they_are_based(self):
        """The guest: the people based in a building it is shown (one not hidden), and nobody else. Any other login:
        everyone, without the rooms it is not shown (a hidden building's, but to a login given Hidden buildings)."""
        vault = Floor.objects.create(building=Building.objects.create(name='District office', hidden=True))
        lobby = Floor.objects.create(building=Building.objects.create(name='Visitor center'))
        Room.objects.create(floor=vault, number='V1', points=[[0, 0], [9, 0], [9, 9], [0, 9]]).people.add(Person.objects.create(first_name='Vera', last_name='Vault'))
        Room.objects.create(floor=lobby, number='L1', points=[[0, 0], [9, 0], [9, 9], [0, 9]]).people.add(Person.objects.create(first_name='Lou', last_name='Lobby'))
        Person.objects.create(first_name='Nell', last_name='Nowhere')
        Role.objects.filter(key='guest').update(people='view')
        _, without = self.role('People', people='view')
        _, given = self.role('People and hidden', people='view', hidden_buildings=True)
        guest = access.set_guest(True)
        shown = {who: sorted(people.shown_to(account).values_list('last_name', flat=True)) for who, account in (('guest', guest), ('without', without), ('given', given))}
        self.assertEqual(shown, {'guest': ['Bob', 'Garner', 'Lobby'], 'without': ['Bob', 'Garner', 'Lobby', 'Nowhere', 'Vault'],
                                 'given': ['Bob', 'Garner', 'Lobby', 'Nowhere', 'Vault']})
        vera = Person.objects.get(last_name='Vault')
        self.client.force_login(without)
        page = self.client.get(f'/people/{vera.pk}/')
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'District office')                                 # (where she is based, it is not shown)
        self.client.force_login(given)
        self.assertContains(self.client.get(f'/people/{vera.pk}/'), 'District office')
        self.client.force_login(guest)
        self.assertEqual(self.client.get(f'/people/{vera.pk}/').status_code, 404)


class AccountsTests(Base):
    """A local account is given Admin, a preset, or permissions of its own, on Settings → Users & permissions."""

    def save(self, **fields):
        self.client.force_login(self.it)
        r = self.client.post('/settings/', {**fields, 'confirm-password': 'x'}, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def test_an_account_can_have_the_guests_permissions_and_is_not_the_guest_login(self):
        self.assertIn('"staff" now has the role Guest (was Custom)', self.save(**{f'user{self.viewer.pk}-role': 'guest'}))
        self.assertEqual((access.role(self.viewer).key, access.is_guest(self.viewer)), ('guest', False))
        self.assertFalse(Role.objects.filter(key=None).exists())                       # (its own, let go of)
        self.assertTrue(self.client.login(username='staff', password='x'))

    def test_a_new_account_has_the_role_chosen_for_it(self):
        said = self.save(**{'newlogin-username': 'desk', 'newlogin-role': 'guest', 'newlogin-password1': 'tape-measure-22', 'newlogin-password2': 'tape-measure-22'})
        self.assertIn('Added the account "desk" (Guest)', said)
        self.assertEqual(access.kind(get_user_model().objects.get(username='desk')), 'guest')
        said = self.save(**{'newlogin-username': 'aide', 'newlogin-role': 'nonsense', 'newlogin-password1': 'tape-measure-22', 'newlogin-password2': 'tape-measure-22'})
        self.assertIn('Choose one of the roles', said)
        self.assertFalse(get_user_model().objects.filter(username='aide').exists())

    def test_an_account_deleted_takes_its_own_permissions_with_it(self):
        own = Role.objects.get(accounts__user=self.viewer)
        self.assertIn('Deleted account "staff"', self.save(**{f'user{self.viewer.pk}-remove': 'on'}))
        self.assertFalse(Role.objects.filter(pk=own.pk).exists())
        self.assertEqual(sorted(Role.objects.values_list('key', flat=True)), ['email', 'guest'])

    def test_an_account_made_an_admin_keeps_no_permissions_of_its_own(self):
        own = Role.objects.get(accounts__user=self.viewer)
        self.assertIn('"staff" now has the role Admin (was Custom)', self.save(**{f'user{self.viewer.pk}-role': 'admin'}))
        self.assertFalse(Account.objects.filter(user=self.viewer).exists())
        self.assertFalse(Role.objects.filter(pk=own.pk).exists())
        # and made something else again, it starts from what it is given
        self.save(**{f'user{self.viewer.pk}-role': 'custom', f'user{self.viewer.pk}-p-map': 'edit'})
        self.assertEqual((access.kind(self.viewer), Role.objects.get(accounts__user=self.viewer).map, Role.objects.get(accounts__user=self.viewer).settings), ('custom', 'edit', True))

    def test_changing_permissions_takes_the_password_and_nothing_changed_asks_nothing(self):
        self.client.force_login(self.it)
        save = lambda **fields: self.client.post('/settings/', fields, headers={'X-Requested-With': 'fetch'}).json()
        field = f'user{self.viewer.pk}-p-map'
        said = save(**{field: 'edit'})
        self.assertEqual((said['ok'], said.get('password'), Role.objects.get(accounts__user=self.viewer).map), (False, True, 'view'))
        self.assertIn('Incorrect password', save(**{field: 'edit', 'confirm-password': 'a guess'})['message'])
        self.assertEqual(save(**{field: 'edit', 'confirm-password': 'x'}), {'ok': True})
        self.assertEqual(Role.objects.get(accounts__user=self.viewer).map, 'edit')
        self.assertEqual(save(**{field: 'edit'}), {'ok': True})                          # (as it is: nothing to ask)


class SizesInTheWindowTests(Base):
    """How much a login may upload is part of its window: two sizes in GB, the second of which may be empty (no limit)."""

    def save(self, **fields):
        self.client.force_login(self.it)
        return self.client.post('/settings/', {**fields, 'confirm-password': 'x'}, headers={'X-Requested-With': 'fetch'}).json()

    def test_sizes_are_set_and_said(self):
        v = f'user{self.viewer.pk}-p-'
        self.assertEqual(self.save(**{f'{v}file_each': '7', f'{v}files_all': ''}), {'ok': True})
        own = Role.objects.get(accounts__user=self.viewer)
        self.assertEqual((own.file_each, own.files_all), (7, None))
        for too_many in ('lots', '100001'):
            said = self.save(**{f'{v}file_each': too_many})
            self.assertEqual((said['ok'], 'enter a number of GB' in said['message']), (False, True))
        page = self.client.get('/settings/').content.decode()
        self.assertIn(f'name="{v}file_each" value="7"', page)
        self.assertIn(f'name="{v}files_all" value=""', page)
        self.assertEqual(Role.objects.get(key='email').file_each, 5)                  # the presets as they start: 5 GB a file,
        self.assertEqual(Role.objects.get(key='email').files_all, 50)                 # 50 GB in all


class KeptAcrossRedrawsTests(PeopleBase):
    """A page drawn again (the Edit switch, a Save) draws open the folds that were open: the cookie "kept" names them."""

    def test_a_persons_permissions_fold_is_drawn_open_as_it_was(self):
        self.email_login(self.bob)
        self.client.force_login(self.it)
        self.assertNotIn('id="loginperms" open', self.client.get(f'/people/{self.bob.pk}/').content.decode())
        self.client.cookies[cookie('kept')] = 'loginperms'
        self.assertIn('id="loginperms" open data-kept', self.client.get(f'/people/{self.bob.pk}/').content.decode())

    def test_peoples_buildings_are_listed_open_with_a_box_to_find_one(self):
        for n in range(8):
            Building.objects.create(name=f'School {n}')
        self.client.force_login(self.it)
        stacked = self.client.get('/people/').context['stack']
        self.assertEqual((stacked['folds'], stacked['listed'], bool(stacked['find']), len(stacked['others'])), (False, True, True, 9))
        # One picked is the heading, under every building, with the others folded away behind it, to pick another.
        picked = Building.objects.get(name='School 3')
        stacked = self.client.get(f'/people/?building={picked.pk}').context['stack']
        self.assertEqual(([line['name'] for line in stacked['up']], stacked['head']['name'], stacked['folds'], len(stacked['others'])),
                         (['All buildings'], 'School 3', True, 8))


class SendingTests(Base):
    """Only a login that may change something sends anything large, and only a file for Downloads is larger than
    a backup; nothing is taken in that would leave the disk all but full."""

    def answer(self, user, path, size, *, free=10 * 1024 ** 3):
        from inventory.security import Limits
        request = RequestFactory().post(path, CONTENT_LENGTH=str(size))
        request.user = user
        with mock.patch('inventory.security.shutil.disk_usage', return_value=mock.Mock(free=free)):
            return Limits(lambda request: mock.Mock(status_code=200))(request).status_code

    def test_how_much_each_may_send_and_where(self):
        _, people_editor = self.role('Secretary', people='edit')
        mb = 1024 * 1024
        self.assertEqual(self.answer(self.viewer, '/people/', 2 * mb), 413)                 # a login that changes nothing: a form's worth
        self.assertEqual(self.answer(people_editor, '/people/', 2 * mb), 200)               # a photo
        self.assertEqual(self.answer(people_editor, '/people/', 300 * mb), 413)
        self.assertEqual(self.answer(self.it, '/settings/backups/', 250 * mb), 200)         # a backup to restore
        self.assertEqual(self.answer(self.it, '/downloads/', 1900 * mb), 200)              # a file for Downloads
        self.assertEqual(self.answer(self.it, '/api/files/', 1900 * mb), 200)
        self.assertEqual(self.answer(self.it, '/downloads/', 6 * 1024 * mb, free=100 * 1024 ** 3), 200)       # an OS image
        self.assertEqual(self.answer(self.it, '/downloads/', 21 * 1024 * mb, free=100 * 1024 ** 3), 200)          # (an admin's files have no limit in all, as a copy starts)
        _, librarian = self.role('Librarian', downloads='edit', files_all=10)
        self.assertEqual(self.answer(librarian, '/downloads/', 11 * 1024 * mb, free=100 * 1024 ** 3), 413)        # more than its files may take in all: before any of it is read
        self.assertEqual(self.answer(librarian, '/downloads/', 9 * 1024 * mb, free=100 * 1024 ** 3), 200)
        self.assertEqual(self.answer(self.it, '/downloads/', 900 * mb, free=1024 ** 3), 507)       # a disk with 1 GB left takes in less than that

    def test_each_kind_of_file_is_sent_large_only_by_whoever_manages_it(self):
        _, librarian = self.role('Librarian', downloads='edit')
        _, network = self.role('Network', map='view', device_files='edit')
        big = 1500 * 1024 ** 2
        self.assertEqual([self.answer(librarian, '/downloads/', big), self.answer(librarian, '/api/files/', big), self.answer(network, '/api/files/', big),
                          self.answer(network, '/downloads/', big)], [200, 413, 200, 200])      # (a model's files are added on Downloads too: the page then says whether this login may add which)
        from django.contrib.auth.models import AnonymousUser
        self.assertEqual(self.answer(AnonymousUser(), '/downloads/', 5 * 1024 ** 2), 401)       # a login that ran out, with files on their way: said so

    def test_the_web_server_takes_in_as_much_as_the_largest_file(self):
        import re
        from pathlib import Path
        from inventory.security import Limits
        said = re.search(r'max_request_body_size = ([^#\n]+)', (Path(__file__).resolve().parents[2] / 'config' / 'web.py').read_text()).group(1)
        self.assertGreaterEqual(eval(said), Limits.FILES)

    def test_a_login_line_and_the_active_list_say_what_the_permissions_are_called(self):
        from inventory import security
        _, account = self.role('Front office', map='view')
        with self.assertLogs(security.logins, 'INFO') as logged:
            self.client.post('/accounts/login/', {'username': account.username, 'password': 'x'})
        self.assertIn(f'Logged in: {account.username} (Custom)', logged.output[-1])
        self.client.get('/')
        self.assertIn((account.username, 'Custom'), [seen[:2] for seen in security.SEEN.values()])


class CommandTests(Base):
    def test_login_sets_a_password_and_keeps_what_the_account_may_do(self):
        from config import cli
        own = Role.objects.get(accounts__user=self.viewer)
        with mock.patch('getpass.getpass', return_value='tape-measure-22'), mock.patch('builtins.print'):
            cli.set_login('staff', False)
            self.assertEqual(Role.objects.get(accounts__user=self.viewer), own)
            cli.set_login('helper', False)                              # a new one: the email logins' permissions
            cli.set_login('staff', True)                                # and one made an admin
        self.assertEqual(access.kind(get_user_model().objects.get(username='helper')), 'email')
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.is_staff and self.viewer.check_password('tape-measure-22'))


class NothingOutOfSightTests(PeopleBase):
    """What a login is not shown it does not change either, by a part of the app that it may change: a person's
    rooms, a line in a cart, the people in a room, a device assigned to someone."""

    def vault(self):
        """A hidden building with a room, a cart and a device of Bob's in it; Bob is based there now."""
        from inventory import people
        from inventory.models import Item
        floor = Floor.objects.create(building=Building.objects.create(name='Vault', hidden=True))
        room = Room.objects.create(floor=floor, number='V1', name='NOC', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        cart = Device.objects.create(floor=floor, room=room, type=self.ap, name='Vault cart', x=2, y=2, product=self.cr1)
        line = Item.objects.create(device=cart, name='Spare laptops', quantity=4)
        mine = Device.objects.create(floor=floor, room=room, type=self.ap, name='Vault iPad', x=3, y=3, person=self.bob, product=self.air)
        people.move(self.bob, floor.building)
        self.bob.rooms.add(room)
        return room, line, mine

    def test_a_people_editor_is_not_offered_rooms_it_cannot_see_and_does_not_take_people_out_of_them(self):
        room, _, mine = self.vault()
        _, hr = self.role('HR', map='view', people='edit', people_phone=True, equipment=True)
        self.client.force_login(hr)
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        for unseen in ('NOC', 'Vault'):
            self.assertNotIn(unseen, page)
        self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-phone': '555-0100', f'p{self.bob.pk}-building': '', f'p{self.bob.pk}-room': [''],
                                                     f'p{self.bob.pk}-drop': [f'd:{mine.pk}']}, follow=True)          # (the page as it draws him: no building it is shown)
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.phone, self.bob.building.name, self.bob.rooms.filter(pk=room.pk).exists()), ('555-0100', 'Vault', True))
        self.assertEqual(Device.objects.get(pk=mine.pk).person, self.bob)          # nor unassigns a device it is not shown
        # Nor does it move him out of a building it is not shown, nor give him a room, nor say where he is.
        for sent in ({f'p{self.bob.pk}-building': str(self.floor.building_id)}, {f'p{self.bob.pk}-room': ['22 – Lab']}, {f'p{self.bob.pk}-room': ['V1 – NOC']}):
            answer = self.client.post('/people/', sent, headers={'X-Requested-With': 'fetch'}).json()
            self.assertEqual((answer['ok'], 'Vault' in answer['message']), (False, False), sent)
        self.assertEqual((Person.objects.get(pk=self.bob.pk).building.name, list(Person.objects.get(pk=self.bob.pk).rooms.all())), ('Vault', [room]))

    def test_a_people_editor_not_shown_phone_numbers_does_not_change_them(self):
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0100')
        _, hr = self.role('HR', map='view', people='edit')
        self.client.force_login(hr)
        self.assertNotContains(self.client.get(f'/people/{self.bob.pk}/'), '555-0100')
        self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-phone': '', f'p{self.bob.pk}-role': 'Principal'}, follow=True)
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.phone, self.bob.role), ('555-0100', 'Principal'))

    def test_an_inventory_editor_cannot_change_a_line_held_in_what_it_cannot_see(self):
        _, line, _ = self.vault()
        _, stock = self.role('Stock', map='view', inventory='edit')
        self.client.force_login(stock)
        for change in ({f'i{line.pk}-inote': 'taken'}, {f'i{line.pk}-remove': 'on'}):
            said = self.client.post('/inventory/', change, headers={'X-Requested-With': 'fetch'}).json()
            self.assertEqual((said['ok'], 'was deleted after this page was opened' in said['message'], 'Spare laptops' in said['message']), (False, True, False))
        line.refresh_from_db()
        self.assertEqual(line.notes, '')

    def test_a_map_editor_without_people_moves_people_in_and_out_and_makes_nobody(self):
        _, mapper = self.role('Mappers', map='edit')
        self.client.force_login(mapper)
        answer = self.typed('rooms', self.room.pk, {'occupants': ['Big Bob - Principal', 'Garner', 'Somebody New']})
        self.assertEqual((answer.status_code, 'not in People' in answer.json()['error']), (400, True))
        self.assertFalse(Person.objects.filter(last_name='New').exists())
        self.assertEqual(self.typed('rooms', self.room.pk, {'occupants': ['Big Bob - Principal']}).status_code, 200)
        self.assertEqual((Person.objects.get(pk=self.bob.pk).role, list(self.room.people.all())), ('5th grade', [self.bob]))       # no role said; Garner moved out
        self.assertTrue(Person.objects.filter(pk=self.garner.pk).exists())                     # and kept, not let go of as a slip

    def test_the_model_picker_counts_only_what_the_login_is_shown(self):
        self.vault()
        _, hr = self.role('HR', map='view', people='edit')
        self.client.force_login(hr)
        counts = self.client.get('/api/models/in-use/').json()['counts']
        self.assertEqual((counts.get(str(self.air.pk), 0), counts.get(str(self.cr1.pk), 0)), (0, 0))         # the vault's iPad and its cart are not counted
        self.client.force_login(self.it)
        counts = self.client.get('/api/models/in-use/').json()['counts']
        self.assertEqual((counts[str(self.air.pk)], counts[str(self.cr1.pk)]), (1, 1))

    def test_a_room_or_a_device_saved_from_the_map_answers_as_the_floor_does(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from inventory import downloads
        from inventory.models import Download
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0100', email='bob@school.example')
        downloads.take(SimpleUploadedFile('secret-driver.exe', b'MZ'), self.it, product=self.air, notes='in the vault')
        _, mapper = self.role('Mappers', map='edit', downloads='')
        self.client.force_login(mapper)
        saved = self.typed('rooms', self.room.pk, {'name': 'Lab 2'}, rooms={self.room.pk: self.room.points})          # (renamed, its outline saved with it)
        self.assertEqual((saved.status_code, saved.json()), (200, {}))          # (the Save tells nothing of the room: the map fetches its floor again)
        bob = next(o for o in self.room_told(self.room.pk)['occupants'] if o['id'] == self.bob.pk)
        self.assertEqual((bob['email'], bob['phone'], bob['photo']), ('', '', ''))          # People is not this login's
        made = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'name': 'New AP', 'x': 3, 'y': 3, 'model': self.air.label}).json()
        self.assertEqual(made['model_files'], [])                               # nor the model's files: the downloads are not either
        self.assertTrue(Download.objects.exists())


class HiddenPersonBase(PeopleBase):
    fetch = {'X-Requested-With': 'fetch'}

    def hidden_person(self):
        """Someone based only in a hidden building: the guest is not shown them (any other login is, as based nowhere)."""
        annex = Floor.objects.create(building=Building.objects.create(name='Annex', hidden=True))
        vault = Room.objects.create(floor=annex, number='9', name='Vault', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        hidden = Person.objects.create(first_name='Hidden', last_name='Person', email='hidden@corp.example', phone='555-0199')
        hidden.rooms.add(vault)
        return hidden

    def the_guest(self, **what):
        """The guest, let in, given these permissions besides its own: the one login not shown everyone in People. (Let
        in again, any guest session there was ends: access.set_guest.)"""
        Role.objects.filter(key='guest').update(**what)
        return access.set_guest(True)


class OutOfSightTests(HiddenPersonBase):
    """A page, a search or a save tells nothing of, and changes nothing of, what a login is not shown."""

    def test_a_models_page_says_who_has_one_and_its_details_only_to_who_is_shown_them(self):
        self.give_bob_a_laptop()                        # Bob carries a MacBook Air, its notes "serial C02XYZ"
        Device.objects.filter(pk=self.pad.pk).update(product=self.air, notes='pad secret note', memory='16 GB')
        self.staff_may(equipment=False, details=False, people='')
        page = self.as_staff(f'/inventory/models/{self.air.pk}/').content.decode()
        for hidden in ('Big Bob', 'serial C02XYZ', 'pad secret note', '16 GB'):
            self.assertNotIn(hidden, page)
        self.assertIn('With a person', page)
        self.staff_may(equipment=True, details=True)
        page = self.as_staff(f'/inventory/models/{self.air.pk}/').content.decode()
        for shown in ('Big Bob', 'serial C02XYZ', 'pad secret note', '16 GB'):
            self.assertIn(shown, page)

    def test_a_persons_page_shows_their_things_details_only_to_who_is_shown_them_and_keeps_them(self):
        self.give_bob_a_laptop()
        Device.objects.filter(pk=self.pad.pk).update(notes='pad secret note', memory='7 GB')
        self.staff_may(details=False, people='edit')
        page = self.as_staff(f'/people/{self.bob.pk}/').content.decode()
        for hidden in ('pad secret note', 'serial C02XYZ', '7 GB', f'name="p{self.bob.pk}-inote"', f'name="p{self.bob.pk}-mem"'):
            self.assertNotIn(hidden, page)
        line = Item.objects.get(person=self.bob)
        self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-id': str(line.pk), f'p{self.bob.pk}-what': [line.label, str(line.product_id or '')], f'p{self.bob.pk}-qty': '2',
                                                     f'p{self.bob.pk}-inote': '', f'p{self.bob.pk}-mem': ''}, headers=self.fetch)
        line.refresh_from_db()
        self.assertEqual((line.quantity, line.notes), (2, 'serial C02XYZ'))          # what it may change, and nothing it is not shown

    def test_a_carts_lines_keep_their_details_from_who_is_not_shown_them(self):
        self.fill_the_cart()                            # a line's notes: "two cracked"
        self.staff_may(details=False, map='edit')
        self.client.force_login(self.viewer)
        told = self.client.get(f'/api/devices/{self.pad.pk}/').json()['contents']
        self.assertEqual({(line['notes'], line['memory'], line['storage']) for line in told}, {('', '', '')})
        self.assertEqual(self.patch(self.pad, contents=[{**line, 'notes': 'overwritten'} for line in told]).status_code, 200)
        self.assertIn('two cracked', Item.objects.filter(device=self.pad).values_list('notes', flat=True))
        self.assertEqual(self.patch(self.pad, contents=[{'name': 'Chargers', 'quantity': 3}]).status_code, 400)     # (a list afresh would let them go)
        self.assertFalse(any(r['kind'] == 'device' for r in self.client.get('/api/search/?q=cracked').json()['results']))

    def test_what_is_plugged_into_a_switch_is_wiring(self):
        from inventory.models import SwitchPort
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-CORE', x=10, y=10, port_count=8)
        Device.objects.filter(pk=self.pad.pk).update(switch_port=SwitchPort.objects.create(switch=switch, name='1'), connection='wired')
        Device.objects.create(floor=self.floor, type=self.ap, name='Other AP', x=12, y=12)
        self.staff_may(wiring=False)
        for path in (f'/inventory/?switch={switch.pk}&view=list', f'/inventory/?switch={switch.pk}&view=list&export=csv'):
            page = self.as_staff(path).content.decode()
            self.assertIn('Other AP', page, path)                   # (the filter is let go of: everything, as without it)
            self.assertNotIn('plugged into it', page, path)
        self.staff_may(wiring=True)
        self.assertNotIn('Other AP', self.as_staff(f'/inventory/?switch={switch.pk}&view=list').content.decode())

    def test_nobody_is_reached_by_their_number_who_is_not_shown(self):
        hidden = self.hidden_person()
        self.client.force_login(self.the_guest(map='edit', people='edit', all_types=True, people_email=True, people_phone=True, equipment=True))
        self.client.post('/people/', {f'p{self.bob.pk}-merge': str(hidden.pk)}, headers=self.fetch)
        self.assertTrue(Person.objects.filter(pk=hidden.pk).exists())                     # not merged away
        r = self.typed('rooms', self.room.pk, {'occupants': [{'id': self.bob.pk}, {'id': self.garner.pk}, {'id': hidden.pk}]})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('Hidden Person', [o['name'] for o in self.room_told(self.room.pk)['occupants']])
        self.assertFalse(hidden.rooms.filter(pk=self.room.pk).exists())
        self.typed('rooms', self.room.pk, {'occupants': ['Big Bob', 'Garner', 'Hidden Person']})
        self.assertFalse(hidden.rooms.filter(pk=self.room.pk).exists())                   # nor by their name
        self.assertEqual(self.send('patch', f'/api/devices/{self.pad.pk}/', {'person': hidden.pk}).status_code, 404)
        self.assertEqual(Device.objects.get(pk=self.pad.pk).person, self.bob)

    def test_inventory_offers_to_assign_only_to_someone_shown_and_only_to_who_is_shown_who_has_what(self):
        self.hidden_person()
        self.client.force_login(self.the_guest(inventory='edit', equipment=False, all_types=True))
        self.assertNotIn('list="peoplenames"', self.client.get('/inventory/?view=list').content.decode())
        self.assertEqual(self.client.get('/api/peoplenames/').status_code, 403)          # (nor are any names offered on request)
        Role.objects.filter(key='guest').update(equipment=True)
        self.assertIn('list="peoplenames"', self.client.get('/inventory/?view=list').content.decode())
        offered = self.client.get('/api/peoplenames/').json()['people']                  # (asked for as Assigned to is first used)
        self.assertIn('Big Bob', offered)
        self.assertNotIn('Hidden Person', offered)
        self.staff_may(inventory='edit', equipment=True)               # (any other login is shown them, as based nowhere: a device may be theirs)
        self.as_staff('/inventory/?view=list')
        self.assertIn('Hidden Person', self.client.get('/api/peoplenames/').json()['people'])

    def test_settings_shows_nothing_its_other_permissions_do_not(self):
        Device.objects.filter(pk=self.pad.pk).update(notes='pad secret note')
        self.staff_may(settings=True, addresses=False, details=False)
        told = self.as_staff(f'/api/devices/{self.pad.pk}/').json()
        self.assertEqual((told['ip'], told['notes']), ('', ''))
        self.assertEqual(self.client.get('/settings/buildings/').status_code, 200)

    def test_settings_opens_a_persons_page_for_their_login_and_files_and_nothing_else_is_editable(self):
        bob = self.email_login(self.bob)
        self.staff_may(settings=True, people='view')
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get('/people/'), f'name="p{self.bob.pk}-first"')        # People to look at: no boxes to save
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), f'name="login{self.bob.pk}-active"')
        said = self.client.post(f'/people/{self.bob.pk}/', {f'login{self.bob.pk}-active': '', 'confirm-password': 'x'}, headers=self.fetch).json()
        self.assertEqual(said, {'ok': True})
        bob.refresh_from_db()
        self.assertFalse(bob.is_active)
        self.staff_may(people='')
        self.assertEqual(self.client.get(f'/people/{self.bob.pk}/').status_code, 200)            # without People, still their login and files

    def test_nobody_changes_their_own_login_or_the_shared_permissions_they_have(self):
        bob = self.email_login(self.bob)
        Account.objects.filter(user=bob).update(role=Role.objects.create(key=None, name='', settings=True, people='edit'))
        self.client.force_login(bob)
        for change in ({f'login{self.bob.pk}-active': ''}, {f'login{self.bob.pk}-role': 'guest'}):
            said = self.client.post(f'/people/{self.bob.pk}/', {**change, 'confirm-password': 'x'}, headers=self.fetch).json()
            self.assertEqual((said['ok'], 'your own login' in said['message']), (False, True), change)
        bob.refresh_from_db()
        self.assertEqual((bob.is_active, access.kind(bob)), (True, 'custom'))
        desk = get_user_model().objects.create_user('desk', password='x')
        Account.objects.create(user=desk, role=Role.objects.get(key='email'))
        # A preset never has Settings (everyone in People with an address has the Email logins'), whatever a copy holds:
        # its logins are no admins, and the window neither offers it nor keeps it once anything of it is saved.
        Role.objects.filter(key='email').update(settings=True)
        self.client.force_login(desk)
        self.assertEqual(self.client.get('/settings/').status_code, 403)
        self.assertFalse(access.is_admin(desk))
        self.client.force_login(self.it)
        self.assertNotIn('name="email-p-settings"', self.client.get('/settings/').content.decode())
        self.client.post('/settings/', {'email-p-exports': 'on', 'confirm-password': 'x'}, headers=self.fetch)
        self.assertEqual(Role.objects.filter(key='email').values_list('exports', 'settings').get(), (True, False))


class MoreOutOfSightTests(HiddenPersonBase):
    """More of the paths that could tell of, or change, what a login is not shown; a save that lets go of nothing its form
    never showed; and the map's room form."""

    def mapper(self, *types, **more):
        """A login that edits the map and its wiring, shown these device types and nothing else."""
        _, login = self.role('Mapper', map='edit', wiring=True, all_types=False, hidden_buildings=True, **more)
        Role.objects.get(accounts__user=login).types.set(types)
        self.client.force_login(login)
        return login

    def test_a_save_lets_go_of_no_cable_its_form_never_showed(self):
        from inventory.models import Cable
        camera, projector = DeviceType.objects.create(name='Camera', role='camera'), DeviceType.objects.create(name='Projector')
        cam = Device.objects.create(floor=self.floor, room=self.room, type=camera, name='CAM-1', x=6, y=6)
        proj = Device.objects.create(floor=self.floor, room=self.room, type=projector, name='PROJ-1', x=8, y=8)
        hidden = Cable.objects.create(device=self.pad, to_device=cam, kind='usb')
        self.mapper(self.ap, projector)
        self.assertEqual(self.client.get(f'/api/devices/{self.pad.pk}/?edit=1').json()['cables'], [])
        self.assertEqual(self.patch(self.pad, cables=[{'kind': 'hdmi', 'to_device': proj.pk}]).status_code, 200)
        self.assertTrue(Cable.objects.filter(pk=hidden.pk).exists())
        self.assertEqual(sorted(Cable.objects.filter(device=self.pad).values_list('kind', flat=True)), ['hdmi', 'usb'])

    def test_a_save_unplugs_nothing_from_gear_its_form_showed_blank(self):
        from inventory.models import SwitchPort
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='SW-1', x=10, y=10, port_count=8)
        Device.objects.filter(pk=self.pad.pk).update(connection='wired', switch_port=SwitchPort.objects.create(switch=switch, name='3'), route_notes='above the tiles')
        self.mapper(self.ap)
        told = self.client.get(f'/api/devices/{self.pad.pk}/?edit=1').json()
        self.assertEqual((told['wiring']['uplink']['switch'], told['route_notes']), ('a switch', ''))
        # Its form saved as it stood: a switch it cannot pick, so none; and no cable notes.
        self.assertEqual(self.patch(self.pad, name='Cart iPad', connection='wired', wiring={'switch': None, 'port': '', 'vlan': ''}, route_notes='').status_code, 200)
        pad = Device.objects.get(pk=self.pad.pk)
        self.assertEqual((pad.name, pad.switch_port.switch_id, pad.route_notes), ('Cart iPad', switch.pk, 'above the tiles'))

    def test_a_taken_port_does_not_name_what_the_login_is_not_shown(self):
        from inventory.models import SwitchPort
        camera = DeviceType.objects.create(name='Camera', role='camera')
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='SW-1', x=10, y=10, port_count=8)
        Device.objects.create(floor=self.floor, room=self.room, type=camera, name='OFFICE-CAM', x=12, y=12, connection='wired',
                              switch_port=SwitchPort.objects.create(switch=switch, name='3'))
        self.mapper(self.ap, self.sw)
        r = self.send('patch', f'/api/devices/{self.pad.pk}/', {'connection': 'wired', 'wiring': {'switch': switch.pk, 'port': '3'}})
        self.assertEqual((r.status_code, 'OFFICE-CAM' in r.json()['error'], 'already in use' in r.json()['error']), (400, False, True))

    def test_auto_route_draws_nothing_to_gear_the_login_is_not_shown(self):
        panel_type = DeviceType.objects.create(name='Patch Panel', role='panel')
        Device.objects.create(floor=self.floor, room=self.room, type=panel_type, name='PP-1', x=15, y=15, port_count=24)
        Device.objects.filter(pk=self.pad.pk).update(connection='wired', route=[])
        self.mapper(self.ap)
        self.auto_route({'device': self.pad.pk})
        self.assertEqual(Device.objects.get(pk=self.pad.pk).route, [])
        self.assertNotIn([15, 15], [p for d in self.client.get(f'/api/floors/{self.floor.pk}/').json()['devices'] for p in d['route']])

    def test_who_has_what_names_nobody_the_login_is_not_shown(self):
        import csv
        import io
        hidden = self.hidden_person()
        Device.objects.filter(pk=self.pad.pk).update(person=hidden)
        line = Item.objects.create(person=hidden, name='Secret Laptop', quantity=1)
        self.client.force_login(self.the_guest(map='view', inventory='edit', people='view', all_types=True, equipment=True, exports=True))
        told = self.client.get(f'/api/devices/{self.pad.pk}/').json()
        self.assertEqual((told['person'], told['person_name']), (None, ''))
        self.assertNotIn(hidden.pk, [d['person'] for d in self.client.get(f'/api/floors/{self.floor.pk}/').json()['devices']])
        for path in ('/inventory/?view=list', '/inventory/?view=list&sort=person', '/inventory/?view=list&q=Hidden'):
            self.assertNotIn('Hidden Person', self.client.get(path).content.decode(), path)
        self.assertNotIn('Secret Laptop', self.client.get('/inventory/?view=list').content.decode())       # (what someone not shown carries is not there)
        rows = list(csv.reader(io.StringIO(self.client.get('/inventory/?view=list&export=csv').content.decode('utf-8-sig'))))
        self.assertFalse(any('Hidden Person' in row for row in rows))
        said = self.client.post('/inventory/', {f'i{line.pk}-remove': '1'}, headers=self.fetch).json()
        self.assertEqual((said['ok'], Item.objects.filter(pk=line.pk).exists()), (False, True))

    def test_what_someone_carries_is_found_and_exported_by_its_notes_only_with_details(self):
        self.give_bob_a_laptop()                        # its notes: "serial C02XYZ"
        self.staff_may(details=False, equipment=True, exports=True, people='view')
        self.assertNotIn('Big Bob', self.as_staff('/people/?q=C02XYZ').content.decode())
        self.assertNotIn('C02XYZ', self.as_staff('/people/?export=csv').content.decode('utf-8-sig'))
        self.staff_may(details=True)
        self.assertIn('Big Bob', self.as_staff('/people/?q=C02XYZ').content.decode())

    def test_a_new_password_names_nobody_before_the_password(self):
        """(A login with Settings is an admin: shown everyone, and every building, but it is asked for its password
        before anyone is named. The guest is never given Settings, so it resets nobody's.)"""
        hidden = self.hidden_person()
        self.email_login(hidden)
        _, holder = self.role('Settings desk', map='view', people='view', all_types=True, settings=True)            # (without Hidden buildings)
        self.client.force_login(holder)
        for person in (hidden, self.garner):
            said = self.client.post(f'/people/{person.pk}/password/', {}).json()
            self.assertEqual((said['ok'], person.last_name in said['message']), (False, False))
        self.client.force_login(self.the_guest(map='view', people='view', all_types=True, settings=True))
        self.assertEqual(self.client.post(f'/people/{hidden.pk}/password/', {'confirm-password': 'x'}).status_code, 403)

    def test_staff_member_files_are_for_settings_which_sees_everyone_and_never_for_the_guest(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from inventory import downloads, paths
        hidden = self.hidden_person()
        downloads.take(SimpleUploadedFile('notes.txt', b'hello'), self.it, person=hidden)
        places = ('/downloads/people/', paths.place_path('person', hidden.pk, paths.Known()))
        _, holder = self.role('Settings desk', map='view', all_types=True, settings=True)            # (without Hidden buildings: Settings sees them all the same)
        self.client.force_login(holder)
        self.assertEqual([('Hidden Person' in self.client.get(path).content.decode()) for path in places], [True, True])
        self.client.force_login(self.the_guest(map='view', all_types=True, settings=True))          # (the guest is never given Settings)
        for path in places:
            self.assertNotIn('Hidden Person', self.client.get(path).content.decode(), path)

    def test_the_maps_room_form_has_its_people_for_whoever_edits_the_map(self):
        _, mapper = self.role('Mapper', map='edit', people='edit', all_types=True, hidden_buildings=True)
        self.client.force_login(mapper)
        self.assertEqual(sorted(p['name'] for p in self.client.get(f'/api/floors/{self.floor.pk}/').json()['people']), ['Big Bob', 'Garner'])

    def test_an_admins_email_login_shows_and_keeps_what_it_has(self):
        from inventory import logins
        bob = self.email_login(self.bob)
        type(bob).objects.filter(pk=bob.pk).update(is_staff=True)          # (an admin's login that is a person's: made by hand, kept by the update)
        drawn = logins.state(self.bob)['window']
        shown = {row['field']: row['value'] for g in drawn['groups'] for row in g['rows']}
        self.assertEqual((drawn['role'], shown['settings'], shown['map']), ('admin', True, 'edit'))
        self.client.force_login(self.it)
        p = f'login{self.bob.pk}-'
        said = self.client.post(f'/people/{self.bob.pk}/', {p + 'active': '', 'confirm-password': 'x'}, headers=self.fetch).json()
        self.assertEqual(said, {'ok': True})                                     # (a change of anything else: its role stays)
        bob.refresh_from_db()
        self.assertEqual((bob.is_active, bob.is_staff), (False, True))

    def test_a_pages_mark_cannot_be_matched_against_guesses(self):
        from inventory import pages
        import re
        Person.objects.filter(pk=self.bob.pk).update(phone='4321')
        self.staff_may(people='edit', people_phone=False, people_email=False, details=False, equipment=False)
        page = self.as_staff(f'/people/{self.bob.pk}/').content.decode()
        mark = re.search(rf'name="p{self.bob.pk}-seen" value="([0-9a-f]+)"', page).group(1)
        rooms = sorted(self.bob.rooms.values_list('pk', flat=True))
        unkeyed = lambda *what: __import__('hashlib').blake2s(repr(what).encode(), digest_size=8).hexdigest()
        self.assertNotEqual(unkeyed('Big', 'Bob', '5th grade', '', '4321', '', '', self.floor.building_id, rooms, []), mark)
        self.assertEqual(pages.seen('Big', 'Bob', '5th grade', '', '4321', '', '', self.floor.building_id, rooms, []), mark)     # (the page's own mark, made with the copy's secret)

    def test_the_log_says_only_what_was_written(self):
        from inventory import security
        _, mapper = self.role('Mapper', map='edit', all_types=True, hidden_buildings=True)
        self.client.force_login(mapper)
        with self.assertLogs(security.changes, 'INFO') as logged:
            self.patch(self.pad, name='Renamed', ip='10.9.9.9', serial='SN-FAKE')
        self.assertNotIn('IP address', logged.output[-1])
        self.assertNotIn('serial', logged.output[-1])


class RenamingTests(Base):
    """An account's name is changed where it is shown, on Settings → Users & permissions: one's own too, staying logged in."""

    def save(self, **fields):
        r = self.client.post('/settings/', fields, headers={'X-Requested-With': 'fetch'})
        return r.json()

    def test_an_account_is_renamed_and_what_it_added_says_so(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from inventory import downloads
        from inventory.models import Download
        downloads.take(SimpleUploadedFile('a.exe', b'MZ'), self.viewer)
        self.client.force_login(self.it)
        said = self.save(**{f'user{self.viewer.pk}-username': 'front-desk'})
        self.assertEqual((said['ok'], said.get('password')), (False, True))
        self.assertTrue(self.save(**{f'user{self.viewer.pk}-username': 'front-desk', 'confirm-password': 'x'})['ok'])
        self.viewer.refresh_from_db()
        self.assertEqual((self.viewer.username, Download.objects.get().added_by), ('front-desk', 'front-desk'))
        self.assertTrue(self.client.login(username='front-desk', password='x'))

    def test_ones_own_account_is_renamed_without_being_logged_out(self):
        self.client.force_login(self.it)
        self.assertTrue(self.save(**{f'user{self.it.pk}-username': 'it-desk', 'confirm-password': 'x'})['ok'])
        page = self.client.get('/settings/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'it-desk')
        self.assertEqual(get_user_model().objects.get(pk=self.it.pk).username, 'it-desk')

    def test_a_name_that_cannot_be_had_is_refused_and_nothing_changes(self):
        self.client.force_login(self.it)
        for name, why in (('IT', 'already taken'), ('Guest', 'already taken'), ('no spaces here', 'valid username'), ('', 'Enter a username')):
            said = self.save(**{f'user{self.viewer.pk}-username': name, 'confirm-password': 'x'})
            self.assertEqual((said['ok'], why in said['message']), (False, True), (name, said))
        self.assertEqual(get_user_model().objects.get(pk=self.viewer.pk).username, 'staff')
        self.assertTrue(self.save(**{f'user{self.it.pk}-username': 'It', 'confirm-password': 'x'})['ok'])        # (its own name, capitalized otherwise)

    def test_a_name_is_up_to_150_characters(self):
        self.client.force_login(self.it)
        said = self.save(**{f'user{self.viewer.pk}-username': 'a' * 151, 'confirm-password': 'x'})
        self.assertEqual((said['ok'], 'up to 150 characters' in said['message']), (False, True), said)
        self.assertTrue(self.save(**{f'user{self.viewer.pk}-username': 'a' * 150, 'confirm-password': 'x'})['ok'])
        self.assertEqual(get_user_model().objects.get(pk=self.viewer.pk).username, 'a' * 150)

    def test_the_log_says_who_renamed_whom(self):
        from inventory import security
        self.client.force_login(self.it)
        with self.assertLogs(security.changes, 'INFO') as logged:
            self.assertTrue(self.save(**{f'user{self.viewer.pk}-username': 'front-desk', 'confirm-password': 'x'})['ok'])
        self.assertIn('it changed', logged.output[-1])
        self.assertIn('Renamed the account "staff" to "front-desk".', logged.output[-1])

    def test_renamed_with_a_new_role_and_password_in_one_save(self):
        self.client.force_login(self.it)
        said = self.save(**{f'user{self.viewer.pk}-username': 'front-desk', f'user{self.viewer.pk}-role': 'email',
                            f'user{self.viewer.pk}-password1': 'tape-measure-22', f'user{self.viewer.pk}-password2': 'tape-measure-22', 'confirm-password': 'x'})
        self.assertTrue(said['ok'], said)
        user = get_user_model().objects.get(pk=self.viewer.pk)
        self.assertEqual((user.username, Account.objects.get(user=user).role.key), ('front-desk', 'email'))
        self.client.logout()
        self.assertTrue(self.client.login(username='front-desk', password='tape-measure-22'))
        self.assertFalse(self.client.login(username='staff', password='tape-measure-22'))
