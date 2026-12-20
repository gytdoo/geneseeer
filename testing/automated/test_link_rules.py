"""Public links, round 2 (inventory/links.py): who a link lets in is a file's own say, else the nearest folder's up with
one, else its collection's default, and so whether it is kept in the network; kept there, it is downloaded only from
inside it, by everyone, a login outside it shown it as not available there; an admins-only file or folder is not there
at all but for an admin, and changes no number another login sees; a folder made public, or given a password, gives
anyone with its link a bare page of what it shares, and nothing else; what is kept in the network is let out of it only
from inside."""
import hashlib
import json
import re
from html import unescape
from unittest import mock
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.formats import date_format

from config import hosting
from inventory import access, downloads, links, paths, security
from inventory.models import Account, Download, Folder, Product, Role, Tag

from .base import cookie, picture
from .test_public_links import FETCH, INSIDE, OUTSIDE, Clock, LinksBase, upload


def numbers(page):
    """Every number a page of Downloads says: its count line, its rows' and its lists' (a folder's "1 file", a row's of
    the stack, a list's title)."""
    found = [re.sub(r'<[^>]+>', '', said) for said in re.findall(r'<p class="count">(.*?)</p>', page, re.S)]
    found += re.findall(r'<small>((?:[^<]*\d+ (?:files?|folders?))[^<]*)</small>', page)
    found += re.findall(r'<span class="n">(\d+)</span>', page) + re.findall(r'<h3>[^<]*<em>(\d+)</em>', page) + re.findall(r'<p class="sub">([^<]*\d+ files?)', page)
    return found


class RulesTests(LinksBase):
    def test_a_files_own_say_then_the_nearest_folder_up_with_one_then_its_collection(self):
        forms = Folder.objects.create(name='Forms', parent=self.hr)
        leave = self.take('Leave.pdf', folder=forms)
        of = lambda x: links.Rules().of(Download.objects.get(pk=x.pk) if isinstance(x, Download) else Folder.objects.get(pk=x.pk))
        self.assertEqual(of(leave), ('public', False, None))                          # (General's default)
        Folder.objects.filter(pk=self.hr.pk).update(access='signed', inside=True)
        self.assertEqual((of(leave), of(forms)), (('signed', True, None), ('signed', True, None)))         # (HR's, two up)
        Folder.objects.filter(pk=forms.pk).update(access='password', password=make_password('tulips-77'))
        self.assertEqual(of(leave), ('password', True, ('folder', forms.pk)))          # (Forms' own access, HR's say of the network)
        self.set(leave, 'public', inside=False)
        self.assertEqual(of(leave), ('public', False, None))                          # (its own say, of both)
        self.set(leave, '', inside=False)
        self.assertEqual(of(leave), ('password', False, ('folder', forms.pk)))
        hosting.save({'access_general': 'admins', 'inside_general': True})
        Folder.objects.filter(pk__in=[self.hr.pk, forms.pk]).update(access='', inside=None)
        self.set(leave, '')
        self.assertEqual(of(leave), ('admins', True, None))                           # (and its collection's, when none says)
        rules = links.Rules()
        for at in ('public', 'password', 'signed', 'admins'):          # (the filters say what Rules.of says, file by file)
            self.assertEqual(set(Download.objects.filter(rules.reach_q(at)).values_list('pk', flat=True)),
                             {f.pk for f in Download.objects.all() if rules.of(f)[0] == at}, at)
        self.assertEqual(set(Download.objects.filter(rules.anywhere_q()).values_list('pk', flat=True)), {f.pk for f in Download.objects.all() if not rules.of(f)[1]})


class AdminsOnlyTests(LinksBase):
    """An admins-only file is not there for any login but an admin, as a device's files are not for one without Devices
    & models, and so is an admins-only folder, with everything in it, whatever its own say."""

    def pages(self, user):
        self.client.force_login(user)
        self.client.cookies[cookie('editing')] = '0'
        return {at: self.client.get(at).content.decode() for at in ('/downloads/', '/downloads/HR/', '/downloads/HR/?tag=1', '/downloads/buildings/')}

    def test_an_admins_only_file_changes_no_number_another_login_sees(self):
        tag = Tag.objects.create(name='Forms')
        self.handbook.tags.add(tag)
        before = {at: numbers(page) for at, page in self.pages(self.viewer).items()}
        secret = self.take('Secret.pdf', folder=self.hr)
        secret.tags.add(tag)
        self.set(secret, 'admins')
        lone = self.take('Plan.pdf', building=self.north)           # (a building's directory, too)
        self.set(lone, 'admins')
        after = self.pages(self.viewer)
        self.assertEqual({at: numbers(page) for at, page in after.items()}, before)
        self.assertFalse(any('Secret.pdf' in page or 'Plan.pdf' in page for page in after.values()))
        self.assertEqual(self.client.get(self.path(secret)).status_code, 404)                          # (its address: as one not there)
        level = self.client.get(paths.file_page(secret, paths.Known())).content.decode()
        missing = self.client.get(paths.file_page(secret, paths.Known()).replace('Secret.pdf', 'Missing.pdf')).content.decode()
        self.assertEqual(re.sub(r'csrfmiddlewaretoken" value="[^"]+"', '', level).replace('Secret.pdf', 'Missing.pdf'),
                         re.sub(r'csrfmiddlewaretoken" value="[^"]+"', '', missing))          # (its level: as a name not there)
        self.assertEqual([r for r in self.client.get('/api/search/?q=Secret').json()['results'] if r['kind'] == 'file'], [])
        admin = self.pages(self.it)
        self.assertIn('Secret.pdf', admin['/downloads/HR/'])
        self.assertIn('<span class="tag reach" title="Only admins can download it.">', admin['/downloads/HR/'])
        self.assertTrue([r for r in self.client.get('/api/search/?q=Secret').json()['results'] if r['kind'] == 'file'])

    def test_an_admins_only_folder_goes_with_everything_in_it(self):
        board = Folder.objects.create(name='Board', parent=self.hr, access='admins')
        minutes = Folder.objects.create(name='Minutes', parent=board, access='signed')
        open_one = self.take('Agenda.pdf', folder=minutes)
        self.set(open_one, 'signed')                                # (its own say: still in a folder not there)
        self.client.force_login(self.viewer)
        page = self.client.get('/downloads/HR/?q=a').content.decode()           # (a search, as deep as it goes)
        self.assertNotIn('Board', page)
        self.assertNotIn('Agenda.pdf', page)
        self.assertEqual(self.client.get('/downloads/HR/Board/').status_code, 404)
        self.assertEqual(self.client.get('/downloads/HR/Board/Minutes/').status_code, 404)
        self.assertEqual(self.client.get(self.path(open_one)).status_code, 404)
        self.assertEqual(downloads.shown(self.viewer).filter(pk=open_one.pk).count(), 0)
        _, keeper = self.role('Keepers', downloads='edit')
        said = self.save(keeper, '/downloads/HR/', **{f'f{self.handbook.pk}-in': 'HR / Board'})       # (not there to move into, either)
        self.assertEqual((said['ok'], said['message']), (False, 'There is no folder "HR / Board" in General. Choose one from the list.'))
        self.client.force_login(self.it)
        self.assertIn('Board', self.client.get('/downloads/HR/').content.decode())

    def test_its_address_typed_another_way_says_no_more_than_a_name_not_there(self):
        """Put right, with the letters it has, it would say that there is one."""
        Folder.objects.create(name='Board', parent=self.hr, access='admins')
        self.set(self.take('Secret.pdf', folder=self.hr), 'admins')
        for at, right in (('/downloads/hr/SECRET.pdf', '/downloads/HR/Secret.pdf'), ('/downloads/HR/board/', '/downloads/HR/Board/'), ('/downloads/HR/Board', '/downloads/HR/Board/')):
            self.client.force_login(self.viewer)
            self.assertEqual(self.client.get(at).status_code, 404, at)
            self.client.force_login(self.it)
            self.assertEqual(self.client.get(at)['Location'], right)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/downloads/hr/HANDBOOK.pdf')['Location'], '/downloads/HR/Handbook.pdf')          # (one that is there is)

    def test_a_device_or_a_model_that_has_one_is_deleted_by_an_admin_alone(self):
        """It would go with them, unseen by whoever deletes them; and what went names it."""
        _, tech = self.role('Techs', map='edit', inventory='edit', device_files='edit', hidden_buildings=True, all_types=True)
        other = Product.objects.create(maker='Aruba', name='AP-515-EU')
        at, p = f'/inventory/models/{self.model.pk}/', f'm{self.model.pk}-'
        deletes = lambda: self.client.delete(f'/api/devices/{self.ap1.pk}/')
        merges = lambda: self.client.post(at, {p + 'name': self.model.name, p + 'merge': [other.label, str(other.pk)]}, headers=FETCH).json()
        removes = lambda: self.client.post(at, {p + 'remove': '1'}, headers=FETCH).json()
        for f in (self.config, self.firmware):
            self.set(f, 'admins')
        self.client.force_login(tech)
        for said in (deletes().json()['error'], merges()['message'], removes()['message']):
            self.assertIn('some of what is recorded with it is not shown to your account. Ask an admin.', said)
            self.assertNotIn('config.txt', said)
            self.assertNotIn('firmware', said)
        self.assertEqual(Download.objects.filter(pk__in=[self.config.pk, self.firmware.pk]).count(), 2)
        for f in (self.config, self.firmware):
            self.set(f, 'signed')
        self.assertEqual((deletes().json(), merges()['ok']), ({'ok': True, 'went': 'its 1 file: config.txt'}, True))           # (shown all of it, it may)
        self.assertEqual(Download.objects.get(pk=self.firmware.pk).product, other)
        self.set(self.firmware, 'admins')
        self.client.force_login(self.it)
        self.assertTrue(self.client.post(f'/inventory/models/{other.pk}/', {f'm{other.pk}-remove': '1'}, headers=FETCH).json()['ok'])
        self.assertFalse(Download.objects.filter(pk=self.firmware.pk).exists())

    def test_the_maps_device_panel_and_a_models_page_leave_it_out_but_for_an_admin(self):
        Role.objects.filter(accounts__user=self.viewer).update(device_files='view')
        self.set(self.config, 'admins')
        self.set(self.firmware, 'admins')
        self.client.force_login(self.viewer)
        told = self.client.get(f'/api/devices/{self.ap1.pk}/').json()
        self.assertEqual((told['files'], told['model_files']), ([], []))
        self.assertNotIn('firmware.bin', self.client.get(f'/inventory/models/{self.model.pk}/').content.decode())
        self.client.force_login(self.it)
        told = self.client.get(f'/api/devices/{self.ap1.pk}/').json()
        self.assertEqual(([f['filename'] for f in told['files']], told['files'][0]['mark']['said']), (['config.txt'], 'Admins only'))


