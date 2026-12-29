"""The Settings pages: buildings, device types, logins; saved all together or not at all."""
import html
import json
import math
import re

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from inventory.models import Building, Device, DeviceType, Drop, Floor, Room, RoomType
from .base import Base, cookie
from .forms import Page, tracked


def permissions_of(username):
    """Which permissions an account has, as its window's choice of role says it: 'admin', 'email', 'guest' or 'custom'."""
    from inventory import access
    return access.kind(get_user_model().objects.get(username=username))


class SettingsTests(Base):
    """The Settings page: each section one form with one Save. Buildings and floors, room and device types, logins. Admins only."""

    def test_a_brand_new_copy_starts_with_the_usual_kinds_of_device(self):
        DeviceType.objects.all().delete()
        DeviceType.add_usual()
        for kind in DeviceType.objects.all():
            kind.full_clean()                                               # every icon, role and connection is a real one
        works_as = dict(DeviceType.objects.values_list('name', 'role'))
        self.assertEqual(len(works_as), len(DeviceType.USUAL))
        self.assertEqual([works_as[name] for name in ('Access Point', 'Switch', 'Router / Firewall', 'Patch Panel', 'Cart', 'Storage')],
                         ['', 'switch', 'switch', 'panel', 'cart', 'storage'])
        # A new device starts as most of its type are found: on a cable where it is network gear or powered over it.
        self.assertEqual({c: {t.name for t in DeviceType.objects.filter(default_connection=c)} for c in ('wifi', 'none')},
                         {'wifi': {'Computer', 'Printer', 'Display / TV', 'Apple TV'},
                          'none': {'Projector', 'UPS', 'Other', 'Key Card Reader', 'Patch Panel', 'Cart', 'Storage', 'Rack'}})
        self.assertEqual({t.name for t in DeviceType.objects.all() if t.starts_dhcp}, {'Computer', 'Display / TV', 'Apple TV'})      # (not a printer: its page is at its address)
        # None is drawn near either color the program comes with: well apart from the highlight, the ring round what is
        # selected, and apart from the main color (how far apart in oklab, as a browser mixes: 0.10 and 0.05). All but
        # the teal of switches, carts and key card readers, 0.04 from the green, and no nearer than that.
        from inventory import appearance
        from .test_design import _oklab
        apart = lambda one, other: math.dist(_oklab(one.lower()), _oklab(other))
        self.assertEqual([kind.name for kind in DeviceType.objects.all() if apart(kind.color, appearance.HIGHLIGHT) < 0.10], [])
        near = {kind.name: kind.color for kind in DeviceType.objects.all() if apart(kind.color, appearance.MAIN) < 0.05}
        self.assertEqual(near, dict.fromkeys(['Switch', 'Cart', 'Key Card Reader'], '#0f766e'))
        self.assertGreater(apart('#0f766e', appearance.MAIN), 0.035)
        # The presets are shown the types they start with: email logins, access points, printers and phones; guests none.
        from inventory.models import Role
        shown = lambda key: sorted(Role.objects.get(key=key).types.values_list('name', flat=True))
        self.assertEqual((shown('email'), shown('guest')), (['Access Point', 'Phone', 'Printer'], []))

    def test_only_an_empty_floor_is_offered_for_removal(self):
        annex = Building.objects.create(name='Annex')
        ground, upper = Floor.objects.create(building=annex, name='Ground'), Floor.objects.create(building=annex, name='Upper', level=2)
        Drop.objects.create(floor=upper, label='A', x=1, y=1)              # nothing up there but a wall jack
        self.client.force_login(self.it)
        page = self.client.get('/settings/buildings/').content.decode()
        self.assertIn(f'name="floor{ground.pk}-remove"', page)
        self.assertNotIn(f'name="floor{upper.pk}-remove"', page)
        self.assertNotIn(f'name="b{annex.pk}-remove"', page)

    def test_a_building_is_never_left_with_no_floors(self):
        """The page offers no Delete for a building's only floor. One drawn while it had another sends it all the same (the
        other deleted since, from another tab), and so does one with every floor marked: refused, as the save stands."""
        hut = Building.objects.create(name='Hut')
        ground, upper = Floor.objects.create(building=hut, name='Ground'), Floor.objects.create(building=hut, name='Upper', level=2)
        self.client.force_login(self.it)
        page = self.client.get('/settings/buildings/').content.decode()                  # (drawn while it has two: each has its Delete)
        self.assertEqual([f'name="floor{f.pk}-remove"' in page for f in (ground, upper)], [True, True])
        refused = 'Hut would be left with no floors. A building needs at least one.'
        self.assertEqual(self.said(self.save(**{f'floor{ground.pk}-remove': 'on', f'floor{upper.pk}-remove': 'on'})), refused)
        self.assertEqual(hut.floors.count(), 2)
        self.assertIn('Deleted "Upper" from "Hut"', self.said(self.save(**{f'floor{upper.pk}-remove': 'on'})))         # (one of two goes)
        self.assertNotIn(f'name="floor{ground.pk}-remove"', self.client.get('/settings/buildings/').content.decode())
        self.assertEqual(self.said(self.save(**{f'floor{ground.pk}-remove': 'on'})), refused)                          # (sent by the page drawn before)
        self.assertEqual(list(hut.floors.values_list('name', flat=True)), ['Ground'])

    def rows(self):
        """Every field the page holds, as the browser would send them unchanged."""
        User = get_user_model()
        data = {'confirm-password': 'x'}        # (the admin's own password, which changing accounts asks for)
        for b in Building.objects.all():
            data.update({f'b{b.pk}-name': b.name, f'b{b.pk}-notes': b.notes, **({f'b{b.pk}-hidden': 'on'} if b.hidden else {})})
            for f in b.floors.all():
                data.update({f'floor{f.pk}-name': f.name, f'floor{f.pk}-level': f.level, f'floor{f.pk}-width': f.underlay_width,
                             f'floor{f.pk}-x': f.underlay_x, f'floor{f.pk}-y': f.underlay_y})
        from inventory import access
        for t in DeviceType.objects.all():
            data.update({f'type{t.pk}-name': t.name, f'type{t.pk}-icon': t.icon, f'type{t.pk}-color': t.color,
                         f'type{t.pk}-connection': t.default_connection})
        for u in User.objects.exclude(username='guest'):
            data[f'user{u.pk}-role'] = access.kind(u)
            if u.is_active:
                data[f'user{u.pk}-active'] = 'on'
        if User.objects.filter(username='guest', is_active=True).exists():
            data['guest'] = 'on'
        return data

    def save(self, **changes):
        return self.client.post('/settings/buildings/', {**self.rows(), **changes}, follow=True)

    def said(self, response):
        return ' '.join(str(m) for m in response.context['messages'])

    def test_admins_only_and_django_admin_is_gone(self):
        self.assertEqual(self.client.get('/settings/buildings/').status_code, 302)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/settings/buildings/').status_code, 403)
        self.assertEqual(self.client.post('/settings/buildings/', {'newbuilding': 'X'}).status_code, 403)
        self.assertFalse(Building.objects.filter(name='X').exists())
        self.client.force_login(self.it)
        page = self.client.get('/settings/buildings/')
        self.assertContains(page, 'Open on the map')
        self.assertContains(page, '-newfloor" maxlength="50" placeholder="e.g. 2nd floor"')       # (the box that adds a floor to a building, named as a building's first is: 1st floor)
        self.assertContains(page, 'data-track')
        for login in (self.it, self.viewer):
            self.assertNotContains(page, login.password)                   # not even scrambled
        self.assertEqual(self.client.get('/admin/').status_code, 404)
        self.assertEqual(self.said(self.save()), 'No changes to save.')                 # nothing changed, nothing broken

    def test_buildings_and_floors(self):
        self.client.force_login(self.it)
        self.assertIn('Added High School', self.said(self.save(newbuilding='High School')))
        hs = Building.objects.get(name='High School')
        ground = hs.floors.get()
        r = self.save(**{f'b{hs.pk}-notes': 'two floors', f'floor{ground.pk}-name': 'First', f'floor{ground.pk}-width': '250',
                         f'b{hs.pk}-newfloor': 'Second'})
        self.assertIn('Added Second', self.said(r))
        self.assertEqual(list(hs.floors.values_list('name', 'level', 'underlay_width')), [('First', 1, 250.0), ('Second', 2, 300.0)])
        # A name the building has already is refused in the app's own words (not "Floor with this Building and Name already exists.").
        for sent in ({f'b{hs.pk}-newfloor': 'Second'}, {f'floor{ground.pk}-name': 'Second'}):
            self.assertEqual(self.said(self.save(**sent)), 'High School already has a floor named "Second".')
        self.assertEqual(hs.floors.count(), 2)
        # A tracing image must be a picture.
        self.assertIn('not allowed', self.said(self.save(**{f'floor{ground.pk}-image': SimpleUploadedFile('x.svg', b'<svg/>')})))
        # Only empty floors and buildings can be removed, and one refusal saves nothing else either.
        r = self.save(**{f'floor{self.floor.pk}-remove': 'on', f'b{hs.pk}-notes': 'should not stick'})
        self.assertIn('still has rooms', self.said(r))
        self.assertEqual(Building.objects.get(pk=hs.pk).notes, 'two floors')
        self.assertIn('still has rooms', self.said(self.save(**{f'b{self.floor.building_id}-remove': 'on'})))
        self.assertTrue(Floor.objects.filter(pk=self.floor.pk).exists())
        self.assertIn('Deleted "Second" from "High School"', self.said(self.save(**{f'floor{hs.floors.get(name="Second").pk}-remove': 'on'})))
        self.assertIn('Deleted "High School"', self.said(self.save(**{f'b{hs.pk}-remove': 'on'})))
        self.assertFalse(Building.objects.filter(name='High School').exists())
        self.assertIn('already exists', self.said(self.save(newbuilding='Northgate')))

    def test_a_building_deleted_says_who_was_based_there_and_who_managed_its_files(self):
        """A building with no rooms, devices or files is deleted whoever is based in it or manages its files: nothing of
        theirs goes with it, but they are in no building after, and its files have no managers. They are named by the
        question before Save (the Delete's data-says: ui.js) and by the save, on the page and in the log."""
        from inventory.models import Person
        annex = Building.objects.create(name='Annex')
        Floor.objects.create(building=annex, name='Ground')
        lee, diaz = (Person.objects.create(first_name=first, last_name=last, building=annex) for first, last in (('Ann', 'Lee'), ('Bo', 'Diaz')))
        annex.managers.add(lee)
        annex.manager_accounts.add(self.viewer)
        self.client.force_login(self.it)
        page = self.client.get('/settings/buildings/').content.decode()
        asked = re.search(rf'<label class="remove" title="Delete this building" data-says="([^"]*)"><input type="checkbox" name="b{annex.pk}-remove"', page)
        self.assertEqual(html.unescape(asked.group(1)), 'Bo Diaz and Ann Lee are based in Annex, and will be in no building. Ann Lee and staff manage the files of Annex.')
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            said = self.said(self.save(**{f'b{annex.pk}-remove': 'on'}))
        self.assertEqual(said, 'Saved. Deleted "Annex", where Bo Diaz and Ann Lee were based, and whose files Ann Lee and staff managed.')
        self.assertEqual([line.getMessage() for line in log.records], [f'it changed settings: {said[7:]}'])
        self.assertEqual([Person.objects.get(pk=person.pk).building for person in (lee, diaz)], [None, None])
        # One that nobody is based in, and nobody manages, is deleted with nothing more said, and asked about in no more words.
        shed = Building.objects.create(name='Shed')
        Floor.objects.create(building=shed, name='Ground')
        self.assertIn(f'<label class="remove" title="Delete this building"><input type="checkbox" name="b{shed.pk}-remove"', self.client.get('/settings/buildings/').content.decode())
        self.assertEqual(self.said(self.save(**{f'b{shed.pk}-remove': 'on'})), 'Saved. Deleted "Shed".')
        # Who they let go of is read once for the page, however many buildings could be deleted.
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def asked():
            with CaptureQueriesContext(connection) as questions:
                self.client.get('/settings/buildings/')
            return len(questions)
        keeper = lambda name: Person.objects.create(last_name=f'Keeper of the {name}', building=Building.objects.create(name=name))
        keeper('Barn')
        of_one = asked()
        for name in ('Depot', 'Kiosk', 'Lodge'):
            keeper(name)
        self.assertEqual(asked(), of_one)

    def test_device_types(self):
        self.client.force_login(self.it)
        Device.objects.create(floor=self.floor, type=self.ap, name='AP', x=1, y=1)
        r = self.save(**{f'type{self.ap.pk}-name': 'Wireless AP', f'type{self.ap.pk}-icon': 'wifi', f'type{self.ap.pk}-color': '#112233',
                         'new-name': 'Door reader', 'new-icon': 'other', 'new-color': '#445566', 'new-connection': 'wired'})
        self.assertIn('Added type "Door reader"', self.said(r))
        self.ap.refresh_from_db()
        self.assertEqual((self.ap.name, self.ap.icon, self.ap.color), ('Wireless AP', 'wifi', '#112233'))
        reader = DeviceType.objects.get(name='Door reader')
        # A color is a color and nothing else; one bad row saves nothing.
        r = self.save(**{f'type{self.ap.pk}-name': 'Changed', f'type{self.ap.pk}-color': 'red;position:fixed'})
        self.assertIn('color', self.said(r))
        self.ap.refresh_from_db()
        self.assertEqual(self.ap.name, 'Wireless AP')
        self.assertIn('still', self.said(self.save(**{f'type{self.ap.pk}-remove': 'on'})))
        self.assertIn('Deleted', self.said(self.save(**{f'type{reader.pk}-remove': 'on'})))
        self.assertFalse(DeviceType.objects.filter(name='Door reader').exists())

    # ---------- logins ----------
    def new_login(self, name, first, second, kind=''):         # (no role chosen: Email logins)
        self.client.force_login(self.it)
        return self.said(self.save(**{'newlogin-username': name, 'newlogin-role': kind, 'newlogin-password1': first, 'newlogin-password2': second}))

    def set_password(self, user, first, second):
        self.client.force_login(self.it)
        return self.said(self.save(**{f'user{user.pk}-password1': first, f'user{user.pk}-password2': second}))

    def test_a_new_login_needs_a_free_name_and_a_sound_password(self):
        self.assertIn('did not match', self.new_login('aide', 'tape-measure-22', 'nope'))
        self.assertIn('at least 6 characters', self.new_login('aide', 'gar05', 'gar05'))          # (six or more: nothing else is asked of a password)
        self.assertIn('already taken', self.new_login('IT', 'tape-measure-22', 'tape-measure-22'))
        self.assertIn('Enter a password', self.new_login('aide', '', ''))
        self.assertFalse(get_user_model().objects.filter(username='aide').exists())
        self.assertIn('Added the account "aide" (Email logins)', self.new_login('aide', 'tape-measure-22', 'tape-measure-22'))
        aide = get_user_model().objects.get(username='aide')
        self.assertTrue(aide.check_password('tape-measure-22') and not aide.is_staff)

    def test_a_login_is_made_admin_and_removed(self):
        self.new_login('aide', 'tape-measure-22', 'tape-measure-22')
        aide = get_user_model().objects.get(username='aide')
        self.assertEqual(self.said(self.save(**{f'user{aide.pk}-role': 'admin'})), 'Saved. "aide" now has the role Admin (was Email logins).')
        aide.refresh_from_db()
        self.assertTrue(aide.is_staff)
        self.assertIn('Deleted account "aide"', self.said(self.save(**{f'user{aide.pk}-remove': 'on'})))
        self.assertFalse(get_user_model().objects.filter(username='aide').exists())

    def test_an_account_deleted_says_whose_files_it_managed(self):
        """A local account that manages a building's files is deleted with nothing in the way, and the building loses a
        manager: said by the question before Save, and by the save."""
        aide = get_user_model().objects.create_user('aide', password='x')
        self.floor.building.manager_accounts.add(aide)
        self.client.force_login(self.it)
        page = self.client.get('/settings/').content.decode()
        self.assertIn(f'<label class="remove" title="Delete this account" data-says="aide manages the files of Northgate."><input type="checkbox" name="user{aide.pk}-remove"', page)
        self.assertIn(f'<label class="remove" title="Delete this account"><input type="checkbox" name="user{self.viewer.pk}-remove"', page)        # (one that manages none)
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            self.assertEqual(self.said(self.save(**{f'user{aide.pk}-remove': 'on'})), 'Saved. Deleted account "aide", which managed the files of Northgate.')
        self.assertEqual([line.getMessage() for line in log.records], ['it changed settings: Deleted account "aide", which managed the files of Northgate.'])
        self.assertEqual(self.floor.building.manager_accounts.count(), 0)

    def test_a_page_left_open_does_not_put_back_what_was_changed_since(self):
        # The page sends only what was changed on it (ui.js), and only that is written. Here: one box each of a
        # building, a floor, a type and an account, sent from a page drawn before someone else renamed all four.
        self.client.force_login(self.it)
        building, floor, _User = self.floor.building, self.floor, get_user_model()
        Building.objects.filter(pk=building.pk).update(name='North Campus')
        Floor.objects.filter(pk=floor.pk).update(name='Main level')
        DeviceType.objects.filter(pk=self.ap.pk).update(name='Wireless AP', role='computer')
        said = self.said(self.client.post('/settings/buildings/', {
            f'b{building.pk}-notes': 'Built 1962', f'floor{floor.pk}-level': '2', f'type{self.ap.pk}-color': '#112233',
            f'user{self.viewer.pk}-active': '', 'confirm-password': 'x'}, follow=True))
        self.assertIn('Saved.', said)
        building.refresh_from_db(), floor.refresh_from_db(), self.ap.refresh_from_db(), self.viewer.refresh_from_db()
        self.assertEqual((building.name, building.notes, floor.name, floor.level), ('North Campus', 'Built 1962', 'Main level', 2))
        self.assertEqual((self.ap.name, self.ap.role, self.ap.color), ('Wireless AP', 'computer', '#112233'))
        self.assertEqual((self.viewer.is_active, self.viewer.is_staff), (False, False))
        # A floor's box alone reaches its floor; a role can be set back to none.
        self.client.post('/settings/buildings/', {f'floor{floor.pk}-name': 'Ground', f'type{self.ap.pk}-role': ''})
        self.assertEqual((Floor.objects.get(pk=floor.pk).name, DeviceType.objects.get(pk=self.ap.pk).role), ('Ground', ''))

    def test_a_row_of_something_deleted_since_is_not_answered_saved(self):
        """A section left open while someone else deleted a building, a floor, a type or an account it lists: a change to
        that row is refused, saying so, with whatever else the save held. (Each was answered "Saved": a floor typed for the
        building went nowhere, and an account's new role took no password.)"""
        from inventory import access
        self.client.force_login(self.it)
        annex = Building.objects.create(name='Annex')
        attic, loft = Floor.objects.create(building=annex, name='Attic'), Floor.objects.create(building=annex, name='Loft', level=2)
        clock, closet = DeviceType.objects.create(name='Wall clock'), RoomType.objects.create(name='Closet')
        aide = get_user_model().objects.create_user('aide', password='x')
        here = self.floor.building
        gone = lambda what: f'{what} you changed was deleted after this page was opened. Reload the page, then make your other changes again.'
        for path, thing, sent, said in (
                ('/settings/buildings/', loft, {f'floor{loft.pk}-name': 'Mezzanine'}, gone('A floor')),
                ('/settings/buildings/', annex, {f'b{annex.pk}-name': 'Annex West', f'b{annex.pk}-newfloor': 'Basement'}, gone('A building')),
                ('/settings/buildings/', None, {f'floor{attic.pk}-level': '3'}, gone('A floor')),                       # (a floor of the building that went)
                ('/settings/types/', clock, {f'type{clock.pk}-color': '#445566', f'type{clock.pk}-name': 'Clock'}, gone('A device type')),
                ('/settings/types/rooms/', closet, {f'rtype{closet.pk}-name': 'Storage closet'}, gone('A room type')),
                ('/settings/', aide, {f'user{aide.pk}-role': 'guest'}, gone('An account'))):
            if thing is not None:
                thing.delete()                                                 # (meanwhile, from another browser)
            answer = self.client.post(path, {**sent, f'b{here.pk}-notes': 'A note sent with it'}, headers={'X-Requested-With': 'fetch'}).json()
            self.assertEqual(answer, {'ok': False, 'message': said}, sent)
        self.assertEqual((Building.objects.get(pk=here.pk).notes, Floor.objects.filter(name='Basement').exists()), ('', False))
        # No row was drawn for the guest's login, which is no account to change here: one sent all the same is not answered Saved.
        guest = access.set_guest(True)
        answer = self.client.post('/settings/', {f'user{guest.pk}-remove': 'on', 'confirm-password': 'x'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((answer['ok'], get_user_model().objects.filter(pk=guest.pk).exists()), (False, True))

    def test_changing_accounts_takes_the_admins_own_password_and_nothing_else_does(self):
        from django.core.cache import cache
        cache.clear()
        self.client.force_login(self.it)
        User = get_user_model()
        new = {'newlogin-username': 'aide', 'newlogin-role': 'admin', 'newlogin-password1': 'tape-measure-22', 'newlogin-password2': 'tape-measure-22'}
        for change in (new, {f'user{self.viewer.pk}-role': 'admin'}, {f'user{self.viewer.pk}-remove': 'on'}, {f'user{self.viewer.pk}-active': ''},
                       {f'user{self.viewer.pk}-password1': 'hall-ceiling-9', f'user{self.viewer.pk}-password2': 'hall-ceiling-9'},
                       {f'user{self.it.pk}-password1': 'hall-ceiling-9', f'user{self.it.pk}-password2': 'hall-ceiling-9'}):
            self.assertIn('Enter your password', self.said(self.save(**{**change, 'confirm-password': ''})), change)
            self.assertIn('Incorrect password', self.said(self.save(**{**change, 'confirm-password': 'a guess'})), change)
        self.viewer.refresh_from_db()
        self.it.refresh_from_db()
        self.assertEqual((User.objects.count(), self.viewer.is_staff, self.viewer.is_active, self.viewer.check_password('x'), self.it.check_password('x')),
                         (2, False, True, True, True))                          # nothing of it was done
        cache.clear()
        # What is not about accounts is saved without it, though the accounts' rows are sent along as they stand.
        self.assertIn('Added Annex', self.said(self.save(newbuilding='Annex', **{'confirm-password': ''})))
        self.assertIn('Enter your password', self.said(self.save(guest='on', **{'confirm-password': ''})))       # (opening the door to guests is about who gets in, too)
        self.assertIn('Guest access is on', self.said(self.save(guest='on')))
        # Guessing at it is paused, as guessing at a login is.
        for _ in range(8):
            self.assertIn('Incorrect password', self.said(self.save(**{**new, 'confirm-password': 'a guess'})))
        self.assertIn('Too many failed attempts', self.said(self.save(**new)))            # even the right one waits now
        self.assertFalse(User.objects.filter(username='aide').exists())
        cache.clear()
        self.assertIn('Added the account "aide" (Admin)', self.said(self.save(**new)))

    def test_an_admin_cannot_lock_themselves_out(self):
        self.client.force_login(self.it)
        self.assertIn('your own account', self.said(self.save(**{f'user{self.it.pk}-role': 'email'})))
        self.assertIn('your own account', self.said(self.save(**{f'user{self.it.pk}-p-settings': ''})))
        self.assertIn('your own account', self.said(self.save(**{f'user{self.it.pk}-remove': 'on'})))
        self.it.refresh_from_db()
        self.assertTrue(self.it.is_staff and self.it.is_active)

    def test_a_new_password_for_someone_else_and_for_yourself_without_being_logged_out(self):
        self.assertIn('did not match', self.set_password(self.viewer, 'hall-ceiling-9', 'hall-ceiling-8'))
        self.assertIn('New password set for "staff"', self.set_password(self.viewer, 'hall-ceiling-9', 'hall-ceiling-9'))
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.check_password('hall-ceiling-9'))
        self.set_password(self.it, 'patch-panel-48', 'patch-panel-48')
        self.it.refresh_from_db()
        self.assertTrue(self.it.check_password('patch-panel-48'))
        self.assertEqual(self.client.get('/settings/buildings/').status_code, 200)
        # A new password of your own together with something that is refused: nothing is changed, and you are still in.
        refused = self.save(throttle_tries='1', **{'confirm-password': 'patch-panel-48', f'user{self.it.pk}-password1': 'hall-ceiling-9', f'user{self.it.pk}-password2': 'hall-ceiling-9'})
        self.assertIn('3 to 100', self.said(refused))                           # (refused after the accounts were dealt with)
        self.it.refresh_from_db()
        self.assertTrue(self.it.check_password('patch-panel-48'))
        self.assertEqual(self.client.get('/settings/buildings/').status_code, 200)

    def test_the_pages_own_save_gets_an_error_back_as_a_message(self):
        self.client.force_login(self.it)
        r = self.client.post('/settings/buildings/', {**self.rows(), 'newbuilding': 'Northgate'}, headers={'X-Requested-With': 'fetch'})
        self.assertEqual((r.json()['ok'], 'already exists' in r.json()['message']), (False, True))
        self.assertTrue(self.client.post('/settings/buildings/', self.rows(), headers={'X-Requested-With': 'fetch'}).json()['ok'])


class SettingsListTests(Base):
    """The lists in Settings (room types, device types, accounts) are laid out as every list is: how many there are,
    Add and Sort over them, headings that sort, and plain text until Edit is switched on."""
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def listed(self, path, field):
        """The names in a list's boxes, in the order the page has them."""
        return re.findall(rf'name="{field}\d+-name" value="([^"]*)"', self.client.get(path).content.decode())

    def test_buildings_have_the_columns_their_rows_fill(self):
        """Hidden and Notes are columns where a building is hidden or has notes, and while editing, when each is a box.
        What a building opens onto spans the columns there are."""
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/settings/buildings/')
        self.assertEqual((page.context['cols'], page.context['columns']), ({'hidden': False, 'notes': False}, 5))
        for gone in ('<td class="one"', '<th>Notes</th>'):          # (no cell for Hidden in any row, and no heading for notes)
            self.assertNotContains(page, gone)
        self.assertContains(page, 'hidden><td colspan="5">')
        Building.objects.filter(pk=self.floor.building_id).update(hidden=True, notes='Built 1964.')
        page = self.client.get('/settings/buildings/')
        self.assertEqual((page.context['cols'], page.context['columns']), ({'hidden': True, 'notes': True}, 7))
        for there in ('<span class="tag">Hidden</span>', '<th>Notes</th>', 'hidden><td colspan="7">'):
            self.assertContains(page, there)
        Building.objects.filter(pk=self.floor.building_id).update(hidden=False, notes='')
        self.assertEqual(self.client.get('/settings/buildings/?sort=hidden').context['cols'], {'hidden': True, 'notes': False})          # (put in order by it: its heading says how the list stands)
        self.client.cookies[cookie('editing')] = '1'
        self.assertEqual(self.client.get('/settings/buildings/').context['columns'], 7)

    def test_a_buildings_counts_say_what_they_count_and_hidden_is_said_once(self):
        """Found in the 1.2 look: on a phone a building was a card of 233 px, its three counts a line each. A count says
        what it counts (data-unit, in the number it is of), which a card of one column sets after it, the three on one
        line (core.css). And Hidden is said once: by its tag when read, by its column or its label while editing, where
        the box said the word again in every row."""
        self.client.cookies[cookie('editing')] = '0'
        cells = re.findall(r'<td class="n" data-label="(Floors|Rooms|Devices)" data-unit="([a-z]+)"[^>]*>([\d,]+)</td>', self.client.get('/settings/buildings/').content.decode())
        self.assertEqual({label for label, _, _ in cells}, {'Floors', 'Rooms', 'Devices'})
        for label, unit, n in cells:
            self.assertEqual(unit, label.lower()[:-1] + ('' if n == '1' else 's'), label)
        Building.objects.filter(pk=self.floor.building_id).update(hidden=True)
        self.assertContains(self.client.get('/settings/buildings/'), '<td class="one" ><span class="tag">Hidden</span></td>')
        self.client.cookies[cookie('editing')] = '1'
        self.assertRegex(self.client.get('/settings/buildings/').content.decode(), r'<td class="one" data-label="Hidden"><label class="check" title="[^"]+"><input type="checkbox" name="b\d+-hidden" checked aria-label="Hide [^"]+"></label></td>')

    def test_device_types_are_listed_by_name_and_in_the_order_asked_for(self):
        DeviceType.objects.create(name='iPad Cart', role='cart', default_connection='none')
        Device.objects.create(floor=self.floor, type=self.sw, name='Core', x=1, y=1)
        self.assertEqual(self.listed('/settings/types/', 'type'), ['Access Point', 'iPad Cart', 'Switch'])       # (a small letter is not sent to the end)
        self.assertEqual(self.listed('/settings/types/?sort=-name', 'type'), ['Switch', 'iPad Cart', 'Access Point'])
        self.assertEqual(self.listed('/settings/types/?sort=-used', 'type')[0], 'Switch')
        self.assertEqual(self.listed('/settings/types/?sort=role', 'type'), ['iPad Cart', 'Access Point', 'Switch'])       # Cart, Device, Switch or router
        self.assertEqual(self.listed('/settings/types/?sort=nonsense', 'type'), ['Access Point', 'iPad Cart', 'Switch'])
        page = self.client.get('/settings/types/?sort=-used').content.decode()
        self.assertIn('<b>3</b> <span>device types</span>', page)             # (the count: in the switch between the two lists of types)
        self.assertIn('data-set="sort=used"', page)                             # pressed again, the heading turns the order round
        self.assertLess(page.index('name="new-name"'), page.index('<table'))    # Add is over the list, not under it
        self.assertNotIn('-hidden"', page)                                     # who is shown a type is said by their permissions

    def test_room_types_have_a_section_of_their_own(self):
        Room.objects.create(floor=self.floor, name='Front office', kind='office', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        for at in (50, 70):
            Room.objects.create(floor=self.floor, number=str(at), kind='classroom', points=[[at, 0], [at + 10, 0], [at + 10, 10], [at, 10]])
        names = self.listed('/settings/types/rooms/', 'rtype')
        self.assertEqual(names, sorted(names, key=str.lower))
        self.assertEqual(len(names), RoomType.objects.count())
        self.assertEqual(self.listed('/settings/types/rooms/?sort=-used', 'rtype')[:4], ['Classroom', 'Office', 'Common area', 'Exit / entrance'])     # the unused, by name
        self.assertEqual(self.listed('/settings/types/rooms/?sort=used', 'rtype')[-2:], ['Office', 'Classroom'])
        self.assertEqual(self.listed('/settings/types/rooms/?sort=role', 'rtype')[0], 'Exit / entrance')              # "Entrance or exit" comes first
        page = self.client.get('/settings/types/rooms/').content.decode()
        self.assertLess(page.index('name="newroomtype-name"'), page.index('<table'))
        self.assertNotIn('newroomtype', self.client.get('/settings/buildings/').content.decode())                    # (on its own page: not under the buildings)
        self.assertLess(self.client.get('/settings/buildings/').content.decode().index('name="newbuilding"'), self.client.get('/settings/buildings/').content.decode().index('<table'))

    def test_with_edit_off_the_lists_are_text_and_only_an_add_form_takes_anything(self):
        self.client.cookies[cookie('editing')] = '0'
        for path, name, adds in (('/settings/buildings/', 'Northgate', 'newbuilding'), ('/settings/types/', 'Access Point', 'new-name'),
                                 ('/settings/types/rooms/', 'Classroom', 'newroomtype-name'), ('/settings/', 'staff', 'newlogin-username'),
                                 ('/settings/appearance/', 'Geneseeer', None)):
            page = self.client.get(path).content.decode()
            self.assertIn(f'<b>{name}</b>', page, path)
            if adds:
                self.assertIn(f'name="{adds}"', page, path)                     # adding needs no Edit
                self.assertIn('data-set="sort=', page, path)                    # and it sorts all the same
            self.assertNotIn('-remove"', page, path)                            # but changing and deleting do: what is there is only read,
            form = tracked(page)
            self.assertEqual([box.name for box in form.boxes if not (box.adds or box.disabled or box.type == 'hidden')], [], path)       # as text or in a disabled box
        self.assertNotIn('-name" value=', self.client.get('/settings/types/').content.decode())
        self.assertIn('id="icons"', self.client.get('/settings/types/').content.decode())             # (what Add device type picks its icon from)
        self.assertIn(f'name="b{self.floor.building_id}-newfloor"', self.client.get('/settings/buildings/').content.decode())       # a floor, in a building's list of floors

    def test_with_edit_off_each_add_saves_what_it_adds_and_nothing_else(self):
        # What an Add form sends with Edit off: its own boxes (and, adding an account, the admin's password).
        self.client.cookies[cookie('editing')] = '0'
        said = lambda path, sent: ' '.join(str(m) for m in self.client.post(path, sent, follow=True).context['messages'])
        with self.assertLogs('geneseeer.change', 'INFO') as log:                # (in the activity log, as any save is)
            self.assertEqual(said('/settings/buildings/', {'newbuilding': 'Annex'}), 'Saved. Added Annex with its first floor. Open it on the map to start drawing.')
        self.assertEqual([line.getMessage() for line in log.records], ['it changed settings: Added Annex with its first floor. Open it on the map to start drawing.'])
        building = self.floor.building
        self.assertEqual(said('/settings/buildings/', {f'b{building.pk}-newfloor': 'Upstairs'}), f'Saved. Added Upstairs to {building.name}.')
        self.assertEqual(said('/settings/types/rooms/', {'newroomtype-name': 'Library', 'newroomtype-role': '', 'newroomtype-color': '#aabbcc'}), 'Saved. Added room type "Library".')
        self.assertEqual(said('/settings/types/', {'new-name': 'Door reader', 'new-icon': 'keycard', 'new-color': '#445566', 'new-role': '', 'new-connection': 'wired', 'new-web': ''}),
                         'Saved. Added type "Door reader".')
        new = {'newlogin-username': 'aide', 'newlogin-role': 'email', 'newlogin-password1': 'tape-measure-22', 'newlogin-password2': 'tape-measure-22'}
        self.assertIn('Enter your password', said('/settings/', new))       # (who can log in, Edit on or not)
        self.assertEqual(said('/settings/', {**new, 'confirm-password': 'x'}), 'Saved. Added the account "aide" (Email logins).')
        self.assertEqual((Building.objects.get(name='Annex').floors.count(), building.floors.filter(name='Upstairs').exists(), RoomType.objects.get(name='Library').color,
                          DeviceType.objects.get(name='Door reader').icon, permissions_of('aide')), (1, True, '#aabbcc', 'keycard', 'email'))
        building.refresh_from_db()
        self.assertEqual(building.name, 'Northgate')                            # (the building a floor was added to, as it was)

    def test_a_login_without_settings_adds_nothing_there(self):
        self.staff_may(people='edit', map='edit', inventory='edit')            # (whatever else it may change)
        self.client.force_login(self.viewer)
        for path, sent in (('/settings/buildings/', {'newbuilding': 'Annex'}), ('/settings/buildings/', {f'b{self.floor.building_id}-newfloor': 'Upstairs'}),
                           ('/settings/types/rooms/', {'newroomtype-name': 'Library'}), ('/settings/types/', {'new-name': 'Door reader'}),
                           ('/settings/', {'newlogin-username': 'aide', 'newlogin-password1': 'tape-measure-22', 'newlogin-password2': 'tape-measure-22', 'confirm-password': 'x'})):
            for editing in ('0', '1'):
                self.client.cookies[cookie('editing')] = editing
                self.assertEqual(self.client.post(path, sent).status_code, 403, path)
        self.assertEqual((Building.objects.count(), Floor.objects.count(), RoomType.objects.filter(name='Library').exists(), DeviceType.objects.filter(name='Door reader').exists(),
                          get_user_model().objects.filter(username='aide').exists()), (1, 1, False, False, False))

    def test_accounts_sort_and_the_add_form_brings_its_own_password_box(self):
        User = get_user_model()
        User.objects.create_user('aide', password='x', is_staff=True)
        names = lambda path: re.findall(r'name="user\d+-username" value="([^"]+)"', self.client.get(path).content.decode().split('id="accounts"')[0])     # (with Edit on: each name is its box)
        self.assertEqual(names('/settings/'), ['aide', 'it', 'staff'])
        self.assertEqual(names('/settings/?sort=-name'), ['staff', 'it', 'aide'])
        self.assertEqual(names('/settings/?sort=role'), ['aide', 'it', 'staff'])                     # admins, then staff
        self.client.login(username='it', password='x')                         # (a real login, so that there is a last one)
        self.assertEqual(names('/settings/?sort=-login')[0], 'it')       # those who never have come last
        self.assertNotIn('confirm-password', self.client.get('/settings/').content.decode())     # no box for it: it is asked for
        # The page's Save is answered "password", and the page asks for it in its dialog and sends the save again with it.
        new = {'newlogin-username': 'sub', 'newlogin-role': 'email', 'newlogin-password1': 'tape-measure-22', 'newlogin-password2': 'tape-measure-22'}
        post = lambda typed: self.client.post('/settings/', {**new, 'confirm-password': typed}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual(post(''), {'ok': False, 'password': True, 'message': 'Enter your password to save these changes to who can log in.'})
        self.assertEqual(post('wrong'), {'ok': False, 'password': True, 'message': 'Incorrect password. Nothing was saved. Try again.'})
        self.assertFalse(User.objects.filter(username='sub').exists())
        self.assertEqual(post('x'), {'ok': True})
        self.assertEqual(permissions_of('sub'), 'email')


class AllOrNothingTests(Base):
    """A save that is refused part of the way through leaves nothing behind, in the database or the hosting file."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def test_a_wrong_building_keeps_the_hosting_file_from_changing_too(self):
        from config import hosting
        Building.objects.create(name='Annex')
        r = self.client.post('/settings/buildings/', {'throttle_tries': '9', f'b{self.floor.building_id}-name': 'annex'}, follow=True)
        self.assertContains(r, 'already exists')
        self.assertEqual(hosting.load()['throttle_tries'], 8)
        self.client.post('/settings/buildings/', {'throttle_tries': '9', 'confirm-password': 'x'})         # (login security: with the admin's password)
        self.assertEqual(hosting.load()['throttle_tries'], 9)

    def test_the_email_domain_is_saved_with_access_and_a_wrong_one_saves_nothing(self):
        from config import hosting
        saved = lambda: (hosting.load()['email_domain'], hosting.load()['throttle_tries'])
        self.client.post('/settings/', {'email_domain': 'schools.example.org', 'throttle_tries': '5', 'confirm-password': 'x'})
        self.assertEqual(saved(), ('schools.example.org', 5))
        r = self.client.post('/settings/', {'email_domain': 'not a domain', 'throttle_tries': '6', 'confirm-password': 'x'}, follow=True)
        self.assertContains(r, 'Not saved')
        self.assertEqual(saved(), ('schools.example.org', 5))
        self.assertContains(self.client.get('/settings/'), 'name="email_domain" value="schools.example.org"')
        self.client.post('/settings/', {'email_domain': ''})                              # and it can be taken away again
        self.assertEqual(saved(), ('', 5))

    def test_a_device_change_refused_at_its_last_step_changes_nothing(self):
        cart = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Cart', role='cart'), name='Cart 1', x=4, y=4)
        r = self.send('patch', f'/api/devices/{cart.id}/', {'name': 'Renamed', 'notes': 'new', 'contents': [{'name': 'Chromebook', 'quantity': 'lots'}]})
        self.assertEqual(r.status_code, 400)
        cart.refresh_from_db()
        self.assertEqual((cart.name, cart.notes, cart.items.count()), ('Cart 1', '', 0))

    def test_an_upload_that_is_not_a_backup_is_refused_and_not_kept(self):
        from inventory import backups
        r = self.client.post('/settings/backups/', {'action': 'backup_upload', 'file': SimpleUploadedFile('x.sqlite3', b'not a database')}, follow=True)
        self.assertEqual([(m.level_tag, str(m)) for m in r.context['messages']], [('error', 'This file is not a Geneseeer backup.')])          # (not "not a database": it was sent as a backup)
        self.assertEqual([b for b in backups.listing() if 'uploaded' in b['name']], [])
        self.assertEqual(Building.objects.get().name, 'Northgate')

    def test_logging_everyone_else_out_leaves_this_browser_in(self):
        other = self.client_class()
        other.force_login(self.viewer)
        self.assertEqual(other.get('/').status_code, 200)
        self.client.post('/settings/server/', {'action': 'sessions_clear'})
        self.assertEqual((other.get('/').status_code, self.client.get('/').status_code), (302, 200))


class HelpTests(Base):
    """Every page has one help, called Help, in the foot of its panel: written after the panel and before the stage,
    it stands under the panel, and on a phone under the stage (frame.css). Left open, it is open on every page until it
    is closed (the cookie ui.js keeps), so a page drawn again, as when Edit is switched, shows it as it was left; any
    other word in the cookie leaves it closed."""

    def helps(self, url):
        """The page's helps in its panel's foot (after the panel, before the stage), each drawn open or not, and how many
        the page has in all: none of them in the panel itself."""
        page = self.client.get(url).content.decode()
        panel, foot = page.split('<main', 1)[0].split('<div class="foot">', 1)
        self.assertNotIn('id="help"', panel, url)
        return re.findall(r'<details class="fold" id="help"( open data-kept)?><summary>.*?<span>Help</span>', foot, re.S), page.count('id="help"')

    def test_every_page_has_one_in_the_foot_of_its_panel(self):
        from django.urls import reverse
        from inventory import access
        from inventory.models import Account, Folder, Person, Product
        self.client.force_login(self.it)
        thing = Product.objects.create(name='OptiPlex 7010', maker='Dell', kind='Computer')
        person = Person.objects.create(first_name='Pat', last_name='Lee')
        Account.objects.create(user=self.it, own_files=True)            # (an admin with My files)
        Folder.objects.create(name='Lessons', person=person)            # (and something kept for someone else: Downloads' Users is there)
        pages = [reverse(name) for name, *_ in access.SETTINGS] + ['/inventory/', '/people/', '/downloads/', '/downloads/models/',
                                                                  '/downloads/people/', f'/inventory/models/{thing.pk}/', f'/people/{person.pk}/', '/design/']
        for url in pages:
            found, count = self.helps(url)
            self.assertEqual((len(found), count), (1, 1), url)

    def test_a_phones_way_to_it_is_in_the_accounts_menu(self):
        """Where the frame is one column the help stands after the stage, at the foot of a page that may be long: the
        account's menu leads there (drawn only there: frame.css). Not on the map, whose help is in its sheet."""
        way = '<a class="if-narrow" href="#help" data-help>'
        self.client.force_login(self.it)
        for url in ('/inventory/', '/people/', '/downloads/', '/settings/buildings/', '/settings/server/'):
            self.assertContains(self.client.get(url), way, 1)
        self.assertNotContains(self.client.get('/'), way)

    def test_left_open_it_is_open_everywhere(self):
        self.client.force_login(self.it)
        for said, opened in (('open', True), ('', False), ('closed', False), ('Open', False), ('nonsense', False)):
            self.client.cookies[cookie('help')] = said
            for url in ('/settings/', '/settings/server/', '/inventory/', '/people/'):
                self.assertEqual(self.helps(url)[0], [' open data-kept' if opened else ''], (said, url))


class UsersTests(Base):
    """Settings → Users & permissions: the accounts, each a row that opens onto its permissions; then email logins and guest access,
    each turned on in its row, which opens onto the permissions they share. One window for all of them
    (permissions.window): a login's has its role to choose (Admin, Email logins, Guest or Custom), a preset's has
    Reset to default in that place."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def page(self):
        return self.client.get('/settings/').content.decode()

    def save(self, **sent):
        return self.client.post('/settings/', {**sent, 'confirm-password': 'x'}, headers={'X-Requested-With': 'fetch'}).json()

    def role(self):
        from inventory.models import Role
        return Role.objects.get(accounts__user=self.viewer)

    def test_the_accounts_then_email_logins_and_guests_each_opening_onto_its_permissions(self):
        page = self.page()
        self.assertLess(page.index(f'aria-controls="perms{self.viewer.pk}"'), page.index('aria-controls="permsemail"'))
        self.assertLess(page.index('aria-controls="permsemail"'), page.index('aria-controls="permsguest"'))
        for prefix in (f'user{self.viewer.pk}-p-', 'email-p-', 'guest-p-'):
            self.assertIn(f'name="{prefix}wiring"', page)
            self.assertIn(f'name="{prefix}types"', page)
        self.assertEqual(page.count('data-reset='), 2)                                  # the two presets' Reset to default
        for kind in ('admin', 'email', 'guest', 'custom'):                              # a login's choice of role
            self.assertIn(f'name="user{self.viewer.pk}-role" value="{kind}"', page)
        self.assertNotIn('/settings/roles/', page)                                # no list of roles, no page for one
        # One's own account: its permissions are shown, and changed by another admin.
        mine = page[page.index(f'id="perms{self.it.pk}"'):]
        mine = mine[:mine.index('</tbody>')]
        self.assertIn('Only another admin can change your role', mine)
        boxes = re.findall(r'<input type="(?:radio|checkbox)" name="user\d+-[^>]*>', mine)
        self.assertEqual([box for box in boxes if 'disabled' not in box], [f'<input type="checkbox" name="user{self.it.pk}-p-own_files" data-perm="own_files" >'])       # (but My files, an admin's own switch)

    def test_changing_a_permission_makes_it_the_logins_own(self):
        from inventory.models import Role
        v = f'user{self.viewer.pk}-'
        # A login on a preset, its permissions changed one by one: it is Custom, with its own; the preset is untouched.
        self.assertEqual(self.save(**{f'{v}role': 'email'}), {'ok': True})
        self.assertEqual((permissions_of('staff'), self.role().key), ('email', 'email'))
        self.assertFalse(Role.objects.filter(key=None).exists())                       # (its own set, let go of)
        said = self.save(**{f'{v}role': 'custom', f'{v}p-wiring': 'on'})
        self.assertEqual(said, {'ok': True})
        own = self.role()
        self.assertEqual((own.key, own.wiring, own.people, own.map), (None, True, 'view', 'view'))
        self.assertFalse(Role.objects.get(key='email').wiring)
        # The page's script switches the role to Custom as a box is changed; the server does the same if it did not.
        self.save(**{f'{v}role': 'email'})
        self.assertEqual(self.save(**{f'{v}role': 'email', f'{v}p-exports': 'on'}), {'ok': True})
        self.assertEqual((permissions_of('staff'), self.role().exports), ('custom', True))
        # Chosen with the preset's own permissions filled in (as choosing it does), it is the preset.
        email = Role.objects.get(key='email')
        self.save(**{f'{v}role': 'email', f'{v}p-people': email.people, f'{v}p-wiring': ''})
        self.assertEqual(permissions_of('staff'), 'email')

    def test_admin_is_every_permission_and_there_is_always_one(self):
        from inventory.models import Account
        v = f'user{self.viewer.pk}-'
        self.save(**{f'{v}role': 'admin', f'{v}p-settings': 'on'})                      # (as choosing Admin fills the window)
        self.viewer.refresh_from_db()
        self.assertEqual((self.viewer.is_staff, Account.objects.filter(user=self.viewer).exists()), (True, False))
        self.assertIn('Everything', self.page().split(f'id="perms{self.viewer.pk}"')[0].split(f'aria-controls="perms{self.viewer.pk}"')[1])
        # Two admins: either may make the other something else, never itself.
        self.assertEqual(self.save(**{f'{v}role': 'guest'}), {'ok': True})
        self.assertEqual(permissions_of('staff'), 'guest')
        said = self.save(**{f'user{self.it.pk}-role': 'email'})
        self.assertEqual((said['ok'], 'your own account' in said['message']), (False, True))
        said = self.save(**{f'user{self.it.pk}-active': ''})
        self.assertEqual((said['ok'], 'your own account' in said['message']), (False, True))

    def test_the_device_types_a_login_is_shown_are_ticked(self):
        v = f'user{self.viewer.pk}-'
        printer = DeviceType.objects.create(name='Printer')
        for kind, name in ((self.ap, 'AP-1'), (self.sw, 'SW-1'), (printer, 'PR-1')):
            Device.objects.create(floor=self.floor, type=kind, name=name, x=1, y=1)
        self.assertEqual(self.save(**{f'{v}p-all_types': '', f'{v}p-types': [str(self.ap.pk), str(printer.pk), '99999', 'x']}), {'ok': True})
        self.assertEqual((self.role().all_types, sorted(self.role().types.values_list('name', flat=True))), (False, ['Access Point', 'Printer']))
        self.client.force_login(self.viewer)
        self.assertEqual(sorted(d['name'] for d in self.client.get(f'/api/floors/{self.floor.id}/').json()['devices']), ['AP-1', 'PR-1'])
        self.client.force_login(self.it)
        self.save(**{f'{v}p-all_types': 'on'})
        self.client.force_login(self.viewer)
        self.assertEqual(len(self.client.get(f'/api/floors/{self.floor.id}/').json()['devices']), 3)

    def test_the_presets_are_changed_in_their_own_rows_and_put_back_with_reset(self):
        from inventory import access
        from inventory.models import Role
        said = self.save(**{'email-p-people_phone': 'on', 'guest-p-people': 'view'})
        self.assertEqual(said, {'ok': True})
        self.assertEqual((Role.objects.get(key='email').people_phone, Role.objects.get(key='guest').people), (True, 'view'))
        # Reset to default puts its boxes back as the preset starts; the page sends them with its Save.
        reset = json.loads(html.unescape(re.search(r'data-reset="([^"]+)"', self.page()).group(1)))
        self.assertEqual((reset['people_phone'], reset['map'], reset['inventory'], reset['addresses'], reset['device_files']), (False, 'view', '', False, ''))
        self.save(**{f'email-p-{field}': ('on' if value is True else '' if value is False else value) for field, value in reset.items() if field != 'types'},
                  **{'email-p-types': [str(t) for t in reset['types']]})
        self.assertFalse(Role.objects.get(key='email').people_phone)
        # Guests may be given anything but Settings, Hidden buildings and My files, which anyone could then have: sent
        # all the same, a Save takes them off.
        access.set_guest(True)
        Role.objects.filter(key='guest').update(settings=True, hidden_buildings=True, own_files=True)          # (as a copy might hold them)
        self.save(**{'guest-p-settings': 'on', 'guest-p-map': 'edit'})
        self.assertEqual(Role.objects.filter(key='guest').values_list('map', 'settings', 'hidden_buildings', 'own_files').get(), ('edit', False, False, False))
        self.client.force_login(access.set_guest(True))
        self.assertEqual(self.client.get('/settings/types/').status_code, 403)

    def test_guests_given_nothing_are_not_let_in_so_guest_access_is_off(self):
        from inventory import access
        told = lambda **sent: ' '.join(str(m) for m in self.client.post('/settings/', {**sent, 'confirm-password': 'x'}, follow=True).context['messages'])
        # Turned on with nothing given, it stays off, and says what to do.
        said = told(guest='on', **{'guest-p-map': ''})
        self.assertEqual((access.guest_enabled(), 'Guest access stays off: guests are given nothing to open.' in said), (False, True))
        # Given something, it is on; everything taken away again, it is off, the switch untouched.
        told(guest='on', **{'guest-p-map': 'view'})
        self.assertTrue(access.guest_enabled())
        said = told(**{'guest-p-map': ''})
        self.assertEqual((access.guest_enabled(), 'Guest access is off: guests are given nothing to open now.' in said), (False, True))
        self.client.logout()
        self.assertNotContains(self.client.get('/accounts/login/'), 'Continue as guest')

    def test_guests_are_never_given_manage_nor_sizes(self):
        from inventory.models import Role
        page = self.page()
        self.assertNotIn('name="guest-p-file_each"', page)
        self.assertNotIn('name="guest-p-files_all"', page)
        self.assertNotIn('name="guest-p-downloads" value="edit"', page)
        self.assertNotIn('name="guest-p-device_files" value="edit"', page)
        self.assertEqual(len(re.findall(r'<div class="perm" data-uploads hidden>', page)), 2)          # (an admin's two: its are the Admin upload limits)
        self.assertIn(f'name="user{self.viewer.pk}-p-files_all"', page)                  # (a login's own window has them: it may manage a building's files)
        # A login given the Guest preset adds no files either: its sizes are not shown.
        from inventory.models import Account
        Account.objects.filter(user=self.viewer).update(role=Role.objects.get(key='guest'))
        size = re.search(rf'<div class="perm" data-uploads( hidden)?>\s*<b id="user{self.viewer.pk}-p-file_each-said">', self.page())
        self.assertEqual(size and size.group(1), ' hidden')
        said = self.save(**{'guest-p-downloads': 'edit'})
        self.assertEqual((said['ok'], 'choose one of the options' in said['message']), (False, True))
        Role.objects.filter(key='guest').update(downloads='edit')                         # (as a copy might hold it: shown and taken as Download)
        self.assertIn('name="guest-p-downloads" value="view" data-perm="downloads" checked', self.page())

    def test_a_change_to_the_guest_says_nothing_of_sizes_and_leaves_them(self):
        """Found on a server where guests were given Downloads: the notice said Max file size 5 GB → False GB and Storage quota
        50 GB → False GB, sizes no guest has, and saved them as 0."""
        from inventory.models import Role
        notice = lambda **sent: self.assertTrue(self.save(**sent)['ok']) or self.page()             # (a Save is told of on the page it opens)
        guest = lambda: Role.objects.values_list('downloads', 'file_each', 'files_all').get(key='guest')
        self.assertIn('Changed the Guest permissions: General None → Download.', notice(**{'guest-p-downloads': 'view', 'guest-p-file_each': '7'}))
        self.assertEqual(guest(), ('view', 5, 50))
        # Saved as 0 by 1.3.0 or 1.3.1: the next change says nothing of it and puts it right, and a login made Custom from it can add a file.
        Role.objects.filter(key='guest').update(file_each=0, files_all=0)
        notice(**{f'user{self.viewer.pk}-role': 'guest'})
        self.assertNotIn('False GB', notice(**{f'user{self.viewer.pk}-role': 'custom', f'user{self.viewer.pk}-p-downloads': 'edit'}))
        self.assertEqual(Role.objects.values_list('downloads', 'file_each', 'files_all').get(accounts__user=self.viewer), ('edit', 5, 50))
        self.assertIn('Changed the Guest permissions: General Download → None.', notice(**{'guest-p-downloads': ''}))
        self.assertEqual(guest(), ('', 5, 50))

    def test_exports_waits_for_a_list_and_my_files_is_counted_in_access(self):
        from inventory.models import Role
        v = f'user{self.viewer.pk}-'
        exports = lambda: re.search(rf'<div class="perm" data-needs="inventory people"( hidden)?>\s*<label class="check"><input type="checkbox" name="{v}p-exports"', self.page()).group(1)
        self.save(**{f'{v}role': 'custom', f'{v}p-inventory': '', f'{v}p-people': '', f'{v}p-map': '', f'{v}p-downloads': '', f'{v}p-own_files': 'on'})
        self.assertEqual(exports(), ' hidden')                                          # (no list to export)
        row = self.page().split(f'aria-controls="perms{self.viewer.pk}"')[1].split('</tr>')[0]
        self.assertIn('<span class="tag">My files</span>', row)                          # (not "Nothing": it opens its own files)
        Role.objects.filter(accounts__user=self.viewer).update(people='view')
        self.assertIsNone(exports())
        # Nor is a size of 0 GB taken: a login that may add files may add one.
        said = self.save(**{f'{v}p-file_each': '0'})
        self.assertEqual((said['ok'], 'enter a number of GB, 1 to' in said['message']), (False, True))

    def test_with_edit_off_the_windows_are_shown_and_not_changed(self):
        self.client.cookies[cookie('editing')] = '0'
        page = self.page()
        self.assertEqual(page.count('data-perms'), 4)                                  # it, staff, email logins, guests
        self.assertNotIn('data-reset=', page)                                          # nothing to put back
        windows = [node for node in Page(page).root.all() if 'data-perms' in node.attrs]
        self.assertEqual([any(up.tag == 'fieldset' and 'disabled' in up.attrs for up in window.above()) for window in windows], [True] * 4)       # every box of them only to be read


class SettingsAsTheyReadTests(Base):
    """Settings as they read: a building exported from its own row, a device type's role called as its column is, and
    File access said as each stands, Edit off."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def test_a_building_is_exported_from_its_own_row_edit_on_or_off(self):
        """The map files are Buildings' (1.3; a section of their own before, Files, with a second list of the same
        buildings): each building's row has its Export, which needs no Edit, in the order the list is in."""
        for name in ('Zeta Hall', 'Annex 10', 'Annex 9'):
            Building.objects.create(name=name)
        want = ['Annex 9', 'Annex 10', 'Northgate', 'Zeta Hall']
        for mode in ('0', '1'):
            self.client.cookies[cookie('editing')] = mode
            page = self.client.get('/settings/buildings/')
            self.assertEqual([b.name for b in page.context['rows']], want)
            exports = re.findall(r'<a class="btn small icon" href="/mapfiles/(\d+)/export/" title="Export ([^"]+) as a map file" aria-label="Export ([^"]+) as a map file">', page.content.decode())
            self.assertEqual(exports, [(str(Building.objects.get(name=name).pk), name, name) for name in want], mode)
        sent = self.client.get(f'/mapfiles/{Building.objects.get(name="Annex 9").pk}/export/')
        self.assertEqual((sent.status_code, sent['Content-Disposition']), (200, 'attachment; filename="annex-9-map.json"'))

    def test_only_what_waits_for_a_restart_says_when_it_applies(self):
        """Found in the 1.2 look: "Applies immediately" stood in three places (a card's head, a setting's note, a page's
        bar) for what everything in the app does: a save applies. Only what waits for a restart is marked, each at the
        end of its own note: Session length, and on Server the six that do (no card is marked whole, for the ones in it
        that do not wait to say so each)."""
        stage = lambda address: ' '.join(self.client.get(address).content.decode().split('<main')[1].split())
        for mode in ('0', '1'):
            self.client.cookies[cookie('editing')] = mode
            for address in ('/settings/buildings/', '/settings/types/', '/settings/types/rooms/', '/settings/appearance/', '/settings/backups/'):
                self.assertNotIn('Applies', stage(address), address)
            users = stage('/settings/')
            self.assertEqual(users.count('Applies'), 1)
            self.assertIn('How long a browser stays logged in. <span class="tag warn">Applies after restart</span></small>', users)
            server = stage('/settings/server/')
            self.assertEqual(server.count('Applies'), 6)
            waits = [line.split('</span>')[0] for line in re.split(r'class="line"><span>', server)[1:] if '<span class="tag warn">Applies after restart</span></small>' in line]
            self.assertEqual(waits, ['Port', 'Listen on', 'Time zone', 'Certificate file', 'Private key file', 'Proxy address'])

    def test_the_panels_note_says_what_edit_is_for_on_each_section(self):
        """While Edit is off nothing that only Edit can use is drawn, so the panel's note says what Edit is for there:
        on a list, to change or delete; on Backups, to restore or delete one, or change the settings; on Buildings,
        whose map files are imported and exported without it, also to replace one with a file's; and a button that is
        waited for has the words in its place."""
        self.client.cookies[cookie('editing')] = '0'
        turn = '<button type="button" class="link" data-edit-on>Turn on Edit</button>'
        note = lambda address: ' '.join(self.client.get(address).content.decode().split('data-fixture="notice">')[1].split('</p>')[0].split())
        for address, said in (('/settings/', f'You can still add. {turn} to change or delete.'), ('/settings/types/', f'You can still add. {turn} to change or delete.'),
                              ('/settings/types/rooms/', f'You can still add. {turn} to change or delete.'),
                              ('/settings/buildings/', f'You can still add, import and export. {turn} to change, delete or replace.'),
                              ('/settings/appearance/', f'Settings are read-only. {turn} to make changes.'), ('/settings/server/', f'Settings are read-only. {turn} to change them.'),
                              ('/settings/backups/', f'You can still back up and download. {turn} to restore, delete or change settings.')):
            self.assertIn(f'<b>Editing is off.</b> {said}</span>', note(address), address)
        # Logging everyone else out is Edit's too, and is for when someone else is logged in: drawn then, never grayed.
        self.assertNotContains(self.client.get('/settings/'), 'form="signout"')
        self.client.cookies[cookie('editing')] = '1'
        self.assertNotContains(self.client.get('/settings/'), 'form="signout"')         # (nobody else is logged in)
        from django.test import Client
        other = Client()
        other.force_login(self.it)
        other.get('/people/')
        users = self.client.get('/settings/')
        self.assertEqual(users.context['sessions'], 2)
        self.assertContains(users, '<button type="submit" form="signout" title="Everyone except you must log in again. Use this after changing a password."')

    def test_the_sections_are_the_panels_stack_folded_behind_its_heading_on_a_phone(self):
        """Settings' sections are the panel's stack, as every page's choices are: all in sight on a computer, and on a
        phone folded away behind the heading of the one open (data-compact: core.css, ui.js), which is the card every
        page's heading is, with what the section is for under its name. Not a thin button and a sheet of their own."""
        import re

        from inventory import access
        addresses = ('/settings/', '/settings/buildings/', '/settings/types/', '/settings/appearance/', '/settings/backups/', '/settings/server/', '/settings/activity/')
        self.assertEqual(len(addresses), len(access.SETTINGS))
        for address, (_, _, name, about) in zip(addresses, access.SETTINGS):
            page = self.client.get(address).content.decode()
            panel = page[page.index('<div class="panel"'):page.index('<div class="foot"')]
            self.assertEqual(len(re.findall(r'<nav aria-label="Settings sections">\s*<div class="levels" data-compact>', panel)), 1, address)
            for gone in ('sheetbtn', 'popover', 'sheethead'):
                self.assertNotIn(gone, panel, address)
            sections = panel[panel.index('<nav aria-label="Settings sections">'):panel.index('</nav>')]
            head = sections[sections.index('<div class="head'):].split('<a class="layer pick')[0]
            for there in (f'<h2>{html.escape(name)}</h2>', f'<p class="sub">{about}</p>', '<span class="chev">'):          # (the chevron: what says a phone's heading is pressed)
                self.assertIn(there, head, address)
            self.assertEqual(sections.count('<a class="layer pick'), len(access.SETTINGS) - 1, address)          # (the others, each a choice about it)

    def test_settings_opens_on_users_and_permissions_the_first_of_seven_sections(self):
        """1.3: nine sections were seven (Files went into Buildings and Inventory, the two lists of types became one
        section), with the one opened most first: Settings itself, the address its links go to, is Users &
        permissions."""
        from inventory import access
        self.assertEqual([name for _, _, name, _ in access.SETTINGS], ['Users & permissions', 'Buildings', 'Types', 'Appearance', 'Backups', 'Server', 'Activity'])
        page = self.client.get('/settings/')
        self.assertEqual(page.context['section'], 'users')
        drawn = page.content.decode()
        self.assertIn('<title>Users &amp; permissions – Settings – ', drawn)
        self.assertIn('id="fileaccess"', drawn)                      # (what the section holds: the accounts, and who a file's link lets in)
        stack = page.context['settings_stack']
        self.assertEqual(([c['name'] for c in stack['before']], stack['head']['name'], [c['name'] for c in stack['after']]),
                         ([], 'Users & permissions', ['Buildings', 'Types', 'Appearance', 'Backups', 'Server', 'Activity']))
        bar = self.client.get('/people/').content.decode().split('<main')[0]
        self.assertEqual(sorted(set(re.findall(r'href="(/settings/[^"]*)"', bar))), ['/settings/'])          # (the bar's Settings, and the account menu's on a phone)

    def test_every_page_the_empty_maps_welcome_leads_to_is_there(self):
        """The welcome on a new copy's empty map (map.js) leads on to Settings by its pages' addresses, written there
        as they are: each is a page an admin is given, the catalog's import on Inventory among them."""
        from pathlib import Path

        import inventory
        script = (Path(inventory.__file__).parent / 'static' / 'inventory' / 'map.js').read_text()
        led_to = sorted(set(re.findall(r"next\('(/[a-z/]+)'", script)) | set(re.findall(r'<a href="(/settings/[a-z/]*)"', script)))
        self.assertEqual(led_to, ['/inventory/', '/settings/', '/settings/appearance/', '/settings/backups/', '/settings/buildings/', '/settings/server/', '/settings/types/'])
        for address in led_to:
            self.assertEqual(self.client.get(address).status_code, 200, address)
        self.assertIn('Import a catalog<input type="file" name="file" form="catalogin"', self.client.get('/inventory/').content.decode())

    def test_the_two_lists_of_types_are_one_section_with_a_switch_that_counts_each(self):
        """Device types and room types are one section, Types: each list's bar begins with the switch between the two,
        which says how many there are of each (the count every list's bar begins with), the one open marked."""
        RoomType.objects.all().delete()
        for name in ('Classroom', 'Office'):
            RoomType.objects.create(name=name, color='#aabbcc')
        DeviceType.objects.create(name='iPad Cart', role='cart', default_connection='none')
        counted = (DeviceType.objects.count(), 2)
        for address, open_one in (('/settings/types/', 0), ('/settings/types/rooms/', 1)):
            page = self.client.get(address)
            drawn = ' '.join(page.content.decode().split())
            bar = drawn[drawn.index('<header class="listbar">'):]
            bar = bar[:bar.index('</header>')]
            switch = re.search(r'<div class="viewswitch which" role="group" aria-label="Types of">(.*?)</div>', bar).group(1)
            choices = re.findall(r'<a href="([^"]+)" ?(aria-current="true")?><b>(\d+)</b> <span>([a-z ]+)</span></a>', switch)
            self.assertEqual(choices, [('/settings/types/', 'aria-current="true"' if open_one == 0 else '', str(counted[0]), 'device types'),
                                       ('/settings/types/rooms/', 'aria-current="true"' if open_one == 1 else '', str(counted[1]), 'room types')], address)
            self.assertLess(bar.index('viewswitch which'), bar.index('class="tools"'), address)          # (where a list's count stands: before its tools)
            self.assertNotIn('<p class="count">', bar, address)                                           # (said once: the switch is the count)
            self.assertEqual(page.context['settings_stack']['head']['name'], 'Types', address)          # (either list: the one section in the panel)
            self.assertIn('<title>Types – Settings – ', drawn, address)
        RoomType.objects.filter(name='Office').delete()
        self.assertIn('<b>1</b> <span>room type</span>', ' '.join(self.client.get('/settings/types/').content.decode().split()))

    def test_a_device_types_role_is_called_as_its_column_is(self):
        page = self.client.get('/settings/types/')
        self.assertIn(('role', 'Behaves as'), page.context['sorts'])
        self.assertRegex(page.content.decode(), r'<th class="quarter"[^>]*><a [^>]*title="Sort by behaves as"[^>]*>Behaves as')
        self.assertNotRegex(' '.join(page.content.decode().split('<main')[1].split()), r'>\s*Role\b')          # (and no heading or label there calls it a role)

    def test_file_access_is_a_line_to_a_collection_read_and_edited(self):
        """Found in the 1.2 look: the card was drawn as a permissions window is, and its choices looked ready to be pressed
        with Edit off. It is read as the page's other settings are: the one mark of who a link lets in, as Downloads has
        it; with Edit on, the choice, and the network beside it."""
        from config import hosting
        card = lambda: ' '.join(re.search(r'<section class="card" id="fileaccess".*?</section>', self.client.get('/settings/').content.decode(), re.S)[0].split())
        self.client.cookies[cookie('editing')] = '0'
        hosting.save({'inside_gear': True})
        marks = re.findall(r'<div class="line"><span id="[a-z_]+-said">([^<]+)</span><div> <p>.*?<span class="tag reach".*?<span>([^<]+)</span></span> ?</p>', card())
        self.assertEqual(marks, [('General', 'Public'), ('Buildings', 'Public'), ('Devices &amp; models', 'Signed in · in the network'), ('Users&#x27; own files', 'Signed in')])
        self.assertNotIn('<input', card())
        self.client.cookies[cookie('editing')] = '1'
        self.assertEqual((card().count('role="radiogroup"'), card().count('type="checkbox"'), card().count('class="tag reach"')), (4, 4, 0))
        self.assertRegex(card(), r'<input type="checkbox" name="inside_gear" checked> In the network only')
