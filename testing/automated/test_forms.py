"""Every page that is edited, saved the way its own script saves it: with the names its template gave its boxes
(forms.py works out from the page what a Save would send). The other tests post names written in the test, and
would not notice a box whose name the page and the server no longer agree on."""
import json
import re
import tempfile

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.db import transaction

from django.core.files.uploadedfile import SimpleUploadedFile

from config import hosting
from inventory import downloads
from inventory.models import Device, DeviceType, Download, Floor, Folder, Item, Person, Product, Role, Room, Tag, same

from .base import PeopleBase
from .forms import tracked

# A box of a row of a list: the 12 of p12-role.
OF_A_ROW = re.compile(r'^(p|m|d|i|b|f|o|t|floor|rtype|type|user|role)\d+-')


def kept():
    """Everything a save can change, as plain values: every row of every list, who is tied to whom, and the settings."""
    out = {}
    for model in [*apps.get_app_config('inventory').get_models(), get_user_model()]:
        for row in model.objects.order_by('pk').values():
            out[f'{model.__name__} {row.pop(model._meta.pk.attname)}'] = {key: str(value) for key, value in row.items() if key not in ('updated', 'last_login', 'date_joined')}
        for tie in model._meta.many_to_many:
            for one, other in tie.remote_field.through.objects.values_list(tie.m2m_column_name(), tie.m2m_reverse_name()).order_by(tie.m2m_column_name(), tie.m2m_reverse_name()):
                out[f'{model.__name__} {one}'].setdefault(tie.name, []).append(other)
    out['settings'] = json.loads(json.dumps(hosting.load(), default=str))
    return out