class NetworkTests(LinksBase):
    """Kept in the network, a file is downloaded only from inside it, by everyone, admins too: a login that may see it
    is shown it, outside, as not available there, and its address says why; someone not logged in is sent to log in."""

    def row(self, page, name):
        return next(r for r in re.findall(r'<tr class="removable[^"]*".*?</tr>', page, re.S) if name in r)

    def test_a_login_outside_the_network_is_shown_it_not_available_and_inside_as_ever(self):
        self.set(self.handbook, 'signed', inside=True)
        for user in (self.viewer, self.it):
            self.client.force_login(user)
            self.client.cookies[cookie('editing')] = '0'
            away = self.row(self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).content.decode(), 'Handbook.pdf')
            self.assertIn('class="removable away"', away)
            self.assertIn('<span class="tag reach" data-away title="Available inside the network only."><span class="ico">', away)
            self.assertNotIn('as=save', away)                      # (no Download, no Copy link)
            self.assertNotIn('data-link', away)
            here = self.row(self.client.get('/downloads/HR/', REMOTE_ADDR=INSIDE).content.decode(), 'Handbook.pdf')
            self.assertIn('<span>Signed in · in the network</span>', here)
            self.assertIn('as=save', here)
            r = self.client.get(self.path(self.handbook), REMOTE_ADDR=OUTSIDE)
            self.assertContains(r, '<b>Handbook.pdf</b> is available inside the network only.', status_code=404)
            self.assertTrue(self.gave(self.client.get(self.path(self.handbook), REMOTE_ADDR=INSIDE), self.handbook))
            level = self.client.get(paths.file_page(self.handbook, paths.Known()), REMOTE_ADDR=OUTSIDE).content.decode()
            self.assertIn('Available inside the network only.', level)
            self.assertNotIn('as=save', level)
        self.client.cookies[cookie('editing')] = '1'                        # (with Edit on, by its boxes, as a manager changes it from anywhere)
        away = self.row(self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).content.decode(), 'Handbook.pdf')
        self.assertIn(f'name="f{self.handbook.pk}-access"', away)
        self.assertIn('data-away', away)
        self.outsider()
        self.set(self.handbook, 'public', inside=True)
        self.assertEqual(self.client.get(self.path(self.handbook), REMOTE_ADDR=OUTSIDE)['Location'], self.ordinary(self.path(self.handbook)))
        self.assertTrue(self.gave(self.client.get(self.path(self.handbook), REMOTE_ADDR=INSIDE), self.handbook))

    def test_the_device_panel_says_so_too(self):
        hosting.save({'inside_gear': True})
        Role.objects.filter(accounts__user=self.viewer).update(device_files='view')
        self.client.force_login(self.viewer)
        told = self.client.get(f'/api/devices/{self.ap1.pk}/', REMOTE_ADDR=OUTSIDE).json()
        self.assertEqual((told['files'][0]['away']['said'], told['model_files'][0]['away']['said']), ('In the network only', 'In the network only'))
        told = self.client.get(f'/api/devices/{self.ap1.pk}/', REMOTE_ADDR=INSIDE).json()
        self.assertEqual((told['files'][0]['away'], told['files'][0]['mark']), (None, None))          # (as its place's default: no mark of its own)

    def test_a_folder_kept_in_the_network_is_not_opened_from_outside(self):
        Folder.objects.filter(pk=self.hr.pk).update(inside=True)
        self.client.force_login(self.viewer)
        row = self.row(self.client.get('/downloads/', REMOTE_ADDR=OUTSIDE).content.decode(), 'HR')
        self.assertIn('class="removable away"', row)
        self.assertNotIn('href="/downloads/HR/"', row)
        self.assertContains(self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE), '<b>HR</b> is available inside the network only.', status_code=404)
        self.assertEqual(self.client.get('/downloads/HR/', REMOTE_ADDR=INSIDE).status_code, 200)


class LetOutTests(LinksBase):
    """What is kept in the network is let out of it only from inside it: its switch turned off, a default's, or moved
    out of a folder kept there."""

    def save_from(self, at, where, **fields):
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        said = self.client.post(where, fields, headers=FETCH, REMOTE_ADDR=at).json()
        if said.get('ask'):             # (let out, it opens outside the network: asked first, and agreed to)
            self.assertEqual(said['message'], 'This makes 1 file open to anyone with its link.')
            said = self.client.post(where, {**fields, 'asked': said['ask']}, headers=FETCH, REMOTE_ADDR=at).json()
        return said

    def test_a_files_switch_a_folders_a_defaults_and_a_move_out(self):
        self.set(self.handbook, '', inside=True)
        refused = '"Handbook.pdf" is in the network only: it can be let out of the network only from inside it. Nothing was changed.'
        self.assertEqual(self.save_from(OUTSIDE, '/downloads/HR/', **{f'f{self.handbook.pk}-inside': ''})['message'], refused)
        self.assertEqual(self.save_from(OUTSIDE, '/downloads/HR/', **{f'f{self.handbook.pk}-access': 'public'})['ok'], True)      # (what does not let it out, from anywhere)
        self.assertTrue(self.save_from(INSIDE, '/downloads/HR/', **{f'f{self.handbook.pk}-inside': ''})['ok'])
        self.handbook.refresh_from_db()
        self.assertEqual(self.handbook.inside, False)
        Folder.objects.filter(pk=self.hr.pk).update(inside=True)
        self.set(self.handbook, 'public')
        said = self.save_from(OUTSIDE, '/downloads/HR/', **{f'f{self.handbook.pk}-in': ''})
        self.assertEqual(said['message'], refused)
        self.assertEqual(self.save_from(OUTSIDE, '/downloads/', **{f'o{self.hr.pk}-inside': ''})['message'],
                         '"HR" is in the network only: it can be let out of the network only from inside it. Nothing was changed.')
        self.assertTrue(self.save_from(INSIDE, '/downloads/HR/', **{f'f{self.handbook.pk}-in': ''})['ok'])
        hosting.save({'inside_gear': True})
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        said = self.client.post('/settings/', {'inside_gear': '', 'confirm-password': 'x'}, headers=FETCH, REMOTE_ADDR=OUTSIDE).json()
        self.assertFalse(said['ok'])
        self.assertIn('Devices & models files" is in the network only', said['message'])
        # (and the page does not offer it from there: the box is drawn disabled outside, as a file's is)
        box = lambda at: re.search(r'<input type="checkbox" name="inside_gear"[^>]*>', self.client.get('/settings/', REMOTE_ADDR=at).content.decode()).group(0)
        self.assertEqual((' disabled' in box(OUTSIDE), ' disabled' in box(INSIDE)), (True, False))


class DeletingTests(LinksBase):
    def test_a_manager_deletes_what_it_has_of_a_folder_and_the_admins_keep_theirs(self):
        forms = Folder.objects.create(name='Forms', parent=self.hr)
        leave = self.take('Leave.pdf', folder=forms)
        secret = self.take('Secret.pdf', folder=forms)
        self.set(secret, 'admins')
        Folder.objects.create(name='Old', parent=forms)
        _, keeper = self.role('Keepers', downloads='edit')
        self.client.force_login(keeper)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/HR/').content.decode()
        mark = re.search(rf'name="o{forms.pk}-remove" value="([^"]+)"', page).group(1)
        self.assertIn('Forms goes with what is in it: 1 file and 1 folder.', page)             # (what it has of it, and no more)
        with self.assertLogs(security.changes, 'INFO') as logged:
            said = self.save(keeper, '/downloads/HR/', **{f'o{forms.pk}-remove': mark})
        self.assertTrue(said['ok'], said)
        self.assertFalse(Download.objects.filter(pk=leave.pk).exists())
        self.assertTrue(Download.objects.filter(pk=secret.pk).exists())
        forms.refresh_from_db()
        self.assertEqual((forms.access, list(forms.folders.all())), ('admins', []))
        self.assertIn('it still holds files only admins see, kept for them, now admins only', ' '.join(logged.output))
        page = self.client.get('/downloads/HR/').content.decode()
        self.assertNotIn(f'o{forms.pk}-name', page)
        self.assertNotIn('href="/downloads/HR/Forms/"', page)


