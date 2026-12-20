"""Where files are kept (models.Place): the general files, a building's, a person's, a local account's own, a model's
and a device's; the folders and tags of the first four; the names a file or a folder may have; each one's address,
which is a path (inventory/paths.py), and what an address is read back as; and who may have, and change, each
place's files (downloads.sees, manages)."""
import re
import unicodedata
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404

from inventory import access, downloads, models, paths
from inventory.models import DEPTH, Account, Building, Device, Download, Floor, Folder, Person, Place, Product, Role, Room, Tag, same
from .base import Base, cookie
from .test_public_links import OPENED

FETCH = {'X-Requested-With': 'fetch'}


def upload(name='notes.txt', body=b'some bytes'):
    return SimpleUploadedFile(name, body, content_type='application/octet-stream')


def counted(asked, most=50):
    """What asks whether a name is taken, asked at most so often: past that, the numbering is going round and round
    (it would hold the database for ever), and the test fails rather than waiting with it."""
    calls = []

    def ask(*args, **kwargs):
        calls.append(1)
        if len(calls) > most:
            raise AssertionError('The numbering went round and round.')
        return asked(*args, **kwargs)
    return ask


class Guarded(set):
    """Names taken (as same() knows them), asked of at most so often (see counted)."""
    def __init__(self, names, most=50):
        super().__init__(names)
        self.ask = counted(super().__contains__, most)

    def __contains__(self, name):
        return self.ask(name)


class PlacesBase(Base):
    def setUp(self):
        super().setUp()
        self.known = paths.Known()

    def file(self, name='notes.txt', **tie):
        """A file kept in a place (tie: what it is tied to, and its folder)."""
        return downloads.take(upload(name), self.it, **tie)

    def signed_in(self):
        """General's and the buildings' files for the logins that may see them, as they were before links: what a test
        finds a login refused is then not given it by the file's link either, which gives a public file to anyone
        (test_public_links)."""
        from config import hosting
        hosting.save({'access_general': 'signed', 'access_buildings': 'signed'})

    def path(self, thing):
        """A file's address, or a folder's."""
        return paths.file_path(thing, paths.Known()) if isinstance(thing, Download) else paths.folder_path(thing, paths.Known())

    def get(self, user, address):
        self.client.cookies.clear()
        self.client.force_login(user)
        return self.client.get(address)

    def drawn(self, address, folder, user=None):
        """What a folder's Delete sends with the Save, as the page at address draws it with Edit on (by the login of
        the client, or user): how many files and folders are in it, and the mark of every one of them."""
        if user is not None:
            self.client.force_login(user)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get(address).content.decode()
        return re.search(rf'name="o{getattr(folder, "pk", folder)}-remove" value="([^"]*)"', page).group(1)