class FormsTests(PeopleBase):
    def setUp(self):
        super().setUp()
        self.fill_the_cart()
        self.give_bob_a_laptop()
        Floor.objects.create(building=self.floor.building, name='Upstairs', level=2)
        Room.objects.create(floor=self.floor, number='23', points=[[30, 0], [40, 0], [40, 10], [30, 10]])          # (a room box's other choice)
        Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Camera', role='camera'), name='CAM-1', x=6, y=6, ip='10.1.1.9')
        self.air.supplies.add(Product.objects.create(maker='Apple', name='USB-C Charger', kind='Charger'))
        Product.objects.filter(pk=self.air.pk).update(links=[{'label': 'Guide', 'url': 'https://example.org/air'}])
        downloads.take(SimpleUploadedFile('setup.exe', b'MZ an app'), self.it)                 # a general file
        downloads.take(SimpleUploadedFile('driver.exe', b'MZ a driver'), self.it, product=self.air)            # and one for every device of a model
        Role.objects.create(name='Front office', people='view')
        # A folder of General kept in the network, with two files that carry a tag: what Downloads opens at a level of
        # its own (a file, a folder, a tag), each changed there where it stands.
        self.hr, self.forms = Folder.objects.create(name='HR', inside=True), Tag.objects.create(name='Forms', color='red')
        self.handbook, self.leave = (downloads.take(SimpleUploadedFile(name, b'%PDF a form'), self.it, folder=self.hr, tags=[self.forms]) for name in ('handbook.pdf', 'leave.pdf'))
        self.levels = ['/downloads/HR/?file=handbook.pdf', '/downloads/HR/', f'/downloads/HR/?tag={self.forms.pk}']
        self.pages = ['/people/', '/people/?view=cards', f'/people/{self.bob.pk}/', '/inventory/', '/inventory/?view=list', '/inventory/?show=all',
                      f'/inventory/models/{self.air.pk}/', '/downloads/', '/downloads/models/', '/settings/buildings/', '/settings/types/rooms/', '/settings/types/', '/settings/',
                      '/settings/', '/settings/appearance/', '/settings/server/', '/settings/backups/', *self.levels]

    def form(self, url):
        form = tracked(self.client.get(url).content.decode())
        self.assertIsNotNone(form, f'{url} has no form to save')
        self.assertEqual(form.problems, [], url)
        return form

    def saved(self, url, form):
        """The page's Save, as its script sends it; what the server answered."""
        answer = self.client.post(url.split('?')[0], form.to_send(), HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(answer['Content-Type'], 'application/json', f'{url} answered a Save with a page')
        return answer.json()

    def test_a_page_saved_as_it_was_drawn_changes_nothing(self):
        before = kept()
        for url in self.pages:
            self.assertEqual(self.saved(url, self.form(url)), {'ok': True}, url)
            self.assertEqual(kept(), before, url)

    def test_a_list_sends_only_what_was_changed_in_it(self):
        """The rows of a list are marked (data-row), and a Save sends of them only the boxes that were changed: so a
        page left open does not put back what was changed since from another. A list that lost its marks would
        send every box of the page with every Save, and nothing else would show it."""
        for url in ('/people/', '/people/?view=cards', '/inventory/', '/inventory/?view=list', '/downloads/', '/downloads/models/', '/settings/buildings/', '/settings/types/rooms/', '/settings/types/',
                    '/settings/', '/settings/appearance/', *self.levels):          # (what Downloads has open at its own level is rows too: each part of it that holds a box)
            form = self.form(url)
            in_rows = [box for box in form.boxes if box.type != 'hidden' and not box.adds and not box.disabled]
            self.assertTrue(in_rows, url)
            self.assertEqual([box.name for box in in_rows if not box.in_row], [], f'{url}: boxes outside any row would be sent with every Save')
            typed = next(box for box in in_rows if box.type in ('text', 'textarea') and (OF_A_ROW.match(box.name) or 'settings' in url))
            typed.value += ' changed'
            sent = set(form.to_send()) - {box.name for box in form.boxes if box.type == 'hidden' or box.adds}
            self.assertEqual(sent, {typed.name}, url)

    def change(self, box, form=None):
        """A box given something else to hold, as a hand would: a word more, the next choice, a tick taken or put; a
        model box, a model picked into it (or taken out), its number put in the hidden box beside it as the picker
        puts it there. False for a box that is not one to try (its page says why)."""
        name, kind = box.name, box.type
        if kind in ('hidden', 'file', 'password') or box.disabled or box.adds:
            return False
        if kind == 'checkbox':
            box.value = not box.value
        elif kind == 'radio':
            if box.value:
                return False                # (the one chosen already: choosing another is that one's try)
            for other in box.group:
                other.value = other is box
        elif kind == 'select':
            others = [value for value, _ in box.choices if value != box.value]
            if not others:
                return False
            box.value = others[0]
        elif kind == 'color':
            box.value = '#123456' if box.value.lower() == '#abcdef' else '#abcdef'
        elif kind == 'number':
            box.value = str(int(float(box.value or 0)) + 1)
        elif re.search(r'-(what|model|supply|merge)$', name):
            box.value = '' if box.value == self.cr1.label else self.cr1.label
            twin = form.boxes[form.boxes.index(box) + 1] if form and form.boxes.index(box) + 1 < len(form.boxes) else None
            if twin and twin.name == name and twin.type == 'hidden':
                twin.value = str(self.cr1.pk) if box.value else ''
        elif name.endswith('-person'):
            box.value = '' if box.value == 'Garner' else 'Garner'
        elif name.endswith('-room'):
            box.value = '' if box.value else '23'
        elif name.endswith('-ip') or name == 'proxy':
            box.value = '10.0.0.77'
        elif name.endswith('-email'):
            box.value = 'someone@elsewhere.example'
        elif name.endswith('-qty'):
            box.value = '7'
        elif name.endswith(('-mem', '-sto')):
            box.value = '64 GB' if box.value != '64 GB' else '32 GB'
        elif name.endswith('-linkurl'):
            box.value = 'https://example.org/guide'
        elif name.endswith('-linklabel') and not box.value:
            return False                    # (the spare line: a name with no address is no link)
        elif name == 'timezone':
            box.value = 'UTC' if box.value != 'UTC' else 'US/Central'
        elif name == 'place-new':
            box.value = str(hosting.DATA / 'elsewhere')
        else:
            box.value = f'{box.value} x' if box.value else 'x'
        return True

    def test_every_box_is_heard(self):
        """Each box of each page, changed by itself and saved: something that is kept changes, and the save says what,
        or the save is refused with a reason. A box that can be changed and saved with nothing coming of it and nothing
        said is one whose name the server no longer reads; one whose change is kept while the save says there was
        nothing to save is one the server writes without saying so."""
        unheard, unsaid, tried = [], [], 0
        for url in self.pages:
            for n in range(len(self.form(url).boxes)):
                form = self.form(url)
                box = form.boxes[n]
                if not self.change(box, form):
                    continue
                tried += 1
                before, settings = kept(), hosting.load()
                mark = transaction.savepoint()
                answer = self.client.post(url.split('?')[0], form.to_send(), HTTP_X_REQUESTED_WITH='fetch')
                said, told = answer.json(), ' '.join(str(m) for m in get_messages(answer.wsgi_request))
                if said.get('ok') and kept() == before or not said.get('ok') and not said.get('message'):
                    unheard.append(f'{url} {box.name}')
                elif said.get('ok') and told == 'No changes to save.':
                    unsaid.append(f'{url} {box.name}')
                transaction.savepoint_rollback(mark)
                hosting.save(settings)
        self.assertEqual(unheard, [])
        self.assertEqual(unsaid, [])
        self.assertGreater(tried, 120)

    def test_notes_keep_the_lines_they_are_typed_on(self):
        """Every box for notes grows with its words ({% grows %}), and what is typed on several lines in it is kept on
        them, whatever page it is typed on: a page that had a box of one line ran them together, for good, at the next
        Save of anything else in it. Drawn again, the box holds what is kept, and a Save of it changes nothing."""
        typed, stands, seen = 'First line  \r\n\r\nthen "quoted" <b> & more\r\n', 'First line\n\nthen "quoted" <b> & more', set()
        for url in self.pages:
            for n, box in enumerate(self.form(url).boxes):
                if not box.name.endswith(('-notes', '-inote')) or box.adds:
                    continue
                self.assertEqual(box.type, 'textarea', f'{url} {box.name}')
                before, form, mark = kept(), self.form(url), transaction.savepoint()
                form.boxes[n].value = typed
                self.assertEqual(self.saved(url, form), {'ok': True}, f'{url} {box.name}')
                now = kept()
                came = {key: value for row in now for key, value in (now[row].items() if row in before else ()) if before[row].get(key) != value and key != 'stamp'}
                self.assertEqual(came.get('notes'), stands, f'{url} {box.name}')
                again = self.form(url)
                self.assertEqual(again.boxes[n].value, stands, f'{url} {box.name}')
                self.assertEqual((self.saved(url, again), kept()), ({'ok': True}, now), f'{url} {box.name}')
                seen.add(OF_A_ROW.match(box.name)[1] if OF_A_ROW.match(box.name) else box.name)
                transaction.savepoint_rollback(mark)
        self.assertEqual(seen, {'b', 'd', 'f', 'i', 'm', 'p'})          # (a building's, a device's, a file's, an item's, a model's, a person's)

    # ---------- a page left open while someone else changed what it shows ----------

    def test_a_page_of_one_thing_does_not_put_back_what_was_changed_since(self):
        """A person's page, a model's and the Server and Backups tabs send every box with each Save. Drawn before
        someone else's change, such a page is refused when it is saved, and what they changed stands."""
        person, model = f'/people/{self.bob.pk}/', f'/inventory/models/{self.air.pk}/'
        stale = {url: self.form(url) for url in (person, model, '/settings/server/', '/settings/backups/')}
        # Meanwhile, from another browser:
        Person.objects.filter(pk=self.bob.pk).update(role='Principal')
        Item.objects.create(person=self.bob, name='Dock', quantity=1)
        Product.objects.filter(pk=self.air.pk).update(kind='Notebook')
        hosting.save({'hosts': ['maps.example.org'], 'backup_history': '2y'})
        for url, box, value in ((person, f'p{self.bob.pk}-phone', '555-0100'), (model, f'm{self.air.pk}-notes', 'A note'),
                                ('/settings/server/', 'timezone', 'UTC'), ('/settings/backups/', 'backup_every', 'week')):
            stale[url].named(box)[0].value = value
            before = kept()
            said = self.saved(url, stale[url])
            self.assertEqual((said['ok'], 'Someone else changed this' in said['message']), (False, True), url)
            self.assertEqual(kept(), before, url)
            # Drawn again, the page shows how things stand, and the same change is saved over that.
            fresh = self.form(url)
            fresh.named(box)[0].value = value
            self.assertEqual(self.saved(url, fresh), {'ok': True}, url)
        now = kept()
        self.assertEqual((Person.objects.get(pk=self.bob.pk).role, Person.objects.get(pk=self.bob.pk).phone, self.bob.items.filter(name='Dock').count()), ('Principal', '555-0100', 1))
        self.assertEqual((Product.objects.get(pk=self.air.pk).kind, Product.objects.get(pk=self.air.pk).notes), ('Notebook', 'A note'))
        self.assertEqual((now['settings']['hosts'], now['settings']['timezone'], now['settings']['backup_history'], now['settings']['backup_every']), (['maps.example.org'], 'UTC', '2y', 'week'))

    def test_what_downloads_has_open_does_not_put_back_what_was_changed_since(self):
        """A file's own level, a folder's and a tag's stand in the panel, outside the list: each part of them that holds a
        box is a row all the same, so a Save sends of them only what was changed there. Left open while someone else
        renamed the file, moved it and closed it to all but the admins, closed the folder too and renamed and recolored
        the tag, a change made on each is saved, and theirs stands. (Sent whole, as they were, each put the name, the
        folder, the access and the color back, and asked whether to open the file again.)"""
        file, folder, tag = self.levels
        stale = {url: self.form(url) for url in self.levels}
        # Meanwhile, from another browser:
        archive = Folder.objects.create(name='Archive')
        Download.objects.filter(pk=self.handbook.pk).update(filename='Staff handbook.pdf', key=same('Staff handbook.pdf'), folder=archive, notes='The 2026 one', access='admins')
        Folder.objects.filter(pk=self.hr.pk).update(access='admins')
        Tag.objects.filter(pk=self.forms.pk).update(name='Paperwork', key=same('Paperwork'), color='blue')
        for url, box, value in ((file, f'f{self.handbook.pk}-tag', 'Read first'), (folder, f'f{self.leave.pk}-notes', 'For a leave of absence'), (tag, f'f{self.leave.pk}-name', 'leave of absence')):
            stale[url].named(box)[0].value = value
            self.assertEqual({name for name in stale[url].to_send() if re.match(r'[fot]\d+-', name)}, {box}, url)
            self.assertEqual(self.saved(url, stale[url]), {'ok': True}, url)
        handbook, leave, hr, forms = Download.objects.get(pk=self.handbook.pk), Download.objects.get(pk=self.leave.pk), Folder.objects.get(pk=self.hr.pk), Tag.objects.get(pk=self.forms.pk)
        self.assertEqual((handbook.filename, handbook.folder, handbook.notes, handbook.access, handbook.inside), ('Staff handbook.pdf', archive, 'The 2026 one', 'admins', None))
        self.assertEqual(sorted(handbook.tags.values_list('name', flat=True)), ['Paperwork', 'Read first'])
        self.assertEqual((leave.filename, leave.notes, leave.folder), ('leave of absence.pdf', 'For a leave of absence', hr))
        self.assertEqual((hr.name, hr.parent, hr.access, hr.inside), ('HR', None, 'admins', True))
        self.assertEqual((forms.name, forms.color), ('Paperwork', 'blue'))

    def test_a_box_unticked_where_downloads_has_something_open_is_heard(self):
        """In the network only, unticked at a file's own level or a folder's: a browser sends nothing for a box that is not
        ticked, so it is said empty, as a row of a list says it (ui.js). (Outside any row, it was answered Saved and stayed.)
        What it lets out of the network is asked first, and saved once that is answered, as the page's script sends it."""
        Download.objects.filter(pk=self.handbook.pk).update(inside=True)
        for url, name, row in ((self.levels[0], f'f{self.handbook.pk}-inside', Download.objects.filter(pk=self.handbook.pk)), (self.levels[1], f'o{self.hr.pk}-inside', Folder.objects.filter(pk=self.hr.pk))):
            form = self.form(url)
            box = form.named(name)[0]
            self.assertEqual((box.drawn, row.get().inside), (True, True), url)
            box.value = False
            self.assertEqual(form.to_send()[name], [''], url)
            asks = self.saved(url, form)
            self.assertEqual((asks['ok'], asks['message']), (False, 'This makes 1 file open to anyone with its link.'), url)
            self.assertEqual(self.client.post(url.split('?')[0], {**form.to_send(), 'asked': asks['ask']}, HTTP_X_REQUESTED_WITH='fetch').json(), {'ok': True}, url)
            self.assertEqual(row.get().inside, False, url)

    def test_the_mark_is_of_what_the_page_writes_and_of_nothing_else(self):
        """A device given to someone on the map while their page is open is none of the page's business: its save
        goes through. A model renamed meanwhile is: the page would send the line they carry under its old name."""
        person = f'/people/{self.garner.pk}/'
        open_since = self.form(person)
        Device.objects.filter(pk=self.pad.pk).update(person=self.garner)
        open_since.named(f'p{self.garner.pk}-phone')[0].value = '555-0101'
        self.assertEqual(self.saved(person, open_since), {'ok': True})
        self.assertEqual((Person.objects.get(pk=self.garner.pk).phone, Device.objects.get(pk=self.pad.pk).person), ('555-0101', self.garner))
        bob = f'/people/{self.bob.pk}/'
        open_since = self.form(bob)
        Product.objects.filter(pk=self.air.pk).update(name='MacBook Aero')
        open_since.named(f'p{self.bob.pk}-phone')[0].value = '555-0102'
        said = self.saved(bob, open_since)
        self.assertEqual((said['ok'], 'Someone else changed this' in said['message'], self.bob.items.first().product), (False, True, self.air))
        # The places backed up to are added to or taken from, never put back: one added meanwhile does not stop the tab's save.
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        backups = self.form('/settings/backups/')
        hosting.save({'backup_places': [elsewhere.name]})
        backups.named('backup_every')[0].value = 'hour'
        self.assertEqual(self.saved('/settings/backups/', backups), {'ok': True})
        self.assertEqual((hosting.load()['backup_every'], hosting.load()['backup_places']), ('hour', [elsewhere.name]))

    def test_a_row_of_something_that_has_gone_is_not_answered_saved(self):
        """A list left open while a row of it was deleted elsewhere: a change to that row is refused, saying so."""
        line, upstairs = self.pad.items.first(), Floor.objects.get(name='Upstairs')
        gone = {'/people/': (f'p{self.garner.pk}-role', self.garner), '/inventory/?view=list': (f'i{line.pk}-qty', line), '/inventory/': (f'm{self.cr1.pk}-name', self.cr1),
                '/settings/buildings/': (f'floor{upstairs.pk}-name', upstairs), '/settings/types/': (f'type{self.sw.pk}-name', self.sw)}
        forms = {url: self.form(url) for url in gone}
        for url, (name, thing) in gone.items():
            forms[url].named(name)[0].value = '9'
            thing.delete()
            said = self.saved(url, forms[url])
            self.assertEqual((said['ok'], 'was deleted after this page was opened' in said['message']), (False, True), url)