class SharedFolderTests(LinksBase):
    """A folder made public, or given a password, itself or by a folder over it: its link gives anyone a bare page of what
    it shares, and nothing of the rest of the app, nor of what is over it but the folder it is in, where that shares with
    them too."""

    def setUp(self):
        super().setUp()
        self.forms = Folder.objects.create(name='Forms', parent=self.hr, access='public')
        self.leave = self.take('Leave.pdf', folder=self.forms)
        self.salaries = self.take('Salaries.pdf', folder=self.forms)
        self.set(self.salaries, 'signed')
        self.keys = self.take('Keys.pdf', folder=self.forms)
        self.set(self.keys, 'password', 'roses-888')
        self.trips = Folder.objects.create(name='Trips', parent=self.forms)
        self.bus = self.take('Bus.pdf', folder=self.trips)
        self.board = Folder.objects.create(name='Board', parent=self.forms, access='signed')
        self.take('Minutes.pdf', folder=self.board)
        self.outsider()

    def text(self, r):
        return re.sub(r'<[^>]+>', ' ', r.content.decode())

    def test_its_page_lists_what_it_shares_and_nothing_else(self):
        r = self.client.get('/downloads/HR/Forms/', REMOTE_ADDR=OUTSIDE)
        page = r.content.decode()
        self.assertEqual((r.status_code, r['Cache-Control'], r['X-Robots-Tag']), (200, 'no-store', 'noindex, nofollow'))
        self.assertNotIn('class="topbar', page)
        self.assertIn('<h2>Forms</h2>', page)
        self.assertIn('1 folder · 2 files', page)                  # (what it shares: no count of the rest)
        self.assertTrue(f'href="{self.path(self.leave)}">Leave<wbr>.pdf</a>' in page and f'href="{self.path(self.leave)}?as=save"' in page)       # (its name opens it, its arrow saves it)
        self.assertIn('href="/downloads/HR/Forms/Trips/"', page)
        self.assertRegex(page, re.compile(r'Keys<wbr>\.pdf</a>.*?<span>Password</span>', re.S))          # (its own password: its mark, and it asks)
        for absent in ('Salaries', 'Board', 'Minutes', 'General'):
            self.assertNotIn(absent, page)
        self.assertNotIn('HR', self.text(r))                       # (nothing over it said: only in the addresses)
        self.assertTrue(self.gave(self.client.get(self.path(self.leave), REMOTE_ADDR=OUTSIDE), self.leave))
        self.assertIn('<h2>Trips</h2>', self.client.get('/downloads/HR/Forms/Trips/').content.decode())
        self.assertTrue(self.gave(self.client.get(self.path(self.bus)), self.bus))

    def test_a_folder_in_one_that_lets_them_in_too_leads_back_up_to_it_and_to_nothing_else(self):
        """A folder a level down from one that shares has a line back up to it, over its heading; of a folder over it that
        would not let them in (signed in, admins only, in the network to someone outside it) nothing is said, not even its
        name, and a folder shared by itself says nothing of where it is kept."""
        back = '<a class="layer" href="/downloads/HR/Forms/" title="Back to Forms">'
        trips = self.client.get('/downloads/HR/Forms/Trips/', REMOTE_ADDR=OUTSIDE).content.decode()
        self.assertIn(back, trips)
        self.assertLess(trips.index(back), trips.index('<h2>Trips</h2>'))          # (over its heading, as a line back up stands in the app)
        self.assertNotIn('HR', self.text(self.client.get('/downloads/HR/Forms/Trips/', REMOTE_ADDR=OUTSIDE)))           # (only the one over it, and only by its name)
        self.assertNotIn('class="layer" href', self.client.get('/downloads/HR/Forms/', REMOTE_ADDR=OUTSIDE).content.decode())       # (HR follows General's default: for its files, by their links)
        agendas = Folder.objects.create(name='Agendas', parent=self.board, access='public')          # (shared itself, in a folder for those signed in)
        self.take('Agenda.pdf', folder=agendas)
        page = self.client.get('/downloads/HR/Forms/Board/Agendas/', REMOTE_ADDR=OUTSIDE)
        self.assertContains(page, '<h2>Agendas</h2>')
        self.assertNotIn('Board', self.text(page))
        self.assertNotContains(page, 'class="layer" href')
        # Kept in the network, the folder over it leads back up only from inside: its page is nobody's from outside.
        Folder.objects.filter(pk=self.forms.pk).update(inside=True)
        Folder.objects.filter(pk=self.trips.pk).update(inside=False)
        outside, inside = (self.client.get('/downloads/HR/Forms/Trips/', REMOTE_ADDR=at).content.decode() for at in (OUTSIDE, INSIDE))
        self.assertIn('<h2>Trips</h2>', outside)
        self.assertNotIn('Forms', re.sub(r'<[^>]+>', ' ', outside))
        self.assertIn(back, inside)

    def test_whatever_it_does_not_share_is_the_login_page_as_what_is_not_there(self):
        refusals = [self.client.get(at, REMOTE_ADDR=OUTSIDE) for at in ('/downloads/HR/Forms/Board/', '/downloads/HR/Forms/Nothing/', '/downloads/HR/',
                                                                          '/downloads/HR/Forms/Salaries.pdf', '/downloads/HR/Forms/Board/Minutes.pdf')]
        self.assertEqual({(r.status_code, r['Location'].split('?')[0], r.content) for r in refusals}, {(302, '/accounts/login/', b'')})       # (HR: General's default is for its files)
        Folder.objects.filter(pk=self.forms.pk).update(inside=True)
        self.assertEqual(self.client.get('/downloads/HR/Forms/', REMOTE_ADDR=OUTSIDE).status_code, 302)
        self.assertEqual(self.client.get('/downloads/HR/Forms/', REMOTE_ADDR=INSIDE).status_code, 200)

    def test_with_a_password_it_is_asked_once_for_the_folder_and_what_is_in_it(self):
        Folder.objects.filter(pk=self.forms.pk).update(access='password', password=make_password('tulips-77'))
        with Clock() as clock:
            self.assertContains(self.client.get('/downloads/HR/Forms/'), '<b>Forms</b> needs a password.')
            self.assertContains(self.client.get(self.path(self.leave)), '<b>Leave.pdf</b> needs a password.')         # (one of its, by its own link)
            with self.assertLogs(security.logins, 'WARNING') as logged:
                self.assertContains(self.client.post('/downloads/HR/Forms/', {'password': 'wrong-one'}), 'Incorrect password.')
            self.assertEqual(logged.output, ['WARNING:geneseeer.login:Wrong password for the folder "Forms" (General / HR) from 127.0.0.1'])
            r = self.client.post('/downloads/HR/Forms/', {'password': 'tulips-77'})
            self.assertEqual((r.status_code, r['Location']), (303, '/downloads/HR/Forms/'))
            self.assertContains(self.client.get('/downloads/HR/Forms/'), '<h2>Forms</h2>')
            self.assertTrue(self.gave(self.client.get(self.path(self.leave)), self.leave))
            self.assertTrue(self.gave(self.client.get(self.path(self.bus)), self.bus))           # (and what is in its folders)
            self.assertContains(self.client.get(self.path(self.keys)), '<b>Keys.pdf</b> needs a password.')            # (its own: its own password)
            clock.on(links.GRANT + 1)
            self.assertContains(self.client.get('/downloads/HR/Forms/'), 'needs a password')
        self.client.cookies.clear()
        r = self.client.post(self.path(self.leave), {'password': 'tulips-77'})          # (typed at one of its files: that file, then)
        self.assertEqual((r.status_code, r['Location']), (303, self.path(self.leave)))

    def test_a_login_that_may_see_it_has_downloads_there(self):
        self.client.force_login(self.viewer)
        page = self.client.get('/downloads/HR/Forms/').content.decode()
        self.assertIn('class="topbar', page)
        self.assertIn('Salaries.pdf', page)
        self.assertIn('<span>Public</span>', page)                 # (marked, at its heading: not as the folder it is in)

    def test_the_owner_shares_a_folder_of_their_own_in_one_step(self):
        jane = self.email_login(self.jane)
        Role.objects.filter(key='email').update(own_files=True)
        videos = Folder.objects.create(name='Videos', person=self.jane)
        lesson = self.take('lesson.mp4', person=self.jane, folder=videos)
        self.client.force_login(jane)
        r = self.client.post(f'/api/folders/{videos.pk}/share/', headers=FETCH)
        self.assertEqual(r.json(), {'ok': True, 'said': 'Link copied. Anyone with the link can download everything in it that follows it.'})
        self.outsider()
        page = self.client.get(paths.folder_path(videos, paths.Known())).content.decode()
        self.assertIn('lesson.mp4', page)
        self.assertNotIn('Jane', page.split('<main')[1].split('href')[0])
        self.assertTrue(self.gave(self.client.get(self.path(lesson)), lesson))


class AddressForLinksTests(LinksBase):
    """Settings → Server's Address for links: an http or https address with nothing after its name, which Copy link puts
    before a file's or a folder's address; empty, the address the page is open at."""

    def test_it_is_an_origin_and_copy_link_puts_it_before_an_address(self):
        clean = lambda at: hosting.clean({**hosting.load(), 'link_address': at})['link_address']
        self.assertEqual((clean('HTTPS://Maps.Example.org/'), clean('http://10.0.0.5:8000'), clean('')), ('https://maps.example.org', 'http://10.0.0.5:8000', ''))
        for bad in ('maps.example.org', 'ftp://maps.example.org', 'https://maps.example.org/files', 'https://maps.example.org?x=1', 'https://me@maps.example.org',
                    'https://maps.example.org:0', 'https://maps example.org'):
            with self.assertRaises(ValueError, msg=bad):
                clean(bad)
        self.client.force_login(self.viewer)
        self.client.cookies[cookie('editing')] = '0'
        self.assertIn(f'data-copy="{self.path(self.handbook)}" data-link', self.client.get('/downloads/HR/').content.decode())
        hosting.save({'link_address': 'https://maps.example.org'})
        page = self.client.get('/downloads/HR/').content.decode()
        self.assertIn(f'data-copy="https://maps.example.org{self.path(self.handbook)}" data-link', page)
        self.client.force_login(self.it)
        self.assertIn('name="link_address" value="https://maps.example.org"', self.client.get('/settings/server/').content.decode())


    def test_nothing_but_an_origin_and_changing_it_takes_the_admins_password(self):
        clean = lambda at: hosting.clean({**hosting.load(), 'link_address': at})['link_address']
        for typed, kept in (('https://[::1]:8443', 'https://[::1]:8443'), ('https://[2001:DB8::1]/', 'https://[2001:db8::1]'), ('http://localhost:08000', 'http://localhost:8000'),
                            ('https://xn--80ak6aa92e.com', 'https://xn--80ak6aa92e.com'), ('https://maps-1.example.org', 'https://maps-1.example.org')):
            self.assertEqual(clean(typed), kept)
        for bad in ('https://evil.example\\.maps.example.org', 'https://maps.example.org\\', 'https://maps.example.org\\@evil.example', 'https://-maps.example.org',
                    'https://maps-.example.org', 'https://maps..example.org', 'https://maps.example.org.', 'https://10.0.0.300', 'https://1.2.3', 'https://[::1',
                    'https://[fe80::1%25eth0]', 'https://maps.example.org:65536', 'https://maps.example.org:', 'https://maps.example.org#x', 'https://maps.example.org;x',
                    'https://%6daps.example.org', 'https://ma\u212aps.example.org', 'https://b\u00fccher.example', 'javascript://maps.example.org', 'https://maps.example.org//'):
            with self.assertRaises(ValueError, msg=bad):
                clean(bad)
        self.client.force_login(self.it)
        save = lambda at, **more: ' '.join(str(m) for m in self.client.post('/settings/server/', {'action': 'settings_save', 'link_address': at, **more}, follow=True).context['messages'])
        self.assertIn('Address for links must be http:// or https://', save('https://evil.example\\.maps.example.org', **{'confirm-password': 'x'}))
        self.assertEqual(save('https://maps.example.org'), 'Enter your password to change the address for links.')
        self.assertEqual(hosting.load()['link_address'], '')
        # A name this server does not answer to would leave every link refused: it is among Extra names, or refused.
        self.assertIn('this server does not answer to maps.example.org', save('https://maps.example.org', **{'confirm-password': 'x'}))
        self.assertEqual(hosting.load()['link_address'], '')
        self.assertEqual(save('https://maps.example.org', hosts='maps.example.org', **{'confirm-password': 'x'}), 'Saved and applied.')
        self.assertEqual(save('HTTPS://Maps.Example.org/', hosts='maps.example.org'), 'No changes to save.')             # (the same address, typed otherwise: nothing asked)
        self.assertEqual(hosting.load()['link_address'], 'https://maps.example.org')
        self.assertIn('this server does not answer to maps.example.org', save('https://maps.example.org', hosts=''))      # (nor is the name taken away under it)