class NamesTests(PlacesBase):
    """One name per file or folder in its folder, in any capitalization and in any Unicode form; none that an
    address cannot hold; none of the words that lead to other places, at the top of General; ten deep at most."""

    def test_a_name_is_kept_in_one_unicode_form_and_known_in_any_capitalization(self):
        decomposed = unicodedata.normalize('NFD', 'Résumé.pdf')
        f = self.file(decomposed)
        self.assertEqual(f.filename, 'Résumé.pdf')                          # (an accent typed on another computer is the same letter)
        self.assertEqual(self.file('RÉSUMÉ.PDF').filename, 'RÉSUMÉ (2).PDF')         # (the same name, capitalized otherwise: numbered)
        self.assertEqual(same('Straße'), same('STRASSE'))

    def test_a_file_and_a_folder_in_one_folder_never_share_a_name(self):
        Folder.objects.create(name='Forms')
        self.assertEqual(self.file('forms').filename, 'forms (2)')          # (an upload is numbered past it)
        f = self.file('Policy.pdf')
        f.filename = 'FORMS'
        with self.assertRaisesMessage(ValidationError, 'already a file or folder named "FORMS" in General'):
            f.full_clean()
        with self.assertRaisesMessage(ValidationError, 'already a file or folder named'):
            Folder(name='policy.PDF').full_clean()

    def test_what_a_folder_may_not_be_called(self):
        for name, says in (('', 'needs a name'), ('a/b', 'slash'), ('a\\b', 'slash'), ('..', 'more than dots'), ('tab\there', 'control characters'),
                           ('Buildings', 'top of General'), ('MODELS', 'top of General'), ('x' * 256, '255 bytes')):
            with self.assertRaisesMessage(ValidationError, says):
                Folder(name=name).full_clean()
        for name, says in (('', 'A folder needs a name.'), ('x' * 256, f'"{"x" * 40}…" is too long: a folder name can be up to 255 bytes.')):
            with self.assertRaises(ValidationError) as refused:
                Folder(name=name).full_clean()
            self.assertEqual(refused.exception.messages, [says])            # (said once, in the app's own words: Django's own stood before them)
        top = Folder.objects.create(name='Shared')
        Folder(name='Buildings', parent=top).full_clean()                   # (a word kept at the top alone)
        Folder(name='People', building=self.floor.building).full_clean()    # (and in General alone)

    def test_no_name_holds_what_is_not_drawn_or_is_drawn_as_a_slash_and_look_alikes_are_one_name(self):
        for name in ('H\u200bR', 'H\u200fR', '\ufeffHR', 'H\u00adR', 'H\u2060R', 'evil\u202egpj.exe', 'Buildings\u200b'):
            with self.assertRaisesMessage(ValidationError, 'not drawn'):
                Folder(name=name).full_clean()
        for name in ('a\uff0fb', 'a\u2215b', 'a\u2044b', 'a\uff3cb'):
            with self.assertRaisesMessage(ValidationError, 'drawn like one'):
                Folder(name=name).full_clean()
        for name in ('models.', 'Models . ', 'ＭＯＤＥＬＳ', 'people..'):          # (nor what would pass for a word of the other places, at the top)
            with self.assertRaisesMessage(ValidationError, 'top of General'):
                Folder(name=name).full_clean()
        Folder.objects.create(name='HR')
        for name in ('ＨＲ', 'hr'):                    # (full width, or another capitalization: the same name)
            with self.assertRaisesMessage(ValidationError, 'already a file or folder named'):
                Folder(name=name).full_clean()
        self.assertEqual(self.file('ﬁle.pdf').filename, 'ﬁle.pdf')
        self.assertEqual(self.file('file.pdf').filename, 'file (2).pdf')           # (a ligature is the letters it joins)
        with self.assertRaisesMessage(ValidationError, 'not drawn'):
            Tag(name='Urgent\u200b').full_clean()
        # (An upload is named as it was sent, but for what no name may hold: let go of, or a dash for a slash.)
        self.assertEqual([self.file(n).filename for n in ('Bell\u200b schedule.pdf', 'evil\u202egpj.exe', 'a\u2215b.txt')], ['Bell schedule.pdf', 'evilgpj.exe', 'a-b.txt'])

    def test_folders_go_ten_deep_and_no_deeper_and_never_into_themselves(self):
        at = None
        for n in range(DEPTH):
            at = Folder.objects.create(name=f'Level {n + 1}', parent=at)
        with self.assertRaisesMessage(ValidationError, f'"One more" would be {DEPTH + 1} folders deep: folders go up to {DEPTH} deep.'):
            Folder(name='One more', parent=at).full_clean()
        top = Folder.objects.get(name='Level 1')
        top.parent = at
        with self.assertRaisesMessage(ValidationError, 'in itself, or in a folder inside it'):
            top.full_clean()
        other = Folder.objects.create(name='Other')
        tall = Folder.objects.get(name='Level 2')
        tall.parent = other                                                 # (nine folders deep from Level 2: one under Other is ten)
        tall.full_clean()
        deeper = Folder.objects.create(name='Deeper', parent=other)
        tall.parent = deeper
        with self.assertRaisesMessage(ValidationError, f'"Level {DEPTH}" (in Level 2) would be {DEPTH + 1} folders deep'):          # (the one at the foot of what is moved)
            tall.full_clean()

    def test_a_folder_and_what_is_in_it_stay_in_one_place(self):
        general = Folder.objects.create(name='Shared')
        with self.assertRaisesMessage(ValidationError, 'a folder of another place'):
            Folder(name='Forms', parent=general, building=self.floor.building).full_clean()
        f = downloads.take(upload('a.txt'), self.it, building=self.floor.building)
        f.folder = general
        with self.assertRaisesMessage(ValidationError, 'a folder of another place'):
            f.full_clean()
        model = Product.objects.create(maker='HP', name='M402n')
        f = downloads.take(upload('b.txt'), self.it, product=model)
        f.folder = general
        with self.assertRaisesMessage(ValidationError, 'a folder of another place'):
            f.full_clean()

    def test_a_long_name_taken_is_numbered_once_the_number_kept_and_the_name_cut_short_before_it(self):
        with mock.patch('inventory.models.taken', counted(models.taken)):
            first, second, third = (self.file('x' * 300 + '.pdf') for _ in range(3))
        self.assertEqual([f.filename for f in (first, second, third)], ['x' * 251 + '.pdf', 'x' * 247 + ' (2).pdf', 'x' * 247 + ' (3).pdf'])
        self.assertEqual(downloads.numbered('é' * 200 + '.pdf', Guarded({same('é' * 125 + '.pdf')})), 'é' * 123 + ' (2).pdf')       # (bytes, not letters)
        self.assertEqual(downloads.numbered('F' * 300, Guarded({same('F' * 255)}), ending=False), 'F' * 251 + ' (2)')
        # (And it is not numbered for ever: past what any folder holds, the file is refused, and nothing waits on it.)
        for name in ('Guide.pdf', 'Guide (2).pdf', 'Guide (3).pdf', 'Guide (4).pdf'):
            self.file(name)
        with mock.patch('inventory.models.NUMBERED', 3), self.assertRaisesMessage(ValidationError, 'Too many files'):
            self.file('Guide.pdf')
        with mock.patch('inventory.downloads.NUMBERED', 3), self.assertRaisesMessage(ValidationError, 'Too many files'):
            downloads.numbered('Guide.pdf', Guarded({same('Guide.pdf'), *(same(f'Guide ({n}).pdf') for n in range(2, 9))}, most=10))

    def test_a_name_is_numbered_with_one_question_to_the_database_however_many_are_taken(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        hr = Folder.objects.create(name='HR')
        for n in range(1, 61):
            Download.objects.create(filename=f'Report ({n}).pdf' if n > 1 else 'Report.pdf', file='x', size=1, folder=hr)
        Folder.objects.create(name='Report (61).pdf', parent=hr)            # (a folder's name is taken as a file's is)
        with CaptureQueriesContext(connection) as asked:
            name = Download(folder=hr).free_name('Report.pdf')
        self.assertEqual((name, len(asked)), ('Report (62).pdf', 2))         # (the files of the name, and the folders: once each)

    def test_a_tag_is_its_places_own_one_to_a_name(self):
        Tag.objects.create(name='Forms', color='blue')
        with self.assertRaisesMessage(ValidationError, 'already a tag named "forms"'):
            Tag(name='forms').full_clean()
        Tag(name='Forms', building=self.floor.building).full_clean()        # (a building's are its own)
        with self.assertRaisesMessage(ValidationError, 'not one of the colors'):
            Tag(name='Other', color='teal').full_clean()


class AddressTests(PlacesBase):
    """Each file's address is its place, its folders and its name; each folder's ends in a slash."""

    def setUp(self):
        super().setUp()
        self.lakeview = self.floor.building
        self.model = Product.objects.create(maker='HP', name='LaserJet Pro M402n')
        self.device = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', x=1, y=1)
        self.jane = Person.objects.create(first_name='Jane', last_name='Doe')
        self.desk = get_user_model().objects.create_user('library-desk', password='x')

    def test_each_kind_of_place_has_its_own_addresses(self):
        hr = Folder.objects.create(name='HR')
        forms = Folder.objects.create(name='Forms', building=self.lakeview)
        videos = Folder.objects.create(name='Videos', person=self.jane)
        made = {
            'general': self.file('Staff-Handbook.pdf', folder=hr), 'building': self.file('Trip.pdf', building=self.lakeview, folder=forms),
            'model': self.file('driver.zip', product=self.model), 'device': self.file('config.txt', device=self.device),
            'person': self.file('lesson.mp4', person=self.jane, folder=videos), 'account': self.file('notes.pdf', account=self.desk)}
        self.assertEqual({kind: self.path(f) for kind, f in made.items()}, {
            'general': '/downloads/HR/Staff-Handbook.pdf', 'building': '/downloads/buildings/Northgate/Forms/Trip.pdf',
            'model': '/downloads/models/HP%20LaserJet%20Pro%20M402n/driver.zip', 'device': f'/downloads/devices/{self.device.pk}/config.txt',
            'person': '/downloads/people/Jane%20Doe/Videos/lesson.mp4', 'account': f'/downloads/accounts/{self.desk.pk}/notes.pdf'})          # (a local account by its id: its name is a login's)
        self.assertEqual(self.client.get('/downloads/accounts/library-desk/notes.pdf').status_code, 302)              # (and not by its name: nobody logged in is sent to log in)
        self.assertEqual((self.path(hr), paths.file_page(made['general'], self.known)), ('/downloads/HR/', '/downloads/HR/?file=Staff-Handbook.pdf'))
        self.client.force_login(self.it)
        for kind, f in made.items():                                        # (each read back as what it is, and handed out)
            r = self.client.get(self.path(f))
            self.assertEqual((r.status_code, r['Content-Disposition']), (200, f'{"inline" if f.filename.endswith(OPENED) else "attachment"}; filename="{f.filename}"'), kind)

    def test_a_thing_whose_name_cannot_be_part_of_an_address_is_known_by_its_id(self):
        slashed = Product.objects.create(maker='Cisco', name='C9300-48P/UXM')
        twin_a, twin_b = Building.objects.create(name='Annex'), Building.objects.create(name='ANNEX ')       # (one name, in any capitalization: neither's)
        numbered = Building.objects.create(name='2024')
        nomodel = Product.objects.create(maker='', name='No model')
        known = paths.Known()
        self.assertEqual([known.part('model', slashed.pk), known.part('building', twin_a.pk), known.part('building', twin_b.pk), known.part('building', numbered.pk),
                          known.part('model', nomodel.pk), known.part('building', self.lakeview.pk)],
                         [str(slashed.pk), str(twin_a.pk), str(twin_b.pk), str(numbered.pk), str(nomodel.pk), 'Northgate'])
        self.assertIsNone(known.find('building', 'Annex'))                  # (and not by its name, which is no one's)
        self.assertEqual(known.find('building', str(numbered.pk)), numbered.pk)
        self.assertIsNone(known.find('building', str(self.lakeview.pk)))  # (one with a name of its own is known by it alone: no second address)
        self.assertEqual(paths.resolve('models/No model/', known).level, 'nomodel')         # (and No model is the devices with none, whatever a model is called)
        self.assertEqual(paths.resolve(f'models/{nomodel.pk}/', known).place, Place('model', nomodel))

    def test_a_name_of_digits_however_they_are_written_is_never_taken_for_anothers_id(self):
        slashed = Building.objects.create(name='Annex A/B')             # (known by its id, for its slash)
        wide = Building.objects.create(name=''.join(chr(0xff10 + int(digit)) for digit in str(slashed.pk)))       # (that id's digits, in full width: the same, as same() reads names)
        circled = Building.objects.create(name='\u2460')                 # (a 1 in a circle: a digit, to same())
        known = paths.Known()
        self.assertEqual([known.part('building', b.pk) for b in (slashed, wide, circled)], [str(slashed.pk), str(wide.pk), str(circled.pk)])
        self.assertEqual([paths.resolve(f'buildings/{b.pk}/', known).place for b in (slashed, wide, circled)], [Place('building', b) for b in (slashed, wide, circled)])
        self.client.force_login(self.it)
        for b in (slashed, wide):           # (each one's directory opens on itself: the first one's was sent on to the second's)
            page = self.client.get(paths.place_path('building', b.pk, paths.Known()))
            self.assertEqual((page.status_code, page.context['place']), (200, Place('building', b)))

    def test_people_of_one_name_are_each_known_by_their_id_and_an_address_never_comes_to_mean_another(self):
        maya = Person.objects.create(first_name='Maya', last_name='Arkwright')
        twin = Person.objects.create(first_name='maya', last_name='ARKWRIGHT')
        theirs = self.file('x.pdf', person=twin)
        known = paths.Known()
        self.assertEqual([known.part('person', p.pk) for p in (self.jane, maya, twin)], ['Jane Doe', str(maya.pk), str(twin.pk)])
        self.assertEqual([known.find('person', part) for part in ('jane doe', str(maya.pk), str(twin.pk), 'Maya Arkwright', 'Maya Arkwright (2)')], [self.jane.pk, maya.pk, twin.pk, None, None])
        old = self.path(theirs)
        maya.delete()                   # (one of the two gone: the other is known by their name again, and the old address is nobody's)
        self.assertEqual(self.path(theirs), '/downloads/people/maya%20ARKWRIGHT/x.pdf')
        self.client.force_login(self.it)
        self.assertEqual([self.client.get(a).status_code for a in (old, f'/downloads/people/{maya.pk}/x.pdf', self.path(theirs))], [404, 404, 200])

    def test_each_thing_has_one_address_and_any_other_way_of_asking_for_it_is_sent_on_to_it(self):
        cafe = Folder.objects.create(name='Café')
        f = self.file('Menü.pdf', folder=cafe)
        Folder.objects.create(name='Forms', building=self.lakeview)
        self.file('Lesson.pdf', person=self.jane)                       # (something kept for someone: Users is there)
        self.client.force_login(self.it)
        r = self.client.get('/downloads/Caf%C3%A9/Men%C3%BC.pdf')
        self.assertEqual((r.status_code, r['Content-Disposition']), (200, "inline; filename*=utf-8''Men%C3%BC.pdf"))
        for address, there in (('/downloads/CAFÉ/menü.PDF', '/downloads/Caf%C3%A9/Men%C3%BC.pdf'), ('/downloads/' + unicodedata.normalize('NFD', 'café/MENÜ.pdf'), '/downloads/Caf%C3%A9/Men%C3%BC.pdf'),
                               ('/downloads/café?file=Men%C3%BC.pdf', '/downloads/Caf%C3%A9/?file=Men%C3%BC.pdf'), ('/downloads/BUILDINGS/northgate/forms/', '/downloads/buildings/Northgate/Forms/'),
                               ('/downloads/buildings/Northgate', '/downloads/buildings/Northgate/'), ('/downloads/people/Jane%20Doe', '/downloads/people/Jane%20Doe/'),
                               (f'/downloads/accounts/{self.desk.pk}', f'/downloads/accounts/{self.desk.pk}/'), (f'/downloads/devices/{self.device.pk}', f'/downloads/devices/{self.device.pk}/'),
                               ('/downloads/Models/no%20MODEL/', '/downloads/models/No%20model/'), ('/downloads/People/', '/downloads/people/')):
            r = self.client.get(address)
            self.assertEqual((r.status_code, r.get('Location')), (302, there), address)
            self.assertEqual(self.client.get(there).status_code, 200, there)
        self.assertEqual(paths.resolve('Café/Menü.pdf', self.known).file, f)
        # (Not the same thing at a second address: a device's id written another way, nor a save sent to another way of writing it.)
        self.assertEqual(self.client.get(f'/downloads/devices/0{self.device.pk}/').status_code, 404)
        self.assertEqual([self.client.get(address).status_code for address in (f'/downloads/accounts/0{self.desk.pk}/', '/downloads/accounts/library-desk/')], [404, 404])         # (nor an account by its name)
        self.assertEqual(self.client.post('/downloads/CAFÉ/', {'new-folder': 'Menus'}, headers=FETCH).status_code, 404)

    def test_names_an_address_must_encode_are_sent_on_encoded_and_an_encoded_slash_is_no_part_of_a_name(self):
        for name in ('a?b', 'c#d', 'pct%', 'x%2Fy'):
            Folder.objects.create(name=name)
        self.client.force_login(self.it)
        for asked, there in (('/downloads/a%3Fb', '/downloads/a%3Fb/'), ('/downloads/c%23d', '/downloads/c%23d/'), ('/downloads/pct%25', '/downloads/pct%25/'),
                             ('/downloads/x%252Fy', '/downloads/x%252Fy/')):
            r = self.client.get(asked)
            self.assertEqual((r.status_code, r.get('Location')), (302, there), asked)
            self.assertEqual(self.client.get(there).context['folder'].name, unquote(there.split('/')[2]), there)
        # (The server leaves an encoded slash as it was sent, %2F, in the path it hands on, and keeps the address as it
        # was asked for: a slash in a part is no name's, and the one address of x%2Fy is with its percent sign encoded.)
        r = self.client.get('/downloads/x%2Fy/', PATH_INFO='/downloads/x%2Fy/', REQUEST_URI='/downloads/x%2Fy/')
        self.assertEqual((r.status_code, r.get('Location')), (302, '/downloads/x%252Fy/'))
        r = self.client.get('/downloads/x%252Fy/', PATH_INFO='/downloads/x%2Fy/', REQUEST_URI='/downloads/x%252Fy/')
        self.assertEqual((r.status_code, r.context['folder'].name), (200, 'x%2Fy'))

    def test_a_folder_asked_for_without_its_slash_is_sent_on_and_a_file_with_one_is_not_there(self):
        hr = Folder.objects.create(name='HR')
        self.file('Handbook.pdf', folder=hr)
        self.client.force_login(self.it)
        self.assertRedirects(self.client.get('/downloads/HR?q=leave'), '/downloads/HR/?q=leave', fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/downloads/buildings'), '/downloads/buildings/', fetch_redirect_response=False)
        for address in ('/downloads/HR/Handbook.pdf/', '/downloads/HR/Nothing.pdf', '/downloads/Nothing/', '/downloads/HR//Handbook.pdf', '/downloads/accounts/',
                        '/downloads/devices/', f'/downloads/devices/{self.device.pk}/x/y', '/downloads/models/HP%20LaserJet%20Pro%20M402n/a/b'):
            self.assertEqual(self.client.get(address).status_code, 404, address)

    def test_renamed_or_moved_its_address_changes_and_nothing_is_left_at_the_old_one(self):
        hr = Folder.objects.create(name='HR')
        f = self.file('Handbook.pdf', folder=hr)
        old = self.path(f)
        hr.name = 'People and HR'
        hr.save()
        self.client.force_login(self.it)
        self.assertEqual((self.client.get(old).status_code, self.client.get(self.path(f)).status_code), (404, 200))
        self.assertEqual(self.path(f), '/downloads/People%20and%20HR/Handbook.pdf')

    def test_the_words_of_the_other_places_lead_there_in_any_capitalization(self):
        self.file('driver.zip', product=self.model)
        self.client.force_login(self.it)
        r = self.client.get('/downloads/MODELS/hp%20laserjet%20pro%20m402n/DRIVER.ZIP')
        self.assertEqual((r.status_code, r['Location']), (302, '/downloads/models/HP%20LaserJet%20Pro%20M402n/driver.zip'))
        self.assertEqual(paths.resolve('Models/', self.known).level, 'models')
        self.assertEqual(paths.resolve('people/', self.known).level, 'people')
        self.assertEqual(paths.resolve('models/No%20model/'.replace('%20', ' '), self.known).level, 'nomodel')
        with self.assertRaises(Http404):
            paths.resolve('people/Nobody/', self.known)


class WhoHasWhatTests(PlacesBase):
    """Who may have each place's files (downloads.sees: list, open and download them) and change them (manages)."""

    def setUp(self):
        super().setUp()
        self.lakeview = self.floor.building
        self.annex = Building.objects.create(name='Annex', hidden=True)
        self.jane = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example')
        self.jane.rooms.add(self.room)
        self.desk = get_user_model().objects.create_user('library-desk', password='x')
        Account.objects.create(user=self.desk, role=Role.objects.create(key=None, name='', downloads='view', own_files=True))

    def test_the_general_files_are_for_whoever_is_given_them(self):
        self.signed_in()
        f = self.file('setup.exe')
        _, reader = self.role('Readers', downloads='view')
        _, keeper = self.role('Keepers', downloads='edit')
        _, nobody = self.role('Nobody', map='view', downloads='')
        general = Place('general')
        self.assertEqual([(downloads.sees(u, general), downloads.manages(u, general)) for u in (reader, keeper, nobody, self.it)],
                         [(True, False), (True, True), (False, False), (True, True)])
        self.assertEqual([self.get(u, self.path(f)).status_code for u in (reader, nobody)], [200, 403])

    def test_a_buildings_files_are_its_managers_and_the_admins_and_read_by_the_rest_once_there_are_some(self):
        _, reader = self.role('Readers', downloads='view', hidden_buildings=False)
        _, keeper = self.role('Keepers', downloads='edit', hidden_buildings=True)       # (General to manage: not a building's)
        _, manager = self.role('Office', map='view', downloads='')                  # (no General at all: a manager all the same)
        self.lakeview.manager_accounts.add(manager)
        here, there = Place('building', self.lakeview), Place('building', self.annex)
        self.assertEqual([downloads.sees(u, here) for u in (reader, keeper, manager, self.it)], [False, False, True, True])      # (empty: to readers, not there)
        f = self.file('Trip.pdf', building=self.lakeview)
        for u in (reader, keeper, manager):
            access.forget(u)
            u.__dict__.pop('_managed', None)
        self.assertEqual([(downloads.sees(u, here), downloads.manages(u, here)) for u in (reader, keeper, manager, self.it)],
                         [(True, False), (True, False), (True, True), (True, True)])
        self.file('Secret.pdf', building=self.annex)
        self.assertEqual([downloads.sees(u, there) for u in (reader, keeper, manager, self.it)], [False, True, False, True])         # (hidden: by the permission)
        self.assertEqual([self.get(u, self.path(f)).status_code for u in (reader, manager)], [200, 200])

    def test_a_person_who_manages_a_building_does_so_through_their_email_login(self):
        self.lakeview.managers.add(self.jane)
        jane = self.email_login(self.jane)
        self.file('Trip.pdf', building=self.lakeview)
        here = Place('building', self.lakeview)
        self.assertTrue(downloads.manages(jane, here))
        self.lakeview.managers.remove(self.jane)
        jane = get_user_model().objects.get(pk=jane.pk)
        self.assertEqual((downloads.sees(jane, here), downloads.manages(jane, here)), (True, False))       # (an email login given General reads it)

    def test_ones_own_files_are_ones_own_while_my_files_is_on_and_the_admins(self):
        jane = self.email_login(self.jane)
        hers, desks = Place('person', self.jane), Place('account', self.desk)
        f, g = self.file('plan.docx', person=self.jane), self.file('notes.pdf', account=self.desk)
        self.assertEqual((downloads.sees(jane, hers), downloads.sees(self.desk, desks)), (False, True))       # (an email login's are off as it starts)
        Role.objects.filter(key='email').update(own_files=True)
        jane = get_user_model().objects.get(pk=jane.pk)
        self.assertEqual([(downloads.sees(u, p), downloads.manages(u, p)) for u, p in ((jane, hers), (jane, desks), (self.desk, desks), (self.desk, hers), (self.it, hers), (self.it, desks))],
                         [(True, True), (False, False), (True, True), (False, False), (True, True), (True, True)])
        self.assertEqual([self.get(u, self.path(x)).status_code for u, x in ((jane, f), (jane, g), (self.desk, g), (self.desk, f))], [200, 404, 200, 404])
        Role.objects.filter(accounts__user=self.desk).update(own_files=False)        # (turned off: kept, out of its sight; an admin's still)
        self.assertEqual((self.get(self.desk, self.path(g)).status_code, Download.objects.filter(pk=g.pk).exists(), self.get(self.it, self.path(g)).status_code), (404, True, 200))

    def test_a_place_one_may_not_have_is_not_there_at_all(self):
        """Its address answers as one that names nothing does, and a page of it says nothing of it: a folder's name is
        seen only by whoever may see the folder."""
        secret = Folder.objects.create(name='Counseling', person=self.jane)
        self.file('notes.pdf', person=self.jane, folder=secret)
        _, reader = self.role('Readers', downloads='view', people='view')
        for address in (self.path(secret), self.path(secret)[:-1], paths.place_path('person', self.jane.pk, self.known), '/downloads/people/'):
            r = self.get(reader, address)
            self.assertEqual(r.status_code, 404, address)
            self.assertNotIn('Counseling', r.content.decode(), address)
        self.assertEqual(self.get(reader, '/downloads/people/Nobody%20Here/').status_code, 404)

    def test_a_place_hidden_from_the_login_is_found_not_there_before_any_of_its_folders_is_looked_for(self):
        self.signed_in()
        forms = Folder.objects.create(name='Forms', building=self.annex)
        self.file('Trip.pdf', building=self.annex, folder=forms)
        walked = AssertionError('Its folders were looked for.')
        with mock.patch('inventory.paths.named_folder', side_effect=walked), mock.patch('inventory.paths.named_file', side_effect=walked), self.assertRaises(Http404):
            paths.resolve('buildings/Annex/Forms/Trip.pdf', paths.Known(), among=lambda kind: Building.objects.exclude(pk=self.annex.pk))
        _, reader = self.role('Readers', downloads='view')
        with mock.patch('inventory.paths.named_folder', side_effect=walked), mock.patch('inventory.paths.named_file', side_effect=walked):
            self.assertEqual([self.get(reader, a).status_code for a in ('/downloads/buildings/Annex/Forms/Trip.pdf', '/downloads/buildings/Nowhere/Forms/Trip.pdf')], [404, 404])

    def test_a_place_hidden_from_the_login_asks_the_database_what_a_missing_one_does(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        import re
        self.signed_in()
        hidden_room = Room.objects.create(floor=Floor.objects.create(building=self.annex, name='1st floor'), number='9', points=[[0, 0], [9, 0], [9, 9], [0, 9]])
        hidden = Device.objects.create(floor=hidden_room.floor, room=hidden_room, type=self.ap, name='AP-9', x=1, y=1)
        self.file('Trip.pdf', building=self.annex)
        self.file('notes.pdf', person=self.jane)
        self.file('config.txt', device=hidden)
        _, reader = self.role('Readers', downloads='view', device_files='view')
        self.client.force_login(reader)

        def said(address):              # (what the database is asked, its numbers and names aside)
            with CaptureQueriesContext(connection) as asked:
                self.assertEqual(self.client.get(address).status_code, 404, address)
            return [re.sub(r"'[^']*'|\b\d+\b", '?', q['sql']) for q in asked]
        for hidden_at, missing_at in (('/downloads/buildings/Annex/Trip.pdf', '/downloads/buildings/Nowhere/Trip.pdf'),
                                      ('/downloads/people/Jane%20Doe/notes.pdf', '/downloads/people/No%20One/notes.pdf'),
                                      (f'/downloads/devices/{hidden.pk}/config.txt', '/downloads/devices/99999/config.txt')):
            self.assertEqual(said(hidden_at), said(missing_at), hidden_at)

    def test_downloads_itself_opens_a_logins_first_collection_where_it_has_no_general_files(self):
        _, gear = self.role('Gear', downloads='', device_files='view')
        _, own = self.role('Own', downloads='', own_files=True)
        self.assertEqual([self.get(gear, '/downloads/')['Location'], self.get(own, '/downloads/')['Location']], ['/downloads/models/', f'/downloads/accounts/{own.pk}/'])

    def test_every_write_is_of_what_the_login_may_see(self):
        f = self.file('plan.docx', person=self.jane)
        building = self.file('Trip.pdf', building=self.annex)
        hidden = Folder.objects.create(name='Secret', person=self.jane)
        _, keeper = self.role('Keepers', downloads='edit')
        self.client.force_login(keeper)
        for sent in ({f'f{f.pk}-remove': 'on'}, {f'f{building.pk}-name': 'Mine'}, {f'f{f.pk}-notes': 'x'}):
            said = self.client.post('/downloads/', sent, headers=FETCH).json()
            self.assertEqual((said['ok'], 'plan' in said['message'] or 'Trip' in said['message']), (False, False), sent)
        self.assertEqual(self.client.post(self.path(hidden), {'new-file': [upload('x.txt')]}, headers=FETCH).status_code, 404)
        self.assertEqual(sorted(Download.objects.values_list('filename', flat=True)), ['Trip.pdf', 'plan.docx'])


class MyFilesSwitchTests(PlacesBase):
    """My files (Role.own_files): off for what is made from now on, its presets among them; an admin's its own switch,
    kept in its account's row (which has no permissions: role none)."""

    def test_an_admins_row_for_its_switch_is_let_go_of_with_being_an_admin(self):
        from inventory import permissions
        Account.objects.create(user=self.it, role=None, own_files=True)
        access.forget(self.it)
        self.assertEqual((access.kind(self.it), access.has_my_files(self.it), access.role(self.it) is access.EVERYTHING), ('admin', True, True))
        self.assertEqual(permissions.held(self.it)['own_files'], True)
        permissions.give(self.it, 'email', {})              # (an admin no longer: My files as its permissions say, the switch let go of)
        self.assertEqual((access.kind(self.it), Account.objects.get(user=self.it).own_files, access.has_my_files(self.it)), ('email', False, False))
        permissions.give(self.it, 'admin', {})
        self.assertEqual((access.kind(self.it), Account.objects.filter(user=self.it).exists(), access.has_my_files(self.it)), ('admin', False, False))
        Account.objects.create(user=self.it, role=None, own_files=True)
        access.forget(self.it)
        self.assertIn('now has permissions of its own', permissions.give(self.it, 'custom', {'map': 'view'}))
        self.assertEqual((access.kind(self.it), access.has_my_files(self.it)), ('custom', True))       # (turned Custom: what it had, its My files among it)

    def test_it_is_off_for_new_logins_and_presets_and_reset_puts_it_off(self):
        self.assertFalse(Role().own_files)
        self.assertEqual((Role.DEFAULTS['email']['own_files'], Role.objects.get(key='email').own_files), (False, False))
        email = Role.objects.get(key='email')
        email.own_files = True
        email.save()
        self.assertFalse(email.reset().own_files)
        self.assertFalse(access.has_my_files(access.set_guest(True)))       # (never the guest's: anyone can be the guest)
        self.assertFalse(access.has_my_files(self.it))                      # (an admin's own switch: off to begin with)


class FolderTests(PlacesBase):
    """Folders on the page: added where the page is open (no Edit needed), renamed where their name stands, moved by
    their In box (their heading dragged does the same), deleted with what is in them; files moved by their Folder box."""

    def save(self, address, user=None, **sent):
        self.client.force_login(user or self.it)
        return self.client.post(address, sent, headers=FETCH).json()

    def test_a_folder_is_added_where_the_page_is_open_and_never_where_it_cannot_be(self):
        self.assertTrue(self.save('/downloads/', **{'new-folder': ' HR '})['ok'])
        self.assertTrue(self.save('/downloads/HR/', **{'new-folder': 'Forms'})['ok'])
        forms = Folder.objects.get(name='Forms')
        self.assertEqual((forms.parent.name, self.path(forms)), ('HR', '/downloads/HR/Forms/'))
        for address, name, says in (('/downloads/', 'people', 'top of General'), ('/downloads/HR/', 'forms', 'already a file or folder'), ('/downloads/HR/', 'a/b', 'slash')):
            said = self.save(address, **{'new-folder': name})
            self.assertEqual((said['ok'], says in said['message']), (False, True), name)
        model = Product.objects.create(maker='HP', name='M402n')
        self.assertIn('cannot add a folder here', self.save(paths.place_path('model', model.pk, self.known), **{'new-folder': 'Drivers'})['message'])
        _, reader = self.role('Readers', downloads='view')
        self.assertEqual(self.client.post('/downloads/', {'new-folder': 'Mine'}, headers=FETCH).status_code, 200)        # (as the admin still)
        self.client.force_login(reader)
        self.assertEqual(self.client.post('/downloads/', {'new-folder': 'Mine'}, headers=FETCH).status_code, 403)
        self.assertEqual(sorted(Folder.objects.values_list('name', flat=True)), ['Forms', 'HR', 'Mine'])

    def test_a_folder_is_renamed_and_moved_and_its_address_follows(self):
        hr, forms, other = Folder.objects.create(name='HR'), None, Folder.objects.create(name='Other')
        forms = Folder.objects.create(name='Forms', parent=hr)
        f = self.file('Trip.pdf', folder=forms)
        said = self.save('/downloads/HR/', **{f'o{hr.pk}-name': 'People and HR', f'o{forms.pk}-in': 'Other'})
        self.assertTrue(said['ok'], said)
        f.refresh_from_db()
        self.assertEqual(self.path(f), '/downloads/Other/Forms/Trip.pdf')
        self.assertIn('Renamed the folder HR to People and HR', said.get('message', '') or ' '.join(str(m) for m in self.client.get('/downloads/').context['messages']))
        for sent, says in (({f'o{other.pk}-in': 'Other / Forms'}, 'in itself, or in a folder inside it'), ({f'o{forms.pk}-in': 'Nowhere'}, 'no folder "Nowhere"'),
                           ({f'o{forms.pk}-name': 'people and hr', f'o{forms.pk}-in': ''}, 'already a file or folder named "people and hr"')):
            said = self.save('/downloads/', **sent)
            self.assertEqual((said['ok'], says in said['message']), (False, True), (sent, said))

    def test_a_folder_deleted_takes_what_is_in_it_and_says_so_first(self):
        hr = Folder.objects.create(name='HR')
        forms = Folder.objects.create(name='Forms', parent=hr)
        kept = [self.file('a.pdf', folder=hr), self.file('b.pdf', folder=forms)]
        stored = [Path(f.file.path) for f in kept]
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/HR/').content.decode()
        self.assertIn('data-says="HR goes with what is in it: 2 files and 1 folder."', page)
        self.assertRegex(page, rf'name="o{hr.pk}-remove" value="2:1:[0-9a-f]{{16}}"')          # (and the mark of what that is: every file and folder by number)
        drawn = re.search(rf'name="o{hr.pk}-remove" value="([^"]*)"', page).group(1)
        self.assertIn('<span>Holds</span><div class="v">2 files and 1 folder</div>', page)          # (said alike: the folder itself is not among them)
        # (What goes with it is what the question said: had anything come into it since the page was drawn, nothing goes.)
        later = self.file('c.pdf', folder=forms)
        said = self.save('/downloads/HR/', **{f'o{hr.pk}-remove': drawn})
        self.assertEqual((said['ok'], 'HR has changed since this page was drawn: it now holds 3 files and 1 folder' in said['message']), (False, True), said)
        later.delete()
        self.assertFalse(self.save('/downloads/HR/', **{f'o{hr.pk}-remove': 'on'})['ok'])          # (nor one sent without what it counted)
        with self.captureOnCommitCallbacks(execute=True):
            said = self.save('/downloads/HR/', **{f'o{hr.pk}-remove': drawn, f'f{kept[1].pk}-notes': 'gone with it'})
        self.assertTrue(said['ok'], said)
        self.assertEqual((Folder.objects.exists(), Download.objects.exists(), [p.exists() for p in stored]), (False, False, [False, False]))

    def test_a_file_is_moved_by_its_folder_box_within_its_place_and_never_onto_a_name_taken(self):
        hr = Folder.objects.create(name='HR')
        f, twin = self.file('Guide.pdf'), self.file('guide.PDF', folder=hr)
        said = self.save('/downloads/', **{f'f{f.pk}-in': 'HR'})
        self.assertEqual((said['ok'], 'already a file or folder named "Guide.pdf" in HR' in said['message']), (False, True), said)
        twin.delete()
        self.assertTrue(self.save('/downloads/', **{f'f{f.pk}-in': ' hr '})['ok'])            # (a folder named as the box writes it, in any capitalization)
        f.refresh_from_db()
        self.assertEqual(f.folder, hr)
        self.assertTrue(self.save('/downloads/HR/', **{f'f{f.pk}-in': ''})['ok'])              # (empty: the top of its place)
        f.refresh_from_db()
        self.assertIsNone(f.folder)
        theirs = Folder.objects.create(name='HR', building=self.floor.building)
        b = self.file('Trip.pdf', building=self.floor.building)
        self.assertTrue(self.save('/downloads/', **{f'f{b.pk}-in': 'HR'})['ok'])                # (a building's file goes into the building's HR, never General's)
        b.refresh_from_db()
        self.assertEqual(b.folder, theirs)
        gone = Folder.objects.create(name='Old')
        said = self.save('/downloads/', **{f'o{gone.pk}-remove': self.drawn('/downloads/', gone), f'f{f.pk}-in': 'Old'})
        self.assertEqual((said['ok'], 'deleted in this save' in said['message']), (False, True))

    def test_a_folder_box_sent_for_a_file_of_a_place_without_folders_is_refused_in_words(self):
        model = Product.objects.create(maker='HP', name='M402n')
        f = self.file('driver.zip', product=model)
        said = self.save('/downloads/', **{f'f{f.pk}-in': 'HR'})
        self.assertEqual((said['ok'], "which has no folders: it can't be put in one" in said['message']), (False, True), said)

    def test_a_file_moved_or_deleted_with_rows_another_login_may_not_change_is_refused_whole(self):
        building = self.floor.building
        theirs = Folder.objects.create(name='Forms', building=building)
        f = self.file('Trip.pdf', building=building, folder=theirs)
        _, keeper = self.role('Keepers', downloads='edit', hidden_buildings=True)       # (General to manage, and the building's to read)
        g = self.file('setup.exe')
        for sent in ({f'o{theirs.pk}-name': 'Mine'}, {f'o{theirs.pk}-remove': 'on'}, {f'f{f.pk}-in': ''}, {f'f{g.pk}-name': 'x', f'f{f.pk}-remove': 'on'}):
            said = self.save('/downloads/', keeper, **sent)
            self.assertEqual((said['ok'], 'cannot change' in said['message']), (False, True), sent)
        self.assertEqual((Folder.objects.get(pk=theirs.pk).name, Download.objects.filter(pk=f.pk, folder=theirs).exists(), Download.objects.get(pk=g.pk).filename), ('Forms', True, 'setup.exe'))
        secret = Folder.objects.create(name='Counseling', person=Person.objects.create(last_name='Doe'))
        said = self.save('/downloads/', keeper, **{f'o{secret.pk}-name': 'x'})
        self.assertEqual((said['ok'], 'was deleted after this page was opened' in said['message'], 'Counseling' in said['message']), (False, True, False))


class TagEditTests(PlacesBase):
    """A file's tags: added in its row (a new name makes a tag, in the next color), taken off by their ×; a tag at its
    own level renamed, recolored or deleted (its files stay). One no file carries goes."""

    def save(self, address, **sent):
        self.client.force_login(self.it)
        return self.client.post(address, sent, headers=FETCH).json()

    def test_tags_are_added_and_taken_off_and_one_carried_by_nothing_goes(self):
        f, g = self.file('a.pdf'), self.file('b.pdf')
        self.assertTrue(self.save('/downloads/', **{f'f{f.pk}-tag': ['Forms', 'Policy'], f'f{g.pk}-tag': ['forms']})['ok'])
        forms, policy = Tag.objects.get(name='Forms'), Tag.objects.get(name='Policy')
        self.assertEqual(((forms.color, policy.color), sorted(f.tags.values_list('name', flat=True)), list(g.tags.all())), (('red', 'orange'), ['Forms', 'Policy'], [forms]))
        self.assertTrue(self.save('/downloads/', **{f'f{f.pk}-untag': [str(policy.pk), str(forms.pk)]})['ok'])
        self.assertEqual((list(f.tags.all()), Tag.objects.filter(pk=policy.pk).exists(), Tag.objects.filter(pk=forms.pk).exists()), ([], False, True))

    def test_a_tag_is_renamed_recolored_and_deleted_at_its_own_level(self):
        f = self.file('a.pdf', tags=())
        self.save('/downloads/', **{f'f{f.pk}-tag': 'Forms'})
        tag = Tag.objects.get()
        said = self.save(f'/downloads/?tag={tag.pk}', **{f't{tag.pk}-name': 'Paperwork', f't{tag.pk}-color': 'purple'})
        self.assertTrue(said['ok'], said)
        tag.refresh_from_db()
        self.assertEqual((tag.name, tag.color), ('Paperwork', 'purple'))
        self.assertEqual(self.save(f'/downloads/?tag={tag.pk}', **{f't{tag.pk}-color': 'teal'})['ok'], False)
        self.assertTrue(self.save(f'/downloads/?tag={tag.pk}', **{f't{tag.pk}-remove': 'on'})['ok'])
        self.assertEqual((Tag.objects.exists(), Download.objects.filter(pk=f.pk).exists()), (False, True))

    def test_a_tag_longer_than_a_tags_name_may_be_is_refused_and_not_cut_into_another(self):
        f, g = self.file('a.pdf', tags=()), self.file('b.pdf', tags=())
        long = 'Curriculum and Instruction 2026-27 Forms'          # (40 characters)
        self.assertTrue(self.save('/downloads/', **{f'f{f.pk}-tag': long})['ok'])
        tag = Tag.objects.get()
        # (One with a letter more was cut to it, and was that tag: two names alike in their first 40 letters, one tag.)
        for sent in ({f'f{g.pk}-tag': long + ' B'}, {f't{tag.pk}-name': long + ' B'}):
            said = self.save(f'/downloads/?tag={tag.pk}' if f't{tag.pk}-name' in sent else '/downloads/', **sent)
            self.assertEqual((said['ok'], said['message']), (False, f'"{long}…" is too long: a tag\'s name can be up to 40 characters.'), sent)
        self.assertEqual((list(Tag.objects.values_list('name', flat=True)), list(g.tags.all())), ([long], []))
        said = self.save(f'/downloads/?tag={tag.pk}', **{f't{tag.pk}-name': ' '})
        self.assertEqual((said['ok'], said['message']), (False, 'A tag needs a name.'))          # (said once: not after "This field cannot be blank.")


class LongListsTests(PlacesBase):
    """However much there is: a long list of the panel draws a hundred of its rows, and its find box finds the others
    (stack.capped); the stage's list draws a hundred rows, its folders first, then its files; and a page asks the
    database the same few questions for thousands as for a handful."""

    def test_a_list_of_hundreds_draws_a_hundred_and_finds_the_rest(self):
        for n in range(150):
            self.file(f'File {n:03}.pdf').tags.add(Tag.objects.create(name=f'Tag {n:03}'))
        page = self.get(self.it, '/downloads/').context
        tags = next(r for r in page['under'] if r['title'] == 'Tags')
        self.assertEqual((tags['n'], len(tags['rows']), tags['finds'], tags['left']), (150, 100, 'find-tags', 50))
        found = next(r for r in self.get(self.it, '/downloads/?find-tags=tag 14').context['under'] if r['title'] == 'Tags')
        self.assertEqual(([c['name'] for c in found['rows']], found['left']), (['Tag 014', 'Tag 114', *[f'Tag {n}' for n in range(140, 150)]], 0))
        self.assertContains(self.get(self.it, '/downloads/'), 'name="find-tags" form="live"')

    def test_the_lists_hundred_rows_are_its_folders_first_then_its_files(self):
        for n in range(80):
            Folder.objects.create(name=f'Folder {n:03}')
            self.file(f'File {n:03}.pdf')
        page = self.get(self.it, '/downloads/')
        self.assertEqual((len(page.context['folder_rows']), len(page.context['rows']), page.context['folders_found'], page.context['found'], page.context['more']), (80, 20, 80, 80, 200))
        self.assertContains(page, '<b>80</b> folders · <b>80</b> files')
        self.assertContains(page, 'Showing the first 100 of 160.')
        page = self.get(self.it, '/downloads/?rows=200').context          # (Show more: the rest of the files)
        self.assertEqual((len(page['folder_rows']), len(page['rows']), page['more']), (80, 80, 0))

    def test_a_page_asks_as_many_questions_of_thousands_as_of_a_few(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        hr = Folder.objects.create(name='HR')
        shared = Tag.objects.create(name='Shared')          # (carried by half the folders, and by a file in each of the others)
        people = []

        def fill(n):
            for i in range(n):
                parent = Folder.objects.create(name=f'Sub {len(people)}-{i}', parent=hr)
                f = Download.objects.create(filename=f'file {len(people)}-{i}.pdf', file='x', size=1, folder=parent)
                f.tags.add(Tag.objects.create(name=f'Tag {len(people)}-{i}'))
                (parent if i % 2 else f).tags.add(shared)
                p = Person.objects.create(first_name='Pat', last_name=f'Person {len(people)}-{i}')
                p.rooms.add(self.room)
                Download.objects.create(filename='notes.pdf', file='x', size=1, person=p)
                people.append(p)
            for i in range(n):
                Download.objects.create(filename=f'here {len(people)}-{i}.pdf', file='x', size=1, folder=hr)

        def asked(address):
            self.client.force_login(self.it)
            with CaptureQueriesContext(connection) as said:
                self.assertEqual(self.client.get(address).status_code, 200)
            return len(said.captured_queries)
        # (HR's every row drawn: a hundred of thousands would be its folders alone, and its files not read whole at all.)
        addresses = ['/downloads/', '/downloads/HR/?rows=300', '/downloads/people/', paths.place_path('person', 0, self.known).replace('/0/', '/Pat%20Person%200-0/'),
                     f'/downloads/people/?building={self.floor.building_id}', '/downloads/HR/?file=here%2010-0.pdf',
                     f'/downloads/HR/?tag={shared.pk}&rows=300', '/downloads/?q=file&rows=300']
        fill(10)
        [asked(a) for a in addresses]               # (the first page drawn works out how the disk is used, once a minute)
        few = [asked(a) for a in addresses]
        fill(120)
        self.assertEqual([asked(a) for a in addresses], few)


class BuildingsTests(PlacesBase):
    """Each building's directory, under Buildings (right under General): the buildings a level down (the login's own
    first), or, for a login shown one alone, that one, which Buildings then is; read by whoever is given General once it
    holds files; its managers' and the admins' to change, and to see even empty."""

    def setUp(self):
        super().setUp()
        self.north = self.floor.building
        self.south = Building.objects.create(name='Southside')
        self.south_room = Room.objects.create(floor=Floor.objects.create(building=self.south, name='1st floor'), number='5', points=[[0, 0], [9, 0], [9, 9], [0, 9]])

    def collections(self, user, address='/downloads/'):
        """The collections at the front, as the panel offers them: (name, address, what is said under the name)."""
        stack = self.get(user, address).context['stack']
        return [(c['name'], c['url'], c['sub']) for c in [*stack['before'], stack['head'], *stack['after']]]

    def test_the_directories_are_listed_as_each_login_may_have_them(self):
        _, reader = self.role('Readers', downloads='view')
        theirs = lambda b: paths.place_path('building', b.pk, paths.Known())
        # (an admin: every one, even empty, a level down from Buildings, right under General; Users only once anyone has My files, or anything is kept for someone)
        self.assertEqual(self.collections(self.it), [('General', '/downloads/', '0 files'), ('Buildings', '/downloads/buildings/', '0 files'),
                                                     ('Devices & models', '/downloads/models/', '0 files')])
        self.assertEqual(self.collections(reader), [('General', '/downloads/', '0 files')])          # (to a reader, none until one holds files)
        self.file('Trip.pdf', building=self.south)
        # (one there is to list: Buildings is that building, named under it, with no level between them)
        self.assertEqual(self.collections(reader)[1], ('Buildings', theirs(self.south), 'Southside · 1 file'))
        page = self.get(reader, theirs(self.south)).context
        self.assertEqual((page['stack']['up'], page['stack']['head']['key'], page['stack']['head']['sub'], page['collection']), ([], 'files:buildings', 'Southside · 1 file', 'buildings'))
        self.file('Map.pdf', building=self.north)
        self.assertEqual(self.collections(reader)[1], ('Buildings', '/downloads/buildings/', '2 files'))
        page = self.get(reader, '/downloads/buildings/').context
        self.assertEqual((page['stack']['head']['name'], [(r['title'], [c['name'] for c in r['rows']]) for r in page['under']], [f.filename for f in page['rows']], page['level']),
                         ('Buildings', [('All buildings', ['Northgate', 'Southside'])], ['Map.pdf', 'Trip.pdf'], 'buildings'))
        page = self.get(reader, theirs(self.south)).context              # (a building: a level down, among the others)
        self.assertEqual(([line['name'] for line in page['stack']['up']], page['stack']['head']['name'], [c['name'] for c in page['stack']['before'] + page['stack']['after']]),
                         (['Buildings'], 'Southside', ['Northgate']))
        Download.objects.filter(building__isnull=False).delete()
        empty = self.get(self.it, '/downloads/buildings/')                 # (an admin: every building, none with files yet)
        self.assertEqual(empty.context['rows'], [])
        self.assertContains(empty, '<b>No files for buildings yet</b><span>Open a building to add its files.</span>')

    def test_building_files_front_lists_every_file_of_the_buildings_shown_flat(self):
        forms = Folder.objects.create(name='Forms', building=self.south)
        trips = Folder.objects.create(name='Trips', parent=forms, building=self.south)
        self.file('Trip.pdf', building=self.south, folder=trips)
        self.file('Map.pdf', building=self.north)
        self.file('Secret.pdf', building=Building.objects.create(name='Lakeview', hidden=True))
        self.file('setup.exe')                                              # (a general file: not Buildings')
        _, reader = self.role('Readers', downloads='view')
        page = self.get(reader, '/downloads/buildings/')
        self.assertEqual([(f.filename, f.building.name, f.folder_said) for f in page.context['rows']], [('Map.pdf', 'Northgate', ''), ('Trip.pdf', 'Southside', 'Forms / Trips')])
        self.assertEqual((page.context['for_column'], page.context['editable'], page.context['found'], [key for key, _ in page.context['sorts']]),
                         (True, False, 2, ['name', 'for', '-size', '-added']))
        self.assertContains(page, '<small>In Forms / Trips</small>')        # (where each is, under its name: the list is flat)
        self.assertContains(page, 'data-label="For"')
        listed = lambda address: [f.filename for f in self.get(reader, address).context['rows']]
        self.assertEqual((listed('/downloads/buildings/?sort=-for'), listed('/downloads/buildings/?q=southside'), listed('/downloads/buildings/?q=trip')),
                         (['Trip.pdf', 'Map.pdf'], ['Trip.pdf'], ['Trip.pdf']))       # (by what each is for, its building; searched by its name too)
        self.assertEqual(len(self.get(self.it, '/downloads/buildings/').context['rows']), 3)          # (an admin: every building's)

    def test_on_building_files_front_each_row_is_changed_where_this_login_may(self):
        self.file('Trip.pdf', building=self.south)
        self.file('Map.pdf', building=self.north)
        trip, plan = Download.objects.get(filename='Trip.pdf'), Download.objects.get(filename='Map.pdf')
        _, manager = self.role('Office', downloads='view')               # (General to read: the other building's files are read too)
        self.south.manager_accounts.add(manager)
        self.client.force_login(manager)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/buildings/')
        self.assertEqual((page.context['editable'], page.context['editing'], {f.filename: f.boxes for f in page.context['rows']}),
                         (True, True, {'Map.pdf': False, 'Trip.pdf': True}))
        html = page.content.decode()
        self.assertEqual((f'name="f{trip.pk}-name"' in html, f'name="f{plan.pk}-name"' in html, f'name="f{trip.pk}-remove"' in html, f'name="f{plan.pk}-remove"' in html,
                          'data-track' in html, f'name="f{trip.pk}-tag"' in html), (True, False, True, False, True, False))      # (tags are changed in their own building)
        said = self.client.post('/downloads/buildings/', {f'f{trip.pk}-notes': 'Signed'}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        said = self.client.post('/downloads/buildings/', {f'f{plan.pk}-notes': 'Mine'}, headers=FETCH).json()
        self.assertEqual((said['ok'], 'cannot change' in said['message']), (False, True), said)
        self.assertEqual((Download.objects.get(pk=trip.pk).notes, Download.objects.get(pk=plan.pk).notes), ('Signed', ''))
        _, reader = self.role('Readers', downloads='view')
        self.assertEqual((self.get(reader, '/downloads/buildings/').context['editable'], self.client.post('/downloads/buildings/', {}, headers=FETCH).status_code), (False, 403))

    def test_a_folder_of_a_building_is_under_its_line_or_under_buildings_where_it_is_the_one(self):
        forms = Folder.objects.create(name='Forms', building=self.south)
        trips = Folder.objects.create(name='Trips', parent=forms, building=self.south)
        self.file('Trip.pdf', building=self.south, folder=trips)
        _, reader = self.role('Readers', downloads='view')
        address = paths.folder_path(trips, paths.Known())
        lines = lambda user: [(line['name'], line['sub']) for line in self.get(user, address).context['stack']['up']]
        self.assertEqual(lines(reader), [('Buildings', 'Southside · 1 file'), ('Forms', '')])
        self.assertEqual(lines(self.it), [('Buildings', '1 file'), ('Southside', ''), ('Forms', '')])

    def test_a_manager_given_no_general_has_buildings_alone(self):
        self.signed_in()
        payroll = Folder.objects.create(name='Payroll')
        self.file('Salaries-2026.pdf', folder=payroll)
        top = self.file('Hidden-Handbook.pdf')
        top.tags.add(Tag.objects.create(name='Confidential-Tag'))
        tag = top.tags.get()
        _, manager = self.role('Office', downloads='')
        self.north.manager_accounts.add(manager)
        self.file('Trip.pdf', building=self.north)
        theirs = paths.place_path('building', self.north.pk, paths.Known())
        self.assertEqual((downloads.collections(get_user_model().objects.get(pk=manager.pk)), downloads.first_page(manager)), (['buildings'], theirs))
        # (Downloads itself leads to its first collection, Buildings, which is its one building: whatever was asked of it)
        for asked in ('/downloads/', f'/downloads/?tag={tag.pk}', '/downloads/?file=Hidden-Handbook.pdf', '/downloads/?q=handbook', '/downloads/?sort=size'):
            self.assertRedirects(self.get(manager, asked), theirs, fetch_redirect_response=False)
        page = self.get(manager, theirs)
        self.assertEqual(([c['key'] for c in [*page.context['stack']['before'], page.context['stack']['head'], *page.context['stack']['after']]], [f.filename for f in page.context['rows']]),
                         (['files:buildings'], ['Trip.pdf']))
        for word in ('Confidential-Tag', 'Hidden-Handbook', 'Salaries-2026', 'Payroll', 'files:general'):
            self.assertNotContains(page, word)
        for asked in ('/downloads/Payroll/', '/downloads/Payroll/Salaries-2026.pdf', '/downloads/Hidden-Handbook.pdf', '/downloads/Nothing/', '/downloads/Payroll'):
            self.assertEqual(self.get(manager, asked).status_code, 404, asked)
        self.assertEqual(self.client.post('/downloads/', {'new-folder': 'Mine'}, headers=FETCH).status_code, 404)
        self.assertEqual(self.get(manager, paths.file_path(Download.objects.get(filename='Trip.pdf'), paths.Known())).status_code, 200)        # (its own building's: its to have)
        self.assertEqual(sorted(Folder.objects.values_list('name', flat=True)), ['Payroll'])

    def test_a_building_may_not_be_named_what_looks_like_anothers_name_wherever_it_is_named(self):
        import json
        from inventory import mapfile
        bayside = Building.objects.create(name='Bayside Middle School (Demo)')
        f = self.file('trip.pdf', building=bayside)
        address = self.path(f)
        alike = 'Bayside Middle School (Demo\uff09'             # (a full-width parenthesis: the same name, looked at)
        self.client.force_login(self.it)
        for sent in ({'newbuilding': alike}, {f'b{self.south.pk}-name': alike}, {'newbuilding': 'BAYSIDE MIDDLE SCHOOL (DEMO)'}):
            said = self.client.post('/settings/buildings/', sent, headers=FETCH).json()
            self.assertEqual((said['ok'], 'A building named "Bayside Middle School (Demo)" already exists' in said['message'] or 'already exists' in said['message']), (False, True), sent)
        self.assertIn('and "Bayside Middle School (Demo\uff09" would be taken for it', self.client.post('/settings/buildings/', {'newbuilding': alike}, headers=FETCH).json()['message'])
        with self.assertRaisesMessage(ValidationError, 'already exists'):
            Building(name=alike).full_clean()
        data = json.loads(json.dumps(mapfile.dump_building(self.south)))
        data['building']['name'] = alike                        # (a map file bringing it: as one bringing a name taken)
        with self.assertRaisesMessage(ValueError, 'already exists. Choose Replace'):
            mapfile.load_building(data)
        self.assertEqual((Building.objects.filter(name=alike).exists(), self.path(f)), (False, address))        # (its address is its own still)
        # (Two of one name made before names were told apart so: each still changed in Settings, keeping its name.)
        twin = Building.objects.create(name='BAYSIDE MIDDLE SCHOOL (DEMO)')
        said = self.client.post('/settings/buildings/', {f'b{twin.pk}-name': twin.name, f'b{twin.pk}-notes': 'The old one'}, headers=FETCH).json()
        self.assertEqual((said['ok'], Building.objects.get(pk=twin.pk).notes), (True, 'The old one'), said)

    def test_a_name_is_kept_without_what_is_not_drawn_so_none_reads_as_another(self):
        """A zero-width space pasted with a name, a mark that turns the writing round, a control character: left out of a
        building's, a floor's, a room's, a person's, a device's, a model's and a type's name as it is kept (models.tidy)."""
        import json
        from inventory import mapfile
        from inventory.models import DeviceType, Floor, Person, Product, RoomType
        self.client.force_login(self.it)
        post = lambda url, **sent: self.client.post(url, sent, headers=FETCH).json()
        lab = Building.objects.create(name='Lab')
        for alike in ('La\u200bb', 'Lab\u200d', 'La\u00adb', '\u200fLab', 'L\x00ab'):          # (each read "Lab" exactly, and was a second building)
            said = post('/settings/buildings/', newbuilding=alike)
            self.assertEqual((said['ok'], 'A building named "Lab" already exists' in said['message']), (False, True), ascii(alike))
        self.assertEqual(post('/settings/buildings/', newbuilding='\u200b')['message'], 'Enter a name for the building.')          # (nothing of it is drawn)
        self.assertTrue(post('/settings/buildings/', **{'newbuilding': 'Gym\u200b \u202eAnnex', f'b{lab.pk}-newfloor': 'Up\u200bper'})['ok'])
        self.assertEqual((Building.objects.filter(name='Gym Annex').count(), Floor.objects.filter(building=lab, name='Upper').count()), (1, 1))
        # One saved with such a character before is that name still, to a second given plainly; and is changed as it was.
        old = Building.objects.create(name='Sho\u200bp')
        self.assertEqual(post('/settings/buildings/', newbuilding='Shop')['ok'], False)
        self.assertTrue(post('/settings/buildings/', **{f'b{old.pk}-notes': 'By the gate'})['ok'])
        self.assertEqual(Building.objects.get(pk=old.pk).notes, 'By the gate')
        data = json.loads(json.dumps(mapfile.dump_building(old)))          # (and its map file, as it was written, is taken)
        self.assertEqual(mapfile.load_building(data, replace=True).name, 'Sho\u200bp')
        # A person, a room, a device, a model and the two kinds of type.
        self.assertTrue(post('/people/', **{'new-first': 'Jo\u200b', 'new-last': 'Ro\u202ee\x07'})['ok'])
        self.assertEqual(Person.objects.filter(first_name='Jo', last_name='Roe').count(), 1)
        self.assertEqual(Person.split('Sam\u200b Lee\u200f'), ('Sam', 'Lee'))
        floor = lab.floors.first()
        send = lambda url, data: self.client.post(url, json.dumps(data), content_type='application/json').json()
        room = send('/api/rooms/', {'floor': floor.pk, 'number': '1\u200b', 'name': 'Stu\u200bdio', 'points': [[0, 0], [10, 0], [10, 10], [0, 10]]})
        device = send('/api/devices/', {'floor': floor.pk, 'type': self.ap.pk, 'name': 'AP\u200b-1\u202e', 'x': 2, 'y': 2, 'model': 'Aruba AP\u200b-515'})
        self.assertEqual((room['number'], room['name'], device['name'], Product.objects.get(name__startswith='AP').name), ('1', 'Studio', 'AP-1', 'AP-515'))
        self.assertTrue(post('/settings/types/', **{'new-name': 'Kio\u200bsk'})['ok'])
        self.assertTrue(post('/settings/types/rooms/', **{'newroomtype-name': 'Stu\u200bdio'})['ok'])
        self.assertEqual((DeviceType.objects.filter(name='Kiosk').count(), RoomType.objects.filter(name='Studio').count()), (1, 1))

    def test_a_logins_own_buildings_come_first(self):
        jane = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example')
        jane.rooms.add(self.south_room)
        login = self.email_login(jane)
        for b in (self.north, self.south):
            self.file('Trip.pdf', building=b)
        page = self.get(login, '/downloads/buildings/').context
        self.assertEqual([(r['title'], [c['name'] for c in r['rows']]) for r in page['under']], [('Your buildings', ['Southside']), ('Other buildings', ['Northgate'])])

    def test_a_manager_manages_their_buildings_files_and_folders_and_nothing_else(self):
        _, manager = self.role('Office', map='view', downloads='')          # (no General at all: a manager all the same)
        self.south.manager_accounts.add(manager)
        theirs, other = paths.place_path('building', self.south.pk, self.known), paths.place_path('building', self.north.pk, self.known)
        self.client.force_login(manager)
        self.assertEqual(self.client.get(theirs).status_code, 200)             # (even empty)
        self.assertEqual(self.client.get(other).status_code, 404)
        said = self.client.post(theirs, {'new-folder': 'Forms', 'new-file': [upload('Trip.pdf')], 'new-tag': 'Field trips'}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        f = Download.objects.get(filename='Trip.pdf')
        forms = Folder.objects.get(name='Forms')
        self.assertEqual((f.place, forms.place, [t.name for t in f.tags.all()]), (Place('building', self.south), Place('building', self.south), ['Field trips']))
        said = self.client.post(theirs, {f'f{f.pk}-in': 'Forms', f'o{forms.pk}-name': 'Trip forms'}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(self.path(Download.objects.get(pk=f.pk)), f'{theirs}Trip%20forms/Trip.pdf')
        self.assertEqual(self.client.post(other, {'new-folder': 'Mine'}, headers=FETCH).status_code, 404)
        self.assertEqual(self.client.post('/downloads/', {'new-folder': 'Mine'}, headers=FETCH).status_code, 404)          # (General: not there for it)
        self.assertRedirects(self.client.get('/downloads/'), theirs, fetch_redirect_response=False)          # (Downloads: Buildings, its one building)
        self.assertEqual(downloads.first_page(manager), theirs)
        said = self.client.post(theirs, {f'b{self.south.pk}-add': f'a{manager.pk}'}, headers=FETCH).json()
        self.assertEqual((said['ok'], 'Only an admin' in said['message']), (False, True))           # (who manages it: the admins' to say)
        self.assertEqual(self.client.get('/api/managers/?q=office').status_code, 403)                  # (nor is anyone found for it)
        page = self.client.get(theirs).content.decode()
        self.assertIn('Managers', page)
        self.assertNotIn('-unmanage', page)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.client.post(theirs, {f'o{forms.pk}-remove': self.drawn(theirs, forms)}, headers=FETCH).json()['ok'])
        self.assertFalse(Download.objects.filter(pk=f.pk).exists())
        _, reader = self.role('Readers', downloads='view')
        self.file('Map.pdf', building=self.south)
        self.assertNotIn('Managers', self.get(reader, theirs).content.decode())

    def test_a_person_merged_into_another_leaves_the_buildings_they_manage_to_the_one_kept(self):
        sam, jane = Person.objects.create(first_name='Sam', last_name='Rowe', email='srowe@school.example'), Person.objects.create(first_name='Jane', last_name='Doe')
        login = self.email_login(sam)
        self.south.managers.add(sam)
        self.client.force_login(self.it)
        said = self.client.post('/people/', {'p': [jane.pk], f'p{jane.pk}-merge': sam.pk}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(list(self.south.managers.all()), [jane])
        self.assertEqual(Account.objects.get(user=login).person, jane)              # (their login with them)
        self.assertTrue(downloads.manages(get_user_model().objects.get(pk=login.pk), Place('building', self.south)))

    def test_only_an_admin_merges_or_deletes_someone_who_manages_a_buildings_files(self):
        """(Merged into another, the other would manage them: whom an admin chooses. Deleted, the building would lose them.)"""
        sam, jane = Person.objects.create(first_name='Sam', last_name='Rowe'), Person.objects.create(first_name='Jane', last_name='Doe')
        self.south.managers.add(sam)
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        for sent in ({'p': [sam.pk], f'p{sam.pk}-remove': 'on'}, {'p': [jane.pk], f'p{jane.pk}-merge': sam.pk}):
            said = self.client.post('/people/', sent, headers=FETCH).json()
            self.assertEqual((said['ok'], 'Only an admin can' in said['message']), (False, True), sent)
        self.assertEqual((list(self.south.managers.all()), Person.objects.filter(pk=sam.pk).exists()), ([sam], True))

    def found(self, typed, has=''):
        """What Add a manager finds for what is typed (an admin's): (key, name, line) of each, and how many more."""
        self.client.force_login(self.it)
        answer = self.client.get('/api/managers/', {'q': typed, 'has': has}).json()
        return [(f['key'], f['name'], f['line']) for f in answer['found']], answer['more']

    def test_one_box_finds_anyone_by_name_people_and_local_accounts_a_few_at_a_time(self):
        from config import hosting
        jane = Person.objects.create(first_name='Jane', last_name='Doe', role='5th grade', email='jdoe@school.example')
        jan = Person.objects.create(first_name='Jan', last_name='Adams')          # (no address: no email login)
        _, desk = self.role('Jane Desk', downloads='view')
        _, power = self.role('Janitor', settings=True)                  # (a login with Settings: an admin, managing every building's already)
        self.email_login(jane)
        found, more = self.found('jan')
        self.assertEqual((found, more), ([(f'p{jan.pk}', 'Jan Adams', 'No email login'), (f'p{jane.pk}', 'Jane Doe', '5th grade'),
                                          (f'a{desk.pk}', 'jane-desk', 'Local account')], 0))          # (those a word of whose name begins so first: all of them here)
        self.assertEqual(self.found('doe jane')[0], [(f'p{jane.pk}', 'Jane Doe', '5th grade')])       # (every word, anywhere in the name)
        self.assertEqual(self.found('jan', has=f'p{jane.pk},a{desk.pk}')[0], [(f'p{jan.pk}', 'Jan Adams', 'No email login')])        # (those in the line already: not offered)
        self.assertEqual(self.found('it')[0], [])                       # (an admin is none)
        nell = Person.objects.create(first_name='Nell', last_name='Low', role='Counselor', email='nlow@school.example')
        from inventory import logins
        logins.sync()
        self.assertEqual(self.found('nell')[0], [(f'p{nell.pk}', 'Nell Low', 'Counselor · Not set up yet')])          # (why she can't be picked yet)
        self.email_login(nell)
        get_user_model().objects.filter(account__person=nell).update(is_active=False)
        self.assertEqual(self.found('nell')[0], [(f'p{nell.pk}', 'Nell Low', 'Counselor · Disabled')])          # (set up and disabled: picked all the same, said as such)
        cannot = lambda typed: [(f['key'], f['cannot']) for f in self.client.get('/api/managers/', {'q': typed}).json()['found']]
        self.assertEqual(cannot('jan') + cannot('nell'), [(f'p{jan.pk}', True), (f'p{jane.pk}', False), (f'a{desk.pk}', False), (f'p{nell.pk}', False)])          # (listed muted: no email login)
        self.assertEqual(self.found('')[0], [])
        for n in range(12):
            Person.objects.create(first_name=f'Pat{n:02}', last_name='Lee')
        found, more = self.found('pat')
        self.assertEqual((len(found), more), (6, 6))                    # (a few at a time: typing more finds the rest)
        answer = self.client.get('/api/managers/', {'q': 'jane'}).json()['found']
        self.assertEqual([(f['initials'], f['photo'], bool(f['icon'])) for f in answer], [('JD', '', False), ('', '', True)])          # (each with its mark: initials, a photo, or the account icon)
        hosting.save({'email_logins': False})
        self.assertEqual(self.found('jan')[0], [(f'a{desk.pk}', 'jane-desk', 'Local account')])          # (email logins off: nobody logs in with one, so local accounts alone)
        _, reader = self.role('Readers', downloads='view')
        self.client.force_login(reader)
        self.assertEqual(self.client.get('/api/managers/?q=jan').status_code, 403)          # (an admin's alone)

    def test_an_admin_adds_several_in_one_save_and_takes_them_off(self):
        from django.contrib.messages import get_messages
        jane = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example')
        sam = Person.objects.create(first_name='Sam', last_name='Rowe', email='srowe@school.example')
        login = self.email_login(jane)
        self.email_login(sam)
        _, desk = self.role('Desk', downloads='view')
        theirs = paths.place_path('building', self.south.pk, self.known)
        self.client.force_login(self.it)
        said = self.client.post(theirs, {f'b{self.south.pk}-add': [f'p{jane.pk}', f'p{sam.pk}', f'a{desk.pk}']}, headers=FETCH)
        self.assertTrue(said.json()['ok'], said.json())
        self.assertEqual((list(self.south.managers.all()), list(self.south.manager_accounts.all())), ([jane, sam], [desk]))
        self.assertIn('Jane Doe, Sam Rowe and desk now manage the files of Southside.', str(list(get_messages(said.wsgi_request))[-1]))
        self.assertTrue(downloads.manages(login, Place('building', self.south)))
        said = self.client.post(theirs, {f'b{self.south.pk}-add': f'p{jane.pk}'}, headers=FETCH).json()          # (one already a manager: nothing to add, and nothing said)
        self.assertEqual(said, {'ok': True})
        said = self.client.post(theirs, {f'b{self.south.pk}-unmanage': [f'p{jane.pk}', f'a{desk.pk}']}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual((list(self.south.managers.all()), self.south.manager_accounts.count()), ([sam], 0))

    def test_who_may_be_added_and_how_each_stands_on_their_chip(self):
        from config import hosting
        ready = Person.objects.create(first_name='Ready', last_name='Set', email='rset@school.example')
        waiting = Person.objects.create(first_name='Not', last_name='Yet', email='nyet@school.example')
        gone = Person.objects.create(first_name='Off', last_name='Line', email='oline@school.example')
        nobody = Person.objects.create(first_name='No', last_name='Address')
        self.email_login(ready)
        self.email_login(gone)
        get_user_model().objects.filter(account__person=gone).update(is_active=False)
        _, desk = self.role('Desk', downloads='view')
        _, power = self.role('Office', settings=True)
        theirs = paths.place_path('building', self.south.pk, self.known)
        self.client.force_login(self.it)
        # A person manages through their email login once they have set up their account (a login with no password yet is
        # set up by whoever types its address first): one not set up yet, or with no email login, is refused; a disabled
        # one is taken, and shown as such.
        for who, says in ((waiting, "Not Yet hasn't set up their account yet: add them once they have."), (nobody, "No Address hasn't set up their account yet: add them once they have."),
                          ((waiting, nobody), "No Address and Not Yet haven't set up their accounts yet: add them once they have.")):          # (in People's order)
            said = self.client.post(theirs, {f'b{self.south.pk}-add': [f'p{ready.pk}'] + [f'p{x.pk}' for x in (who if isinstance(who, tuple) else (who,))]}, headers=FETCH).json()
            self.assertEqual((said['ok'], says in said['message']), (False, True), said)
        self.assertEqual(self.south.managers.count(), 0)
        said = self.client.post(theirs, {f'b{self.south.pk}-add': [f'p{x.pk}' for x in (ready, gone)] + [f'a{desk.pk}']}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.south.managers.add(waiting, nobody)          # (made managers while that was allowed: their chips say how to put it right)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get(theirs).content.decode()
        chips = {m['key']: (m['says'], m['off']) for m in self.client.get(theirs).context['managers']}
        self.assertEqual(chips, {f'p{ready.pk}': ('', False),
                                 f'p{waiting.pk}': ('Not Yet has not set up their account yet, and cannot while they manage these files: take them off, and add them back once they have.', False),
                                 f'p{gone.pk}': ("Off Line's login is disabled: they manage these files once it is enabled.", True),
                                 f'p{nobody.pk}': ('No Address has no email login: take them off, and add them back once they have one and have set up their account.', False),
                                 f'a{desk.pk}': ('', False)})
        self.assertIn('title="Not Yet has not set up their account yet, and cannot while they manage these files: take them off, and add them back once they have."', page)
        self.assertEqual(page.count('<span class="tag off">Disabled</span>'), 1)              # (a disabled login, shown as such)
        self.assertIn('placeholder="Add a manager"', page)
        for sent, says in (({f'b{self.south.pk}-add': 'a' + str(self.it.pk)}, 'is an admin'), ({f'b{self.south.pk}-add': f'a{power.pk}'}, 'is an admin'),
                           ({f'b{self.south.pk}-add': 'p999999'}, 'no longer here'), ({f'b{self.south.pk}-add': 'a999999'}, 'no longer here')):
            said = self.client.post(theirs, sent, headers=FETCH).json()
            self.assertEqual((said['ok'], says in said['message']), (False, True), sent)
        # Nor a login given the Guest preset, which anyone could be: it manages no files, and Add a manager does not offer it.
        from inventory.models import Account, Role
        wanderer = get_user_model().objects.create_user('front-desk-guest', password='x')
        Account.objects.create(user=wanderer, role=Role.objects.get(key='guest'))
        said = self.client.post(theirs, {f'b{self.south.pk}-add': f'a{wanderer.pk}'}, headers=FETCH).json()
        self.assertEqual((said['ok'], 'front-desk-guest has the Guest permissions, which manage no files' in said['message']), (False, True), said)
        self.assertEqual([f['key'] for f in self.client.get('/api/managers/?q=front').json()['found']], [])
        hosting.save({'email_logins': False})
        sam = Person.objects.create(first_name='Sam', last_name='Rowe')
        said = self.client.post(theirs, {f'b{self.south.pk}-add': f'p{sam.pk}'}, headers=FETCH).json()
        self.assertEqual((said['ok'], 'Email logins are off, so Sam Rowe could not log in to manage these files' in said['message']), (False, True), said)
        page = self.client.get(theirs).content.decode()
        self.assertIn('placeholder="Add a local account"', page)                          # (the box says what it finds now)
        self.assertEqual(page.count('manages these files once they are on."'), 4)          # (the people stay, said as such)
        self.assertEqual(self.client.post(theirs, {f'b{self.south.pk}-add': f'a{desk.pk}', f'b{self.south.pk}-unmanage': f'p{nobody.pk}'}, headers=FETCH).json()['ok'], True)
        hosting.save({'email_logins': True})
        page = self.get(desk, theirs).content.decode()                     # (a manager is shown the others' names alone: how a login stands is the admins' business)
        self.assertEqual(('Off Line' in page, 'tag off">Disabled' in page, 'set up their account' in page, 'login is disabled' in page), (True, False, False, False))

    def test_namesakes_are_told_apart_by_their_job_titles(self):
        from django.contrib.messages import get_messages
        fifth = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example', role='5th grade')
        counselor = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe2@school.example', role='Counselor')
        self.email_login(fifth)
        self.email_login(counselor)
        theirs = paths.place_path('building', self.south.pk, self.known)
        self.client.force_login(self.it)
        for sent, said_so in (('add', 'now manage the files of Southside.'), ('unmanage', 'no longer manage the files of Southside.')):
            said = self.client.post(theirs, {f'b{self.south.pk}-{sent}': [f'p{fifth.pk}', f'p{counselor.pk}']}, headers=FETCH)
            self.assertTrue(said.json()['ok'], said.json())
            message = str(list(get_messages(said.wsgi_request))[-1])
            self.assertEqual(sorted(re.findall(r'Jane Doe \(([^)]*)\)', message)) + [said_so in message], ['5th grade', 'Counselor', True], message)

    def test_a_building_replaced_from_a_map_file_keeps_who_may_see_it_so_its_directory_is_shown_no_wider(self):
        from inventory import mapfile
        self.south.hidden = True
        self.south.save()
        self.file('Payroll.pdf', building=self.south)
        data = __import__('json').loads(__import__('json').dumps(mapfile.dump_building(self.south)))
        data['building']['hidden'] = False
        loaded = mapfile.load_building(data, replace=True)
        self.assertEqual((loaded.hidden, Download.objects.get(filename='Payroll.pdf').building), (True, loaded))
        self.assertIn('It is still hidden here, as it was; the file has it shown.', ' '.join(loaded.left_out))

    def test_a_directory_stays_with_its_building_replaced_from_a_map_file_and_keeps_it_from_being_deleted(self):
        from inventory import mapfile
        forms = Folder.objects.create(name='Forms', building=self.south)
        f = self.file('Trip.pdf', building=self.south, folder=forms, tags=())
        f.tags.add(Tag.objects.create(name='Trips', building=self.south))
        _, desk = self.role('Desk', downloads='view')
        self.south.manager_accounts.add(desk)
        data = __import__('json').loads(__import__('json').dumps(mapfile.dump_building(self.south)))
        with self.captureOnCommitCallbacks(execute=True):
            again = mapfile.load_building(data, replace=True)
        f = Download.objects.get(pk=f.pk)
        self.assertEqual((f.building, f.folder.building, [t.building for t in f.tags.all()], list(again.manager_accounts.all())), (again, again, [again], [desk]))
        self.assertTrue(Path(f.file.path).exists())
        Room.objects.filter(floor__building=again).delete()             # (its rooms gone, its files are still in its directory)
        self.client.force_login(self.it)
        said = self.client.post('/settings/buildings/', {f'b{again.pk}-remove': 'on'}, headers=FETCH).json()
        self.assertEqual((said['ok'], 'files or folders in its directory' in said['message']), (False, True), said)


class MyFilesTests(PlacesBase):
    """My files for every login: an email login's are its person's, a local account's its own, an admin's its own by
    its own switch (Account.own_files); never the guest's. Turned off, a login's files are kept, out of its sight, for
    the admins to manage in Users, which lists everyone's but one's own."""

    def users(self, **sent):
        self.client.force_login(self.it)
        return self.client.post('/settings/', {**sent, 'confirm-password': 'x'}, headers=FETCH).json()

    def test_every_login_but_the_guest_may_have_them_at_its_own_address(self):
        _, desk = self.role('Desk', downloads='view', own_files=True)
        jane = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example')
        login = self.email_login(jane)
        Role.objects.filter(key='email').update(own_files=True)
        Account.objects.create(user=self.it, own_files=True)
        for user, place, address in ((desk, Place('account', desk), f'/downloads/accounts/{desk.pk}/'), (get_user_model().objects.get(pk=login.pk), Place('person', jane), '/downloads/people/Jane%20Doe/'),
                                     (get_user_model().objects.get(pk=self.it.pk), Place('account', self.it), f'/downloads/accounts/{self.it.pk}/')):
            self.assertEqual((access.has_my_files(user), access.own_place(user), downloads.first_page(user)), (True, place, address), user)
            page = self.get(user, address).context
            self.assertEqual((page['collection'], page['stack']['head']['name'], page['page'].views[0]), ('mine', 'My files', 'mine'))
            self.assertTrue(self.client.post(address, {'new-file': [upload('mine.txt')], 'new-folder': 'Lessons'}, headers=FETCH).json()['ok'])
            self.assertTrue(Download.objects.filter(place.files(), filename='mine.txt').exists() and Folder.objects.filter(place.kept(), name='Lessons').exists())
        Role.objects.filter(key='guest').update(own_files=True, downloads='view')
        self.assertFalse(access.has_my_files(access.set_guest(True)))

    def test_an_admins_switch_is_its_own_in_its_window_and_leaves_it_an_admin(self):
        other = get_user_model().objects.create_user('second-admin', password='x', is_staff=True, is_superuser=True)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/settings/').content.decode()
        import re
        boxes = lambda name: re.findall(rf'<input [^>]*name="user{self.it.pk}-p-{name}"[^>]*>', page)
        self.assertEqual([('disabled' in box) for box in boxes('own_files')], [False])          # (in its own window too, the rest fixed)
        self.assertTrue(boxes('map') and all('disabled' in box for box in boxes('map')))
        self.assertNotIn('guest-p-own_files', page)                         # (no files of its own for the guest)
        said = self.users(**{f'user{other.pk}-role': 'admin', f'user{other.pk}-p-own_files': 'on', f'user{self.it.pk}-role': 'admin', f'user{self.it.pk}-p-own_files': 'on'})
        self.assertTrue(said['ok'], said)
        for user in (other, self.it):
            user = get_user_model().objects.get(pk=user.pk)
            self.assertEqual((access.kind(user), access.has_my_files(user), Account.objects.get(user=user).role), ('admin', True, None))
        self.client.post('/settings/', {f'user{other.pk}-role': 'admin', f'user{other.pk}-p-own_files': '', 'confirm-password': 'x'}, headers=FETCH)
        self.assertFalse(access.has_my_files(get_user_model().objects.get(pk=other.pk)))
        said = self.client.post('/settings/', {f'user{other.pk}-role': 'admin', f'user{other.pk}-p-own_files': 'on'}, headers=FETCH).json()
        self.assertEqual(said.get('password'), True)                         # (a change to what a login may do: the admin's password first)

    def test_turned_off_its_files_are_kept_out_of_its_sight_for_the_admins(self):
        role, desk = self.role('Desk', downloads='view', own_files=True)
        mine = self.file('notes.pdf', account=desk)
        self.assertEqual(self.get(desk, self.path(mine)).status_code, 200)
        role.own_files = False
        role.save()
        desk = get_user_model().objects.get(pk=desk.pk)
        self.assertEqual((self.get(desk, self.path(mine)).status_code, self.get(desk, '/downloads/').context['page'].views), (404, ['general']))
        page = self.get(self.it, '/downloads/people/').context
        self.assertEqual([(r['title'], [c['name'] for c in r['rows']]) for r in page['under'] if r['title'] == 'Accounts'], [('Accounts', ['desk'])])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.client.post(paths.place_path('account', desk.pk, self.known), {f'f{mine.pk}-remove': 'on'}, headers=FETCH).json()['ok'])
        self.assertFalse(Download.objects.exists())

    def test_ones_own_are_my_files_and_not_listed_among_everyones(self):
        Account.objects.create(user=self.it, own_files=True)
        self.file('mine.pdf', account=self.it)
        _, desk = self.role('Desk', downloads='view')
        self.file('theirs.pdf', account=desk)
        page = self.get(get_user_model().objects.get(pk=self.it.pk), '/downloads/people/').context
        self.assertEqual([[c['name'] for c in r['rows']] for r in page['under'] if r['title'] == 'Accounts'], [['desk']])

    def test_an_account_whose_my_files_hold_anything_is_not_deleted_with_them(self):
        _, desk = self.role('Desk', downloads='view', own_files=True)
        f = self.file('notes.pdf', account=desk)
        Folder.objects.create(name='Old', account=desk)
        self.client.force_login(self.it)
        sent = {'user': [desk.pk], f'user{desk.pk}-remove': 'on', 'confirm-password': 'x'}
        said = self.client.post('/settings/', sent, headers=FETCH).json()
        self.assertEqual((said['ok'], f'desk still has 1 file and 1 folder in its My files (/downloads/accounts/{desk.pk}/ in Downloads)' in said['message']), (False, True), said)
        self.assertTrue(get_user_model().objects.filter(pk=desk.pk).exists())
        f.delete()
        Folder.objects.filter(account=desk).delete()
        self.assertTrue(self.client.post('/settings/', sent, headers=FETCH).json()['ok'])
        self.assertFalse(get_user_model().objects.filter(pk=desk.pk).exists())

    def test_a_persons_folders_count_as_their_files_do_when_they_are_deleted_or_merged(self):
        jane, twin = Person.objects.create(first_name='Jane', last_name='Doe'), Person.objects.create(first_name='Jane', last_name='Doe')
        Folder.objects.create(name='Lessons', person=jane)
        Folder.objects.create(name='Videos', person=twin)
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        for sent in ({'p': [jane.pk], f'p{jane.pk}-remove': 'on'}, {'p': [jane.pk], f'p{jane.pk}-merge': twin.pk}):
            said = self.client.post('/people/', sent, headers=FETCH).json()
            self.assertEqual((said['ok'], 'Only an admin can' in said['message']), (False, True), sent)
        self.assertEqual(Folder.objects.count(), 2)

    def test_their_page_says_their_folders_go_with_them_as_their_files_do(self):
        jane = Person.objects.create(first_name='Jane', last_name='Doe')
        Folder.objects.create(name='Lessons', person=jane)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        self.assertContains(self.client.get(f'/people/{jane.pk}/'), 'The 1 folder kept for them is deleted; merged instead, it moves to the entry kept.')
        self.file('notes.pdf', person=jane)
        self.file('plan.pdf', person=jane)
        self.assertContains(self.client.get(f'/people/{jane.pk}/'), 'The 2 files and 1 folder kept for them are deleted; merged instead, they move to the entry kept.')

    def test_an_admin_adds_a_local_accounts_first_file_at_the_front_by_its_username(self):
        _, desk = self.role('Desk', downloads='view', own_files=True)           # (with My files: Users is there, for its files)
        self.client.force_login(self.it)
        said = self.client.post('/downloads/people/', {'new-file': [upload('Welcome.pdf')], 'new-for': 'person', 'new-person': 'DESK'}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(Download.objects.get().place, Place('account', desk))


class UsersTests(PlacesBase):
    """Users, the admins' collection of everyone's own files, is offered only while it is wanted: while some login that
    can log in has My files on, or files or folders are kept for someone. Otherwise it is not in the panel, and its
    addresses are not found, as those of a collection a login does not have are not."""

    def setUp(self):
        super().setUp()
        self.jane = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example')
        self.desk_role, self.desk = self.role('Desk', downloads='view')

    def there(self):
        """Whether an admin has Users now: in the panel, and at its addresses (its front, a person's, an account's),
        all of them or none."""
        listed = 'people' in downloads.collections(get_user_model().objects.get(pk=self.it.pk))        # (asked afresh: a login keeps what it was told for one request)
        page = self.get(self.it, '/downloads/')
        self.assertEqual('files:people' in page.content.decode(), listed)
        pages = [self.get(self.it, address).status_code for address in ('/downloads/people/', paths.place_path('person', self.jane.pk, paths.Known()),
                                                                          paths.place_path('account', self.desk.pk, paths.Known()))]
        self.assertEqual(pages, [200] * 3 if listed else [404] * 3)
        return listed

    def test_it_is_there_while_some_login_that_can_log_in_has_my_files_on(self):
        from config import hosting
        self.assertFalse(self.there())              # (nobody has My files, and nothing is kept for anyone)
        self.desk_role.own_files = True
        self.desk_role.save()
        self.assertTrue(self.there())               # (a local account, by its permissions)
        get_user_model().objects.filter(pk=self.desk.pk).update(is_active=False)
        self.assertFalse(self.there())              # (one that cannot log in has no use for them)
        Role.objects.filter(key='email').update(own_files=True)
        self.assertFalse(self.there())              # (the email logins' preset, with email logins off: nobody logs in with one)
        self.email_login(self.jane)
        self.assertTrue(self.there())
        hosting.save({'email_logins': False})
        self.assertFalse(self.there())
        Account.objects.create(user=self.it, own_files=True)
        self.assertFalse(self.there())              # (an admin's own switch: its own are its My files, nothing of anyone else's)
        other = get_user_model().objects.create_user('second-admin', password='x', is_staff=True)
        Account.objects.create(user=other, own_files=True)
        self.assertTrue(self.there())               # (another admin's)

    def test_a_lone_admin_whose_only_files_are_its_own_has_no_users(self):
        Account.objects.create(user=self.it, own_files=True)
        self.file('Mine.pdf', account=self.it)
        Folder.objects.create(name='Mine', account=self.it)
        self.assertFalse(self.there())              # (they are its My files, which Users leaves out: nothing would be in it)
        self.file('Notes.pdf', person=self.jane)
        self.assertTrue(self.there())               # (another's: Users is there)

    def test_it_is_there_while_anything_is_kept_for_someone(self):
        with self.captureOnCommitCallbacks(execute=True):
            f = self.file('Notes.pdf', person=self.jane)
        self.assertTrue(self.there())               # (with nobody's My files on: the admins' to look at, or delete)
        with self.captureOnCommitCallbacks(execute=True):
            f.delete()
        self.assertFalse(self.there())
        Folder.objects.create(name='Scans', account=self.desk)
        self.assertTrue(self.there())               # (a folder, even an empty one)

    def test_one_kept_for_by_folders_alone_is_listed_saying_so(self):
        self.client.force_login(self.it)
        self.assertNotContains(self.client.get(f'/people/{self.jane.pk}/'), 'In Downloads')
        Folder.objects.create(name='Lessons', person=self.jane)          # (her files deleted, the folder left; or made with My files, then My files turned off)
        Folder.objects.create(name='Scans', account=self.desk)
        self.assertTrue(self.there())
        rows = {c['name']: c['sub'] for r in self.get(self.it, '/downloads/people/').context['under'] for c in r['rows']}
        self.assertEqual((rows.get('Jane Doe'), rows.get('desk')), ('1 folder', '1 folder'))          # (what Users is there for: listed, each saying what they hold)
        self.file('Notes.pdf', person=self.jane)
        rows = {c['name']: c['sub'] for r in self.get(self.it, '/downloads/people/').context['under'] for c in r['rows']}
        self.assertEqual(rows.get('Jane Doe'), '1 file')
        self.client.force_login(self.it)
        self.assertContains(self.client.get(f'/people/{self.jane.pk}/'), 'In Downloads')          # (her page leads there, files or folders)

    def test_a_persons_page_keeps_their_files_for_an_admin_whatever_users_shows(self):
        self.assertFalse(self.there())
        self.client.force_login(self.it)
        self.assertContains(self.client.get(f'/people/{self.jane.pk}/'), 'id="files"')         # (their Files, with Add files)
        said = self.client.post(f'/people/{self.jane.pk}/', {'new-file': [upload('Plan.pdf')], 'new-for': 'person', 'new-person-id': self.jane.pk}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertTrue(self.there())               # (and the first kept there brings Users)

    def test_whose_finds_anyone_as_it_is_typed_and_the_files_go_to_whom_was_picked(self):
        self.desk_role.own_files = True
        self.desk_role.save()
        twin = Person.objects.create(first_name='Jane', last_name='Doe', role='Counselor')       # (two of one name: told apart by the one picked)
        self.client.force_login(self.it)
        found = self.client.get('/api/whose/', {'q': 'jane'}).json()
        self.assertEqual(sorted((f['key'], f['line']) for f in found['found']), sorted([(f'p{self.jane.pk}', ''), (f'p{twin.pk}', 'Counselor')]))
        self.assertEqual([(f['key'], f['line']) for f in self.client.get('/api/whose/', {'q': 'desk'}).json()['found']], [(f'a{self.desk.pk}', 'Local account')])
        add = lambda name, typed, whose: self.client.post('/downloads/people/', {'new-file': [upload(name)], 'new-for': 'person', 'new-person': typed, 'new-whose': whose}, headers=FETCH).json()
        said = add('Plan.pdf', 'Jane Doe', f'p{twin.pk}')
        self.assertTrue(said['ok'], said)
        self.assertEqual(Download.objects.get(filename='Plan.pdf').person, twin)         # (the one picked, though two have the name)
        self.assertTrue(add('Scan.pdf', 'desk', f'a{self.desk.pk}')['ok'])
        self.assertEqual(Download.objects.get(filename='Scan.pdf').place, Place('account', self.desk))
        said = add('x.pdf', 'Somebody', 'p999999')
        self.assertEqual((said['ok'], 'no longer here' in said['message']), (False, True))
        said = add('y.pdf', 'Jane Doe', '')                 # (typed, not picked: a name two share is a question, as ever)
        self.assertEqual((said['ok'], '2 people are called "Jane Doe"' in said['message']), (False, True), said)
        _, reader = self.role('Readers', downloads='view')
        self.client.force_login(reader)
        self.assertEqual(self.client.get('/api/whose/?q=jane').status_code, 403)

    def test_an_accounts_files_lead_an_admin_to_its_row_in_settings(self):
        self.file('Scan.pdf', account=self.desk)
        page = self.get(self.it, paths.place_path('account', self.desk.pk, paths.Known()))
        self.assertContains(page, f'href="/settings/#account{self.desk.pk}">Open in Settings')
        self.assertContains(self.get(self.it, '/settings/'), f'id="account{self.desk.pk}"')

    def test_a_save_that_takes_the_last_of_it_away_draws_the_page_where_downloads_opens(self):
        first, second = self.file('One.pdf', person=self.jane), self.file('Two.pdf', person=self.jane)
        hers = paths.place_path('person', self.jane.pk, paths.Known())
        self.client.force_login(self.it)
        self.assertEqual(self.client.post(hers, {'open': hers, f'f{first.pk}-remove': 'on'}, headers=FETCH).json(), {'ok': True})        # (one left: the page stands)
        self.assertEqual(self.client.post(hers, {'open': hers, f'f{second.pk}-remove': 'on'}, headers=FETCH).json(), {'ok': True, 'at': '/downloads/'})
        self.assertFalse(self.there())


class WhoseTests(PlacesBase):
    """In a list of several things' files (Users' front, Buildings', Devices & models'), what each is for (Whose, For)
    leads to that thing's own files here, at the address its choice in the panel has, what is looked at kept, gone to in
    place as that choice is; the thing's own page (People, the map, the model's) is a press away from there."""

    def test_users_front_leads_to_each_ones_files_as_the_panel_does(self):
        jane = Person.objects.create(first_name='Jane', last_name='Doe')
        jane.rooms.add(self.room)
        _, desk = self.role('Desk', downloads='view')
        self.file('Plan.pdf', person=jane)
        self.file('Scan.pdf', account=desk)
        page = self.get(self.it, '/downloads/people/?sort=-size')
        listed = {c['name']: c['url'] for r in page.context['under'] for c in r['rows'] if r['title'] in ('People', 'Accounts')}
        self.assertEqual({f.filename: f.home for f in page.context['rows']}, {'Plan.pdf': listed['Jane Doe'], 'Scan.pdf': listed['desk']})
        self.assertEqual(listed['Jane Doe'], '/downloads/people/Jane%20Doe/?sort=-size')
        self.assertContains(page, '<a class="ref" href="/downloads/people/Jane%20Doe/?sort=-size" title="Open Jane Doe&#x27;s files" data-go data-down>')
        page = self.get(self.it, f'/downloads/people/?building={self.floor.building_id}').context          # (a building chosen: under it, as its list has them)
        self.assertEqual([f.home for f in page['rows']], [c['url'] for c in page['under'][0]['rows']])
        self.assertIn(f'building={self.floor.building_id}', page['rows'][0].home)
        self.assertContains(self.get(self.it, listed['Jane Doe']), f'href="/people/{jane.pk}/">Open their page')          # (their own page, from theirs)

    def test_buildings_front_leads_to_each_buildings_directory_and_that_to_the_map(self):
        south = Building.objects.create(name='Southside')
        self.file('Trip.pdf', building=south)
        self.file('Map.pdf', building=self.floor.building)
        page = self.get(self.it, '/downloads/buildings/?q=pdf').context
        listed = {c['name']: c['url'] for c in page['under'][0]['rows']}
        self.assertEqual({f.filename: f.home for f in page['rows']}, {'Map.pdf': listed['Northgate'], 'Trip.pdf': listed['Southside']})
        self.assertEqual(listed['Southside'], '/downloads/buildings/Southside/?q=pdf')
        self.assertContains(self.get(self.it, '/downloads/buildings/Northgate/'), f'href="/?building={self.floor.building_id}">Show on the map')
        _, reader = self.role('Readers', downloads='view', map='')
        self.assertNotContains(self.get(reader, '/downloads/buildings/Northgate/'), 'Show on the map')          # (no map: no way there)

    def test_devices_and_models_lead_to_each_models_and_devices_own(self):
        model = Product.objects.create(maker='HP', name='LaserJet')
        device = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', x=1, y=1, product=model)
        self.file('driver.zip', product=model)
        self.file('config.txt', device=device)
        page = self.get(self.it, '/downloads/models/').context
        under = {c['name']: c['url'] for r in page['under'] for c in r['rows']}
        self.assertEqual({f.filename: f.home for f in page['rows']}, {'driver.zip': under['HP LaserJet'], 'config.txt': under['AP-1']})
        self.assertEqual((under['HP LaserJet'], under['AP-1']), ('/downloads/models/HP%20LaserJet/', f'/downloads/devices/{device.pk}/'))
        self.assertContains(self.get(self.it, f'/downloads/devices/{device.pk}/'), 'Show on the map')
        self.assertContains(self.get(self.it, '/downloads/models/HP%20LaserJet/'), "Open the model's page")


class AfterSaveTests(PlacesBase):
    """What a Save says it did, in words, and where the page stands once it has gone through: a folder open that is
    renamed, moved or deleted, a file open at its own level renamed or deleted, a tag chosen deleted."""

    def save(self, address, open_at=None, **sent):
        self.client.force_login(self.it)
        return self.client.post(address, {'open': open_at or address, **sent}, headers=FETCH).json()

    def said(self, address, user=None, **sent):
        """What a save says it did (shown on the page drawn after it)."""
        from django.contrib.messages import get_messages
        self.client.force_login(user or self.it)
        r = self.client.post(address, sent, headers=FETCH)
        self.assertTrue(r.json()['ok'], r.json())
        return str(list(get_messages(r.wsgi_request))[-1])          # (this save's: the last, after any not yet shown)

    def test_the_page_is_sent_where_what_it_has_open_now_stands(self):
        hr = Folder.objects.create(name='HR')
        forms = Folder.objects.create(name='Forms', parent=hr)
        f = self.file('Leave.pdf', folder=forms)
        said = self.save('/downloads/HR/Forms/', **{f'o{forms.pk}-name': 'Leave forms'})
        self.assertEqual((said['ok'], said.get('at')), (True, '/downloads/HR/Leave%20forms/'), said)
        said = self.save('/downloads/HR/Leave%20forms/', open_at='/downloads/HR/Leave%20forms/?file=Leave.pdf', **{f'f{f.pk}-name': 'Leave request'})
        self.assertEqual(said.get('at'), '/downloads/HR/Leave%20forms/?file=Leave+request.pdf')
        said = self.save('/downloads/HR/Leave%20forms/', open_at='/downloads/HR/Leave%20forms/?file=Leave+request.pdf', **{f'f{f.pk}-in': 'HR'})
        self.assertEqual(said.get('at'), '/downloads/HR/?file=Leave+request.pdf')            # (moved at its own level: open in its new folder)
        self.assertNotIn('at', self.save('/downloads/HR/', **{f'f{f.pk}-notes': 'Signed'}))          # (nothing open moved: the page stays)
        tag = Tag.objects.create(name='Urgent')
        f.tags.add(tag)
        self.assertNotIn('at', self.save('/downloads/', open_at=f'/downloads/?tag={tag.pk}', **{f't{tag.pk}-name': 'Pressing'}))     # (its address is its id)
        self.assertEqual(self.save('/downloads/', open_at=f'/downloads/?tag={tag.pk}&sort=size', **{f't{tag.pk}-remove': 'on'}).get('at'), '/downloads/?sort=size')
        said = self.save('/downloads/HR/Leave%20forms/', **{f'o{forms.pk}-remove': self.drawn('/downloads/HR/Leave%20forms/', forms)})
        self.assertEqual(said.get('at'), '/downloads/HR/')                 # (deleted: the folder over it)
        self.client.force_login(self.it)                                    # (and without the page's script, the same: sent there)
        r = self.client.post('/downloads/HR/', {'open': '/downloads/HR/', f'o{hr.pk}-name': 'Staff'})
        self.assertRedirects(r, '/downloads/Staff/', fetch_redirect_response=False)

    def test_what_happened_to_tags_is_said_and_files_added_to_ones_own_are_added_to_my_files(self):
        f, g = self.file('a.pdf'), self.file('b.pdf')
        old = Tag.objects.create(name='Old')
        f.tags.add(old)
        said = self.said('/downloads/', **{f'f{f.pk}-tag': 'Forms', f'f{g.pk}-tag': 'forms', f'f{f.pk}-untag': old.pk})
        self.assertEqual(said, 'Saved. Made the tag Forms. Tagged a.pdf and b.pdf with Forms. Took the tag Old off a.pdf. The tag Old is gone: no file or folder carries it now.')
        forms = Tag.objects.get(name='Forms')
        self.assertEqual(self.said('/downloads/', **{f't{forms.pk}-color': 'blue'}), 'Saved. Changed the color of the tag Forms.')
        self.assertEqual(self.said('/downloads/', **{f'f{f.pk}-notes': 'Signed'}), 'Saved. Changed the notes of a.pdf.')
        _, desk = self.role('Desk', downloads='view', own_files=True)
        self.assertEqual(self.said(f'/downloads/accounts/{desk.pk}/', desk, **{'new-file': [upload('Notes.pdf')]}), 'Saved. Added Notes.pdf to My files.')

    def test_add_folder_with_no_name_is_refused_in_words_and_not_offered_ten_deep(self):
        said = self.save('/downloads/', **{'new-folder': ' ', 'adding': 'folder'})
        self.assertEqual((said['ok'], said['message']), (False, 'Type a name for the new folder, then press Add folder.'))
        self.assertTrue(self.save('/downloads/', **{'new-folder': ''})['ok'])          # (a Save with the box left empty adds nothing, and is no fault)
        at = None
        for n in range(DEPTH):
            at = Folder.objects.create(name=f'Level {n + 1}', parent=at)
        self.client.force_login(self.it)
        self.assertEqual([self.client.get(self.path(x)).context['adds_folder'] for x in (at.parent, at)], [True, False])

    def test_the_lists_titles_and_lines_say_what_they_are(self):
        hr = Folder.objects.create(name='HR')
        self.file('a.pdf', folder=hr)
        self.client.force_login(self.it)
        front = self.client.get('/downloads/').context
        # (Nothing of the folders or the buildings under the stack: the folders are in the list, the buildings in Buildings.)
        self.assertEqual((front['under'], [(o.name, o.held) for o in front['folder_rows']]), ([], [('HR', '1 file')]))
        building_files = lambda: next(c for c in self.client.get('/downloads/').context['stack']['after'] if c['key'] == 'files:buildings')
        self.assertEqual((building_files()['url'], building_files()['sub']), (paths.place_path('building', self.floor.building_id, paths.Known()), 'Northgate · 0 files'))
        Building.objects.create(name='Southside')
        self.assertEqual((building_files()['url'], building_files()['sub']), ('/downloads/buildings/', '0 files'))      # (or all of them, a level down)
        page = self.client.get('/downloads/HR/')
        self.assertEqual(page.context['stack']['up'][0]['sub'], '1 file')                # (the collection's line says how many it holds, at every level)
        self.assertContains(page, '<title>HR – Downloads – ')
        self.client.cookies[cookie('editing')] = '1'
        tag = Tag.objects.create(name='Urgent')
        Download.objects.get().tags.add(tag)
        self.assertContains(self.client.get(f'/downloads/?tag={tag.pk}'), 'is taken off them." data-fileless>')         # (deleting a tag deletes no file: the question says nothing of files)
        self.assertRegex(self.client.get('/downloads/HR/').content.decode(), rf'name="o{hr.pk}-remove" value="1:0:[0-9a-f]{{16}}"')
        empty = Folder.objects.create(name='Empty')
        self.assertContains(self.client.get('/downloads/Empty/'), 'data-fileless>')
        jane = Person.objects.create(first_name='Jane', last_name='Doe', email='jdoe@school.example')
        login = self.email_login(jane)
        Role.objects.filter(key='email').update(own_files=True, downloads='view')
        r = self.get(login, '/downloads/')
        self.assertContains(r, '<title>General – My files – ')             # (its bar says My files: the page says what is open in it)
        self.assertContains(r, 'aria-current="page" aria-label="My files"')
        r = self.get(self.it, '/downloads/people/')
        self.assertEqual(r.content.decode().count('aria-current="page"'), 1)       # (Downloads alone, not People besides)
        self.assertIsNone(empty.parent)

    def test_each_level_has_its_own_lists_its_details_under_them_and_a_tag_is_a_step(self):
        import re
        hr = Folder.objects.create(name='HR')
        forms = Folder.objects.create(name='Forms', parent=hr)
        f = self.file('a.pdf', folder=forms)
        tag = Tag.objects.create(name='Urgent')
        f.tags.add(tag)
        self.client.force_login(self.it)
        top, there = (self.client.get(a).content.decode() for a in ('/downloads/', '/downloads/HR/'))
        # (One Tags list at every level, its title the same, so that it stands still as the level changes; what is known
        # of what is open under it.)
        self.assertEqual((top.count('<h3>Tags <em>'), there.count('<h3>Tags <em>')), (1, 1))
        self.assertLess(there.index('aria-label="Tags"'), there.index('<span>Holds</span>'))
        self.assertIn(f'data-set="tag={tag.pk}" data-keep data-clears="file rows" data-step', there)        # (a tag chosen: a step of the history)
        self.assertNotIn('data-layer="folder:', top)                # (no folder in the panel at a place's top)
        # (A model's files, edited: its name box alone in its cell, as wide as before, so the list keeps its room.)
        self.client.cookies[cookie('editing')] = '1'
        self.file('driver.zip', product=Product.objects.create(maker='HP', name='M402n'))
        cell = re.search(r'<td><div class="what">.*?</td>', self.client.get('/downloads/models/').content.decode(), re.S).group(0)
        self.assertNotIn('class="fields"', cell)


class FoldersInTheListTests(PlacesBase):
    """Folders go with the files: the stage lists the folders of what is open before its files, in the
    same list, and changes them in their rows while editing; the panel shows of the folders only the way down to the
    one open, its heading alone. The tags of what is open are the panel's filter, and work through the folders."""

    def setUp(self):
        super().setUp()
        self.a = Folder.objects.create(name='A')
        self.b = Folder.objects.create(name='B', parent=self.a)
        self.c = Folder.objects.create(name='C', parent=self.b)

    def stack(self, address, user=None):
        """The panel's stack at an address, read: (its lines, its heading, the others at the heading's level), and the
        titles of the lists under it."""
        page = self.get(user or self.it, address).context
        s = page['stack']
        return [line['name'] for line in s['up']], s['head']['name'], [c['name'] for c in s['before'] + s['after']], [r['title'] for r in page['under']]

    def test_the_panel_shows_of_the_folders_only_the_way_down_to_the_one_open(self):
        self.file('deep.pdf', folder=self.c).tags.add(Tag.objects.create(name='Forms'))
        everything = ['Buildings', 'Devices & models']           # (no Users: nobody has My files, and nothing is kept for anyone)
        self.assertEqual(self.stack('/downloads/'), ([], 'General', everything, ['Tags']))
        self.assertEqual(self.stack(self.path(self.c)), (['General', 'A', 'B'], 'C', [], ['Tags']))      # (alone: no folder about it)
        self.assertEqual(self.stack(self.path(self.b)), (['General', 'A'], 'B', [], ['Tags']))
        tag = Tag.objects.get()
        self.assertEqual(self.stack(f'/downloads/?tag={tag.pk}'), (['General'], 'Forms', [], []))         # (a tag chosen: its own level)
        self.assertEqual(self.stack(f'{self.path(self.b)}?tag={tag.pk}'), (['General', 'A', 'B'], 'Forms', [], []))
        for address in ('/downloads/', self.path(self.a), self.path(self.c)):
            page = self.get(self.it, address).context
            self.assertFalse([c for r in page['under'] for c in r['rows'] if c['key'].startswith('folder:')], address)
        # (Someone's files, as an admin: their buildings over them, their tags under them; their folders in the list.)
        jane = Person.objects.create(first_name='Jane', last_name='Doe')
        jane.rooms.add(self.room)
        lessons = Folder.objects.create(name='Lessons', person=jane)
        self.file('plan.pdf', person=jane, folder=lessons).tags.add(Tag.objects.create(name='Science', person=jane))
        hers = paths.place_path('person', jane.pk, paths.Known())
        self.assertEqual(self.stack(hers), (['Users', 'Northgate'], 'Jane Doe', [], ['Tags']))
        self.assertEqual([(o.name, o.held) for o in self.get(self.it, hers).context['folder_rows']], [('Lessons', '1 file')])
        self.assertEqual(self.stack(self.path(lessons)), (['Users', 'Northgate', 'Jane Doe'], 'Lessons', [], ['Tags']))
        # (One's own, My files: the heading among the collections, its folders a line once opened.)
        Account.objects.create(user=self.it, own_files=True)
        mine = Folder.objects.create(name='Mine', account=self.it)
        self.assertEqual(self.stack(self.path(mine))[:3], (['My files'], 'Mine', []))

    def test_the_list_holds_the_folders_first_with_what_is_in_them(self):
        self.file('a.pdf', folder=self.a)
        self.file('deep.pdf', folder=self.c)
        Folder.objects.create(name='Zebra')
        for name in ('first.txt', 'zzz.txt'):
            self.file(name)
        page = self.get(self.it, '/downloads/')
        rows = page.context['folder_rows']
        self.assertEqual([(o.name, o.held, o.size, o.url) for o in rows], [('A', '2 files', 20, '/downloads/A/'), ('Zebra', '0 files', 0, '/downloads/Zebra/')])
        self.assertEqual([f.filename for f in page.context['rows']], ['first.txt', 'zzz.txt'])
        self.assertContains(page, '<b>2</b> folders · <b>2</b> files')
        self.assertContains(page, '<a href="/downloads/A/" data-go data-down>A</a><small>2 files</small>')
        self.assertNotContains(page, 'data-drop=')                       # (nothing is dropped anywhere, Edit off)
        # (Sorted, the folders are put in order among themselves, and stand before the files: the largest, the newest.)
        Folder.objects.filter(name='Zebra').update(added=self.a.added.replace(year=self.a.added.year + 1))
        page = self.get(self.it, '/downloads/?sort=-size').context
        self.assertEqual(([o.name for o in page['folder_rows']], [o.url for o in page['folder_rows']]), (['A', 'Zebra'], ['/downloads/A/?sort=-size', '/downloads/Zebra/?sort=-size']))
        self.assertEqual([o.name for o in self.get(self.it, '/downloads/?sort=-added').context['folder_rows']], ['Zebra', 'A'])
        self.assertEqual([o.name for o in self.get(self.it, '/downloads/?sort=-name').context['folder_rows']], ['Zebra', 'A'])
        self.assertEqual([f.filename for f in self.get(self.it, '/downloads/?sort=-name').context['rows']], ['zzz.txt', 'first.txt'])
        # (A search: every match in and under what is open, flat; folders whose names match too, each saying where it is.)
        page = self.get(self.it, '/downloads/A/?q=c').context
        self.assertEqual(([(o.name, o.held) for o in page['folder_rows']], [f.filename for f in page['rows']]), ([('C', 'In A / B · 1 file')], []))
        page = self.get(self.it, '/downloads/?q=deep').context
        self.assertEqual(([o.name for o in page['folder_rows']], [(f.filename, f.folder_said) for f in page['rows']]), ([], [('deep.pdf', 'A / B / C')]))

    def test_with_edit_on_a_folder_row_still_says_what_it_holds(self):
        self.file('a.pdf', folder=self.a)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/').content.decode()
        self.assertRegex(page, rf'(?s)name="o{self.a.pk}-in"[^>]*></label>\s*<div class="fields reachbox inrow">.*?</div>\s*</div><small>1 file</small>')          # (under its boxes, the folder it is in and its access side by side, as it is under its name when read)

    def test_the_owners_example_a_tag_lists_what_carries_it_through_the_folders(self):
        """At the top of General, 1.file tagged boop, and a folder with no tag, folder 1, holding 2.file tagged
        boop: choosing boop lists 1.file and 2.file, the second saying it is in folder 1, and no folder (a tag is its
        file's own, as a Mac's Finder has it: folder 1 carries none); folder 1 opened, the tag still on, lists 2.file."""
        boop = Tag.objects.create(name='boop')
        self.file('1.file').tags.add(boop)
        folder_1 = Folder.objects.create(name='folder 1')
        self.file('2.file', folder=folder_1).tags.add(boop)
        self.file('3.file', folder=Folder.objects.create(name='folder 2'))          # (a folder with no file tagged boop: left out)
        self.file('4.file')
        page = self.get(self.it, f'/downloads/?tag={boop.pk}')
        self.assertEqual((page.context['folder_rows'], [(f.filename, f.folder_said) for f in page.context['rows']]), ([], [('1.file', ''), ('2.file', 'folder 1')]))          # (where each is: nothing for one in what is open)
        self.assertContains(page, '<b>2</b> files')
        self.assertContains(page, '<small>In folder 1</small>')
        self.assertEqual([(c['name'], c['n']) for c in [page.context['stack']['head']]], [('boop', 2)])          # (counted in what is open and every folder under it: what is listed)
        page = self.get(self.it, f'/downloads/folder%201/?tag={boop.pk}').context
        self.assertEqual(([o.name for o in page['folder_rows']], [(f.filename, f.folder_said) for f in page['rows']], page['stack']['head']['name'], [line['name'] for line in page['stack']['up']]),
                         ([], [('2.file', '')], 'boop', ['General', 'folder 1']))
        page = self.get(self.it, f'/downloads/folder%202/?tag={boop.pk}')            # (asked for where none carries it: nothing listed, and said so)
        self.assertEqual((page.context['folder_rows'], page.context['rows']), ([], []))
        self.assertContains(page, 'Nothing here is tagged boop')
        self.assertEqual([(o.name, o.held) for o in self.get(self.it, '/downloads/').context['folder_rows']], [('A', '0 files'), ('folder 1', '1 file'), ('folder 2', '1 file')])

    def count(self, address):
        """What the count over the list says, its words alone."""
        html = self.get(self.it, address).content.decode()
        said = re.search(r'<p class="count">(.*?)</p>', html, re.S).group(1)
        return ' '.join(re.sub(r'<[^>]+>', ' ', re.sub(r'<span class="tag">.*?</span>|<a class="clear".*?</a>', '', said, flags=re.S)).split())

    def test_the_count_says_what_is_listed(self):
        self.assertEqual(self.count('/downloads/'), '1 folder')                       # (folders alone: never none of the other)
        self.assertEqual(self.count(self.path(self.c)), '0 files')                     # (nothing at all: the bar says so, as over every list, and the empty state what to do)
        self.assertContains(self.get(self.it, self.path(self.c)), 'Nothing in this folder yet')
        self.file('deep.pdf', folder=self.c)
        self.assertEqual(self.count(self.path(self.c)), '1 file')                      # (files alone)
        for name in ('a.pdf', 'b.pdf'):
            self.file(name)
        Folder.objects.create(name='Z')
        self.assertEqual(self.count('/downloads/'), '2 folders · 2 files')
        page = self.get(self.it, '/downloads/')
        self.assertNotContains(page, 'Clear filters')
        self.assertContains(self.get(self.it, '/downloads/?q=pdf'), '<b>3</b> files')

    def test_clear_filters_lets_go_of_the_search_and_the_tag_together(self):
        boop = Tag.objects.create(name='boop')
        self.file('1.file').tags.add(boop)
        link = lambda address: re.search(r'<a class="clear"[^>]*>Clear filters</a>', self.get(self.it, address).content.decode())
        self.assertEqual(link(f'/downloads/?tag={boop.pk}&q=1&sort=-size').group(0),
                         '<a class="clear" href="?sort=-size" data-set="q=" data-clears="tag tagged rows" data-keep data-step>Clear filters</a>')          # (a tag let go of: a step of the history)
        self.assertEqual(link(f'/downloads/?tag={boop.pk}').group(0), '<a class="clear" href="?" data-set="q=" data-clears="tag tagged rows" data-keep data-step>Clear filters</a>')
        self.assertEqual(link('/downloads/?q=1').group(0), '<a class="clear" href="?" data-set="q=" data-clears="tag tagged rows" data-keep>Clear filters</a>')
        self.assertIsNone(link('/downloads/'))
        page = self.get(self.it, f'{self.path(self.c)}?tag={boop.pk}')              # (the empty state of a tag, too)
        self.assertContains(page, '<b>Nothing here is tagged boop</b><span><a href="?" data-set="q=" data-clears="tag tagged rows" data-keep data-step>Clear filters</a> to see every file here.</span>')

    def test_a_folders_row_is_changed_where_it_stands(self):
        self.file('a.pdf', folder=self.c)
        other = Folder.objects.create(name='Other')
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/downloads/A/').content.decode()
        b = self.b.pk
        # (Its name and the folder it is in, boxes where they stand; its icon, which still opens it, carried onto a folder,
        # its row where what is carried is put down; deleted with what is in it, which the question before Save says.)
        self.assertIn('<tr class="removable" data-row data-drop="A / B">', page)
        self.assertIn(f'href="/downloads/A/B/" data-go data-down draggable="false" data-carry="o{b}-in" data-path="A / B" data-room="8" data-name="B"', page)
        self.assertRegex(page, rf'<textarea name="o{b}-name"[^>]*>\nB</textarea>')
        self.assertIn(f'name="o{b}-in" value="A"', page)
        self.assertRegex(page, rf'data-says="B goes with what is in it: 1 file and 1 folder." ><input type="checkbox" name="o{b}-remove" value="1:1:[0-9a-f]{{16}}"')
        # (The lines over what is open take what is carried, its heading and the rows of the stack do not.)
        self.assertIn('data-layer="files:general" data-drop=""', page)
        self.assertIn(f'<div class="head" data-layer="folder:{self.a.pk}" data-opens-out >', page)          # (no row of the stack before it: it opens out, stack.js)
        self.assertEqual(page.count('data-drop='), 2)              # (General's line, B's row)
        page = self.client.get('/downloads/A/B/C/').content.decode()
        self.assertEqual(re.findall(r'data-drop="([^"]*)"', page), ['', 'A', 'A / B'])         # (the lines, the place's top and each folder over it)
        said = self.client.post('/downloads/A/', {f'o{b}-name': 'Bee', f'o{b}-in': 'Other'}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(self.path(Folder.objects.get(pk=b)), '/downloads/Other/Bee/')
        with self.captureOnCommitCallbacks(execute=True):
            said = self.client.post('/downloads/Other/', {f'o{b}-remove': self.drawn('/downloads/Other/', b)}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual((sorted(Folder.objects.values_list('name', flat=True)), Download.objects.exists(), other.files.exists()), (['A', 'Other'], False, False))


class FolderTagsTests(PlacesBase):
    """Folders carry tags too, as a Mac's do: changed in a folder's row and at its own level as a file's
    are, by whoever manages its place; counted in the panel's Tags with the files; listed by the filter when they carry
    the tag (opened plainly) or hold what does (opened with the tag kept); a tag goes when nothing carries it."""

    def save(self, address, user=None, **sent):
        self.client.force_login(user or self.it)
        return self.client.post(address, sent, headers=FETCH).json()

    def test_a_folders_tags_are_changed_in_its_row_and_at_its_level_by_whoever_manages_its_place(self):
        hr = Folder.objects.create(name='HR')
        forms = Folder.objects.create(name='Forms', parent=hr)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        row = self.client.get('/downloads/HR/').content.decode()
        self.assertIn(f'name="o{forms.pk}-tag" list="filetags"', row)                    # (in its row, where a file's is)
        said = self.save('/downloads/HR/', **{f'o{forms.pk}-tag': ['Policies', 'Templates']})
        self.assertTrue(said['ok'], said)
        self.assertEqual(sorted(forms.tags.values_list('name', flat=True)), ['Policies', 'Templates'])
        templates = Tag.objects.get(name='Templates')
        self.client.cookies[cookie('editing')] = '1'
        level = self.client.get('/downloads/HR/Forms/').content.decode()             # (and at its own level, under its heading)
        self.assertIn(f'name="o{forms.pk}-untag" value="{templates.pk}"', level)
        from django.contrib.messages import get_messages
        r = self.client.post('/downloads/HR/Forms/', {f'o{forms.pk}-untag': templates.pk}, headers=FETCH)
        self.assertEqual(str(list(get_messages(r.wsgi_request))[-1]), 'Saved. Took the tag Templates off the folder Forms. The tag Templates is gone: no file or folder carries it now.')
        self.assertEqual((list(forms.tags.values_list('name', flat=True)), Tag.objects.filter(name='Templates').exists()), (['Policies'], False))
        page = self.get(self.it, '/downloads/HR/')                                     # (read: its chips in the Tags column, and on its level's Tags line)
        self.assertContains(page, 'Policies</span>')
        self.assertRegex(self.get(self.it, '/downloads/HR/Forms/').content.decode(), r'<span>Tags</span><div class="v fields">\s*<div class="chips"><span class="tag"><span class="tagdot"[^>]*></span>Policies</span>')
        # (Changed only by whoever manages the place: a login that only reads it is refused, in words where it may look.)
        _, reader = self.role('Readers', downloads='view')
        self.assertEqual(self.client.post('/downloads/HR/', {}, headers=FETCH).status_code, 200)
        self.client.force_login(reader)
        self.assertEqual(self.client.post('/downloads/HR/', {f'o{forms.pk}-tag': 'Mine'}, headers=FETCH).status_code, 403)
        theirs = Folder.objects.create(name='Trips', building=self.floor.building)
        self.file('Trip.pdf', building=self.floor.building, folder=theirs)
        _, keeper = self.role('Keepers', downloads='edit')                             # (General to manage; the building's to read)
        said = self.save('/downloads/', keeper, **{f'o{theirs.pk}-tag': 'Mine'})
        self.assertEqual((said['ok'], 'cannot change' in said['message'], theirs.tags.exists()), (False, True, False), said)

    def test_the_owners_example_with_folders_that_carry_the_tag(self):
        boop = Tag.objects.create(name='boop')
        self.file('1.file').tags.add(boop)
        folder_1 = Folder.objects.create(name='folder 1')
        self.file('2.file', folder=folder_1).tags.add(boop)
        Folder.objects.create(name='Inner', parent=folder_1).tags.add(boop)           # (a folder tagged boop inside folder 1)
        projects = Folder.objects.create(name='Projects')
        projects.tags.add(boop)                                                        # (and one at the top)
        self.file('plan.file', folder=projects)
        self.file('3.file', folder=Folder.objects.create(name='folder 2'))            # (nothing of boop in it: left out)
        page = self.get(self.it, f'/downloads/?tag={boop.pk}')
        rows = [(o.name, o.held, o.url) for o in page.context['folder_rows']]
        # (Every folder that carries it, wherever under what is open, each opened plainly and saying where it is; folder 1,
        # which only holds what carries it, is not listed, and what it holds is.)
        self.assertEqual(rows, [('Inner', 'In folder 1 · 0 files', '/downloads/folder%201/Inner/'), ('Projects', '1 file', '/downloads/Projects/')])
        self.assertEqual([(f.filename, f.folder_said) for f in page.context['rows']], [('1.file', ''), ('2.file', 'folder 1')])
        self.assertContains(page, '<b>2</b> folders · <b>2</b> files')
        head = page.context['stack']['head']
        self.assertEqual((head['name'], head['sub']), ('boop', '2 files and 2 folders'))          # (each file and folder once)
        tags = next(r for r in self.get(self.it, '/downloads/').context['under'] if r['title'] == 'Tags')
        self.assertEqual([(c['name'], c['n']) for c in tags['rows']], [('boop', 4)])
        page = self.get(self.it, f'/downloads/folder%201/?tag={boop.pk}').context          # (folder 1 opened, the tag still on)
        self.assertEqual(([(o.name, o.held, o.url) for o in page['folder_rows']], [f.filename for f in page['rows']]),
                         ([('Inner', '0 files', '/downloads/folder%201/Inner/')], ['2.file']))
        page = self.get(self.it, '/downloads/Projects/').context                       # (Projects opened plainly: what was found)
        self.assertEqual((page['tag'], [f.filename for f in page['rows']]), (None, ['plan.file']))
        self.assertEqual([o.name for o in self.get(self.it, '/downloads/?q=boop').context['folder_rows']], ['Inner', 'Projects'])         # (a search finds a folder by its tags too)

    def test_a_tag_goes_when_no_file_and_no_folder_carries_it(self):
        hr = Folder.objects.create(name='HR')
        kept, only = Tag.objects.create(name='Kept'), Tag.objects.create(name='Only')
        hr.tags.add(kept, only)
        f = self.file('a.pdf')
        f.tags.add(kept)
        said = self.save('/downloads/', **{f'f{f.pk}-untag': kept.pk})                # (off its file: its folder still carries it)
        self.assertTrue(said['ok'], said)
        self.assertTrue(Tag.objects.filter(pk=kept.pk).exists())
        said = self.save('/downloads/', **{f'o{hr.pk}-untag': [kept.pk, only.pk]})     # (off its last folder: it goes)
        self.assertTrue(said['ok'], said)
        self.assertFalse(Tag.objects.filter(pk__in=[kept.pk, only.pk]).exists())
        tag = Tag.objects.create(name='Forms')
        hr.tags.add(tag)
        self.client.cookies[cookie('editing')] = '1'
        self.assertContains(self.client.get(f'/downloads/?tag={tag.pk}'), 'data-says="Its files and folders stay: the tag Forms is taken off them."')
        self.assertTrue(self.save('/downloads/', **{f't{tag.pk}-remove': 'on'})['ok'])          # (deleted: off the folder, which stays)
        self.assertEqual((Tag.objects.filter(pk=tag.pk).exists(), Folder.objects.filter(pk=hr.pk).exists()), (False, True))

    def test_a_persons_folders_keep_their_tags_when_they_are_merged_into_another(self):
        jane, twin = Person.objects.create(first_name='Jane', last_name='Doe'), Person.objects.create(first_name='Jane', last_name='Doe')
        hers, theirs, own = Tag.objects.create(name='Lessons', person=jane), Tag.objects.create(name='lessons', person=twin), Tag.objects.create(name='Videos', person=twin)
        Folder.objects.create(name='Math', person=jane).tags.add(hers)
        math = Folder.objects.create(name='Math', person=twin)
        math.tags.add(theirs, own)
        f = self.file('plan.pdf', person=twin, folder=math)
        f.tags.add(theirs)
        self.client.force_login(self.it)
        said = self.client.post('/people/', {'p': [jane.pk], f'p{jane.pk}-merge': twin.pk}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        math.refresh_from_db()
        own.refresh_from_db()
        self.assertEqual((math.person, math.name, sorted(math.tags.values_list('pk', flat=True)), list(f.tags.all()), own.person, Tag.objects.filter(pk=theirs.pk).exists()),
                         (jane, 'Math (2)', sorted([hers.pk, own.pk]), [hers], jane, False))      # (re-keyed to the kept one's tag of that name)


class FrontTagsTests(PlacesBase):
    """The tags at the fronts of Users and of Buildings: at the foot of the panel, those the
    files listed there carry, in folders or not, the tags of one name in several places one row; with a building chosen
    in Users, its people's. A tag chosen is a level down: its files listed, and those whose files carry it under it, each
    opening with their own tag of that name chosen."""

    def setUp(self):
        super().setUp()
        self.north, self.east, self.south = self.floor.building, Building.objects.create(name='Eastlake'), Building.objects.create(name='Southside')

    def panel(self, address, user=None):
        """The panel at an address, read: its lines, its heading and how many it counts, and the lists under it, each
        row by its name and how many."""
        page = self.get(user or self.it, address).context
        s = page['stack']
        return [line['name'] for line in s['up']], (s['head']['name'], s['head']['n']), [(r['title'], [(c['name'], c['n']) for c in r['rows']]) for r in page['under']]

    def test_the_owners_example(self):
        """A tags 1.file boop; B has a folder holding 2.file, tagged with B's own boop; C has a Boop too; nothing else is
        tagged."""
        a = Person.objects.create(first_name='Ann', last_name='Able', building=self.north)
        b = Person.objects.create(first_name='Bo', last_name='Baker', building=self.north)
        c = Person.objects.create(first_name='Cy', last_name='Cole', building=self.south)
        boop_a, boop_b, boop_c = (Tag.objects.create(name=name, person=p, color=color) for name, p, color in (('boop', a, 'blue'), ('boop', b, 'blue'), ('Boop', c, 'red')))
        self.file('1.file', person=a).tags.add(boop_a)
        self.file('2.file', person=b, folder=Folder.objects.create(name='Lessons', person=b)).tags.add(boop_b)
        self.file('3.file', person=c).tags.add(boop_c)
        self.file('4.file', person=a)
        front = self.get(self.it, '/downloads/people/')
        tags = front.context['under'][-1]
        self.assertEqual((tags['title'], [(t['name'], t['n'], t['dot']) for t in tags['rows']]), ('Tags', [('boop', 3, 'var(--tag-blue)')]))          # (at the foot, one row for the three: the name and color most have)
        self.assertContains(front, '<th>Tags</th>')                         # (and each file's in its row)
        # Chosen: its files, a level down, with those whose files carry it under it.
        page = self.get(self.it, '/downloads/people/?tagged=boop')
        self.assertEqual([f.filename for f in page.context['rows']], ['1.file', '2.file', '3.file'])
        self.assertEqual(self.panel('/downloads/people/?tagged=boop'), (['Users'], ('boop', 3), [('People', [('Ann Able', 1), ('Bo Baker', 1), ('Cy Cole', 1)])]))
        self.assertContains(page, '<a class="clear" href="?" data-set="q=" data-clears="tag tagged rows" data-keep data-step>Clear filters</a>')
        # B opened from there: B's directory, with B's own boop chosen.
        theirs = {c['name']: c['url'] for c in page.context['under'][0]['rows']}
        self.assertEqual(theirs['Bo Baker'], f'{paths.place_path("person", b.pk, self.known)}?tag={boop_b.pk}')
        opened = self.get(self.it, theirs['Bo Baker']).context
        self.assertEqual((opened['tag'], opened['stack']['head']['name'], opened['folder_rows'], [(f.filename, f.folder_said) for f in opened['rows']]), (boop_b, 'boop', [], [('2.file', 'Lessons')]))
        # A building chosen: its people's files alone (Cy is based elsewhere), and so their tags.
        self.assertEqual(self.panel(f'/downloads/people/?building={self.north.pk}')[2][-1], ('Tags', [('boop', 2)]))
        self.assertEqual(self.panel(f'/downloads/people/?building={self.north.pk}&tagged=boop'),
                         (['Users', self.north.name], ('boop', 2), [('People', [('Ann Able', 1), ('Bo Baker', 1)])]))
        Person.objects.filter(pk=b.pk).update(building=self.east)
        self.assertEqual(self.panel(f'/downloads/people/?building={self.north.pk}')[2][-1], ('Tags', [('boop', 1)]))         # (one whose people include only A: A's tags)

    def test_a_search_narrows_the_list_and_not_the_tags_as_a_places_do_not(self):
        a = Person.objects.create(first_name='Ann', last_name='Able', building=self.north)
        self.file('1.file', person=a).tags.add(Tag.objects.create(name='boop', person=a))
        self.file('2.file', person=a)
        page = self.get(self.it, '/downloads/people/?q=2.file').context
        self.assertEqual(([f.filename for f in page['rows']], [(t['name'], t['n']) for t in page['under'][-1]['rows']]), (['2.file'], [('boop', 1)]))
        page = self.get(self.it, '/downloads/people/?tagged=nope')                  # (asked for where none carries it: nothing listed, and said so)
        self.assertEqual((page.context['rows'], page.context['stack']['head']['name']), ([], 'nope'))
        self.assertContains(page, 'Nothing here is tagged nope')
        self.assertEqual(self.get(self.it, f'{paths.place_path("person", a.pk, self.known)}?tagged=boop').context['stack']['head']['name'], 'Ann Able')         # (a place's tags are its own: ?tag=)

    def test_accounts_are_listed_under_one_and_users_stays_the_admins(self):
        _, desk = self.role('Desk', downloads='view')
        forms = Tag.objects.create(name='Forms', account=desk)
        self.file('scan.pdf', account=desk).tags.add(forms)
        self.assertEqual(self.panel('/downloads/people/?tagged=forms'), (['Users'], ('Forms', 1), [('Accounts', [('desk', 1)])]))
        url = self.get(self.it, '/downloads/people/?tagged=forms').context['under'][0]['rows'][0]['url']
        self.assertEqual(url, f'{paths.place_path("account", desk.pk, self.known)}?tag={forms.pk}')
        self.assertEqual(self.get(desk, '/downloads/people/?tagged=forms').status_code, 404)

    def test_a_tag_whose_name_as_same_knows_it_has_spaces_in_it_or_runs_long_is_chosen_from_its_row(self):
        a = Person.objects.create(first_name='Ann', last_name='Able', building=self.north)
        # (A spacing accent, which same() makes a space and its mark, two spaces running; and a name of 40 characters,
        # each of which same() makes 18: 720 in all.)
        for name in ('Grade \u00b4A\u00b4', '\ufdfa' * 40):
            self.file(f'{len(name)}.pdf', person=a).tags.add(Tag.objects.create(name=name, person=a))
        rows = self.get(self.it, '/downloads/people/').context['under'][-1]['rows']
        self.assertEqual(len(rows), 2)
        for row in rows:          # (its own row's link chooses it: its files listed under it)
            page = self.get(self.it, '/downloads/people/' + row['url']).context
            self.assertEqual((page['stack']['head']['name'], page['stack']['head']['n'], len(page['rows'])), (row['name'], 1, 1))

    def test_the_logins_own_files_are_its_my_files_and_users_front_leaves_them_out(self):
        Account.objects.update_or_create(user=self.it, defaults={'own_files': True})          # (an admin with My files on: its own are its My files)
        a = Person.objects.create(first_name='Ann', last_name='Able', building=self.north)
        self.file('1.file', person=a).tags.add(Tag.objects.create(name='boop', person=a))
        self.file('mine.file', account=self.it).tags.add(Tag.objects.create(name='boop', account=self.it))
        page = self.get(self.it, '/downloads/people/').context
        self.assertEqual(([f.filename for f in page['rows']], page['stack']['head']['n'], [(t['name'], t['n']) for t in page['under'][-1]['rows']]),
                         (['1.file'], 1, [('boop', 1)]))          # (its list, the collection's count, and the tags)
        self.assertEqual(self.panel('/downloads/people/?tagged=boop'), (['Users'], ('boop', 1), [('People', [('Ann Able', 1)])]))

    def test_a_tag_chosen_at_the_front_is_let_go_of_once_a_save_leaves_no_file_there_carrying_it(self):
        a = Person.objects.create(first_name='Ann', last_name='Able', building=self.north)
        c = Person.objects.create(first_name='Cy', last_name='Cole', building=self.south)
        first, last = self.file('1.file', person=a), self.file('3.file', person=c)
        self.file('2.file', person=a)                   # (an untagged one: Users stays)
        first.tags.add(Tag.objects.create(name='boop', person=a))
        last.tags.add(Tag.objects.create(name='Boop', person=c))
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        at = '/downloads/people/?tagged=boop&sort=-size'
        self.assertEqual(self.client.post(at, {'open': at, f'f{last.pk}-remove': 'on'}, headers=FETCH).json(), {'ok': True})          # (A's still carries it: the page stands)
        said = self.client.post(at, {'open': at, f'f{first.pk}-remove': 'on'}, headers=FETCH).json()
        self.assertEqual(said, {'ok': True, 'at': '/downloads/people/?sort=-size'})          # (none does: back at the front, as a place lets go of a tag deleted)

    def test_buildings_front_has_them_too_of_the_directories_each_login_is_shown(self):
        forms_n, forms_s = Tag.objects.create(name='Forms', building=self.north), Tag.objects.create(name='forms', building=self.south)
        self.file('a.pdf', building=self.north).tags.add(forms_n)
        self.file('b.pdf', building=self.south, folder=Folder.objects.create(name='HR', building=self.south)).tags.add(forms_s)
        lakeview = Building.objects.create(name='Lakeview', hidden=True)
        self.file('c.pdf', building=lakeview).tags.add(Tag.objects.create(name='forms', building=lakeview))
        self.assertEqual(self.panel('/downloads/buildings/')[2][-1], ('Tags', [('forms', 3)]))
        held = sorted([('Lakeview', 1), (self.north.name, 1), ('Southside', 1)])
        self.assertEqual(self.panel('/downloads/buildings/?tagged=forms'), (['Buildings'], ('forms', 3), [('Buildings', held)]))          # (the buildings whose files carry it)
        page = self.get(self.it, '/downloads/buildings/?tagged=forms').context
        self.assertEqual([f.filename for f in page['rows']], ['a.pdf', 'b.pdf', 'c.pdf'])
        url = next(c['url'] for c in page['under'][0]['rows'] if c['name'] == 'Southside')
        self.assertEqual(url, f'{paths.place_path("building", self.south.pk, self.known)}?tag={forms_s.pk}')
        opened = self.get(self.it, url).context
        self.assertEqual((opened['folder_rows'], [(f.filename, f.folder_said) for f in opened['rows']]), ([], [('b.pdf', 'HR')]))
        # A reader, shown Lakeview's directory not at all: its tags are not among them, nor counted.
        _, reader = self.role('Readers', downloads='view')
        self.assertEqual(self.panel('/downloads/buildings/', reader)[2][-1], ('Tags', [('Forms', 2)]))          # (one each: the first made names it)
        self.assertEqual(self.panel('/downloads/buildings/?tagged=forms', reader), (['Buildings'], ('Forms', 2), [('Buildings', sorted([(self.north.name, 1), ('Southside', 1)]))]))


class OneSaveTests(PlacesBase):
    """What one Save does when it holds several changes of the same folders: moves before
    deletes, a folder deleted with a folder in it once, and ten deep judged on the tree as the whole Save leaves it."""

    def said(self, address, **sent):
        from django.contrib.messages import get_messages
        self.client.force_login(self.it)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(address, sent, headers=FETCH)
        answer = r.json()
        return answer, (str(list(get_messages(r.wsgi_request))[-1]) if answer['ok'] else answer['message'])

    def test_what_is_moved_out_of_a_folder_deleted_in_the_same_save_stays(self):
        parent = Folder.objects.create(name='Parent')
        child = Folder.objects.create(name='Child', parent=parent)
        keep_me, keep_file, goes = self.file('keep-me.txt', folder=child), self.file('keep-file.txt', folder=parent), self.file('goes.txt', folder=parent)
        # (Child carried onto General's line, keep-file.txt typed to the top, then Delete this folder: as the page drew
        # Parent, 3 files and 1 folder.)
        answer, said = self.said('/downloads/Parent/', **{f'o{child.pk}-in': '', f'f{keep_file.pk}-in': '', f'o{parent.pk}-remove': self.drawn('/downloads/Parent/', parent, self.it)})
        self.assertTrue(answer['ok'], said)
        self.assertEqual((Folder.objects.filter(pk=parent.pk).exists(), Folder.objects.get(pk=child.pk).parent, Download.objects.get(pk=keep_me.pk).folder,
                          Download.objects.get(pk=keep_file.pk).folder, Download.objects.filter(pk=goes.pk).exists()), (False, None, child, None, False))
        self.assertIn('Deleted the folder Parent (with 1 file in it).', said)        # (what went with it: what was left in it)

    def test_a_folder_and_a_folder_in_it_deleted_in_one_save_are_one_deletion(self):
        for outer, inner in (('AParent', 'ZChild'), ('ZParent', 'AChild')):          # (either way round by name)
            parent = Folder.objects.create(name=outer)
            child = Folder.objects.create(name=inner, parent=parent)
            self.file('p.txt', folder=parent)
            self.file('c.txt', folder=child)
            answer, said = self.said(f'/downloads/{outer}/', **{f'o{parent.pk}-remove': self.drawn(f'/downloads/{outer}/', parent, self.it),
                                                                f'o{child.pk}-remove': self.drawn(f'/downloads/{outer}/', child, self.it)})
            self.assertTrue(answer['ok'], (outer, said))
            self.assertEqual((Folder.objects.exists(), Download.objects.exists()), (False, False), outer)
            self.assertIn(f'Deleted the folder {outer} (with 2 files and 1 folder in it).', said)          # (as the question before Save said it)
            self.assertNotIn(inner, said)

    def test_several_moves_in_one_save_never_go_past_ten_deep(self):
        at = None
        for n in range(1, 9):
            at = Folder.objects.create(name=f'D{n}', parent=at)
        target, mover = Folder.objects.create(name='AAA-T'), Folder.objects.create(name='ZZZ-X')
        kid = Folder.objects.create(name='kid', parent=mover)
        self.file('f.txt', folder=kid)
        deep = ' / '.join(f'D{n}' for n in range(1, 9))
        answer, said = self.said('/downloads/', **{f'o{target.pk}-in': deep, f'o{mover.pk}-in': 'AAA-T'})
        self.assertEqual((answer['ok'], said), (False, '"kid" (in AAA-T) would be 11 folders deep: folders go up to 10 deep.'))
        self.assertEqual((Folder.objects.get(pk=target.pk).parent, Folder.objects.get(pk=mover.pk).parent), (None, None))       # (nothing of it saved)
        answer, said = self.said('/downloads/', **{f'o{target.pk}-in': deep, f'o{kid.pk}-in': 'AAA-T'})            # (ten deep at most: allowed)
        self.assertTrue(answer['ok'], said)
        self.assertEqual(len(Folder.objects.get(pk=kid.pk).chain()), 10)

    def test_a_name_freed_in_a_save_is_taken_in_it_whatever_the_order(self):
        a, b = self.file('a.txt'), self.file('b.txt')
        answer, said = self.said('/downloads/', **{f'f{a.pk}-name': 'b', f'f{b.pk}-remove': 'on'})            # (a.txt, first by name, renamed b while b.txt is deleted)
        self.assertTrue(answer['ok'], said)
        self.assertEqual(list(Download.objects.values_list('pk', 'filename')), [(a.pk, 'b.txt')])
        x = Folder.objects.create(name='X')
        moved, deleted = self.file('C.txt'), self.file('c.txt', folder=x)          # (C.txt listed first: moved onto the name of one deleted)
        answer, said = self.said('/downloads/', **{f'f{moved.pk}-in': 'X', f'f{deleted.pk}-remove': 'on'})
        self.assertTrue(answer['ok'], said)
        self.assertEqual((Download.objects.get(pk=moved.pk).folder, Download.objects.filter(pk=deleted.pk).exists()), (x, False))

    def test_two_files_or_two_folders_trade_names_in_one_save(self):
        one, two = self.file('One.txt'), self.file('Two.txt')
        answer, said = self.said('/downloads/', **{f'f{one.pk}-name': 'Two', f'f{two.pk}-name': 'One'})
        self.assertTrue(answer['ok'], said)
        self.assertEqual((Download.objects.get(pk=one.pk).filename, Download.objects.get(pk=two.pk).filename), ('Two.txt', 'One.txt'))
        alpha, beta = Folder.objects.create(name='Alpha'), Folder.objects.create(name='Beta')
        answer, said = self.said('/downloads/', **{f'o{alpha.pk}-name': 'Beta', f'o{beta.pk}-name': 'Alpha'})
        self.assertTrue(answer['ok'], said)
        self.assertEqual((Folder.objects.get(pk=alpha.pk).name, Folder.objects.get(pk=beta.pk).name), ('Beta', 'Alpha'))
        answer, said = self.said('/downloads/', **{f'f{one.pk}-name': 'Three', f'f{two.pk}-name': 'Three'})         # (two given one name: refused, as ever)
        self.assertEqual((answer['ok'], said), (False, 'There is already a file or folder named "Three.txt" in General.'))

    def test_a_folder_holding_as_many_as_drawn_but_not_the_same_is_not_deleted(self):
        p = Folder.objects.create(name='P')
        shown, other = self.file('shown.txt', folder=p), self.file('other.txt')
        drawn = self.drawn('/downloads/P/', p, self.it)              # (P as the page drew it: shown.txt)
        Download.objects.filter(pk=shown.pk).update(folder=None)       # (meanwhile someone else moves it out, and another in)
        Download.objects.filter(pk=other.pk).update(folder=p)
        answer, said = self.said('/downloads/P/', **{f'o{p.pk}-remove': drawn})
        self.assertEqual((answer['ok'], said), (False, 'P has changed since this page was drawn: it now holds 1 file. Look at it again before deleting it.'))
        self.assertEqual(Download.objects.get(pk=other.pk).folder, p)

    def test_a_folder_or_a_place_deleted_as_something_is_added_to_it_is_said_in_words(self):
        """Truly at once: a save reads the folder it adds to, then waits its turn to write while another deletes that
        folder, or whose place it is in. What it adds would be tied to nothing: refused in the app's words, not Django's
        ("folder instance with id 17 is not a valid choice.")."""
        from inventory import downloads_page
        save = downloads_page.save_from

        def once(gone):
            """The page's save, run once another save has had its turn first and deleted these."""
            def late(request, *args):
                gone.delete()
                return save(request, *args)
            return mock.patch.object(downloads_page, 'save_from', late)

        p, q, jane = Folder.objects.create(name='P'), Folder.objects.create(name='Q'), Person.objects.create(first_name='Jane', last_name='Doe')
        self.file('in-p.txt', folder=p), self.file('hers.txt', person=jane)
        hers = paths.of_place(Place('person', jane), paths.Known())
        for address, gone, sent, refused in (
                ('/downloads/P/', Folder.objects.filter(pk=p.pk), {'new-file': upload('late.txt')}, 'The folder P was deleted while you were adding to it.'),
                ('/downloads/Q/', Folder.objects.filter(pk=q.pk), {'new-folder': 'Inner', 'adding': 'folder'}, 'The folder Q was deleted while you were adding to it.'),
                (hers, Person.objects.filter(pk=jane.pk), {'new-file': upload('late.txt')}, 'Jane Doe was deleted while you were adding to them.')):
            with once(gone):
                answer, said = self.said(address, **sent)
            self.assertEqual((answer['ok'], said), (False, refused), address)
        self.assertEqual((Download.objects.filter(filename='late.txt').count(), Folder.objects.filter(name='Inner').count()), (0, 0))

    def test_folders_moved_round_in_one_save_are_judged_as_the_save_leaves_them(self):
        a = Folder.objects.create(name='A')
        b = Folder.objects.create(name='B', parent=a)
        answer, said = self.said('/downloads/', **{f'o{b.pk}-in': '', f'o{a.pk}-in': 'A / B'})          # (turned round: B out to the top, A into B)
        self.assertTrue(answer['ok'], said)
        self.assertEqual((Folder.objects.get(pk=b.pk).parent, Folder.objects.get(pk=a.pk).parent), (None, b))
        c, d = Folder.objects.create(name='C'), Folder.objects.create(name='D')
        answer, said = self.said('/downloads/', **{f'o{c.pk}-in': 'D', f'o{d.pk}-in': 'C'})              # (each into the other: refused, and nothing moved)
        self.assertEqual((answer['ok'], said), (False, '"C" cannot be put in itself, or in a folder inside it.'))
        self.assertEqual((Folder.objects.get(pk=c.pk).parent, Folder.objects.get(pk=d.pk).parent), (None, None))

    def test_the_heading_takes_what_is_carried_where_the_list_holds_what_is_not_in_it(self):
        hr = Folder.objects.create(name='HR')
        forms = Folder.objects.create(name='Forms', parent=hr)
        self.file('deep.pdf', folder=forms)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        head = lambda address: re.search(r'<div class="head" [^>]*>', self.client.get(address).content.decode()).group(0)
        self.assertNotIn('data-drop', head('/downloads/HR/'))                         # (its own rows are in it already)
        self.assertIn('data-drop="HR"', head('/downloads/HR/?q=deep'))                # (a search lists what is deeper: carried onto it, moved up into it)
        self.assertIn('data-drop=""', head('/downloads/?q=deep'))

    def test_under_a_tag_a_folder_carrying_it_has_its_whole_size_and_one_that_only_holds_matches_is_not_listed(self):
        boop = Tag.objects.create(name='boop')
        holder, carrier = Folder.objects.create(name='Holder'), Folder.objects.create(name='Carrier')
        carrier.tags.add(boop)
        downloads.take(upload('match.file', b'x' * 30), self.it, folder=holder).tags.add(boop)
        downloads.take(upload('other.file', b'x' * 500), self.it, folder=holder)
        downloads.take(upload('a.file', b'x' * 40), self.it, folder=carrier)
        downloads.take(upload('b.file', b'x' * 60), self.it, folder=carrier)
        outer = Folder.objects.create(name='Outer')           # (holding a folder that carries it, a file in that also carrying it: each file once)
        inner = Folder.objects.create(name='Inner', parent=outer)
        inner.tags.add(boop)
        downloads.take(upload('in-tagged.file', b'x' * 20), self.it, folder=inner).tags.add(boop)
        downloads.take(upload('in-plain.file', b'x' * 10), self.it, folder=inner)
        downloads.take(upload('out-tagged.file', b'x' * 5), self.it, folder=outer).tags.add(boop)
        downloads.take(upload('out-plain.file', b'x' * 1000), self.it, folder=outer)
        rows = lambda address: [(o.name, o.size) for o in self.get(self.it, address).context['folder_rows']]
        self.assertEqual(rows(f'/downloads/?tag={boop.pk}&sort=-size'), [('Carrier', 100), ('Inner', 30)])
        files = lambda address: [(f.filename, f.size, f.folder_said) for f in self.get(self.it, address).context['rows']]
        self.assertEqual(files(f'/downloads/?tag={boop.pk}&sort=-size'), [('match.file', 30, 'Holder'), ('in-tagged.file', 20, 'Outer / Inner'), ('out-tagged.file', 5, 'Outer')])          # (each file that carries it, once, with where it is)
        self.assertEqual(rows('/downloads/?sort=-size'), [('Outer', 1035), ('Holder', 530), ('Carrier', 100)])
        self.client.cookies[cookie('editing')] = '1'            # (with Edit on too: each row with what goes with it, deleted)
        page = self.client.get(f'/downloads/?tag={boop.pk}&sort=-size')
        self.assertEqual([(o.name, o.size, o.held, o.counted.rpartition(':')[0]) for o in page.context['folder_rows']],
                         [('Carrier', 100, '2 files', '2:0'), ('Inner', 30, 'In Outer · 2 files', '2:0')])