class RenamingTests(LinksBase):
    """A building's, a person's and a model's files have addresses under its name: renamed, where any of them, or a
    folder of it, can be opened by its link, the Save asks first, as a file's rename does."""

    def test_a_building_a_person_and_a_model_renamed_say_so_first(self):
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/settings/buildings/').content.decode()
        self.assertIn(f'<textarea name="b{self.north.pk}-name" rows="1" cols="12" aria-label="Name of {self.north.name}" maxlength="100" '
                      f'data-warns="1 file of {self.north.name}&#x27;s can be downloaded by its link: renamed, it has a new link, and the old one stops working."', page)
        self.assertIn('data-warns-title="Change links?"', page)
        self.set(self.trip, 'signed')
        self.assertNotIn(f'data-warns="1 file of {self.north.name}', self.client.get('/settings/buildings/').content.decode())
        self.set(self.notes, 'public')
        Folder.objects.create(name='Videos', person=self.jane, access='password', password=make_password('tulips-77'))
        said = "1 file and 1 folder of Jane Doe&#x27;s can be opened by their links: renamed, they have new links, and the old ones stop working."
        self.assertEqual(self.client.get(f'/people/{self.jane.pk}/').content.decode().count(f'data-warns="{said}"'), 2)       # (first name and last)
        self.assertEqual(self.client.get('/people/').content.decode().count(f'data-warns="{said}"'), 2)
        self.set(self.firmware, 'public')
        page = self.client.get(f'/inventory/models/{self.model.pk}/').content.decode()
        self.assertEqual(page.count('data-warns="1 file of Aruba AP-515&#x27;s can be downloaded by its link'), 2)            # (its name and its maker)
        self.client.cookies[cookie('editing')] = '0'
        self.assertNotIn('data-warns="', self.client.get('/settings/buildings/').content.decode())

    def test_a_namesake_added_or_gone_changes_the_others_links_and_the_save_says_so(self):
        """Two people of one name are each known by their id in addresses (paths.Known): the links to the first one's
        files change as the second comes, and again as they go, with nobody renamed. The Save said nothing of it."""
        from inventory.models import Person
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        self.set(self.notes, 'public')
        link = self.path(self.notes)
        said = lambda sent: unescape(' '.join(str(m) for m in self.client.post('/people/', sent, follow=True).context['messages']))
        self.assertIn("Jane Doe's files have new links, because another person has that name now: the old link to 1 file no longer works.", said({'new-first': 'Jane', 'new-last': 'Doe'}))
        self.assertEqual((self.path(self.notes), self.client.get(link).status_code), (f'/downloads/people/{self.jane.pk}/notes.pdf', 404))
        other = Person.objects.exclude(pk=self.jane.pk).get(last_name='Doe')
        self.assertIn("Jane Doe's files have new links, because nobody else has that name now: the old link to 1 file no longer works.", said({f'p{other.pk}-remove': 'on'}))
        self.assertEqual(self.path(self.notes), link)
        self.set(self.notes, 'signed')          # (no link opens anything of hers: nothing to say)
        self.assertNotIn('new links', said({'new-first': 'Jane', 'new-last': 'Doe'}))


class FolderAccessTests(LinksBase):
    """A folder's access, set where it stands (its row, its own level) by whoever manages its place, as a file's is."""

    def test_set_by_an_admin_any_and_by_a_manager_any_but_admins_only(self):
        said = self.save(self.it, '/downloads/', **{f'o{self.hr.pk}-access': 'password', f'o{self.hr.pk}-password': 'tulips'})
        self.assertEqual((said['ok'], said['message']), (False, 'The password for "HR" is too short: a folder\'s password needs at least 8 characters.'))
        said = self.save(self.it, '/downloads/', agree=True, **{f'o{self.hr.pk}-access': 'password', f'o{self.hr.pk}-password': 'tulips-77'})
        self.assertTrue(said['ok'], said)
        self.hr.refresh_from_db()
        self.assertEqual((self.hr.access, self.hr.password.startswith('md5$'), 'tulips' in self.hr.password), ('password', True, False))
        self.assertIn('Saved. Changed who can download the folder HR: Password.', [str(m) for m in self.client.get('/downloads/').context['messages']])
        _, keeper = self.role('Keepers', downloads='edit')
        said = self.save(keeper, '/downloads/', **{f'o{self.hr.pk}-access': 'admins'})
        self.assertEqual((said['ok'], said['message']), (False, 'Only an admin can make "HR" admins only.'))
        self.assertTrue(self.save(keeper, '/downloads/', **{f'o{self.hr.pk}-access': 'public', f'o{self.hr.pk}-inside': 'on'})['ok'])
        self.hr.refresh_from_db()
        self.assertEqual((self.hr.access, self.hr.inside, self.hr.password), ('public', True, ''))
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post('/downloads/', {f'o{self.hr.pk}-access': 'signed'}, headers=FETCH).status_code, 403)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        level = self.client.get('/downloads/HR/').content.decode()
        self.assertIn(f'<select name="o{self.hr.pk}-access"', level)
        self.assertIn(f'name="o{self.hr.pk}-inside" checked', level)

    def test_one_public_by_its_collections_default_says_what_is_public_and_who_opens_it(self):
        """Under its Public mark, a folder that follows General's default says that its files are public, each by its own
        link, and that the folder itself opens for those signed in: as one sentence, it read as a contradiction of its mark."""
        self.client.force_login(self.it)
        self.assertContains(self.client.get('/downloads/HR/'), '<small>Its files are public by their links. The folder itself opens for people signed in who can see it.')
        Folder.objects.filter(pk=self.hr.pk).update(inside=True)
        self.assertContains(self.client.get('/downloads/HR/', REMOTE_ADDR=INSIDE),
                            '<small>Its files are public by their links, inside the network. The folder itself opens for people signed in who can see it, from inside the network.')
        Folder.objects.filter(pk=self.hr.pk).update(access='public', inside=None)          # (made public itself: its link is a page of what it shares)
        self.assertContains(self.client.get('/downloads/HR/'), '<small>Anyone with the link can open it.')


class ClosedFolderTests(LinksBase):
    """An admins-only folder closes everything in it, whatever its own say (Rules): to everyone but an admin, by its link
    too, at any depth, for those not logged in, from inside the network or out, and for logins, whose 404 is not
    followed by what the link would give anyone. An admin is shown all of it as admins only, and offered nothing else."""

    def setUp(self):
        super().setUp()
        Folder.objects.filter(pk=self.hr.pk).update(access='public')           # (shared, over it: its page leaves it out)
        self.board = Folder.objects.create(name='Board', parent=self.hr, access='admins')
        self.minutes = self.take('Minutes.pdf', folder=self.board)
        self.set(self.minutes, 'public')                                       # (its own say: public)
        self.press = Folder.objects.create(name='Press', parent=self.board, access='public')
        self.release = self.take('Release.pdf', folder=self.press)            # (Press's say: public)
        self.archive = Folder.objects.create(name='Archive', parent=self.press, access='password', password=make_password('tulips-77'))
        self.old = self.take('Old.pdf', folder=self.archive)                  # (three down, under Archive's password)
        known = paths.Known()
        self.addresses = [self.path(f) for f in (self.minutes, self.release, self.old)] + [paths.folder_path(o, known) for o in (self.board, self.press, self.archive)]

    def test_its_links_give_nothing_to_anyone_not_logged_in(self):
        archive = paths.folder_path(self.archive, paths.Known())
        for at in (OUTSIDE, INSIDE):
            self.outsider()
            for path in self.addresses:
                r = self.client.get(path, REMOTE_ADDR=at)
                self.assertEqual((r.status_code, r.get('Location')), (302, self.ordinary(path)), (at, path))
            r = self.client.post(archive, {'password': 'tulips-77'}, REMOTE_ADDR=at)          # (its password opens nothing)
            self.assertEqual((r.status_code, r.get('Location')), (302, self.ordinary(archive)), at)
            self.assertFalse(self.gave(self.client.get(self.path(self.old), REMOTE_ADDR=at), self.old))
            page = self.client.get('/downloads/HR/', REMOTE_ADDR=at).content.decode()          # (HR's page: none of it)
            self.assertIn('Handbook.pdf', page)
            for gone in ('Board', 'Minutes', 'Press', 'Release', 'Archive', 'Old.pdf'):
                self.assertNotIn(gone, page, (at, gone))

    def test_nor_to_a_login_but_an_admin(self):
        self.client.force_login(self.viewer)
        for at in (INSIDE, OUTSIDE):
            for path in self.addresses:
                self.assertEqual(self.client.get(path, REMOTE_ADDR=at).status_code, 404, (at, path))
        self.assertEqual(downloads.shown(self.viewer).filter(pk__in=[self.minutes.pk, self.release.pk, self.old.pk]).count(), 0)
        self.client.force_login(self.it)
        self.assertTrue(self.gave(self.client.get(self.path(self.minutes)), self.minutes))
        self.assertEqual(self.client.get(paths.folder_path(self.press, paths.Known())).status_code, 200)

    def test_an_admin_is_shown_it_all_as_admins_only_and_offered_what_applies(self):
        rules = links.Rules()
        self.assertEqual([rules.of(x)[0] for x in (self.minutes, self.press, self.release, self.archive, self.old)], ['admins'] * 5)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/downloads/HR/Board/').content.decode()
        for said in (links.does('public', False), links.opens('public', False, True)):
            self.assertNotIn(said.replace("'", '&#x27;'), page)           # (what is in it is marked as Board is, admins only: no mark)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/HR/Board/').content.decode()
        box = re.search(rf'<select name="f{self.minutes.pk}-access"[^>]*>(.*?)</select>', page, re.S)[1]
        self.assertEqual(re.findall(r'>([^<]+)</option>', box), ['Default (Admins only)', 'Public', 'Password', 'Admins only'])        # (its own say kept in the box; a password, asked of admins)
        self.assertNotIn('data-open', box)
        said = self.save(self.it, '/downloads/HR/Board/', **{f'f{self.minutes.pk}-access': 'signed'})
        self.assertEqual((said['ok'], said['message']), (False, '"Minutes.pdf" is in an admins-only folder: everything in it is admins only, whatever its own access.'))
        self.assertTrue(self.save(self.it, '/downloads/HR/Board/', **{f'f{self.minutes.pk}-access': ''})['ok'])
        self.minutes.refresh_from_db()
        self.assertEqual(self.minutes.access, '')


    def test_admins_are_asked_a_password_there_all_the_same(self):
        # (The closing takes from everyone but the admins, never from them: a password of its own, or a folder's in it.)
        self.set(self.minutes, 'password', 'tulips-88')
        self.assertEqual([links.Rules().of(x)[::2] for x in (self.minutes, self.old, self.release)],
                         [('admins', ('file', self.minutes.pk)), ('admins', ('folder', self.archive.pk)), ('admins', None)])
        self.client.force_login(self.it)
        for f, password in ((self.minutes, 'tulips-88'), (self.old, 'tulips-77')):
            asked = self.client.get(self.path(f))
            self.assertEqual((asked.status_code, asked.streaming, 'name="password"' in asked.content.decode()), (200, False, True), f.filename)
            self.assertEqual(self.client.post(self.path(f), {'password': password}).status_code, 303)
            self.assertTrue(self.gave(self.client.get(self.path(f)), f), f.filename)
        self.assertTrue(self.gave(self.client.get(self.path(self.release)), self.release))          # (none asked there: as ever)
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/downloads/HR/Board/').content.decode()
        self.assertIn('title="Only admins can download it, with its password."', page)              # (its mark: the lock, and "· password")
        self.assertIn('<span>Admins only · password</span>', page)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.path(self.minutes)).status_code, 404)                 # (to anyone else, nothing still)


class OpeningTests(LinksBase):
    """Save asks first whenever a move or an access, of a file, a folder or a collection's default, opens by their links
    what was not open, saying how many, or lets out of the network what was open only in it (from inside it, as only
    from there it can be); sent again with what was asked, it goes through. What opens nothing is saved as ever."""

    def setUp(self):
        super().setUp()
        self.board = Folder.objects.create(name='Board', parent=self.hr, access='admins')
        self.minutes = self.take('Minutes.pdf', folder=self.board)
        self.set(self.minutes, 'public')                                        # (its own say: public, closed in Board)
        self.plan = self.take('Plan.pdf', folder=self.board)
        self.set(self.plan, 'signed')
        self.press = Folder.objects.create(name='Press', parent=self.board, access='public')
        self.release = self.take('Release.pdf', folder=self.press)

    def test_a_move_out_of_an_admins_only_folder(self):
        said = self.save(self.it, '/downloads/HR/Board/', **{f'f{self.minutes.pk}-in': 'HR'})
        self.assertEqual((said['ok'], said['title'], said['message']), (False, 'Change links?', 'This makes 1 file open to anyone with its link.'))
        self.assertEqual(Download.objects.get(pk=self.minutes.pk).folder, self.board)            # (nothing saved)
        self.assertFalse(self.save(self.it, '/downloads/HR/Board/', asked='a guess', **{f'f{self.minutes.pk}-in': 'HR'})['ok'])      # (only what was asked lets it through)
        self.assertTrue(self.save(self.it, '/downloads/HR/Board/', agree=True, **{f'f{self.minutes.pk}-in': 'HR'})['ok'])
        self.outsider()
        self.assertTrue(self.gave(self.client.get(self.path(Download.objects.get(pk=self.minutes.pk)), REMOTE_ADDR=OUTSIDE), self.minutes))
        self.assertTrue(self.save(self.it, '/downloads/HR/Board/', **{f'f{self.plan.pk}-in': 'HR'})['ok'])          # (one that opens nothing: saved, as ever)

    def test_what_was_asked_lets_through_that_save_alone(self):
        """The key of what was asked is the server's own: none worked out beforehand lets a save through, nor the key
        asked of one save another that opens the same, nor one login's another's."""
        move = {f'f{self.minutes.pk}-in': 'HR'}
        worked_out = hashlib.sha256(json.dumps([[[self.minutes.pk], []], [[], []]]).encode()).hexdigest()[:20]
        self.assertFalse(self.save(self.it, '/downloads/HR/Board/', asked=worked_out, **move)['ok'])
        key = self.save(self.it, '/downloads/HR/Board/', **move)['ask']
        more = {**move, f'f{self.plan.pk}-in': 'HR'}                              # (Plan as well: it opens nothing more)
        said = self.save(self.it, '/downloads/HR/Board/', asked=key, **more)
        self.assertEqual((said['ok'], said['message']), (False, 'This makes 1 file open to anyone with its link.'))     # (asked again)
        self.assertNotEqual(said['ask'], key)
        other = get_user_model().objects.create_user('it2', password='x', is_staff=True)               # (another admin)
        self.assertFalse(self.save(other, '/downloads/HR/Board/', asked=key, **move)['ok'])
        self.assertEqual(Download.objects.get(pk=self.minutes.pk).folder, self.board)             # (nothing saved yet)
        self.assertTrue(self.save(self.it, '/downloads/HR/Board/', asked=key, **move)['ok'])

    def test_an_admins_only_folder_set_back_to_its_default(self):
        said = self.save(self.it, '/downloads/HR/', **{f'o{self.board.pk}-access': ''})
        self.assertEqual(said['message'], 'This makes 2 files and 1 folder open to anyone with their links.')           # (Minutes, Release, and Press's page)
        self.assertTrue(self.save(self.it, '/downloads/HR/', agree=True, **{f'o{self.board.pk}-access': ''})['ok'])
        self.assertEqual(links.Rules().of(Folder.objects.get(pk=self.press.pk))[0], 'public')

    def test_what_opens_behind_a_password_is_said_so(self):
        """A password given is in the question: what opens is open to who has the link and the password, not the link alone."""
        said = self.save(self.it, '/downloads/HR/Board/', **{f'o{self.press.pk}-access': 'password', f'o{self.press.pk}-password': 'tulips-77', f'f{self.minutes.pk}-in': 'HR'})
        self.assertEqual(said['message'], 'This makes 1 file open to anyone with its link.')                    # (Press opens nothing while Board is admins only)
        box = {f'o{self.board.pk}-access': 'password', f'o{self.board.pk}-password': 'tulips-77'}
        said = self.save(self.it, '/downloads/HR/', **box)                        # (Minutes and Press say public themselves, and Release is in Press)
        self.assertEqual(said['message'], 'This makes 2 files and 1 folder open to anyone with their links, and 1 folder open to anyone with its link and password.')
        self.set(self.minutes, '')
        self.assertTrue(self.save(self.it, '/downloads/HR/Board/', **{f'o{self.press.pk}-access': ''})['ok'])
        said = self.save(self.it, '/downloads/HR/', **box)                        # (following Board, all of them ask for its password)
        self.assertEqual(said['message'], 'This makes 2 files and 2 folders open to anyone with their links and passwords.')
        Folder.objects.filter(pk=self.board.pk).update(inside=True)
        said = self.save(self.it, '/downloads/HR/', **box)
        self.assertEqual(said['message'], 'This makes 2 files and 2 folders open to anyone in the network with their links and passwords.')
        self.assertTrue(self.save(self.it, '/downloads/HR/', agree=True, **box)['ok'])
        self.assertEqual(links.Rules().of(Folder.objects.get(pk=self.board.pk))[:2], ('password', True))

    def test_opened_in_the_network_only_and_let_out_of_it(self):
        Folder.objects.filter(pk=self.hr.pk).update(inside=True)                 # (HR in the network only)
        said = self.save(self.it, '/downloads/HR/Board/', **{f'f{self.minutes.pk}-in': 'HR'})
        self.assertEqual(said['message'], 'This makes 1 file open to anyone in the network with its link.')
        self.assertTrue(self.save(self.it, '/downloads/HR/Board/', agree=True, **{f'f{self.minutes.pk}-in': 'HR'})['ok'])
        said = self.save(self.it, '/downloads/', **{f'o{self.hr.pk}-inside': ''})            # (from inside: let out)
        self.assertEqual(said['message'], 'This makes 2 files open to anyone with their links.')                  # (Handbook and Minutes)

    def test_a_default_that_opens_is_asked_before_the_password(self):
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        said = self.client.post('/settings/', {'access_own': 'public'}, headers=FETCH).json()
        self.assertEqual((said['ok'], said['message']), (False, 'This makes 1 file open to anyone with its link.'))          # (Jane's notes.pdf)
        asked = said['ask']
        said = self.client.post('/settings/', {'access_own': 'public', 'asked': asked}, headers=FETCH).json()
        self.assertTrue(said.get('password'), said)                               # (then the password, as ever)
        self.assertTrue(self.client.post('/settings/', {'access_own': 'public', 'asked': asked, 'confirm-password': 'x'}, headers=FETCH).json()['ok'])
        self.assertEqual(hosting.load()['access_own'], 'public')


class HiddenNamesTests(LinksBase):
    """What is not there for a login is not named to it by a refusal or a number: a name an admins-only file or folder
    has is refused naming nothing (two can't have one address), and a file added under it is numbered, saying nothing
    of why; a tag only they carry is, to it, no tag: not offered while tags are typed, not chosen by its number (each
    number tried is as one that does not exist), not changed."""
    QUIET = "That name can't be used here: choose another."

    def setUp(self):
        super().setUp()
        self.secret = self.take('Layoffs.xlsx', folder=self.hr)
        self.set(self.secret, 'admins')
        self.board = Folder.objects.create(name='Board', parent=self.hr, access='admins')
        self.agenda = self.take('Agenda.pdf', folder=self.board)
        self.set(self.agenda, 'public')                                       # (its own say: public, in a folder not there)
        self.tags = [Tag.objects.create(name=name) for name in ('Restructuring 2027', 'Board only', 'Agenda items')]
        self.secret.tags.add(self.tags[0])
        self.board.tags.add(self.tags[1])
        self.agenda.tags.add(self.tags[2])
        self.forms = Tag.objects.create(name='Forms')
        self.handbook.tags.add(self.forms)
        _, self.keeper = self.role('Keepers', downloads='edit')

    def test_a_name_it_has_is_refused_naming_nothing(self):
        plan = self.take('Plan.xlsx', folder=self.hr)
        drafts = Folder.objects.create(name='Drafts', parent=self.hr)
        for fields in ({f'f{plan.pk}-name': 'Layoffs'}, {'new-folder': 'board'}, {f'o{drafts.pk}-name': 'Board'}, {f'o{drafts.pk}-name': 'Layoffs.xlsx'},
                       {f't{self.forms.pk}-name': 'restructuring 2027'}):
            said = self.save(self.keeper, '/downloads/HR/', **fields)
            self.assertEqual((said['ok'], said['message']), (False, self.QUIET), fields)
        self.take('Notes.xlsx', folder=self.hr)
        said = self.save(self.keeper, '/downloads/HR/', **{f'f{plan.pk}-name': 'Notes'})          # (one it has: named, as ever)
        self.assertEqual(said['message'], 'There is already a file or folder named "Notes.xlsx" in HR.')
        said = self.save(self.it, '/downloads/HR/', **{f'f{plan.pk}-name': 'Layoffs'})             # (to an admin, all of it)
        self.assertEqual(said['message'], 'There is already a file or folder named "Layoffs.xlsx" in HR.')

    def test_a_file_added_under_it_is_numbered_saying_nothing_of_why(self):
        self.client.force_login(self.keeper)
        self.client.post('/downloads/HR/', {'new-file': [upload('Layoffs.xlsx', b'mine'), upload('Handbook.pdf', b'mine too')]}, headers=FETCH)
        said = ' '.join(str(m) for m in self.client.get('/downloads/HR/').context['messages'])
        self.assertEqual(sorted(Download.objects.filter(uploader=self.keeper).values_list('filename', flat=True)), ['Handbook (2).pdf', 'Layoffs (2).xlsx'])
        self.assertIn('"Handbook.pdf" was already in HR, so the new one is "Handbook (2).pdf".', said)           # (one it has: said)
        self.assertNotIn('Layoffs.xlsx', said)

    def test_a_tag_only_it_carries_is_not_offered_nor_changed(self):
        self.client.force_login(self.keeper)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/HR/').content.decode()
        self.assertIn('<option value="Forms">', page)
        for t in self.tags:
            self.assertNotIn(t.name, page)
        for fields in ({f't{self.tags[0].pk}-name': 'Mine now'}, {f't{self.tags[0].pk}-remove': 'on'}):
            said = self.save(self.keeper, '/downloads/HR/', **fields)
            self.assertEqual((said['ok'], said['message']), (False, 'A tag you changed was deleted after this page was opened. Reload the page, then make your other changes again.'))
        self.assertEqual(list(self.secret.tags.all()), [self.tags[0]])
        self.client.force_login(self.it)
        page = self.client.get('/downloads/HR/').content.decode()
        self.assertTrue(all(f'<option value="{t.name}">' in page for t in self.tags))                # (an admin: every one)

    def test_nor_chosen_by_its_number(self):
        top = Tag.objects.order_by('-pk')[0].pk
        self.client.force_login(self.viewer)
        self.client.cookies[cookie('editing')] = '0'

        def page(at, n):
            said = self.client.get(f'{at}?tag={n}').content.decode()
            return re.sub(r'csrfmiddlewaretoken" value="[^"]+"', '', said).replace(f'tag={n}', 'tag=?').replace(f'tag:{n}', 'tag:?')
        for at in ('/downloads/', '/downloads/HR/'):
            nothing = page(at, top + 1)
            self.assertEqual([n for n in range(1, top + 1) if page(at, n) != nothing], [self.forms.pk], at)          # (every number: only the one it has is a tag)
        for n in (self.tags[0].pk, top + 1):            # (a save sent from the page with it chosen: let go of, as one not there)
            said = self.save(self.keeper, '/downloads/HR/', open=f'/downloads/HR/?tag={n}')
            self.assertEqual(said, {'ok': True, 'at': '/downloads/HR/'}, n)


class GuestsTests(LinksBase):
    """Where guests are let in and have Downloads, what is public is theirs to look through, and so anyone's: the
    address of a page of Downloads that a guest has lets someone not logged in into it, as the guest (links.as_guest).
    A guest has the folders that are public all the way up, and the files there that are public or ask a password of
    their own; never what is for people signed in, by any way; from outside the network, nothing kept in it. What is
    not there for a guest is opened by its link as before, and an address with nothing for one says nothing."""

    def setUp(self):
        super().setUp()
        self.guest = access.set_guest(True)
        Role.objects.filter(key='guest').update(downloads='view')
        self.forms = Folder.objects.create(name='Forms', parent=self.hr)
        self.leave = self.take('Leave.pdf', folder=self.forms)
        self.outsider()

    def who(self):
        """The login this browser is in as; None: nobody. (Read from what the browser keeps: asking the test client for
        its session would make it one.)"""
        kept = self.client.cookies.get(settings.SESSION_COOKIE_NAME)
        pk = SessionStore(session_key=kept.value).get('_auth_user_id') if kept and kept.value else None
        return get_user_model().objects.get(pk=pk).username if pk else None

    def fresh(self):
        """Another browser, with nothing kept and nobody logged in; what the one before was given stays kept, as a
        session does."""
        self.client = self.client_class()

    def listed(self, address, where=OUTSIDE):
        """What a page of Downloads lists, to whoever this browser is: (its folders, its files), by name."""
        r = self.client.get(address, REMOTE_ADDR=where)
        self.assertEqual(r.status_code, 200, address)
        return sorted(o.name for o in r.context['folder_rows']), sorted(f.filename for f in r.context['rows'])

    def nobody_in(self, address, how='get', where=OUTSIDE):
        """Asked by someone not logged in, the address sends them to log in, as an address of nothing does, and lets
        nobody in: no session is kept for it."""
        self.fresh()
        kept = Session.objects.count()
        r = getattr(self.client, how)(address, REMOTE_ADDR=where)
        self.assertRedirects(r, self.ordinary(address), fetch_redirect_response=False, msg_prefix=address)
        self.assertEqual((self.who(), Session.objects.count()), (None, kept), address)

    def test_the_address_of_a_page_a_guest_has_lets_someone_not_logged_in_into_it_as_the_guest(self):
        with self.assertLogs(security.logins, 'INFO') as logged:
            r = self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE)
        self.assertEqual((r.status_code, self.who()), (200, 'guest'))
        self.assertIn('guest', logged.output[-1])                       # (said in the activity log, as the button's are)
        page = r.content.decode()
        self.assertIn('class="topbar', page)                            # (Downloads itself, as a guest has it: its bar, its panel)
        self.assertIn('You are browsing as a <b>guest</b>.', page)
        self.assertEqual((sorted(o.name for o in r.context['folder_rows']), sorted(f.filename for f in r.context['rows'])), (['Forms'], ['Handbook.pdf']))
        self.assertEqual(self.listed('/downloads/HR/Forms/'), ([], ['Leave.pdf']))          # (and from then on a guest, in the session it was given)
        self.assertEqual(Session.objects.count(), 1)
        for address in ('/downloads/', '/downloads/HR/Forms/', '/downloads/HR/?file=Handbook.pdf', '/downloads/?q=leave', '/downloads/buildings/'):
            self.fresh()
            r = self.client.get(address, REMOTE_ADDR=OUTSIDE)
            self.assertEqual((r.status_code, self.who()), (200, 'guest'), address)

    def test_guest_access_off_or_guests_without_downloads_and_a_folders_address_is_as_it_was(self):
        Folder.objects.filter(pk=self.forms.pk).update(access='public')          # (made public itself: its link is a page of what it shares)
        for off in (lambda: Role.objects.filter(key='guest').update(downloads=''), lambda: access.set_guest(False)):
            off()
            self.nobody_in('/downloads/HR/')
            self.nobody_in('/downloads/')
            self.fresh()
            r = self.client.get('/downloads/HR/Forms/', REMOTE_ADDR=OUTSIDE)
            self.assertEqual((r.status_code, self.who()), (200, None))
            self.assertNotIn('class="topbar', r.content.decode())
            self.assertContains(r, 'Leave.pdf')

    def test_an_address_with_nothing_for_a_guest_lets_nobody_in_and_says_no_more_than_one_of_nothing(self):
        Folder.objects.filter(pk=self.forms.pk).update(access='signed')
        self.set(self.handbook, 'signed')
        known = paths.Known()
        for address in ('/downloads/HR/Forms/', '/downloads/HR/Nothing/', '/downloads/Nothing/', self.path(self.handbook), '/downloads/HR/Nothing.pdf',
                        paths.place_path('building', self.annex.pk, known), paths.place_path('person', self.jane.pk, known), '/downloads/models/',
                        paths.place_path('device', self.ap1.pk, known), '/downloads/people/'):
            self.nobody_in(address)
        self.nobody_in('/downloads/HR/', 'head')                         # (only a page asked for brings a session about)
        self.nobody_in('/downloads/HR/', 'post')
        self.fresh()
        self.assertEqual((self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).status_code, self.who()), (200, 'guest'))

    def test_only_a_page_the_browser_goes_to_lets_someone_in_never_a_pages_own_script_or_a_picture(self):
        """A login whose session has run out, its page asking for its list again (ui.js: a script's fetch, which the
        browser says), is sent to log in again as before, which the page then says: it is not made the guest without a
        word. A picture or a frame another page asks for lets nobody in either. A browser that does not say what it
        asks for is taken as going to the page."""
        script = {'Sec-Fetch-Mode': 'cors', 'Sec-Fetch-Dest': 'empty'}
        _, keeper = self.role('Keepers', downloads='view')
        self.client.force_login(keeper)
        Session.objects.all().delete()                                  # (its session has run out)
        r = self.client.get('/downloads/HR/', headers=script, REMOTE_ADDR=OUTSIDE)
        self.assertRedirects(r, self.ordinary('/downloads/HR/'), fetch_redirect_response=False)
        self.assertEqual((self.who(), Session.objects.count()), (None, 0))
        for said in (script, {'Sec-Fetch-Mode': 'no-cors', 'Sec-Fetch-Dest': 'image'}, {'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'iframe'},
                     {'Sec-Fetch-Mode': 'same-origin', 'Sec-Fetch-Dest': 'document'}):
            self.fresh()
            r = self.client.get('/downloads/HR/', headers=said, REMOTE_ADDR=OUTSIDE)
            self.assertRedirects(r, self.ordinary('/downloads/HR/'), fetch_redirect_response=False, msg_prefix=str(said))
            self.assertEqual((self.who(), Session.objects.count()), (None, 0), said)
        for said in ({'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'document'}, {}):
            self.fresh()
            self.assertEqual((self.client.get('/downloads/HR/', headers=said, REMOTE_ADDR=OUTSIDE).status_code, self.who()), (200, 'guest'), said)

    def test_a_guest_deletes_nothing_even_where_a_copy_holds_manage_for_guests(self):
        """Anyone can be the guest, who has no files of its own: it never manages files, whatever the Guest preset
        holds (access.can). In by a folder's link, it is offered nothing to delete, and a delete sent is refused."""
        Role.objects.filter(key='guest').update(downloads='edit')
        self.assertEqual((self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).status_code, self.who()), (200, 'guest'))          # (in by the folder's link)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).content.decode()
        self.assertNotIn(f'name="o{self.forms.pk}-remove"', page)
        self.client.post('/downloads/HR/', {f'o{self.forms.pk}-remove': 'x'}, headers=FETCH, REMOTE_ADDR=OUTSIDE)
        self.assertTrue(Folder.objects.filter(pk=self.forms.pk).exists())

    def test_a_files_own_address_downloads_it_as_before_and_lets_nobody_in(self):
        r = self.client.get(self.path(self.handbook), REMOTE_ADDR=OUTSIDE)
        self.assertTrue(self.gave(r, self.handbook))
        self.assertEqual((self.who(), Session.objects.count()), (None, 0))

    def test_an_address_put_right_is_sent_on_without_a_login_and_only_where_a_guest_has_it(self):
        r = self.client.get('/downloads/hr/', REMOTE_ADDR=OUTSIDE)                # (the folder's one address is as it is written)
        self.assertRedirects(r, '/downloads/HR/', fetch_redirect_response=False)
        self.assertEqual((self.who(), Session.objects.count()), (None, 0))
        Folder.objects.filter(pk=self.hr.pk).update(access='signed')
        self.nobody_in('/downloads/hr/')
        Role.objects.filter(key='guest').update(downloads='', device_files='view')          # (guests without General: Downloads itself is their first collection)
        self.fresh()
        self.assertRedirects(self.client.get('/downloads/', REMOTE_ADDR=OUTSIDE), '/downloads/models/', fetch_redirect_response=False)
        self.assertIsNone(self.who())
        self.assertEqual((self.client.get('/downloads/models/', REMOTE_ADDR=OUTSIDE).status_code, self.who()), (200, 'guest'))

    def test_a_guest_has_the_folders_public_all_the_way_up_and_never_what_is_for_people_signed_in(self):
        staff = self.take('Staff.pdf', folder=self.hr)
        self.set(staff, 'signed')
        pin = self.take('Pin.pdf', folder=self.hr)
        self.set(pin, 'password', 'roses-888')
        private = Folder.objects.create(name='Private', access='signed')
        opened = self.take('Open.pdf', folder=private)
        self.set(opened, 'public')
        shared = Folder.objects.create(name='Shared', parent=private, access='public')
        self.take('In.pdf', folder=shared)
        locked = Folder.objects.create(name='Locked', access='password', password=make_password('tulips-77'))
        self.take('Key.pdf', folder=locked)
        tag = Tag.objects.create(name='Payroll')
        staff.tags.add(tag)
        self.assertEqual(self.listed('/downloads/'), (['HR'], []))              # (let in by the address, and a guest from here on)
        self.assertEqual(self.who(), 'guest')
        self.assertEqual(self.listed('/downloads/HR/'), (['Forms'], ['Handbook.pdf', 'Pin.pdf']))
        self.assertEqual(self.listed('/downloads/?q=pdf'), ([], ['Handbook.pdf', 'Leave.pdf', 'Pin.pdf']))          # (found: no more than is listed)
        self.assertEqual(sorted(r['name'] for r in self.client.get('/api/search/?q=pdf').json()['results'] if r['kind'] == 'file'),
                         ['Handbook.pdf', 'Leave.pdf', 'Pin.pdf', 'Trip.pdf'])          # (the bar's search: the building's too, and never the hidden one's)
        top = self.client.get('/downloads/', REMOTE_ADDR=OUTSIDE).content.decode()
        for name in ('Private', 'Shared', 'Locked', 'Staff.pdf', 'Open.pdf', 'In.pdf', 'Key.pdf', 'Payroll'):
            self.assertNotIn(name, top)
        # What is not there for a guest: nothing at its address, as at one of nothing, and its page offers to log in.
        nothing = self.client.get('/downloads/Nothing/', REMOTE_ADDR=OUTSIDE)
        for address in ('/downloads/Private/', self.path(staff), '/downloads/HR/?file=Staff.pdf'):
            r = self.client.get(address, REMOTE_ADDR=OUTSIDE)
            if address.startswith('/downloads/HR/?'):               # (a file's own page is its folder's: the folder, without it)
                self.assertEqual((r.status_code, 'Staff.pdf' in r.content.decode().replace('file=Staff.pdf', '').replace('file%3DStaff.pdf', '')), (200, False))
                continue
            self.assertEqual(r.status_code, 404, address)
            # (The same page, to the letter, but for the address asked, which Log in comes back to, and each form's token.)
            said = lambda r, at: re.sub(r'name="csrfmiddlewaretoken" value="\w+"', '', r.content.decode().replace(f'/accounts/login/?next={quote(at, safe="/")}', ''))
            self.assertEqual(said(r, address), said(nothing, '/downloads/Nothing/'), address)
        self.assertContains(nothing, 'There is nothing at this address for a guest. It may need an account, or have been deleted or moved.', status_code=404)
        # What a link gave anyone, it gives still: a public file in a folder that is not, a public folder in one, a folder with a password.
        self.assertTrue(self.gave(self.client.get(self.path(opened), REMOTE_ADDR=OUTSIDE), opened))
        bare = self.client.get('/downloads/Private/Shared/', REMOTE_ADDR=OUTSIDE)
        self.assertEqual((bare.status_code, 'class="topbar' in bare.content.decode(), 'In.pdf' in bare.content.decode()), (200, False, True))
        asks = self.client.get('/downloads/Locked/', REMOTE_ADDR=OUTSIDE)
        self.assertEqual((asks.status_code, 'name="password"' in asks.content.decode(), 'Key.pdf' in asks.content.decode()), (200, True, False))
        self.assertContains(self.client.get(self.path(pin), REMOTE_ADDR=OUTSIDE), 'name="password"')           # (its own password, asked of a guest as of anyone)
        # Someone signed in has what is for people signed in, as before; so does an account given the guest's permissions, which is signed in.
        local = get_user_model().objects.create_user('frontdesk', password='x')
        Account.objects.create(user=local, role=Role.objects.get(key='guest'))
        self.staff_may(downloads='view')
        for user in (self.viewer, local):
            self.client.force_login(user)
            self.assertEqual(self.listed('/downloads/'), (['HR', 'Locked', 'Private'], []), user.username)
            self.assertEqual(self.listed('/downloads/HR/'), (['Forms'], ['Handbook.pdf', 'Pin.pdf', 'Staff.pdf']), user.username)
            self.assertEqual(self.listed('/downloads/Private/'), (['Shared'], ['Open.pdf']), user.username)

    def test_one_in_hand_is_there_for_a_guest_exactly_where_the_lists_have_it(self):
        """What is said of a file or a folder in hand (Sight.shows) is what the filters say of the lists (files_q,
        hidden_folders), one by one: for the guest from inside the network, and from outside it."""
        staff = self.take('Staff.pdf', folder=self.hr)
        self.set(staff, 'signed')
        pin = self.take('Pin.pdf', folder=self.hr)
        self.set(pin, 'password', 'roses-888')
        private = Folder.objects.create(name='Private', access='signed')
        self.set(self.take('Open.pdf', folder=private), 'public')
        self.take('In.pdf', folder=Folder.objects.create(name='Shared', parent=private, access='public'))
        self.take('Key.pdf', folder=Folder.objects.create(name='Locked', access='password', password=make_password('tulips-77')))
        self.take('Bell.pdf', folder=Folder.objects.create(name='Schedules', inside=True))
        self.set(self.take('Memo.pdf'), '', inside=True)
        self.set(self.take('Away.pdf', folder=Folder.objects.create(name='Sent', parent=Folder.objects.get(name='Schedules'), inside=False)), '', inside=False)
        everywhere = {'Handbook.pdf', 'Leave.pdf', 'Pin.pdf', 'Trip.pdf', 'Vault.pdf'}             # (as far as access goes: whose place a guest has is another question, downloads.sees)
        for here, files, folders in ((False, everywhere, {'HR', 'Forms'}), (True, everywhere | {'Bell.pdf', 'Memo.pdf', 'Away.pdf'}, {'HR', 'Forms', 'Schedules', 'Sent'})):
            seeing = links.Sight(self.guest, here)
            listed = set(Download.objects.filter(seeing.files_q).values_list('filename', flat=True))
            self.assertEqual((listed, {o.name for o in Folder.objects.exclude(pk__in=seeing.hidden_folders)}), (files, folders), here)
            for f in Download.objects.all():
                self.assertEqual(seeing.shows(f), f.filename in listed, (f.filename, here))
            for o in Folder.objects.all():
                self.assertEqual(seeing.shows(o), o.name in folders, (o.name, here))

    def test_what_is_not_a_guests_is_answered_as_nothing_is_to_the_question_asked_of_the_database(self):
        """Where guests have Downloads as where they do not, someone not logged in learns nothing of what is kept: a
        file or a folder that is not a guest's gets the answer an address of nothing gets, to the header, and asks
        the database the same questions, however deep the address goes on. And so for a guest, who is anyone."""
        staff = self.take('Staff.pdf', folder=self.hr)
        self.set(staff, 'signed')
        private = Folder.objects.create(name='Private', access='signed')
        Folder.objects.create(name='Deeper', parent=private)
        self.take('Minutes.pdf', folder=private)
        self.take('Key.pdf', folder=Folder.objects.create(name='Locked', parent=self.hr, access='signed'))
        known = paths.Known()
        pairs = (('/downloads/Private/', '/downloads/Nothing/'), ('/downloads/Private/Deeper/', '/downloads/Nothing/Deeper/'),
                 ('/downloads/Private/Deeper/More/Still/', '/downloads/Nothing/Deeper/More/Still/'), ('/downloads/Private/Minutes.pdf', '/downloads/Nothing/Minutes.pdf'),
                 ('/downloads/Private/Deeper/x.pdf', '/downloads/Nothing/Deeper/x.pdf'), (self.path(staff), '/downloads/HR/Nothing.pdf'),
                 ('/downloads/HR/Locked/Key.pdf', '/downloads/HR/Nothing/Key.pdf'), ('/downloads/HR/Locked/', '/downloads/HR/Nothing/'),
                 (paths.place_path('building', self.annex.pk, known), '/downloads/buildings/Nowhere/'), (self.path(self.notes), '/downloads/people/No%20One/notes.pdf'),
                 (self.path(self.config), '/downloads/devices/99999/config.txt'))

        def answered(path):             # (the answer, where it leads aside, and what the database is asked, its numbers and names aside)
            with CaptureQueriesContext(connection) as said:
                r = self.client.get(path, REMOTE_ADDR=OUTSIDE)
            return r.status_code, sorted((k, v) for k, v in r.headers.items() if k != 'Location'), [re.sub(r"'[^']*'|\b\d+\b|%s", '?', q['sql']) for q in said]
        for not_theirs, nothing in pairs:
            self.fresh()
            one = answered(not_theirs)
            self.fresh()
            self.assertEqual(one, answered(nothing), not_theirs)
            self.assertEqual((one[0], Session.objects.count()), (302, 0), not_theirs)
        self.assertEqual((self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).status_code, self.who()), (200, 'guest'))
        for not_theirs, nothing in pairs:
            one = answered(not_theirs)
            self.assertEqual((one[0], one[2]), (404, answered(nothing)[2]), not_theirs)

    def test_a_file_is_its_links_to_give_and_never_the_way_in(self):
        """A file's own address is answered by its link or not at all: should the page and the link ever differ over
        one, nobody is let in for it."""
        with mock.patch('inventory.links.linked', return_value=None):
            self.nobody_in(self.path(self.handbook))

    def test_in_a_collection_signed_in_by_default_a_guest_has_only_what_is_made_public(self):
        hosting.save({'access_general': 'signed'})
        out = Folder.objects.create(name='Out', access='public')
        self.take('Flyer.pdf', folder=out)
        deep = Folder.objects.create(name='Deep', parent=self.hr, access='public')          # (public, in a folder that follows the default: by its link alone)
        self.take('Down.pdf', folder=deep)
        notice = self.take('Notice.pdf')
        self.set(notice, 'public')
        for address in ('/downloads/HR/', '/downloads/HR/Forms/'):
            self.nobody_in(address)
        self.fresh()
        self.assertEqual(self.listed('/downloads/'), (['Out'], ['Notice.pdf']))
        self.assertEqual(self.listed('/downloads/Out/'), ([], ['Flyer.pdf']))
        self.assertEqual(self.listed('/downloads/?q=pdf'), ([], ['Flyer.pdf', 'Notice.pdf']))
        self.assertEqual(self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).status_code, 404)
        bare = self.client.get('/downloads/HR/Deep/', REMOTE_ADDR=OUTSIDE)
        self.assertEqual((bare.status_code, 'class="topbar' in bare.content.decode(), 'Down.pdf' in bare.content.decode()), (200, False, True))

    def test_from_outside_the_network_a_guest_has_nothing_that_is_kept_in_it(self):
        Folder.objects.filter(pk=self.hr.pk).update(inside=True)
        memo = self.take('Memo.pdf')
        self.set(memo, '', inside=True)
        self.take('Flyer.pdf')
        self.nobody_in('/downloads/HR/')
        self.nobody_in('/downloads/HR/Forms/')
        self.fresh()
        self.assertEqual(self.listed('/downloads/'), ([], ['Flyer.pdf']))            # (not even as what is not available there: nothing, to anyone outside)
        self.assertEqual(self.listed('/downloads/?q=pdf'), ([], ['Flyer.pdf']))
        self.assertEqual([self.client.get(address, REMOTE_ADDR=OUTSIDE).status_code for address in ('/downloads/HR/', self.path(memo), self.path(self.handbook))], [404, 404, 404])
        self.assertEqual(self.listed('/downloads/', INSIDE), (['HR'], ['Flyer.pdf', 'Memo.pdf']))          # (the same guest, from inside it)
        self.assertEqual(self.listed('/downloads/HR/Forms/', INSIDE), ([], ['Leave.pdf']))
        self.assertTrue(self.gave(self.client.get(self.path(memo), REMOTE_ADDR=INSIDE), memo))
        self.fresh()
        self.assertEqual((self.client.get('/downloads/HR/', REMOTE_ADDR=INSIDE).status_code, self.who()), (200, 'guest'))

    def test_coming_in_by_an_address_is_counted_with_the_login_pages_button(self):
        hosting.save({'throttle_tries': 3})                      # (thirty guests from one address within the pause)
        with Clock() as clock:
            for n in range(30):
                self.fresh()
                how = (lambda: self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE)) if n % 2 else (lambda: self.client.post('/accounts/login/', {'guest': '1'}, REMOTE_ADDR=OUTSIDE))
                how()
                self.assertEqual(self.who(), 'guest', n)
            self.assertEqual(Session.objects.count(), 30)
            self.nobody_in('/downloads/HR/')                      # (as it was answered before guests came in so: sent to log in)
            self.fresh()
            self.assertContains(self.client.post('/accounts/login/', {'guest': '1'}, REMOTE_ADDR=OUTSIDE), 'Too many failed attempts')
            self.assertTrue(self.gave(self.client.get(self.path(self.handbook), REMOTE_ADDR=OUTSIDE), self.handbook))          # (a file's link costs no session, and is counted with none)
            self.assertEqual((self.client.get('/downloads/HR/', REMOTE_ADDR='203.0.113.77').status_code, self.who()), (200, 'guest'))          # (another address has its own)
            clock.on(10 * 60 + 1)
            self.fresh()
            self.assertEqual((self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE).status_code, self.who()), (200, 'guest'))

    def test_copy_link_says_of_a_folder_what_its_address_does_for_someone_not_logged_in(self):
        anyone = '<small>Anyone with the link can open this folder and download what is public in it.'
        as_before = '<small>Its files are public by their links. The folder itself opens for people signed in who can see it.'
        private = Folder.objects.create(name='Private', access='signed')
        shared = Folder.objects.create(name='Shared', parent=private, access='public')
        locked = Folder.objects.create(name='Locked', access='password', password=make_password('tulips-77'))
        plans = Folder.objects.create(name='Plans', building=self.north)
        self.take('Plan.pdf', folder=plans, building=self.north)
        hidden = Folder.objects.create(name='Vaults', building=self.annex)
        self.take('Door.pdf', folder=hidden, building=self.annex)
        self.client.force_login(self.it)
        level = lambda o: self.client.get(paths.folder_path(Folder.objects.get(pk=o.pk), paths.Known()), REMOTE_ADDR=INSIDE)
        for o in (self.hr, self.forms, plans):
            self.assertContains(level(o), anyone, msg_prefix=o.name)
        self.assertContains(level(private), '<small>People signed in who can see it can open it.')
        self.assertContains(level(shared), '<small>Anyone with the link can open it.')              # (a page of what it shares, as before: its link's alone)
        self.assertContains(level(locked), '<small>Anyone with the link and its password can open it.')
        self.assertContains(level(hidden), '<small>Its files are public by their links. The folder itself opens for people signed in who can see it.')          # (a hidden building's: no guest is shown it)
        Folder.objects.filter(pk=self.hr.pk).update(inside=True)
        self.assertContains(level(self.hr), '<small>Anyone in the network with the link can open this folder and download what is public in it.')
        self.assertContains(level(self.forms), '<small>Anyone in the network with the link can open this folder and download what is public in it.')
        Folder.objects.filter(pk=self.hr.pk).update(inside=None)
        Role.objects.filter(key='guest').update(downloads='')
        self.assertContains(level(self.forms), as_before)
        Role.objects.filter(key='guest').update(downloads='view')
        access.set_guest(False)
        self.assertContains(level(self.forms), as_before)

    def test_a_guest_logs_in_from_where_it_is_and_comes_back_there(self):
        Folder.objects.filter(pk=self.forms.pk).update(access='signed')
        page = self.client.get('/downloads/HR/?sort=name', REMOTE_ADDR=OUTSIDE).content.decode()
        self.assertEqual(self.who(), 'guest')
        back = '/accounts/login/?next=/downloads/HR/%3Fsort%3Dname'
        self.assertIn(f'<input type="hidden" name="next" value="{back}">', page)             # (the bar's Log in, in the account's menu)
        r = self.client.get('/downloads/HR/Forms/', REMOTE_ADDR=OUTSIDE)                    # (for people signed in: nothing, to a guest, and the way to log in for it)
        self.assertEqual(r.status_code, 404)
        there = '/accounts/login/?next=/downloads/HR/Forms/'
        self.assertIn(f'<input type="hidden" name="next" value="{there}">\n      <button type="submit" class="primary">', r.content.decode())
        self.assertRedirects(self.client.post('/accounts/logout/', {'next': there}, REMOTE_ADDR=OUTSIDE), there, fetch_redirect_response=False)
        self.assertIsNone(self.who())
        self.staff_may(downloads='view')
        r = self.client.post(there, {'username': 'staff', 'password': 'x'}, REMOTE_ADDR=OUTSIDE)
        self.assertRedirects(r, '/downloads/HR/Forms/', fetch_redirect_response=False)
        self.assertEqual((self.who(), self.listed('/downloads/HR/Forms/')), ('staff', ([], ['Leave.pdf'])))

    def test_a_folders_page_by_its_link_offers_log_in_to_someone_not_logged_in_and_to_a_guest(self):
        private = Folder.objects.create(name='Private', access='signed')
        shared = Folder.objects.create(name='Shared', parent=private, access='public')
        f = self.take('In.pdf', folder=shared)
        downloads.take(picture('Photo.png'), self.it, folder=shared)
        to = '/accounts/login/?next=/downloads/Private/Shared/'
        bare = self.client.get('/downloads/Private/Shared/', REMOTE_ADDR=OUTSIDE).content.decode()
        self.assertIn(f'<a class="btn small" href="{to}">', bare)
        self.assertIn('Photo.png?as=thumb', bare)
        self.assertEqual(self.client.get('/downloads/Private/Shared/Photo.png?as=thumb', REMOTE_ADDR=OUTSIDE).status_code, 200)
        self.assertIn(f'<small>{f.size} bytes · {date_format(timezone.localtime(f.added), "M j, Y")}</small>', bare.replace('\xa0', ' '))
        self.client.get('/downloads/HR/', REMOTE_ADDR=OUTSIDE)
        self.assertEqual(self.who(), 'guest')
        bare = self.client.get('/downloads/Private/Shared/', REMOTE_ADDR=OUTSIDE).content.decode()
        self.assertIn(f'<input type="hidden" name="next" value="{to}"><button type="submit" class="small">', bare)          # (a guest is logged out on the way)
        self.assertNotIn('class="topbar', bare)
        self.assertIn('Photo.png?as=thumb', bare)                # (the page a link gives is the same to a guest as to anyone: a picture's own small one too)
        self.assertEqual(self.client.get('/downloads/Private/Shared/Photo.png?as=thumb', REMOTE_ADDR=OUTSIDE).status_code, 200)
        self.client.force_login(self.role('Clerks', map='view')[1])                 # (a login without Downloads has the page by its link too: it is logged in already)
        bare = self.client.get('/downloads/Private/Shared/', REMOTE_ADDR=OUTSIDE).content.decode()
        self.assertEqual(('In.pdf' in bare, 'Log in' in bare), (True, False))

