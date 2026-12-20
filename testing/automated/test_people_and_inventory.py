"""The People and Inventory pages, the catalog of models, and storage shelves."""
import base64
import html
import re
import zlib
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from inventory import access
from inventory.models import Building, Cable, Device, DeviceType, Item, Person, Product, Role, Room
from .base import Base, PeopleBase, as_typed, cookie, picture


def pdf_text(pdf):
    """The text of a PDF made here, as a reader copies it out: each string on its pages turned back into letters by
    its font's own map (ToUnicode), a line each. ReportLab's PDFs only: objects one after another, streams Flate (and
    ASCII85) encoded, text in literal strings."""
    objects = dict(re.findall(rb'(?m)^(\d+) 0 obj\r?\n(.*?)\r?\nendobj', pdf, re.S))

    def stream(body):
        head, _, data = body.partition(b'stream')
        data = re.sub(rb'^\r?\n', b'', data).rpartition(b'endstream')[0].rstrip(b'\r\n')
        if b'ASCII85Decode' in head:
            data = base64.a85decode(data.strip().removesuffix(b'~>'))
        return zlib.decompress(data) if b'FlateDecode' in head else data

    maps = {}                   # a font, by its name on the page: {a code: the letter it draws}
    for body in objects.values():
        if b'/Type /Font' in body and b'/ToUnicode' in body:
            cmap = stream(objects[re.search(rb'/ToUnicode (\d+) 0 R', body).group(1)])
            maps[re.search(rb'/Name /(\S+)', body).group(1)] = {
                int(code, 16): bytes.fromhex(letter.decode()).decode('utf-16-be')
                for code, letter in re.findall(rb'<([0-9A-Fa-f]{2})>\s*<([0-9A-Fa-f]+)>', cmap.partition(b'beginbfchar')[2])}
    said, font = [], None
    unescaped = lambda m: bytes([int(m.group(1), 8)]) if m.group(1)[:1].isdigit() else {b'n': b'\n', b'r': b'\r', b't': b'\t'}.get(m.group(1), m.group(1))
    for body in objects.values():
        if b'stream' in body and b'/Type /Font' not in body:
            for named, string in re.findall(rb'/(\S+) [\d.]+ Tf|\(((?:\\.|[^\\)])*)\) Tj', stream(body), re.S):
                if named:
                    font = maps.get(named)
                elif font is not None:
                    said.append(''.join(font.get(code, '�') for code in re.sub(rb'\\([0-7]{1,3}|.)', unescaped, string, flags=re.S)))
    return '\n'.join(said)


class PeopleTests(PeopleBase):
    """The People page, email addresses by the usual pattern, and whose a device is."""

    def test_typed_into_a_room_a_full_name_gets_the_usual_address(self):
        seen = {o['name']: o for o in self.client.get(f'/api/floors/{self.floor.id}/').json()['rooms'][0]['occupants']}
        self.assertEqual((seen['Big Bob']['email'], seen['Big Bob']['note'], seen['Garner']['email']), ('bbob@school.example', '5th grade', ''))

    def test_a_default_address_is_in_plain_letters_and_a_name_that_has_none_is_given_no_guess(self):
        import unicodedata
        from inventory.models import usual_email
        apart = lambda text: unicodedata.normalize('NFD', text)         # (a letter and its accent, as a Mac's file names and some pasted text have them)
        for first, last, want in (('José', 'Núñez', 'jnunez'), (apart('José'), apart('Núñez'), 'jnunez'), ('Zoë', 'Peña', 'zpena'), ('Łukasz', 'Kowalski', 'lkowalski'),
                                  ('Søren', 'Strauß', 'sstrauss'), ('Æsa', 'Œuvre', 'aoeuvre'), ('Mary Ann', "O'Brien-Stone", 'mobrienstone'), ('ﬁona', 'Stoﬀ', 'fstoff'), ('ANNE', 'LEE', 'alee')):
            self.assertEqual(usual_email(first, last, 'school.example'), f'{want}@school.example', (first, last))
        for first, last in (('Олег', 'Петров'), ('李', '小龙'), ('Anna', 'Петрова'), ('', 'Cher')):
            self.assertEqual(usual_email(first, last, 'school.example'), '', (first, last))
        jose = Person.objects.create(first_name='José', last_name='Núñez')
        oleg = Person.objects.create(first_name='Олег', last_name='Петров')
        emails = {row['person'].pk: row['email'] for row in self.client.get('/people/').context['rows']}
        self.assertEqual((emails[jose.pk], emails[oleg.pk]), ('jnunez@school.example', ''))
        self.assertContains(self.client.get('/people/?export=csv'), 'José Núñez,,jnunez@school.example,')
        # (The address shown is one the app itself takes, typed in: before, jnúñez@ was shown and then refused.)
        self.assertTrue(self.client.post('/people/', {f'p{jose.pk}-email': 'jnunez@school.example'}, HTTP_X_REQUESTED_WITH='fetch').json()['ok'])
        # Someone whose name gives no address is asked for one on their page, not for the first name they have.
        self.assertContains(self.client.get(f'/people/{oleg.pk}/'), 'No default for this name: enter one')
        self.assertNotContains(self.client.get(f'/people/{oleg.pk}/'), 'Add a first name for the default')
        self.client.cookies[cookie('editing')] = '0'
        self.assertContains(self.client.get(f'/people/{oleg.pk}/'), 'Their name gives no default address: enter one.')
        self.assertContains(self.client.get(f'/people/{Person.objects.create(last_name="Cher").pk}/'), 'A first name gives the default address.')

    def test_an_address_two_people_would_both_be_given_is_shown_as_neithers(self):
        """bbob@ is Big Bob's until there is a Bella Bob: then it cannot be said whose it is, and nobody is shown it."""
        emails = lambda: {row['person'].name: row['email'] for row in self.client.get('/people/').context['rows']}
        self.assertEqual(emails()['Big Bob'], 'bbob@school.example')
        bella = Person.objects.create(first_name='Bella', last_name='Bob')
        self.assertEqual((emails()['Big Bob'], emails()['Bella Bob']), ('', ''))
        seen = {o['name']: o for o in self.client.get(f'/api/floors/{self.floor.id}/').json()['rooms'][0]['occupants']}
        self.assertEqual(seen['Big Bob']['email'], '')
        self.assertContains(self.client.get(f'/people/{bella.pk}/'), 'The default address is taken')
        self.assertNotContains(self.client.get('/people/?export=csv'), 'bbob@')
        # One of them has it as their own, typed in: it is theirs, and still not the other's.
        self.save(**{f'p{bella.pk}-email': 'bbob@school.example'})
        self.assertEqual((emails()['Big Bob'], emails()['Bella Bob']), ('', 'bbob@school.example'))
        bella.delete()
        self.assertEqual(emails()['Big Bob'], 'bbob@school.example')

    def test_names_addresses_and_new_people_are_set_on_the_people_page(self):
        said = self.save(**{f'p{self.garner.pk}-first': "Mary-Ann", f'p{self.bob.pk}-email': 'robert.bob@school.example',
                            'new-first': 'Sam', 'new-last': "O'Neil", 'new-role': 'Custodian'})
        added = Person.objects.get(last_name="O'Neil")
        self.assertIn("Added Sam O'Neil.", html.unescape(said))
        self.assertIn(f'<a class="goto" href="/people/{added.pk}/">Open their page', said)          # (a step away, in a list of hundreds)
        self.assertNotIn('<a', self.save(**{f'p{self.bob.pk}-role': 'Aide'}))          # (nothing added: nowhere to lead)
        self.assertEqual([p.address('school.example') for p in Person.objects.order_by('last_name')],
                         ['robert.bob@school.example', 'mgarner@school.example', 'soneil@school.example'])
        self.assertIn('valid email', self.save(**{f'p{self.bob.pk}-email': 'not an address'}))
        self.assertIn('A last name is required', self.save(**{'new-first': 'Nameless'}))
        self.assertEqual(Person.objects.count(), 3)

    def test_a_photo_sent_with_a_save_that_is_refused_is_not_kept(self):
        from django.conf import settings
        kept = lambda: sorted(p.name for p in settings.MEDIA_ROOT.rglob('*') if p.is_file())
        refused = self.client.post('/people/', {f'p{self.bob.pk}-photo': picture(), 'new-first': 'Nameless'}, HTTP_X_REQUESTED_WITH='fetch').json()
        self.assertEqual((refused['ok'], refused['message']), (False, 'A last name is required.'))
        self.assertEqual((kept(), Person.objects.get(pk=self.bob.pk).photo.name), ([], ''))       # (the database forgot it; so did the folder)
        self.assertTrue(self.client.post('/people/', {f'p{self.bob.pk}-photo': picture()}, HTTP_X_REQUESTED_WITH='fetch').json()['ok'])
        self.assertEqual(len(kept()), 1)

    def test_a_device_can_be_someones_and_shows_with_them(self):
        self.assertEqual(self.patch(self.pad, person=self.garner.id).json()['person_name'], 'Garner')
        self.patch(self.pad, person=self.bob.id)
        page = self.client.get('/people/')
        self.assertContains(page, 'Bob iPad')
        self.assertContains(page, 'data-track')
        self.assertContains(self.client.get('/inventory/?view=list'), 'Big Bob')
        self.assertNotContains(self.client.get('/people/?q=garner'), 'Bob iPad')

    def test_people_export_as_csv_excel_and_pdf(self):
        Person.objects.filter(pk=self.bob.pk).update(phone='309-555-0142')
        self.assertIn('Big Bob,5th grade,bbob@school.example,309-555-0142,Northgate,22 – Lab,Bob iPad', self.client.get('/people/?export=csv').content.decode())
        self.assertEqual(self.client.get('/people/?export=xlsx').status_code, 200)
        self.assertEqual(self.client.get('/people/?export=pdf').content[:4], b'%PDF')

    def test_people_sort_as_asked_and_show_as_cards_or_a_list(self):
        Person.objects.create(first_name='Aaron', last_name='Zimmer', role='Art')
        names = lambda query: re.findall(r'title="Open ([^"]+)"', self.client.get('/people/' + query).content.decode())
        self.assertEqual(names(''), ['Big Bob', 'Garner', 'Aaron Zimmer'])                  # by last name unless asked
        self.assertEqual(names('?sort=-last'), ['Aaron Zimmer', 'Garner', 'Big Bob'])
        self.assertEqual(names('?sort=first'), ['Aaron Zimmer', 'Big Bob', 'Garner'])       # nobody without one comes first
        self.assertEqual(names('?sort=-first'), ['Big Bob', 'Aaron Zimmer', 'Garner'])      # nor when turned round
        self.assertEqual(names('?sort=role'), ['Big Bob', 'Aaron Zimmer', 'Garner'])        # 5th grade, Art, none
        self.assertEqual(names('?sort=nonsense'), names(''))
        cards, listed = (self.client.get('/people/' + query).content.decode() for query in ('?view=cards&sort=role', '?sort=role'))         # a list unless asked
        self.assertNotIn('<table class="list stack', cards)
        for seen in ('<table class="list stack', 'data-set="sort=-role"', ' aria-sort="ascending"><a', 'Sort: Title</span>', 'Bob iPad'):
            self.assertIn(seen, listed)
        self.assertEqual(names('?view=cards&sort=role'), names('?sort=role'))
        self.assertTrue(self.client.get('/people/?export=csv&sort=-last').content.decode().splitlines()[1].startswith('Aaron Zimmer,'))

    def test_inventory_lists_whose_things_are_by_last_name_as_people_does(self):
        """Assigned to puts its rows in People's own order, last names first: a name told whole stands with the one told
        by its last name alone, and whatever is nobody's comes after them."""
        zimmer = Person.objects.create(first_name='Aaron', last_name='Zimmer')
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Zimmer pad', x=5, y=5, person=zimmer)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Garner pad', x=6, y=6, person=self.garner)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Nobody pad', x=7, y=7)
        whose = lambda query: [row['person'].name if row['person'] else '' for row in self.client.get('/inventory/?view=list&sort=' + query).context['rows']]
        self.assertEqual(whose('person'), ['Big Bob', 'Garner', 'Aaron Zimmer', ''])
        self.assertEqual(whose('-person'), ['Aaron Zimmer', 'Garner', 'Big Bob', ''])

    def test_the_name_heading_goes_from_last_names_to_first_names_and_round_again(self):
        """One heading for the one column: by last name as the list opens, then the other way, then by first name both ways,
        then last names again. It says which it is at."""
        heading = lambda query: re.search(r'<th[^>]*><a href="[^"]*" data-set="sort=([^"]+)" data-keep class="sort"([^>]*)title="([^"]+)">([^<]+)', self.client.get('/people/' + query).content.decode()).groups()
        at, steps = '', []
        for _ in range(5):
            to, current, title, says = heading(at)
            self.assertIn('aria-current', current)
            steps.append((says, to, title))
            at = f'?sort={to}'
        self.assertEqual(steps, [('Last name', '-last', 'Sort by last name (descending)'), ('Last name', 'first', 'Sort by first name'),
                                 ('First name', '-first', 'Sort by first name (descending)'), ('First name', 'last', 'Sort by last name'), ('Last name', '-last', 'Sort by last name (descending)')])
        self.assertEqual(heading('?sort=role')[1:], (' ', 'Sort by last name', 'Name'))          # (sorted by something else, it is the column's own name, and starts over)

    def test_every_list_of_people_and_of_buildings_is_in_the_one_order_of_names(self):
        """2 before 10, capitals with small letters, an accented letter with its own (models.natural): the lists themselves
        and those about them, which the database had put in its own order of bytes (10 before 2, Z before a, É last)."""
        from inventory.models import natural
        names = ['Quokka 2', 'Quokka 10', 'aardvark', 'Zyzzyva', 'Écureuil', 'Ecureuil 2', 'Łódź', 'árbol']
        want = ['aardvark', 'árbol', 'Écureuil', 'Ecureuil 2', 'Łódź', 'Quokka 2', 'Quokka 10', 'Zyzzyva']
        self.assertEqual(sorted(names, key=natural), want)
        home = self.floor.building
        for name in names:
            Building.objects.create(name=name).floors.create()
            Person.objects.create(first_name='Pat', last_name=name, building=home)
        ours = lambda found: [n for n in found if n in names]
        people = lambda url: ours(row['person'].last_name for row in self.client.get(url).context['rows'])
        self.assertEqual((people('/people/'), people('/people/?sort=role'), people('/people/?sort=-last')), (want, want, want[::-1]))          # (no role, any of them: in the list's own order)
        self.assertEqual(ours(line.split(',')[0][4:] for line in self.client.get('/people/?export=csv').content.decode('utf-8-sig').splitlines()), want)
        self.assertEqual(ours(name[4:] for name in self.client.get('/api/peoplenames/').json()['people']), want)
        # (A long level is folded behind its heading, and lists the others.)
        choices = lambda made: ours(c['name'].removeprefix('Pat ') for c in made['others'] or [*made['before'], made['head'], *made['after']])
        page = self.client.get(f'/people/{Person.objects.get(last_name="Zyzzyva").pk}/')
        self.assertEqual(choices(page.context['tree']), want[:-1])                               # (the others of their building, in a person's panel)
        self.assertEqual(ours(b.name for b in page.context['buildings']), want)                  # (and what their Building box offers)
        self.assertEqual(choices(self.client.get('/people/').context['stack']), want)            # (People's buildings)
        self.assertEqual(choices(self.client.get('/inventory/').context['stack']), want)         # (Inventory's)
        self.assertEqual(ours(dict.fromkeys(f['building'] for f in self.client.get('/').context['config']['floors'])), want)          # (the map's)
        self.assertEqual(ours(b.name for b in self.client.get('/settings/buildings/').context['rows']), want)          # (Settings → Buildings, where each is exported)
        found = self.client.get('/api/search/?q=quokka').json()['results']
        self.assertEqual([r['name'] for r in found if r['kind'] == 'building'], ['Quokka 2', 'Quokka 10'])
        self.assertEqual([r['name'] for r in found if r['kind'] == 'person'], ['Pat Quokka 2', 'Pat Quokka 10'])

    def test_a_phone_number_is_kept_shown_under_the_address_and_found(self):
        self.assertIn('Saved.', self.save(**{f'p{self.bob.pk}-phone': '  309  555-0142 '}))
        self.assertEqual(Person.objects.get(pk=self.bob.pk).phone, '309 555-0142')
        for path in ('/people/', '/people/?view=cards', f'/people/{self.bob.pk}/'):
            self.assertContains(self.client.get(path), f'name="p{self.bob.pk}-phone" value="309 555-0142"', msg_prefix=path)        # with Edit on, a box
        del self.client.cookies[cookie('editing')]
        for path in ('/people/', '/people/?view=cards', f'/people/{self.bob.pk}/'):
            self.assertContains(self.client.get(path), 'href="tel:3095550142"', msg_prefix=path)                                 # and otherwise a number to dial
        self.client.cookies[cookie('editing')] = '1'
        self.assertContains(self.client.get('/people/?q=555-0142'), 'Big Bob')
        self.assertNotContains(self.client.get('/people/?q=555-0142'), 'title="Open Garner"')
        self.assertEqual([r['name'] for r in self.client.get('/api/search/?q=0142').json()['results']], ['Big Bob'])
        who = [o for r in self.client.get(f'/api/floors/{self.floor.id}/').json()['rooms'] for o in r['occupants'] if o['name'] == 'Big Bob'][0]
        self.assertEqual(who['phone'], '309 555-0142')                      # in the room's panel too, for those shown people
        self.assertIn('at most 40', self.save(**{f'p{self.garner.pk}-phone': '5' * 41}))
        self.assertIn('Added Cy Young.', self.save(**{'new-first': 'Cy', 'new-last': 'Young', 'new-phone': 'ext. 12'}))
        self.assertEqual(Person.objects.get(last_name='Young').phone, 'ext. 12')

    def test_the_contact_heading_sorts_by_address_then_by_number_each_both_ways(self):
        """One heading over both: Contact, until it is pressed; then Email, Email the other way round, Phone, Phone
        the other way round, and Email again. The other way round begins with those who have none."""
        aaron = Person.objects.create(first_name='Aaron', last_name='Zimmer', role='Art', phone='555-0100')
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0199')
        page = lambda query: self.client.get('/people/' + query).content.decode()
        names = lambda query: re.findall(r'title="Open ([^"]+)"', page(query))
        heading = lambda query: re.search(r'data-set="sort=([^"]+)" data-keep class="sort"( aria-current="true")? title="([^"]+)">(Contact|Email|Phone)[<↑↓]', page(query).split('<thead>')[1]).groups()
        self.assertEqual(heading(''), ('email', None, 'Sort by email', 'Contact'))
        self.assertEqual(heading('?sort=email'), ('-email', ' aria-current="true"', 'Sort by email (descending)', 'Email'))
        self.assertEqual(heading('?sort=-email'), ('phone', ' aria-current="true"', 'Sort by phone', 'Email'))
        self.assertEqual(heading('?sort=phone'), ('-phone', ' aria-current="true"', 'Sort by phone (descending)', 'Phone'))
        self.assertEqual(heading('?sort=-phone'), ('email', ' aria-current="true"', 'Sort by email', 'Phone'))
        self.assertEqual(names('?sort=email'), ['Aaron Zimmer', 'Big Bob', 'Garner'])       # azimmer@, bbob@, and Garner, who has no address
        self.assertEqual(names('?sort=-email'), ['Garner', 'Big Bob', 'Aaron Zimmer'])      # turned over: whoever has none is first
        self.assertEqual(names('?sort=phone'), ['Aaron Zimmer', 'Big Bob', 'Garner'])
        self.assertEqual(names('?sort=-phone'), ['Garner', 'Big Bob', 'Aaron Zimmer'])
        self.assertEqual(names('?sort=-phone&view=cards'), names('?sort=-phone'))
        self.assertIn('Sort: Phone</span>', page('?sort=phone'))
        self.assertEqual(aaron.phone, '555-0100')

    def test_the_lists_table_is_styled_as_a_table_and_nothing_else_goes_by_its_name(self):
        """Every list is a table marked "stack" (a card for each row on a phone). No other piece may be styled
        under that name alone: a rule for ".stack" by itself restyles every list (its headings came adrift
        from their columns once, when the map panel's stack of places was given the same name)."""
        self.assertContains(self.client.get('/people/'), '<table class="list stack')
        import inventory
        folder = Path(inventory.__file__).resolve().parent / 'static'
        for sheet in sorted(folder.glob('ui/*.css')) + sorted(folder.glob('inventory/*.css')):
            rules = re.sub(r'/\*.*?\*/', '', sheet.read_text(), flags=re.S)
            alone = re.findall(r'(?<![\w-])(?<!table)\.stack\b[^{}]*\{', rules)
            self.assertEqual(alone, [], sheet.name)

    def test_a_row_of_the_list_is_changed_where_it_stands_and_keeps_what_it_does_not_show(self):
        Person.objects.filter(pk=self.garner.pk).update(notes='Out on Fridays')
        Room.objects.create(floor=self.floor, number='9', name='Hall', points=[[40, 0], [50, 0], [50, 10], [40, 10]])
        page = self.client.get('/people/').content.decode()
        for seen in (f'name="p{self.bob.pk}-first" value="Big"', f'name="p{self.bob.pk}-room" value="22 – Lab"', f'<select name="p{self.bob.pk}-building" data-rooms="p{self.bob.pk}-room" data-fill="buildingnames"',
                     f'<option value="{self.floor.building_id}" selected>Northgate</option></select>', '<datalist id="roomnames"></datalist>', 'name="new-room"', 'name="new-building"'):
            self.assertIn(seen, page)
        self.assertNotIn('<option value="9 – Hall">', page)                           # what the boxes offer is asked for as one is first used,
        self.assertIn('9 – Hall', self.client.get('/api/roomnames/').json()['rooms'][str(self.floor.building_id)])  # not sent with the page (each building's rooms, by their names there)
        self.assertIn(self.bob.name, self.client.get('/api/peoplenames/').json()['people'])          # (and so are the names a box for a person offers)
        row = lambda p, **changed: {f'p{p.pk}-{key}': value for key, value in {'first': p.first_name, 'last': p.last_name, 'role': p.role, 'email': p.email, **changed}.items()}
        self.client.post('/people/', {**row(self.bob), **row(self.garner, first='Pat', room=['9 – hall', ''])}, follow=True)
        self.garner.refresh_from_db()
        self.assertEqual((self.garner.first_name, self.garner.notes, [r.label for r in self.garner.rooms.all()]), ('Pat', 'Out on Fridays', ['9 – Hall']))
        self.assertEqual([r.label for r in self.bob.rooms.all()], ['22 – Lab'])                    # a row that sent no room boxes keeps its rooms
        refused = self.client.post('/people/', {**row(self.garner, role='Aide', room=['Room 101'])}, HTTP_X_REQUESTED_WITH='fetch').json()
        self.assertEqual((refused['ok'], refused['message'], Person.objects.get(pk=self.garner.pk).role),
                         (False, '"Room 101" is not a room of Northgate. Choose one of the rooms offered, or assign the room on the map.', ''))
        self.client.post('/people/', {'new-first': 'Sam', 'new-last': 'Lee', 'new-building': self.floor.building_id, 'new-room': '22 – Lab', f'p{self.garner.pk}-last': 'Garner', f'p{self.garner.pk}-remove': 'on'})
        self.assertEqual(([r.label for r in Person.objects.get(last_name='Lee').rooms.all()], Person.objects.get(last_name='Lee').building_id, Person.objects.filter(pk=self.garner.pk).exists()),
                         (['22 – Lab'], self.floor.building_id, False))
        self.client.cookies[cookie('editing')] = '0'                                                        # looking, the same rows are text and links
        page = self.client.get('/people/').content.decode()
        self.assertNotIn(f'name="p{self.bob.pk}-first"', page)
        for seen in ('<span>22 – Lab</span></a>', '<span>Northgate</span></a>', '<span>Bob iPad</span></a>', f'?floor={self.floor.pk}&amp;room={self.room.pk}'):
            self.assertIn(seen, page)

    def test_staff_look_and_export_but_do_not_change(self):
        page = self.as_staff('/people/')
        self.assertContains(page, 'mailto:bbob@school.example')
        self.assertNotContains(page, 'data-track')
        self.assertNotContains(self.client.get(f'/people/{self.bob.pk}/'), 'data-track')
        self.assertEqual(self.client.post('/people/', {'new-last': 'Sneak'}).status_code, 403)
        self.assertEqual(self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-last': 'Sneak'}).status_code, 403)
        self.assertFalse(Person.objects.filter(last_name='Sneak').exists())

    def test_people_are_not_found_by_the_name_of_gear_the_login_may_not_see(self):
        self.keep_from_staff(self.ap)                   # Bob's iPad is now an admin's business
        self.assertContains(self.client.get('/people/?q=ipad'), 'Big Bob')
        self.assertNotContains(self.as_staff('/people/?q=ipad'), 'Big Bob')

    def test_guests_get_names_in_a_room_only_when_given_people_and_nothing_more(self):
        from inventory import access
        from inventory.models import Role
        Building.objects.update(hidden=False)
        guest = access.set_guest(True)
        self.client.force_login(guest)
        self.assertEqual(self.client.get('/people/').status_code, 403)
        seen = lambda: self.client.get(f'/api/floors/{self.floor.id}/').json()['rooms'][0]['occupants']
        self.assertEqual(seen(), [])            # (not given People, as it starts: nobody's name)
        Role.objects.filter(key='guest').update(people='view')
        access.forget(guest)
        blank = {'email': '', 'phone': ''}      # (given People: names, job titles and photos, as People shows them; no address or number)
        self.assertEqual(sorted(seen(), key=lambda o: o['name']), [{'id': self.bob.pk, 'name': 'Big Bob', 'initials': 'BB', 'note': '5th grade', 'photo': '', **blank},
                                                                  {'id': self.garner.pk, 'name': 'Garner', 'initials': 'G', 'note': '', 'photo': '', **blank}])

    def test_removing_someone_leaves_their_devices_belonging_to_nobody(self):
        self.assertIn('Deleted Big Bob', self.save(**{f'p{self.bob.pk}-remove': 'on'}))
        self.pad.refresh_from_db()
        self.assertIsNone(self.pad.person)

    def test_someone_typed_into_another_room_by_one_name_is_the_same_person(self):
        hall = Room.objects.create(floor=self.floor, number='30', name='Hall', points=[[30, 0], [50, 0], [50, 20], [30, 20]])
        named = lambda who: (self.typed('rooms', hall.id, {'occupants': who}), [o['name'] for o in self.room_told(hall.id)['occupants']])[1]
        self.assertEqual(named(['Bob - IT']), ['Big Bob'])          # last name alone
        self.assertEqual(named(['big']), ['Big Bob'])               # first name alone
        self.assertEqual(named([{'id': self.bob.pk}]), ['Big Bob'])      # picked from the list
        self.bob.refresh_from_db()
        self.assertEqual((Person.objects.count(), self.bob.role), (2, 'IT'))

    def test_a_name_with_an_accented_letter_is_the_same_person_however_it_is_capitalized(self):
        """The database tells A from a alike and no other letter: JOSÉ NÚÑEZ typed for a room made a second José Núñez."""
        import unicodedata
        from inventory import people
        jose = Person.objects.create(first_name='José', last_name='Núñez', building=self.floor.building)
        Person.objects.create(first_name='Łukasz', last_name='Kowalski', building=self.floor.building)
        hall = Room.objects.create(floor=self.floor, number='30', name='Hall', points=[[30, 0], [50, 0], [50, 20], [30, 20]])
        named = lambda who: (self.typed('rooms', hall.id, {'occupants': who}), [o['name'] for o in self.room_told(hall.id)['occupants']])[1]
        self.assertEqual(named(['JOSÉ NÚÑEZ']), ['José Núñez'])
        self.assertEqual(named(['łukasz kowalski']), ['Łukasz Kowalski'])
        self.assertEqual(named(['NÚÑEZ']), ['José Núñez'])                                              # (a last name alone)
        self.assertEqual(named([unicodedata.normalize('NFD', 'josé núñez')]), ['José Núñez'])           # (typed as a letter and its accent)
        self.assertEqual((Person.objects.count(), people.only('JOSÉ núñez'), people.only('Jose Nunez')), (4, jose, None))          # (nobody made twice; and no accent is another name)
        Person.objects.create(first_name='JOSÉ', last_name='NÚÑEZ')
        self.assertIn('2 people are called', self.typed('rooms', hall.id, {'occupants': ['josé núñez']}).json()['error'])

    def test_of_two_of_one_name_one_with_no_job_title_is_said_to_have_no_title(self):
        """A job title is a person's Title (People's column), and one with none is said so, as "no title", wherever two of
        one name are told apart by it: a name typed for a room, and the people the map offers. (It said "no role", the
        word for what a login may do.)"""
        from django.core.exceptions import ValidationError
        from inventory import people
        from inventory.map_page import listed_people
        Person.objects.create(first_name='Chris', last_name='Twin')
        Person.objects.create(first_name='Chris', last_name='Twin', role='Nurse')
        with self.assertRaises(ValidationError) as refused:
            people.only('Chris Twin')
        self.assertIn('2 people are called "Chris Twin" (no title, Nurse)', refused.exception.messages[0])
        self.assertIn('(no title, Nurse)', self.typed('rooms', self.room.id, {'occupants': ['Chris Twin']}).json()['error'])
        self.assertEqual(sorted(p['label'] for p in listed_people(self.it) if p['name'] == 'Chris Twin'), ['Chris Twin (Nurse)', 'Chris Twin (no title)'])

    def test_a_name_two_people_share_asks_which_and_makes_nobody(self):
        Person.objects.create(first_name='Bob', last_name='Marley')
        r = self.typed('rooms', self.room.id, {'occupants': ['Bob']})
        self.assertIn('More than one person matches', r.json()['error'])
        self.assertEqual(Person.objects.count(), 3)

    def test_a_name_is_matched_whole_however_it_is_divided(self):
        from inventory import people
        mary = Person.objects.create(first_name='Mary Ann', last_name='Stone')
        dyke = Person.objects.create(first_name='', last_name='Van Dyke')
        self.assertEqual((people.only('Mary Ann Stone'), people.only('mary  ann stone'), people.only('Van Dyke')), (mary, mary, dyke))
        self.assertIsNone(people.only('Mary Stone'))
        self.typed('rooms', self.room.id, {'occupants': ['Mary Ann Stone', 'Van Dyke', {'id': self.bob.pk}]})
        self.assertEqual(sorted(p.name for p in Person.objects.all()), ['Big Bob', 'Mary Ann Stone', 'Van Dyke'])      # typed into a room, they are who they already were
        self.client.post('/inventory/', {f'd{self.pad.pk}-person': 'Mary Ann Stone'})        # and can be chosen from the list Inventory offers
        self.assertEqual(Device.objects.get(pk=self.pad.pk).person, mary)

    def test_a_persons_page_stands_them_in_their_building_and_leads_there(self):
        """A person's page is a level down from their building in People's tree: the lines are All buildings and their
        building, and its Building line leads to that building's people. There is no list of buildings under them, and
        no address says which building they were come to from."""
        self.client.cookies[cookie('editing')] = '0'                     # (read: the Building line is a link)
        tree = lambda who: self.client.get(f'/people/{who.pk}/').context['tree']
        self.assertEqual([(l['key'], l['url']) for l in tree(self.bob)['up']], [('building:all', '/people/'), (f'building:{self.floor.building_id}', f'/people/?building={self.floor.building_id}')])
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        self.assertIn(f'<a class="ref" href="/people/?building={self.floor.building_id}" title="The people of Northgate">', page)
        self.assertNotIn('Buildings <em>', page)
        nowhere = Person.objects.create(last_name='Nowhere')
        self.assertEqual([l['name'] for l in tree(nowhere)['up']], ['All buildings', 'No building'])

    def test_joining_two_entries_from_a_persons_page_keeps_what_the_other_carried(self):
        twin = Person.objects.create(first_name='Bob', last_name='Marley')
        Item.objects.create(person=twin, name='iPad', quantity=1, notes='serial F9FXL')
        Item.objects.create(person=self.bob, name='Charger', quantity=2)
        p = f'p{self.bob.pk}-'
        said = self.client.post(f'/people/{self.bob.pk}/', {p + 'last': 'Bob', p + 'first': 'Big', p + 'merge': twin.pk,     # the page's own lines, as they stand
                                                           p + 'qty': ['2'], p + 'what': as_typed('Charger'), p + 'mem': [''], p + 'sto': [''], p + 'inote': ['']}, follow=True)
        self.assertContains(said, 'Merged Bob Marley into Big Bob')
        self.assertEqual(sorted(self.bob.items.values_list('name', 'notes')), [('Charger', ''), ('iPad', 'serial F9FXL')])

    def test_a_search_of_many_words_costs_no_more_than_one_of_few(self):
        import time
        for n in range(30):
            someone = Person.objects.create(first_name='Avery', last_name=f'Collins {n}', role='IT office')
            someone.rooms.add(self.room)
            Item.objects.bulk_create(Item(person=someone, name=f'Avery laptop {k}', notes='IT office') for k in range(4))
            Device.objects.bulk_create(Device(floor=self.floor, room=self.room, type=self.ap, name=f'Avery IT tablet {n}-{k}', x=1, y=1, person=someone) for k in range(3))
        began = time.time()
        for url in ('/people/?q=avery+collins+it+office+lab+22', '/inventory/?view=list&q=avery+it+tablet+lab+22+access'):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertLess(time.time() - began, 3)                                             # (each word multiplying the rows gone through would take minutes, at this size)
        self.assertContains(self.client.get('/people/?q=avery+collins+it+office+lab+22'), '<b>30</b> people')

    def test_what_looks_like_a_number_and_is_not_does_no_harm(self):
        Device.objects.create(floor=self.floor, type=self.ap, name='Display 65²', x=2, y=2)
        for url in ('/inventory/', '/inventory/?view=list', '/inventory/?building=²', '/people/?building=²', '/people/?rows=³', '/inventory/?switch=①',
                    '/inventory/?view=list&export=csv'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.post('/inventory/', {'d' + '9' * 30 + '-name': 'x'}).status_code, 302)       # a row number no row could have

    def test_two_entries_that_are_one_person_can_be_joined(self):
        hall = Room.objects.create(floor=self.floor, number='30', name='Hall', points=[[30, 0], [50, 0], [50, 20], [30, 20]])
        other = Person.objects.create(first_name='Bob', last_name='Marley', notes='plays guitar')
        other.rooms.add(hall)
        Device.objects.filter(pk=self.pad.pk).update(person=other)
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), f'name="p{self.bob.pk}-merge"')
        offered = self.client.get(f'/api/people/{self.bob.pk}/others/').json()['people']          # (asked for as the card comes into view)
        self.assertIn({'id': other.pk, 'label': 'Bob Marley'}, offered)
        self.assertNotIn(self.bob.pk, [o['id'] for o in offered])
        self.assertIn('Merged Bob Marley into Big Bob', self.save(**{f'p{self.bob.pk}-merge': other.pk}))
        self.bob.refresh_from_db()
        self.assertEqual((Person.objects.count(), self.bob.notes, self.bob.devices.count()), (2, 'plays guitar', 1))
        self.assertEqual(sorted(r.number for r in self.bob.rooms.all()), ['22', '30'])


class CatalogTests(PeopleBase):
    """Models: typed on a device, held in a cart, carried by a person; pictured and found from one page."""

    def models_post(self, pk='', **data):
        return self.client.post(f'/inventory/models/{pk}/' if pk else '/inventory/', data, headers={'X-Requested-With': 'fetch'}).json()

    def test_a_model_typed_on_a_device_joins_the_catalog_once(self):
        self.assertEqual(self.patch(self.pad, model='HP LaserJet Pro M402n').json()['model'], 'HP LaserJet Pro M402n')
        self.patch(self.pad, model='hp laserjet pro m402N')                 # typed loosely: the same entry
        hp = Product.objects.get(maker='HP')
        self.assertEqual((Product.objects.filter(maker='HP').count(), hp.kind), (1, 'Access Point'))

    def test_a_device_needs_a_name_or_a_model_and_goes_by_its_model_when_it_has_no_name(self):
        self.assertIn('a name or select a model', self.patch(self.pad, name='', model='').json()['error'])
        self.assertEqual(self.patch(self.pad, name='', model='HP LaserJet Pro M402n').json()['name'], 'HP LaserJet Pro M402n')
        self.assertEqual(self.patch(self.pad, model='Apple MacBook Air (M1, 2020)').json()['name'], 'Apple MacBook Air (M1, 2020)')      # it follows a change of model
        self.patch(self.pad, name='Bob iPad', model='HP LaserJet Pro M402n')
        self.assertEqual(self.patch(self.pad, model='').json()['name'], 'Bob iPad')        # a given name stays

    def test_a_cart_holds_counted_lines_tied_to_the_catalog_where_they_match(self):
        got = self.fill_the_cart().json()
        self.assertEqual([(i['quantity'], i['name'], i['notes'], i['model_id']) for i in got['contents']],
                         [(25, 'Asus Chromebook CR1', 'two cracked', self.cr1.pk), (25, 'Chargers', '', None)])
        self.assertEqual(Product.objects.count(), 2)                        # "Chargers" stays as typed: no model is made of it
        self.assertIn('Enter a quantity', self.patch(self.pad, contents=[{'quantity': 'lots', 'name': 'x'}]).json()['error'])
        self.assertEqual(self.pad.items.count(), 2)

    def test_what_a_person_carries_is_set_on_the_people_page(self):
        self.assertIn('Saved', self.give_bob_a_laptop())
        self.assertEqual([(i.quantity, i.label, i.notes) for i in self.bob.items.all()], [(1, 'Apple MacBook Air (M1, 2020)', 'serial C02XYZ')])
        self.assertContains(self.client.get('/people/?q=C02XYZ'), 'MacBook Air')
        self.assertIn('Apple MacBook Air (M1, 2020) (serial C02XYZ)', self.client.get('/people/?export=csv').content.decode())
        page = self.client.get(f'/people/{self.bob.pk}/')
        self.assertContains(page, 'serial C02XYZ')
        self.assertContains(page, 'data-track')

    def test_a_list_sorted_on_the_page_and_then_saved_leaves_its_lines_as_they_were(self):
        """The Equipment list on a person's page sorts where it stands: its rows are then sent in that order. The
        lines kept are the same lines still (another tab that names them goes on working), in the order they had."""
        lines = [Item.objects.create(person=self.bob, name=name, quantity=n) for n, name in ((1, 'Charger'), (2, 'Adapter'), (3, 'Bag'))]
        p = f'p{self.bob.pk}'
        sent = lambda order, **more: self.save(**{f'{p}-id': [str(lines[n].pk) for n in order], f'{p}-what': as_typed(*[lines[n].name for n in order]),
                                                  f'{p}-qty': [str(lines[n].quantity) for n in order], **more})
        self.assertIn('Saved', sent([2, 0, 1], **{f'{p}-notes': 'sorted by name, then saved'}))
        self.assertEqual([(i.pk, i.name) for i in self.bob.items.all()], [(line.pk, line.name) for line in lines])
        # One added from the form at the top of the page, with the list sorted another way, and one of the others
        # changed: the new one comes last, and the rest are the lines they were.
        self.save(**{f'{p}-id': ['', str(lines[1].pk), str(lines[0].pk), str(lines[2].pk)], f'{p}-what': as_typed('Stylus', 'Adapter', 'Charger', 'Bag'), f'{p}-qty': ['1', '5', '1', '3']})
        self.assertEqual([(i.pk, i.name, i.quantity) for i in self.bob.items.all()][:3], [(lines[0].pk, 'Charger', 1), (lines[1].pk, 'Adapter', 5), (lines[2].pk, 'Bag', 3)])
        self.assertEqual([i.name for i in self.bob.items.all()], ['Charger', 'Adapter', 'Bag', 'Stylus'])
        # Marked for deletion, a line goes and the others stay.
        sent([0, 1, 2], **{f'{p}-gone': str(lines[1].pk)})
        self.assertEqual([(i.pk, i.name) for i in self.bob.items.all()][:2], [(lines[0].pk, 'Charger'), (lines[2].pk, 'Bag')])

    def test_a_models_page_says_where_they_are(self):
        self.fill_the_cart()
        self.give_bob_a_laptop()
        self.assertContains(self.client.get('/inventory/'), f'/inventory/models/{self.cr1.pk}/')
        self.assertContains(self.client.get(f'/inventory/models/{self.cr1.pk}/'), '<span>Bob iPad</span></a>')            # each leads to where it is
        self.assertContains(self.client.get(f'/inventory/models/{self.air.pk}/'), f'href="/people/{self.bob.pk}/" title="Open Big Bob"')

    def test_a_models_page_lists_the_buildings_it_is_in_and_narrows_to_one(self):
        from inventory.models import Building, Floor
        annex = Floor.objects.create(building=Building.objects.create(name='Annex'))
        self.fill_the_cart()                                    # (25 in Bob's iPad, in Northgate)
        Item.objects.create(person=self.bob, product=self.cr1, quantity=2)          # (2 carried by Bob, based in Northgate)
        Device.objects.create(floor=annex, type=self.ap, name='CR-9', x=1, y=1, product=self.cr1)            # (one on the map in the Annex)
        page = self.client.get(f'/inventory/models/{self.cr1.pk}/').context
        self.assertEqual(([(c['name'], c['n'], c['url'], c['on']) for c in page['places']['rows']], page['count'], page['here']),
                         ([('All buildings', 28, '?', True), ('Annex', 1, f'?building={annex.building_id}', False), ('Northgate', 27, f'?building={self.floor.building_id}', False)], 28, 28))
        page = self.client.get(f'/inventory/models/{self.cr1.pk}/?building={annex.building_id}').context
        self.assertEqual(([kind for kind, _ in page['rows']], page['here'], [line['name'] for line in page['up']], [c['on'] for c in page['places']['rows']]),
                         (['placed'], 1, ['Annex', 'Access Point'], [False, True, False]))         # (its card there is under the type of the one on the map)
        # Come to a level down from its type on Inventory: back up the same way, and narrowed the same way.
        page = self.client.get(f'/inventory/models/{self.cr1.pk}/?in={self.floor.building_id}').context
        self.assertEqual(([kind for kind, _ in page['rows']], page['here'], [(line['name'], line['url']) for line in page['up']], page['places']['rows'][1]['url']),
                         (['held', 'held'], 27, [('All buildings', '/inventory/'), ('Chromebook', '/inventory/?kind=Chromebook'), ('Northgate', f'/inventory/?kind=Chromebook&in={self.floor.building_id}')],
                          f'?in={annex.building_id}'))
        # In one building only: nothing to choose between.
        self.assertIsNone(self.client.get(f'/inventory/models/{self.air.pk}/').context['places'])

    def test_one_search_leads_to_the_map_a_persons_page_or_a_models_page(self):
        self.fill_the_cart()
        self.give_bob_a_laptop()
        found = {r['name']: r for r in self.client.get('/api/search/?q=cr1100').json()['results']}
        self.assertEqual(found['Bob iPad']['by'], 'Holds 25 × Asus Chromebook CR1')
        self.assertEqual(found['Asus Chromebook CR1']['url'], f'/inventory/models/{self.cr1.pk}/')
        found = {r['kind']: r for r in self.client.get('/api/search/?q=macbook').json()['results']}
        self.assertEqual((found['person']['url'], found['model']['url']), (f'/people/{self.bob.pk}/', f'/inventory/models/{self.air.pk}/'))
        self.assertEqual(self.client.get('/api/search/?q=big+bob').json()['results'][0]['url'], f'/people/{self.bob.pk}/')

    def test_a_model_is_added_once_and_shown_with_the_whole_catalog_on_request(self):
        self.assertTrue(self.models_post(**{'new-maker': 'Epson', 'new-name': 'BrightLink 595Wi', 'new-kind': 'Projector'})['ok'])
        self.assertIn('already', self.models_post(**{'new-maker': 'epson', 'new-name': 'brightlink 595wi'})['message'])
        self.assertContains(self.client.get('/inventory/?show=all'), 'BrightLink 595Wi')
        self.assertNotContains(self.client.get('/inventory/'), 'BrightLink 595Wi')

    def test_the_pickers_list_is_the_catalog_and_how_many_we_have_comes_apart(self):
        self.fill_the_cart()
        listed = self.client.get('/api/models/').json()
        self.assertEqual((listed['whole'], [row[:3] for row in listed['models']]),
                         (True, [[self.cr1.pk, 'Asus', 'Chromebook CR1'], [self.air.pk, 'Apple', 'MacBook Air (M1, 2020)']]))      # (in the catalog's order: by kind first)
        self.assertEqual(self.client.get('/api/models/in-use/').json()['counts'], {str(self.cr1.pk): 25})

    def test_inventory_as_pictures_has_a_card_for_each_model_and_one_for_what_has_none(self):
        self.fill_the_cart()
        self.give_bob_a_laptop()
        Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=9, y=9)
        page = self.client.get('/inventory/').content.decode()
        for seen in ('<section class="kind"', f'/inventory/models/{self.cr1.pk}/', 'No model assigned', '25 in carts', '1 with people'):
            self.assertIn(seen, page)
        self.assertNotIn('<table class="list stack', page)
        self.assertIn('<table class="list stack', self.client.get('/inventory/?view=list').content.decode())

    def test_cards_sort_by_quantity_name_or_manufacturer_and_the_kinds_follow(self):
        self.fill_the_cart()
        self.give_bob_a_laptop()
        kinds = lambda query: [k.strip() for k in re.findall(r'<section class="kind"[^>]*>\s*<h3>([^<]+)<', self.client.get('/inventory/' + query).content.decode())]
        usual = kinds('')
        self.assertEqual((usual[0], len(usual) > 2), ('Chromebook', True))                  # the most first, unless asked
        self.assertEqual(set(kinds('?sort=qty')[-2:]), {'Chromebook', 'Other items'})          # 25 of each, the fewest first
        self.assertEqual(kinds('?sort=name'), sorted(usual, key=str.lower))
        self.assertEqual(kinds('?sort=-name'), sorted(usual, key=str.lower, reverse=True))
        self.assertEqual(kinds('?sort=location'), usual)                                    # not something cards go by
        page = self.client.get('/inventory/?sort=maker').content.decode()
        for seen in ('Sort: Manufacturer</span>', 'data-set="sort=-maker"', 'data-set="sort=-qty"'):
            self.assertIn(seen, page)
        self.assertNotIn('data-set="sort=location"', page)

    def test_rows_of_the_inventory_list_are_changed_where_they_stand(self):
        self.fill_the_cart()
        Device.objects.filter(pk=self.pad.pk).update(notes='Line one\nline two')
        line, d, i = Item.objects.get(name='Chargers'), f'd{self.pad.pk}-', f'i{Item.objects.get(name="Chargers").pk}-'
        page = self.client.get('/inventory/?view=list').content.decode()
        for seen in (f'name="{d}person" value="Big Bob"', f'name="{i}qty" value="25"', f'&device={self.pad.pk}&move=1', 'title="Move Bob iPad on the map"'):
            self.assertIn(seen, page)
        for name, said in (('name', 'Bob iPad'), ('notes', 'Line one\nline two')):
            self.assertRegex(page, rf'<span class="grows" data-said="{said}"[^>]*><textarea name="{d}{name}"[^>]*>\n{said}</textarea></span>')
        stamp = Device.objects.get(pk=self.pad.pk).updated
        row = {d + 'name': 'Bob iPad', d + 'model': as_typed(''), d + 'person': 'Big Bob', d + 'ip': '10.1.1.8', d + 'notes': 'Line one\r\nline two'}          # (a browser sends its line breaks so)
        self.client.post('/inventory/', row)                                                # sent back as it was shown: nothing is saved again
        self.pad.refresh_from_db()
        self.assertEqual((self.pad.updated, self.pad.notes), (stamp, 'Line one\nline two'))
        self.client.post('/inventory/', {**row, d + 'name': 'Lab iPad', d + 'model': as_typed('macbook air (m1, 2020)'), d + 'person': 'garner',
                                         i + 'what': as_typed('Chargers'), i + 'qty': '30', i + 'inote': 'USB-C'})
        self.pad.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual((self.pad.name, self.pad.product, self.pad.person, line.quantity, line.notes), ('Lab iPad', self.air, self.garner, 30, 'USB-C'))
        refused = self.client.post('/inventory/', {**row, d + 'person': 'Nobody Known'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((refused['ok'], 'is not in People' in refused['message']), (False, True))
        self.client.post('/inventory/', {i + 'what': as_typed('Chargers'), i + 'remove': 'on'})
        self.assertFalse(Item.objects.filter(pk=line.pk).exists())

    def test_a_models_card_takes_its_maker_and_name_and_keeps_the_rest(self):
        self.assertRegex(self.client.get('/inventory/?show=all').content.decode(), rf'name="m{self.air.pk}-name"[^>]*>\nMacBook Air \(M1, 2020\)</textarea>')
        self.assertTrue(self.models_post(**{f'm{self.air.pk}-maker': 'Apple', f'm{self.air.pk}-name': 'MacBook Air 13-inch (M1, 2020)'})['ok'])
        self.air.refresh_from_db()
        self.assertEqual((self.air.name, self.air.kind, self.air.notes), ('MacBook Air 13-inch (M1, 2020)', 'Laptop', 'A2337'))

    def test_equipment_is_added_and_taken_off_in_a_persons_row(self):
        self.give_bob_a_laptop()
        laptop = self.bob.items.get()
        page = self.client.get('/people/').content.decode()
        for seen in (f'name="p{self.bob.pk}-drop" value="i:{laptop.pk}"', f'name="p{self.bob.pk}-drop" value="d:{self.pad.pk}"', f'name="p{self.garner.pk}-add"'):
            self.assertIn(seen, page)
        self.client.post('/people/', {f'p{self.bob.pk}-last': 'Bob', f'p{self.bob.pk}-drop': [f'i:{laptop.pk}', f'd:{self.pad.pk}'],
                                      f'p{self.garner.pk}-last': 'Garner', f'p{self.garner.pk}-add': as_typed('asus chromebook cr1')})
        self.assertEqual((self.bob.items.count(), Device.objects.get(pk=self.pad.pk).person, [line.product for line in self.garner.items.all()]),
                         (0, None, [self.cr1]))

    def test_the_panel_narrows_by_kind_and_by_place(self):
        self.fill_the_cart()
        self.assertIn('data-set="kind=Other items"', self.client.get('/inventory/').content.decode())
        listed = lambda query: self.client.get('/inventory/?view=list&' + query).content.decode()
        self.assertIn('Chargers', listed('kind=Other+items'))
        row = f'name="d{self.pad.pk}-name"'                             # (the cart's own row; the Chargers still say which cart holds them)
        self.assertIn(row, listed(''))
        self.assertNotIn(row, listed('kind=Other+items'))
        self.assertIn('Chargers', listed('where=cart'))
        self.assertNotIn('Chargers', listed('where=person'))

    def test_a_type_opened_for_every_building_lists_the_buildings_it_is_in(self):
        from inventory.models import Building, Floor
        annex = Floor.objects.create(building=Building.objects.create(name='Annex'))
        for n in (9, 10):
            Device.objects.create(floor=annex, type=self.ap, name=f'AP-{n}', x=n, y=n)
        self.fill_the_cart()                                    # (in Bob's iPad, in Northgate: chargers, and a Chromebook line)
        Item.objects.create(person=self.bob, name='Chargers', quantity=3)           # (carried by Bob, based in Northgate)
        homes = lambda query: [(c['name'], c['n'], c['url']) for c in self.client.get('/inventory/?' + query).context['kind_homes']['rows']]
        self.assertEqual(homes('kind=Access+Point'), [('Annex', 2, f'?kind=Access+Point&in={annex.building_id}'), ('Northgate', 1, f'?kind=Access+Point&in={self.floor.building_id}')])
        self.assertEqual(homes('kind=Other+items'), [('Northgate', 28, f'?kind=Other+items&in={self.floor.building_id}')])
        self.assertEqual(homes('kind=Other+items&where=person'), [('Northgate', 3, f'?kind=Other+items&where=person&in={self.floor.building_id}')])
        # One of them, a level down from the type: as much of it as that building's own inventory shows.
        page = self.client.get(f'/inventory/?kind=Access+Point&in={annex.building_id}').context
        self.assertEqual(([(line['name'], line['url'], line['clears']) for line in page['stack']['up']], page['stack']['head']['name'], page['kind_homes'], page['total']),
                         ([('All buildings', '?', 'kind switch rows in'), ('Access Point', '?kind=Access+Point', 'in rows')], 'Annex', None, 2))
        self.assertEqual(self.client.get(f'/inventory/?building={annex.building_id}&kind=Access+Point').context['total'], 2)
        self.assertIn(f'href="/inventory/models/{self.cr1.pk}/?in={self.floor.building_id}"', self.client.get(f'/inventory/?kind=Chromebook&in={self.floor.building_id}').content.decode())     # (a model's page, the same way down)
        # A building opened at the top first: the type a level down from it, as before, with no list of buildings.
        page = self.client.get(f'/inventory/?building={annex.building_id}&kind=Access+Point').context
        self.assertEqual(([line['name'] for line in page['stack']['up']], page['stack']['head']['name'], page['kind_homes']), (['Annex'], 'Access Point', None))

    def test_a_models_page_keeps_links_and_what_it_takes(self):
        hp = Product.objects.create(maker='HP', name='LaserJet Pro M402n', kind='Printer')
        base = {f'm{hp.pk}-maker': 'HP', f'm{hp.pk}-name': hp.name, f'm{hp.pk}-kind': 'Printer'}
        self.assertIn('not a valid URL', self.models_post(hp.pk, **base, **{f'm{hp.pk}-linklabel': ['Manual'], f'm{hp.pk}-linkurl': ['ftp://nope']})['message'])
        self.assertIn('is not in the catalog', self.models_post(hp.pk, **base, **{f'm{hp.pk}-supply': as_typed('HP 26A Toner')})['message'])
        toner = Product.objects.create(maker='HP', name='26A Black Toner (CF226A)', kind='Toner')      # a supply is an entry of its own
        self.assertTrue(self.models_post(hp.pk, **base, **{f'm{hp.pk}-linklabel': ['Support and drivers', '', 'A line with no address'],       # (a name, none, and a line that is no link)
                                                           f'm{hp.pk}-linkurl': ['https://support.hp.com/m402', 'https://example.org/guide.pdf', ''],
                                                           f'm{hp.pk}-supply': as_typed('HP 26A Black Toner (CF226A)', '')})['ok'])
        hp.refresh_from_db()
        self.assertEqual(hp.links, [{'label': 'Support and drivers', 'url': 'https://support.hp.com/m402'}, {'label': 'example.org', 'url': 'https://example.org/guide.pdf'}])
        self.assertEqual(list(hp.supplies.all()), [toner])
        page = self.client.get(f'/inventory/models/{hp.pk}/').content.decode()
        for seen in ('https://support.hp.com/m402', '26A Black Toner', 'None in stock'):
            self.assertIn(seen, page)
        addresses = set(re.findall(r'https?://[^"\s<>]+', page)) - {'https://…'}       # (every address on the page but the example in the empty box)
        self.assertEqual(addresses, {'https://support.hp.com/m402', 'https://example.org/guide.pdf'})       # only the pages it was given: nothing is linked by searching
        self.assertIn('Used in', self.client.get(f'/inventory/models/{toner.pk}/').content.decode())

    def test_removing_a_model_leaves_the_cart_line_as_it_was_picked(self):
        self.fill_the_cart()
        self.assertTrue(self.models_post(self.cr1.pk, **{f'm{self.cr1.pk}-name': self.cr1.name, f'm{self.cr1.pk}-remove': 'on'})['ok'])
        line = Item.objects.get(device=self.pad, quantity=25, notes='two cracked')
        self.assertEqual((line.label, line.product), ('Asus Chromebook CR1', None))

    def test_lines_typed_before_a_model_was_listed_are_tied_to_it_by_its_name_alone(self):
        cart = Device.objects.create(floor=self.floor, type=self.sw, name='Cart', x=4, y=4)
        chargers = Item.objects.create(device=cart, name='Chargers', quantity=30)
        typed = Item.objects.create(device=cart, name='Lenovo 300e', quantity=5)
        self.client.post('/inventory/', {'new-maker': 'Lenovo', 'new-name': 'USB-C Chargers 65W', 'new-kind': 'Supply'})
        self.client.post('/inventory/', {'new-maker': 'Lenovo', 'new-name': '300e', 'new-kind': 'Chromebook'})
        chargers.refresh_from_db()
        typed.refresh_from_db()
        self.assertIsNone(chargers.product)                                                 # "Chargers" is not whichever model has the word in it
        self.assertEqual(typed.product, Product.objects.get(name='300e'))                   # the very name is

    def test_staff_change_nothing_in_the_catalog_and_guests_do_not_see_it(self):
        from inventory import access
        self.fill_the_cart()
        self.assertNotContains(self.as_staff('/inventory/'), 'data-track')
        self.assertEqual(self.client.post('/inventory/', {'new-name': 'Sneak'}).status_code, 403)          # nothing is changed from this page
        Building.objects.update(hidden=False)
        self.client.force_login(access.set_guest(True))
        self.assertEqual(self.client.post('/inventory/', {'new-name': 'Sneak'}).status_code, 403)
        self.assertEqual(self.client.get('/api/search/?q=cr1100').json()['results'], [])

    def test_the_catalog_travels_as_a_file_and_bringing_one_in_only_adds(self):
        import io
        from inventory import catalog
        from inventory.models import plain
        toner = Product.objects.create(maker='HP', name='26A Black Toner', kind='Toner')
        printer = Product(maker='HP', name='LaserJet M402', kind='Printer', notes='C5F93A', picture=picture('m402.png'),
                          links=[{'label': 'Support', 'url': 'https://support.hp.com/m402'}])
        printer.save()
        printer.supplies.add(toner)
        self.air.notes = 'typed here'
        self.air.save()
        carried = io.BytesIO()
        catalog.save_to(carried)
        # On another copy: nothing but a MacBook Air with notes of its own.
        Product.objects.exclude(pk=self.air.pk).delete()
        self.air.notes = 'kept as it is'
        self.air.save()
        self.assertEqual(catalog.bring_in(carried), (3, 0))             # the Chromebook, the toner and the printer are new
        back = Product.objects.get(name='LaserJet M402')
        self.assertEqual((back.notes, back.links[0]['url'], [s.name for s in back.supplies.all()]), ('C5F93A', 'https://support.hp.com/m402', ['26A Black Toner']))
        self.assertRegex(back.picture.name, r'^models/m402-[a-z0-9]{7}\.webp$')
        self.assertEqual(Product.objects.get(pk=self.air.pk).notes, 'kept as it is')
        self.assertEqual(catalog.bring_in(carried), (0, 0))             # brought in again: nothing new, nothing changed
        with self.assertRaisesMessage(ValueError, 'not a catalog file'):
            catalog.bring_in(io.BytesIO(b'not a zip'))
        self.assertNotEqual(plain('Newline RS+ Series'), plain('Newline RS Series'))

    def test_inventory_saves_the_catalog_and_brings_one_in(self):
        """The catalog file is Inventory's, an admin's: saved from the list's download menu, and brought in from Add
        model, by a form of its own that sends the file as soon as it is chosen. Each answers on Inventory."""
        page = self.client.get('/inventory/').content.decode()
        self.assertIn('<form method="post" action="/mapfiles/" enctype="multipart/form-data" id="catalogin" hidden>', page)
        self.assertRegex(page, r'<input type="file" name="file" form="catalogin" accept="\.zip" data-sends aria-label="Import models from a catalog file">')
        self.assertRegex(page, r'<a href="/mapfiles/catalog/">\s*<span class="ico">.*?</span> Catalog file</a>')
        reader = Client()
        reader.force_login(self.viewer)
        theirs = reader.get('/inventory/').content.decode()
        self.assertEqual(('catalogin' in theirs, '/mapfiles/catalog/' in theirs, reader.get('/mapfiles/catalog/').status_code), (False, False, 403))
        got = b''.join(self.client.get('/mapfiles/catalog/').streaming_content)
        self.assertEqual(got[:2], b'PK')
        self.cr1.delete()
        sent = self.client.post('/mapfiles/', {'catalog': '1', 'file': SimpleUploadedFile('catalog.zip', got)}, follow=True)
        self.assertEqual(sent.redirect_chain[-1][0], '/inventory/')
        self.assertIn('Imported 1 new model', sent.content.decode())
        self.assertIn('<strong>Not imported.</strong>', self.client.post('/mapfiles/', {'catalog': '1', 'file': SimpleUploadedFile('x.zip', b'junk')}, follow=True).content.decode())


class ColumnsTests(PeopleBase):
    """A list draws the columns in which a row it draws says something, and names once what every row would say again."""

    def setUp(self):
        super().setUp()
        from inventory.models import Floor
        self.annex = Floor.objects.create(building=Building.objects.create(name='Annex'))
        self.far = Device.objects.create(floor=self.annex, type=self.ap, name='CR-9', x=1, y=1, product=self.cr1)
        self.client.cookies[cookie('editing')] = '0'

    def listed(self, path):
        """The page, what it says its list's columns are, and the list alone."""
        page = self.client.get(path)
        return page, page.context['cols'], page.content.decode().partition('<table class="list stack')[2].partition('</table>')[0]

    def test_inventorys_list_has_the_columns_its_rows_fill(self):
        page, cols, table = self.listed('/inventory/?view=list')
        self.assertEqual(cols, {'qty': False, 'person': True, 'specs': False, 'ip': True, 'notes': False})           # (two devices: one is Bob's, with an address)
        for gone in ('Quantity', 'Specs', 'Notes'):
            self.assertNotIn(f'data-label="{gone}"', table)
            self.assertNotIn(f'>{gone}<', table)
        for there in ('data-label="Assigned to"', 'data-label="IP address"'):
            self.assertIn(there, table)
        self.fill_the_cart()                                    # (lines that are held: each has a quantity, one has a note)
        self.assertEqual(self.listed('/inventory/?view=list')[1], {'qty': True, 'person': True, 'specs': False, 'ip': True, 'notes': True})
        # Narrowed to what has nothing of a column, the column goes; put in order by it, it stays, to say how the list stands.
        self.assertEqual(self.listed(f'/inventory/?view=list&building={self.annex.building_id}')[1], {'qty': False, 'person': False, 'specs': False, 'ip': False, 'notes': False})
        _, cols, table = self.listed(f'/inventory/?view=list&building={self.annex.building_id}&sort=person')
        self.assertEqual((cols['person'], 'data-label="Assigned to"' in table), (True, True))
        # While editing a box is something to fill in: a device's person, address and notes.
        self.client.cookies[cookie('editing')] = '1'
        _, cols, table = self.listed(f'/inventory/?view=list&building={self.annex.building_id}')
        self.assertEqual(cols, {'qty': False, 'person': True, 'specs': False, 'ip': True, 'notes': True})
        self.assertIn(f'name="d{self.far.pk}-person"', table)
        # A login that is not shown whose things are, or their addresses, has neither column, whatever the rows hold.
        self.client.cookies[cookie('editing')] = '0'
        self.client.force_login(self.viewer)
        cols = self.client.get('/inventory/?view=list').context['cols']
        self.assertEqual((cols['person'], cols['ip']), (access.sees_equipment(self.viewer) and True, access.sees_addresses(self.viewer) and True))

    def test_a_building_that_is_chosen_is_named_once(self):
        """Every row of a list of several buildings names its building with its room; the rows of one building chosen
        say their rooms alone: the panel names it."""
        named = 'title="Northgate: show on the map"'
        self.assertIn(named, self.listed('/inventory/?view=list')[2])
        self.assertNotIn(named, self.listed(f'/inventory/?view=list&building={self.floor.building_id}')[2])
        self.assertIn('show on the map', self.listed(f'/inventory/?view=list&building={self.floor.building_id}')[2])         # (its room still is)
        page, cols, table = self.listed('/people/')
        self.assertEqual((cols, page.context['one_building'], named in table), ({'role': True, 'contact': True, 'location': True, 'equipment': True}, False, True))
        page, cols, table = self.listed(f'/people/?building={self.floor.building_id}')
        self.assertEqual((page.context['one_building'], named in table, cols['location']), (True, False, True))
        cards = self.client.get(f'/people/?building={self.floor.building_id}&view=cards').content.decode()
        self.assertEqual((named in cards, named in self.client.get('/people/?view=cards').content.decode()), (False, True))

    def test_a_models_list_names_each_device_and_says_where_it_is(self):
        """A device on the map is a row by its name, and where it is stands in the next column; a line that is held has
        a quantity and no name. A list of the one sort has no column for the other's."""
        self.fill_the_cart()                                    # (25 of the model in Bob's iPad; one of it, CR-9, on the map in the Annex)
        page, cols, table = self.listed(f'/inventory/models/{self.cr1.pk}/')
        self.assertEqual((cols, page.context['several']), ({'name': True, 'qty': True, 'specs': False, 'notes': True}, True))
        self.assertEqual(re.findall(r'<th[^>]*>.*?</th>', table.partition('</thead>')[0], re.S).__len__(), 4)            # (Name, Location, Quantity, Notes)
        held, placed = table.partition('<tbody>')[2].split('</tr>')[:2] if [kind for kind, _ in page.context['rows']][0] == 'held' else reversed(table.partition('<tbody>')[2].split('</tr>')[:2])
        self.assertIn('<td></td>', held)                        # (no name of its own)
        self.assertIn('<td class="n" data-label="Quantity">25</td>', held)
        self.assertIn('<td class="n" data-label="Quantity"></td>', placed)          # (one, as every device is)
        self.assertIn('<span>CR-9</span>', placed.partition('data-label="Location"')[0])
        self.assertIn('title="Annex: show on the map"', placed.partition('data-label="Location"')[2])
        # By name: the devices in the order of their names, then what has none.
        self.assertEqual([kind for kind, _ in self.client.get(f'/inventory/models/{self.cr1.pk}/?sort=name').context['rows']], ['placed', 'held'])
        # One building chosen: it is not named again, and of the one sort of row only its own columns.
        page, cols, table = self.listed(f'/inventory/models/{self.cr1.pk}/?building={self.floor.building_id}')
        self.assertEqual((cols, page.context['several'], 'title="Northgate: show on the map"' in table, '<span>Bob iPad</span>' in table),
                         ({'name': False, 'qty': True, 'specs': False, 'notes': True}, False, False, True))
        page, cols, table = self.listed(f'/inventory/models/{self.cr1.pk}/?building={self.annex.building_id}')
        self.assertEqual((cols, 'Quantity' in table), ({'name': True, 'qty': False, 'specs': False, 'notes': False}, False))
        self.assertIn('title="Annex: show on the map"', table)          # (in no room: its building is all there is to say of where it is)
        self.give_bob_a_laptop()                                # (carried: no device, no name)
        self.client.cookies[cookie('editing')] = '0'
        _, cols, table = self.listed(f'/inventory/models/{self.air.pk}/')
        self.assertEqual((cols['name'], cols['qty'], table.count('<td></td>')), (False, True, 0))


class StorageTests(PeopleBase):
    """Spare gear is kept on a storage shelf: a thing placed on the map like a cart, holding counted lines.
    Memory and storage are kept for computers."""

    LINES = [{'quantity': 4, 'name': 'MacBook Air (M1, 2020)', 'memory': '8gb', 'storage': '256', 'notes': 'wiped'}, {'quantity': 2, 'name': 'Old keyboards'}]

    def setUp(self):
        super().setUp()
        kind = DeviceType.objects.create(name='Storage', icon='storage', role='storage', color='#8a6d1f', default_connection='none')
        self.made = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': kind.id, 'name': 'IT office shelf', 'x': 5, 'y': 5}).json()
        self.shelf = Device.objects.get(pk=self.made['id'])
        self.patch(self.shelf, contents=self.LINES)

    def test_a_shelf_stands_in_a_room_off_the_network_and_its_sizes_are_tidied(self):
        self.assertEqual((self.made['room'], self.made['connection']), (self.room.id, 'none'))
        self.assertEqual([(i.quantity, i.label, i.memory, i.storage) for i in self.shelf.items.all()],
                         [(4, 'Apple MacBook Air (M1, 2020)', '8 GB', '256 GB'), (2, 'Old keyboards', '', '')])

    def test_lines_saved_again_unchanged_are_left_alone(self):
        was = list(self.shelf.items.values_list('pk', flat=True))
        self.patch(self.shelf, contents=[{'quantity': '4', 'name': 'Apple MacBook Air (M1, 2020)', 'memory': '8 GB', 'storage': '256 GB', 'notes': 'wiped'},
                                         {'quantity': 2, 'name': 'Old keyboards'}])
        self.assertEqual(list(self.shelf.items.values_list('pk', flat=True)), was)

    def test_a_models_page_says_in_storage_by_what_the_type_works_as(self):
        DeviceType.objects.filter(name='Storage').update(icon='other')                 # whatever it is drawn as
        self.assertContains(self.client.get(f'/inventory/models/{self.air.pk}/'), 'In storage')

    def test_one_list_of_everything_and_what_a_shelf_holds_is_in_storage(self):
        self.client.cookies[cookie('editing')] = '0'
        self.fill_the_cart()
        self.give_bob_a_laptop()
        page = self.client.get('/inventory/?view=list').content.decode()
        for seen in ('Bob iPad', 'IT office shelf', '<span>Big Bob</span></a>', '<span>Bob iPad</span></a>', '<span>22 – Lab</span></a>',
                     '<span class="keep">8 GB</span> · <span class="keep">256 GB</span>', 'In storage'):        # (each part of a spec kept whole where a line breaks)
            self.assertIn(seen, page)
        stored = self.client.get('/inventory/?where=store&export=csv').content.decode()
        self.assertIn('Northgate,"in IT office shelf, 22 – Lab",Laptop,"Apple MacBook Air (M1, 2020)",4,', stored)
        self.assertNotIn('Chargers', stored)                    # what a cart holds is not "in storage"
        self.assertNotIn('Old keyboards', self.client.get('/inventory/?view=list&kind=Laptop').content.decode())
        self.assertIn('Old keyboards', self.client.get('/inventory/?view=list&q=keyboards+shelf').content.decode())
        self.assertContains(self.client.get(f'/inventory/models/{self.air.pk}/'), 'In storage')
        self.assertContains(self.as_staff('/inventory/?view=list'), 'IT office shelf')

    def test_search_finds_what_a_shelf_holds(self):
        found = self.client.get('/api/search/?q=keyboards').json()['results']
        self.assertEqual([(r['kind'], r['name'], r['by']) for r in found], [('device', 'IT office shelf', 'Holds 2 × Old keyboards')])

    def test_a_computer_on_the_map_keeps_its_own_memory_and_storage(self):
        got = self.patch(self.pad, memory='16', storage='1tb').json()
        self.assertEqual((got['memory'], got['storage']), ('16 GB', '1 TB'))

    def test_a_map_file_carries_a_shelf_with_what_it_holds(self):
        saved = self.client.get(f'/mapfiles/{self.floor.building_id}/export/').json()
        kept = [d for d in saved['floors'][0]['devices'] if d['name'] == 'IT office shelf'][0]
        self.assertEqual((kept['type'], kept['contents'][0]['storage'], kept['contents'][1]['name']), ('Storage', '256 GB', 'Old keyboards'))

    def test_looking_inside_a_map_file_draws_it_and_changes_nothing(self):
        saved = self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content
        page = self.client.post('/mapfiles/', {'look': '1', 'file': SimpleUploadedFile('northgate-map.json', saved)}, follow=True)
        self.assertRegex(page.redirect_chain[-1][0], r'^/settings/buildings/\?looked=[0-9a-f]{32}$')          # (drawn at an address of its own, which draws it again)
        for seen in ('<polygon points=', 'IT office shelf', 'has not been imported', '<span class="tag">northgate-map.json</span>'):
            self.assertContains(page, seen)
        self.assertEqual(Building.objects.count(), 1)
        # (The address is the file's alone: another login that is an admin is shown the file, not what this one called it.)
        from django.contrib.auth.models import User
        from django.test import Client

        from config import hosting
        other = Client()
        other.force_login(User.objects.create_user('second-admin', password='x', is_staff=True))
        again = other.get(page.redirect_chain[-1][0])
        self.assertContains(again, 'has not been imported')
        self.assertNotContains(again, 'northgate-map.json')
        reader = Client()                   # (and one that is no admin is shown nothing of it)
        reader.force_login(self.viewer)
        self.assertNotContains(reader.get(page.redirect_chain[-1][0]), 'IT office shelf', status_code=403)
        bad = SimpleUploadedFile('bad.json', b'{"format": "geneseeer-map", "version": 2, "building": {}}')
        refused = self.client.post('/mapfiles/', {'look': '1', 'file': bad}, follow=True)
        self.assertContains(refused, 'corrupted or incomplete')            # (one that cannot be read is refused where it was sent: nothing of it is kept, and no address is made)
        self.assertEqual(len(list(hosting.uploads().glob('mapfile-*.json'))), 1)


class InventoryCornersTests(PeopleBase):
    """Cards of one kind sorted, a cart's lines kept as they were, a model renamed in a cart, people found by the maker of
    what they carry, and the models Unused models adds, counted."""
    def test_cards_of_one_kind_can_still_be_sorted(self):
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', product=Product.objects.create(maker='Aruba', name='AP-515', kind='Access Point'), x=1, y=1)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-2', product=Product.objects.create(maker='Aruba', name='AP-635', kind='Access Point'), x=2, y=2)
        page = self.client.get('/inventory/?kind=Access+Point').content.decode()
        self.assertEqual(page.count('<section class="kind"'), 1)                 # one kind, several cards of it
        self.assertIn('<summary title="Sort">', page)

    def test_a_carts_lines_saved_from_the_map_stay_the_lines_they_were(self):
        """The map's form sends each line with which it is. Saved, a line that was changed is the same line still (a
        list of them open elsewhere goes on naming it), one left out is deleted, and a new one comes last."""
        self.fill_the_cart()
        told = self.client.get(f'/api/devices/{self.pad.id}/').json()['contents']
        first, second = (line['id'] for line in told)
        self.assertEqual([i.pk for i in self.pad.items.all()], [first, second])
        self.patch(self.pad, contents=[{'id': first, 'name': told[0]['name'], 'quantity': 24, 'notes': 'two cracked'}, {'id': '', 'name': 'Styluses', 'quantity': 3}])
        self.assertEqual([(i.pk == first, i.label, i.quantity) for i in self.pad.items.all()], [(True, told[0]['name'], 24), (False, 'Styluses', 3)])
        self.assertFalse(Item.objects.filter(pk=second).exists())
        # A line changed from the Inventory list tells what holds it: the map's form, open since before, is refused.
        seen = self.client.get(f'/api/devices/{self.pad.id}/').json()['stamp']
        self.client.post('/inventory/', {f'i{first}-qty': '23'}, HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(Item.objects.get(pk=first).quantity, 23)
        stale = self.patch(self.pad, seen=seen, contents=[{'id': first, 'name': told[0]['name'], 'quantity': 24}])
        self.assertEqual((stale.status_code, Item.objects.get(pk=first).quantity), (409, 23))

    def test_a_model_renamed_tells_the_cart_that_holds_lines_of_it(self):
        """The map's form for a cart sends its lines by name. Open since before the model of one was renamed, it would
        send that line under the old name and untie it from its model: it is refused instead, as any form is that
        no longer shows how things stand."""
        self.fill_the_cart()
        told = self.client.get(f'/api/devices/{self.pad.id}/').json()
        first, second = told['contents']
        self.assertEqual(Item.objects.get(pk=first['id']).product, self.cr1)
        self.assertEqual(self.client.post('/inventory/', {f'm{self.cr1.pk}-name': 'Chromebook CR1100'}, HTTP_X_REQUESTED_WITH='fetch').json(), {'ok': True})
        stale = self.patch(self.pad, seen=told['stamp'], contents=[first, {**second, 'quantity': 24}])
        self.assertEqual((stale.status_code, Item.objects.get(pk=first['id']).product, Item.objects.get(pk=second['id']).quantity), (409, self.cr1, 25))
        # (A model changed in some other way leaves the form be: its lines are still what they were called.)
        told = self.client.get(f'/api/devices/{self.pad.id}/').json()
        self.client.post('/inventory/', {f'm{self.cr1.pk}-notes': 'CR1100CK, 11 inch'}, HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(self.patch(self.pad, seen=told['stamp'], contents=[told['contents'][0], {**told['contents'][1], 'quantity': 24}]).status_code, 200)

    def test_people_are_found_by_the_maker_of_what_they_carry_as_the_bar_finds_them(self):
        self.give_bob_a_laptop()
        self.assertIn('Big Bob', [r['name'] for r in self.client.get('/api/search/', {'q': 'apple'}).json()['results'] if r['kind'] == 'person'])
        self.assertContains(self.client.get('/people/?q=apple'), 'title="Open Big Bob"')
        self.assertNotContains(self.client.get('/people/?q=apple'), 'title="Open Garner"')

    def test_unused_models_counts_the_cards_it_adds(self):
        """A model that is in use, though not among what the page is narrowed to, is no unused model: it gets no
        card saying none is recorded, and is not counted."""
        Device.objects.filter(pk=self.pad.pk).update(product=self.air)             # a laptop model, on the map as another type of device
        Product.objects.create(maker='Dell', name='Latitude 5440', kind='Laptop')
        for asked, unused in (('kind=Laptop', 1), ('q=A2337', 0), ('', 2), ('q=latitude', 1), ('building=%d' % self.floor.building_id, 0)):
            page = self.client.get(f'/inventory/?show=all&{asked}')
            self.assertEqual((page.context['catalog'], page.content.decode().count('None recorded')), (unused, unused), asked)

    def test_unused_models_bring_their_kinds_into_types_at_zero(self):
        """The unused models are on the list: their kinds are among the types to narrow it to, at zero, though nothing
        of them is recorded; and a kind with no type of its own is drawn as the type it is placed as."""
        Product.objects.create(maker='Kantech', name='KT-400', kind='Key Card Reader')
        Product.objects.create(maker='Dell', name='Latitude 5440', kind='Laptop')
        DeviceType.objects.get_or_create(name='Computer', defaults={'icon': 'computer'})
        types = lambda page: {row['name']: row['n'] for row in page.context['types']['rows']}
        self.assertNotIn('Key Card Reader', types(self.client.get('/inventory/')))
        listed = types(self.client.get('/inventory/?show=all'))
        self.assertEqual(listed['Key Card Reader'], 0)
        self.assertIn('Laptop', listed)
        self.assertNotIn('Key Card Reader', types(self.client.get('/inventory/?show=all&view=list')))       # (the list has no unused models)
        rows = {row['name']: row for row in self.client.get('/inventory/?show=all').context['types']['rows']}
        self.assertEqual(rows['Laptop']['icon'], 'computer')
        page = self.client.get('/inventory/?show=all&kind=Key Card Reader')
        self.assertEqual((page.status_code, page.context['catalog']), (200, 1))

    def test_a_line_said_to_be_a_number_that_is_not_one_is_a_new_line(self):
        from django.http import QueryDict

        post = QueryDict(mutable=True)
        post.setlist('x-what', as_typed('Dock', 'Bag'))
        post.setlist('x-id', ['²', ''])
        post.setlist('x-qty', ['1', '2'])
        rows = Item.posted(post, 'x')
        self.assertEqual([row['name'] for row in rows], ['Dock', 'Bag'])
        Item.fill(self.bob, rows)
        self.assertEqual([i.name for i in self.bob.items.all()], ['Dock', 'Bag'])


class WhatASaveSaysTests(PeopleBase):
    """A save says which things it changed, on the page and in the activity log, whatever page it was made from; one
    that changed nothing says that there was nothing to save, and leaves no line."""

    def logged(self, url, data):
        """The page saved with this: what it said, and the lines the activity log was given."""
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            r = self.client.post(url, data, follow=True)
        return ' '.join(str(m) for m in r.context['messages']), [line.getMessage() for line in log.records]

    def test_a_person_changed_is_named_whatever_of_theirs_was_changed(self):
        bob, garner = self.bob, self.garner
        said, lines = self.logged('/people/', {f'p{bob.pk}-role': 'Principal', f'p{garner.pk}-room': ''})         # (what they are, and where)
        self.assertEqual((said, lines), ('Saved. Changed Big Bob, Garner.', ['it changed people: Changed Big Bob, Garner.']))
        said, lines = self.logged(f'/people/{bob.pk}/', {f'p{bob.pk}-qty': ['2', ''], f'p{bob.pk}-what': as_typed('Docks', ''), f'p{bob.pk}-inote': ['', '']})      # (what they carry)
        self.assertEqual((said, lines), ('Saved. Changed Big Bob.', ['it changed people: Changed Big Bob.']))
        said, lines = self.logged(f'/people/{bob.pk}/', {f'p{bob.pk}-drop': f'd:{self.pad.pk}'})                # (a device taken off them)
        self.assertEqual((said, Device.objects.get(pk=self.pad.pk).person), ('Saved. Changed Big Bob.', None))
        with self.assertNoLogs('geneseeer.change', 'INFO'):                                                    # (sent as it stands: nothing was changed)
            self.assertEqual(self.save(), 'No changes to save.')
            self.assertEqual(self.save(**{f'p{bob.pk}-role': 'Principal', f'p{bob.pk}-drop': 'd:999999'}), 'No changes to save.')

    def test_a_line_tied_to_the_model_of_its_name_is_a_change_though_it_reads_the_same(self):
        """A line typed before its model was in the catalog, then picked as that model on the person's page: it is kept
        with the model now, and the save says so. (It read the same before and after, and the save said there was
        nothing to save.)"""
        line = Item.objects.create(person=self.garner, name='Acme Widget 1', quantity=1)
        widget = Product.objects.create(maker='Acme', name='Widget 1')
        self.assertEqual(widget.label, line.label)
        p = f'p{self.garner.pk}'
        said, lines = self.logged(f'/people/{self.garner.pk}/', {f'{p}-id': str(line.pk), f'{p}-qty': '1', f'{p}-what': [widget.label, str(widget.pk)],
                                                                f'{p}-mem': '', f'{p}-sto': '', f'{p}-inote': ''})
        self.assertEqual((said, lines, Item.objects.get(pk=line.pk).product), ('Saved. Changed Garner.', ['it changed people: Changed Garner.'], widget))
        with self.assertNoLogs('geneseeer.change', 'INFO'):          # (and sent so again, it is as it stands)
            self.assertEqual(' '.join(str(m) for m in self.client.post(f'/people/{self.garner.pk}/', {f'{p}-id': str(line.pk), f'{p}-qty': '1', f'{p}-what': [widget.label, str(widget.pk)],
                                                                                                    f'{p}-mem': '', f'{p}-sto': '', f'{p}-inote': ''}, follow=True).context['messages']), 'No changes to save.')

    def test_someone_deleted_is_said_with_what_goes_with_them(self):
        """Deleted from the list or from their own page, someone's login, the files and folders kept for them and the
        buildings whose files they manage go with them. An admin is told so by the question before Save (the Delete's
        data-says: ui.js) and by the save, on the page and in the log (which said only "Deleted NAME.")."""
        from django.contrib.auth import get_user_model
        from inventory import downloads
        from inventory.models import Download, Folder
        bob, cal = self.bob, Person.objects.create(first_name='Cal', last_name='Diaz')
        with self.captureOnCommitCallbacks(execute=True):
            login = self.email_login(bob)                               # (email logins on: Bob's is bbob@school.example, Cal's cdiaz@)
        videos = Folder.objects.create(name='Videos', person=bob)
        for name, folder in (('plans.pdf', None), ('field-day.mp4', videos)):
            downloads.take(SimpleUploadedFile(name, b'some bytes'), self.it, person=bob, folder=folder)
        self.floor.building.managers.add(bob)
        asked = lambda url, person: [html.unescape(says) for says in re.findall(rf'<label class="remove[^"]*"[^>]*?(?: data-says="([^"]*)")?><input type="checkbox" name="p{person.pk}-remove"', self.client.get(url).content.decode())]
        for url in ('/people/', '/people/?view=cards', f'/people/{bob.pk}/'):
            self.assertEqual(asked(url, bob), ['Deleting Big Bob, who manages the files of Northgate, also deletes their login (bbob@school.example), 2 files and 1 folder.'], url)
        self.assertEqual((asked('/people/', cal), asked('/people/', self.garner)), (['Deleting Cal Diaz also deletes their login (cdiaz@school.example).'], ['']))
        said, lines = self.logged('/people/', {f'p{bob.pk}-remove': 'on', f'p{self.garner.pk}-remove': 'on'})
        self.assertEqual(said, 'Saved. Deleted Big Bob, who managed the files of Northgate, and with them their login (bbob@school.example), 2 files and 1 folder. Deleted Garner.')
        self.assertEqual(lines, [f'it changed people: {said[7:]}'])
        self.assertEqual((get_user_model().objects.filter(pk=login.pk).exists(), Download.objects.filter(person_id=bob.pk).count(), Folder.objects.filter(person_id=bob.pk).count(),
                          self.floor.building.managers.count()), (False, 0, 0, 0))
        # A login that edits People and is no admin is shown no logins: its page says nothing of Cal's, and the log does.
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        self.assertEqual(asked('/people/', cal), [''])
        said, lines = self.logged('/people/', {f'p{cal.pk}-remove': 'on'})
        self.assertEqual((said, lines), ('Saved. Deleted Cal Diaz.', ['staff deleted Cal Diaz, and with them their login (cdiaz@school.example)', 'staff changed people: Deleted Cal Diaz.']))

    def test_a_line_deleted_is_named_with_what_held_it(self):
        """A line deleted in Inventory's list is said as Add equipment says one added: how many of what, and from what
        (it was "Deleted 1 row."); who carried it, only to a login shown who has what."""
        self.fill_the_cart()
        self.give_bob_a_laptop()
        chargers, laptop = self.pad.items.get(name='Chargers'), self.bob.items.get()
        said, lines = self.logged('/inventory/', {f'i{chargers.pk}-remove': 'on', f'i{laptop.pk}-what': as_typed('')})       # (one marked, one emptied of its model)
        self.assertEqual(said, 'Saved. Deleted 25 × Chargers from Bob iPad, Apple MacBook Air (M1, 2020) from Big Bob.')
        self.assertEqual(lines, ['it changed inventory: Deleted 25 × Chargers from Bob iPad, Apple MacBook Air (M1, 2020) from Big Bob.'])
        self.assertEqual((Item.objects.filter(pk__in=(chargers.pk, laptop.pk)).count(), self.pad.items.count()), (0, 1))
        self.give_bob_a_laptop()
        self.staff_may(inventory='edit', equipment=False)
        self.client.force_login(self.viewer)
        self.assertEqual(self.logged('/inventory/', {f'i{self.bob.items.get().pk}-remove': 'on'})[0], 'Saved. Deleted Apple MacBook Air (M1, 2020).')

    def test_lines_models_buildings_and_types_changed_are_named_too(self):
        from inventory.models import RoomType
        self.fill_the_cart()
        line = self.pad.items.get(name='Chargers')
        self.assertEqual(self.logged('/inventory/', {f'i{line.pk}-qty': '24'})[0], 'Saved. Changed Chargers.')
        self.assertEqual(self.logged('/inventory/', {f'm{self.air.pk}-notes': 'A2337, 13 inch', f'm{self.cr1.pk}-kind': 'Laptop'})[1],
                         ['it changed inventory: Changed Asus Chromebook CR1, Apple MacBook Air (M1, 2020).'])              # (in the catalog's order: by kind, as they stood)
        self.assertEqual(self.logged(f'/inventory/models/{self.air.pk}/', {f'm{self.air.pk}-supply': as_typed('Asus Chromebook CR1', '')})[0], 'Saved. Changed Apple MacBook Air (M1, 2020).')
        building = self.floor.building
        self.assertEqual(self.logged('/settings/buildings/', {f'floor{self.floor.pk}-name': 'Main floor'})[0], f'Saved. Changed {building.name}.')
        kind = RoomType.objects.first()
        self.assertEqual(self.logged('/settings/types/rooms/', {f'rtype{kind.pk}-color': '#123456'})[0], f'Saved. Changed room type "{kind.name}".')
        self.assertEqual(self.logged('/settings/types/', {f'type{self.ap.pk}-icon': 'camera', f'type{self.sw.pk}-color': '#123456'})[0],
                         f'Saved. Changed types "{self.ap.name}", "{self.sw.name}".')
        with self.assertNoLogs('geneseeer.change', 'INFO'):
            for url, data in (('/inventory/', {f'i{line.pk}-qty': '24', f'm{self.air.pk}-notes': 'A2337, 13 inch'}), ('/settings/buildings/', {f'floor{self.floor.pk}-name': 'Main floor', f'b{building.pk}-name': building.name}),
                              ('/settings/types/rooms/', {f'rtype{kind.pk}-color': '#123456'}), ('/settings/types/', {f'type{self.ap.pk}-icon': 'camera'})):
                self.assertEqual(' '.join(str(m) for m in self.client.post(url, data, follow=True).context['messages']), 'No changes to save.', url)


class WhatARefusalIsAboutTests(PeopleBase):
    """A refused save tells the page which of its boxes it is about, where that can be told (pages.wrong_box), and an
    Add form's button pressed with the form empty is refused in words, with its box."""

    def refused(self, url, **data):
        said = self.client.post(url, data, headers={'X-Requested-With': 'fetch'}).json()
        self.assertFalse(said['ok'], said)
        return said['message'], said.get('box')

    def test_the_box_is_named_where_it_can_be_told(self):
        from inventory.models import DeviceType
        bob, garner = self.bob, self.garner
        # (of two rows sent, the one whose address is refused: the list's own check names it)
        self.assertEqual(self.refused('/people/', **{f'p{garner.pk}-role': 'Principal', f'p{bob.pk}-email': 'not an address'}), ('Enter a valid email address.', f'p{bob.pk}-email'))
        # (what the database's own check refuses, by its field: the one box sent that is called so)
        self.assertEqual(self.refused('/people/', **{'adding': 'person', 'new-last': 'Newcomer', 'new-email': 'nor this', 'new-role': 'Aide'})[1], 'new-email')
        # (the one box whose words the refusal quotes)
        self.assertEqual(self.refused('/settings/types/', **{f'type{self.sw.pk}-name': self.ap.name, f'type{self.ap.pk}-color': '#123456'}),
                         ('Device type with this Name already exists.', f'type{self.sw.pk}-name'))
        self.assertEqual(DeviceType.objects.get(pk=self.ap.pk).color, self.ap.color)              # (and nothing of the save was kept)
        # (the one box whose words the refusal begins by quoting: here one of a model's supply lines, which share a name)
        said, box = self.refused(f'/inventory/models/{self.air.pk}/', **{f'm{self.air.pk}-supply': as_typed('No such model', ''), f'm{self.air.pk}-notes': 'A2337'})
        self.assertTrue(said.startswith('"No such model" is not in the catalog.'), said)
        self.assertEqual(box, f'm{self.air.pk}-supply')
        # (and the box a refusal names itself, whatever else it quotes)
        self.assertEqual(self.refused('/settings/', **{'adding': 'account', 'newlogin-username': 'newcomer', 'newlogin-password1': 'one long password', 'newlogin-password2': 'another one', 'confirm-password': 'x'})[1], 'newlogin-password2')

    def test_no_box_is_named_where_it_cannot_be_told(self):
        bob, garner = self.bob, self.garner
        # (two addresses sent, the database's check refusing one: which, it does not say)
        self.assertEqual(self.refused('/people/', **{'adding': 'person', 'new-last': 'Newcomer', 'new-email': 'nor this', f'p{garner.pk}-email': 'garner@school.example'})[1], None)
        from unittest import mock
        with mock.patch('inventory.people_page.save_people', side_effect=ValueError('Not this way.')):
            self.assertEqual(self.refused('/people/', **{f'p{bob.pk}-role': 'Principal'}), ('Not this way.', None))

    def test_an_add_button_pressed_with_its_form_empty_is_refused_with_its_box(self):
        building = self.floor.building
        for url, kind, box, said in (('/inventory/', 'model', 'new-name', 'Type a name for the new model, then press Add model.'),
                                     ('/people/', 'person', 'new-first', 'Type a name for the new person, then press Add person.'),
                                     ('/downloads/', 'files', 'new-file', 'Choose the files to add, then press Add files.'),
                                     ('/downloads/', 'folder', 'new-folder', 'Type a name for the new folder, then press Add folder.'),
                                     ('/settings/buildings/', 'building', 'newbuilding', 'Type a name for the new building, then press Add building.'),
                                     ('/settings/buildings/', f'floor:b{building.pk}-newfloor', f'b{building.pk}-newfloor', 'Type a name for the new floor, then press Add floor.'),
                                     ('/settings/types/rooms/', 'roomtype', 'newroomtype-name', 'Type a name for the new room type, then press Add room type.'),
                                     ('/settings/types/', 'type', 'new-name', 'Type a name for the new device type, then press Add device type.'),
                                     ('/settings/', 'account', 'newlogin-username', 'Type a username for the new account, then press Add account.')):
            self.assertEqual(self.refused(url, **{'adding': kind, box: ' '} if box != 'new-file' else {'adding': kind}), (said, box), kind)
        # (with other changes sent beside the empty form, nothing of them is saved either: the press was Add, not Save)
        self.assertEqual(self.refused('/people/', **{'adding': 'person', 'new-first': '', f'p{self.bob.pk}-role': 'Principal'})[1], 'new-first')
        self.assertNotEqual(Person.objects.get(pk=self.bob.pk).role, 'Principal')
        # (a person's last name alone is a name; and a Save with an Add form left empty is no fault)
        self.assertTrue(self.client.post('/people/', {'adding': 'person', 'new-last': 'Lastonly'}, headers={'X-Requested-With': 'fetch'}).json()['ok'])
        self.assertTrue(self.client.post('/people/', {'new-first': '', 'new-last': ''}, headers={'X-Requested-With': 'fetch'}).json()['ok'])


class InventoryListTests(PeopleBase):
    """Inventory's list: a row's building, a model's list in order and sorted
    on the server, counts that leave out the row of all, every filter named, one set of words for each column."""

    def test_the_list_names_each_rooms_building_where_there_are_several(self):
        from inventory.models import Floor
        said = 'title="Northgate: show on the map"'
        self.assertNotContains(self.client.get('/inventory/?view=list'), said)                 # (one building: a room alone says where)
        Floor.objects.create(building=Building.objects.create(name='Annex'))
        self.assertContains(self.client.get('/inventory/?view=list'), said)

    def test_a_place_is_written_from_the_outside_in_in_every_list(self):
        """Its building, its room, what holds it there: the same way round in Inventory, on a model's page, among a
        person's equipment, in People and in Downloads (which is asked in its own tests)."""
        from inventory.models import Floor
        annex = Floor.objects.create(building=Building.objects.create(name='Annex'))
        den = Room.objects.create(floor=annex, name='Den', points=[[0, 0], [9, 0], [9, 9], [0, 9]])
        Device.objects.create(floor=annex, room=den, type=self.ap, name='AP-DEN', x=1, y=1, product=self.cr1, person=self.bob)
        self.fill_the_cart()                                    # (25 in Bob's iPad, in the lab in Northgate)
        self.client.cookies[cookie('editing')] = '0'
        named = lambda page: [re.findall(r'title="([^"]+?)(?: \([^"]*\))?: show on the map"', cell) for cell in re.findall(r'<td data-label="Location">(.*?)</td>', page, re.S)]
        for address in ('/inventory/?view=list', f'/inventory/models/{self.cr1.pk}/'):
            cells = named(self.client.get(address).content.decode())
            self.assertIn(['Northgate', '22 – Lab', 'Bob iPad'], cells, address)
            self.assertIn(['Annex', 'Den'], cells, address)
        own = named(self.client.get(f'/people/{self.bob.pk}/').content.decode())
        self.assertIn(['Annex', 'Den'], own)                    # (theirs in another building than they are based in says which)
        self.assertIn(['22 – Lab'], own)                    # (and one in their own, its room alone)
        self.assertIn(['Northgate', '22 – Lab'], named(self.client.get('/people/?view=list').content.decode()))
        one = named(self.client.get(f'/inventory/?view=list&building={annex.building_id}').content.decode())
        self.assertIn(['Den'], one)                             # (a building chosen is named in the panel alone)

    def test_a_models_list_stands_in_order_of_where_each_one_is_and_sorts_on_the_server(self):
        from inventory.models import Floor
        annex = Floor.objects.create(building=Building.objects.create(name='Annex'))
        for floor, name in ((self.floor, 'Zed AP'), (annex, 'Annex AP'), (self.floor, 'Alpha AP')):
            Device.objects.create(floor=floor, type=self.ap, name=name, x=1, y=1, product=self.cr1)
        self.fill_the_cart()                                    # (25 in Bob's iPad, in the lab in Northgate)
        url = f'/inventory/models/{self.cr1.pk}/'
        where = lambda page: [x.name if kind == 'placed' else f'{x.quantity} in {x.device.name}' for kind, x in page.context['rows']]
        page = self.client.get(url)
        self.assertEqual(where(page), ['Annex AP', 'Alpha AP', 'Zed AP', '25 in Bob iPad'])           # (by building, then room, then name)
        self.assertEqual(page.context['sorts'], [('name', 'Name'), ('location', 'Location'), ('-qty', 'Quantity'), ('specs', 'Specs'), ('notes', 'Notes')])
        self.assertContains(page, '<th aria-sort="ascending"><a href="?sort=-location"')            # (its headings sort on the server, saying how it stands)
        self.assertEqual(where(self.client.get(url + '?sort=-qty'))[0], '25 in Bob iPad')
        self.assertEqual(where(self.client.get(url + '?sort=name')), ['Alpha AP', 'Annex AP', 'Zed AP', '25 in Bob iPad'])            # (by name: the devices, then what has none)
        self.assertEqual(where(self.client.get(url + '?sort=-name')), ['Zed AP', 'Annex AP', 'Alpha AP', '25 in Bob iPad'])            # (the other way round, what has no name is still last, as in every list)
        self.assertEqual(where(self.client.get(url + '?sort=-location')), ['25 in Bob iPad', 'Zed AP', 'Alpha AP', 'Annex AP'])
        self.client.force_login(self.viewer)
        if not access.sees_details(self.viewer):                # (what a login is not shown, it does not sort by)
            self.assertEqual([key for key, _ in self.client.get(url + '?sort=notes').context['sorts']], ['name', 'location', '-qty'])
            self.assertEqual(self.client.get(url + '?sort=notes').context['sort'], 'location')

    def test_a_lists_count_leaves_out_the_row_that_is_all_of_them(self):
        from inventory.models import Floor
        self.assertEqual(self.client.get('/inventory/').context['locations']['n'], 4)            # (on the map, in a cart, with a person, in storage)
        Device.objects.create(floor=Floor.objects.create(building=Building.objects.create(name='Annex')), type=self.ap, name='CR-9', x=1, y=1, product=self.cr1)
        self.fill_the_cart()
        places = self.client.get(f'/inventory/models/{self.cr1.pk}/').context['places']
        self.assertEqual(([c['name'] for c in places['rows']], places['n']), (['All buildings', 'Annex', 'Northgate'], 2))

    def test_unused_models_is_named_with_the_other_filters(self):
        self.assertNotContains(self.client.get('/inventory/'), '<span class="tag">Unused models</span>')
        page = self.client.get('/inventory/?show=all')
        self.assertContains(page, '<span class="tag">Unused models</span>')
        self.assertContains(page, 'Clear filters')

    def test_the_lists_headings_say_what_its_sort_menu_says(self):
        sorting = lambda page: re.findall(r'<th[^>]*><a href="[^"]*" data-set="sort=[^"]*" data-keep class="sort"[^>]*>([^<]+)<', page.content.decode())
        self.assertEqual(sorting(self.client.get('/inventory/?view=list')), ['Name', 'Location', 'IP address', 'Assigned to'])          # (devices alone: no row has a quantity, and there is no column of them)
        self.fill_the_cart()
        page = self.client.get('/inventory/?view=list')
        headings = sorting(page)
        self.assertEqual(headings, ['Name', 'Quantity', 'Location', 'IP address', 'Assigned to'])          # (a column of names is Name, whatever the list is in order by: by type is the menu's alone)
        self.assertLessEqual(set(headings), {label for _, label in page.context['sorts']})

    def test_a_type_that_is_chosen_is_said_once(self):
        """Found in the 1.2 look: with a type chosen in the panel, which names it, every row said it again under its
        name, and the list was sorted by it. The list is by name then, and the menu does not offer Type."""
        self.client.cookies[cookie('editing')] = '0'
        self.fill_the_cart()
        self.air.notes = ''
        self.air.save()
        Device.objects.filter(pk=self.pad.pk).update(product=self.air)
        every, one = (self.client.get(f'/inventory/?view=list{more}') for more in ('', f'&kind={self.ap.name}'))
        self.assertEqual([(page.context['sort'], 'type' in dict(page.context['sorts'])) for page in (every, one)], [('type', True), ('name', False)])
        self.assertContains(every, f'<small class="folds">{self.ap.name} · <a class="quietlink"')
        self.assertNotContains(one, f'<small class="folds">{self.ap.name}')
        self.assertContains(one, '<small class="folds"><a class="quietlink"')          # (its model is still said)
        self.assertEqual(self.client.get(f'/inventory/?view=list&kind={self.ap.name}&sort=-type').context['sort'], 'name')          # (an order asked for before the type was chosen)
        held = self.client.get('/inventory/?view=list&kind=Chromebook')
        self.assertContains(held, 'Asus Chromebook CR1')
        self.assertNotContains(held, '<small class="folds">Chromebook</small>')

    def test_what_is_read_in_a_list_stands_where_it_stood_as_edit_is_switched(self):
        """The user's look at 1.2: turning Edit on pushed a list's columns about. Each column that another follows has the
        share of the list its heading says, read and edited alike, and the last has the rest; what Edit adds most often
        comes last (in Settings, between the name and the counts, which keep the list's end)."""
        from inventory.pages import shares
        self.assertEqual(shares({'a': True, 'b': False, 'c': True}, name='third', a='fifth', b='tenth', c='sixth'), {'name': 'third', 'a': 'fifth', 'b': 'tenth', 'c': ''})
        self.assertEqual(shares({'notes': False}, name='third', notes=''), {'name': '', 'notes': ''})
        self.client.force_login(self.it)
        said = lambda page: [(' '.join(re.sub(r'<[^>]+>|[↑↓]', '', words).split()), name) for name, words in
                             re.findall(r'<th(?: class="([^"]*)")?[^>]*>(.*?)</th>', page.content.decode().split('<thead>', 1)[1].split('</thead>', 1)[0])]
        def both(path):
            got = []
            for on in '01':
                self.client.cookies[cookie('editing')] = on
                got.append(said(self.client.get(path)))
            return got
        read, edited = both('/inventory/?view=list')
        self.assertEqual(read, [('Name', 'third'), ('Location', 'quarter'), ('IP address', 'eighth'), ('Assigned to', '')])
        self.assertEqual(edited, [('Name', 'third'), ('Location', 'quarter'), ('IP address', 'eighth'), ('Assigned to', 'tenth'), ('Notes', ''), ('Actions', 'end')])
        self.fill_the_cart()
        for path in ('/inventory/?view=list', '/inventory/?view=list&kind=Chromebook', '/people/?view=list', '/settings/buildings/', '/settings/types/', '/settings/types/rooms/', '/settings/'):
            with self.subTest(path):
                read, edited = both(path)
                at = [[words for words, _ in edited].index(words) for words, _ in read]          # (none that is read goes)
                self.assertEqual(at, sorted(at))          # (...nor changes places with another)
                for (words, name), place in zip(read, at):
                    if name and 'kept' not in name:
                        self.assertEqual(edited[place], (words, name))
        page = self.client.get('/settings/buildings/')
        self.assertEqual([words for words, _ in said(page)], ['Name', 'Notes', 'Hidden', 'Floors', 'Rooms', 'Devices', 'Actions'])

    def test_memory_and_storage_are_offered_where_a_thing_has_them(self):
        """Found in the 1.2 look: with Edit on, a shelf of cameras had a box for memory and one for storage each."""
        self.client.force_login(self.it)
        camera = Product.objects.create(maker='Axis', name='M3085-V', kind='Camera')
        self.patch(self.pad, contents=[{'quantity': '2', 'name': camera.label, 'model_id': camera.pk}, {'quantity': '3', 'name': self.cr1.label, 'model_id': self.cr1.pk}, {'name': 'Chargers', 'quantity': 25}])
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/inventory/?view=list').content.decode()
        offered = lambda item: f'name="i{item.pk}-mem"' in page
        of = lambda **what: Item.objects.get(**what)
        self.assertEqual([offered(of(product=camera)), offered(of(product=self.cr1)), offered(of(product=None))], [False, True, True])          # (what is no model of the catalog may be anything)
        Item.objects.filter(product=camera).update(memory='8 GB')          # (one that has it is changed there)
        page = self.client.get('/inventory/?view=list').content.decode()
        self.assertTrue(offered(of(product=camera)))
        self.assertNotIn('data-label="Specs"', self.client.get('/inventory/?view=list&kind=Camera&where=map').content.decode())


class ThingPageTests(PeopleBase):
    """A person's page and a model's: their lists say what they list, and merging stands apart from deleting."""

    def test_each_list_says_what_it_lists(self):
        """Found in the 1.2 look: on a phone "No files yet for Bob" was followed by "1 item", his equipment's."""
        self.client.cookies[cookie('editing')] = '0'
        Device.objects.filter(pk=self.pad.pk).update(product=self.air)
        self.assertRegex(self.client.get(f'/people/{self.bob.pk}/').content.decode(), r'<header class="listbar"><h2>.*? Equipment</h2><p class="count"><b>1</b> item</p>')
        self.assertRegex(self.client.get(f'/inventory/models/{self.air.pk}/').content.decode(), r'<header class="listbar"><h2>.*? Locations</h2><p class="count"><b>\d+</b> items?</p>')
        self.client.force_login(self.role('Reception', people='view')[1])          # (one not shown who has what is told their rooms)
        self.assertRegex(self.client.get(f'/people/{self.bob.pk}/').content.decode(), r'<header class="listbar"><h2>.*? Rooms</h2><p class="count"><b>1</b> room</p>')

    def test_deleting_is_a_line_of_its_own_and_says_what_goes(self):
        from inventory.models import Download
        self.client.cookies[cookie('editing')] = '1'
        person, model = f'/people/{self.bob.pk}/', f'/inventory/models/{self.air.pk}/'
        line = lambda address: re.search(r'<div class="line"><span>Delete</span>.*?</small></div></div>', self.client.get(address).content.decode(), re.S)[0]
        self.assertIn('What they carry goes with them. Devices on the map stay, assigned to nobody.</small>', line(person))
        self.assertIn('Its devices stay on the map without a model.</small>', line(model))
        Download.objects.create(person=self.bob, filename='a.pdf', size=1)
        self.assertIn('assigned to nobody. The 1 file kept for them is deleted; merged instead, it moves to the entry kept.</small>', line(person))


class FirstModelTests(Base):
    def test_the_catalogs_models_are_led_to_while_nothing_is_recorded(self):
        Device.objects.all().delete()
        Item.objects.all().delete()
        self.client.force_login(self.it)
        self.assertNotContains(self.client.get('/inventory/'), 'Unused models</a> shows')
        Product.objects.create(maker='Aruba', name='AP-635')
        page = self.client.get('/inventory/')
        self.assertContains(page, 'Nothing recorded yet')
        self.assertContains(page, 'The catalog has 1 model with none recorded: <a href="?show=all" data-set="show=all" data-clears="view rows" data-keep>Unused models</a> shows it.')
        Product.objects.create(maker='Aruba', name='AP-515')
        self.assertContains(self.client.get('/inventory/?view=list'), 'The catalog has 2 models with none recorded')


class PeopleBoxesTests(PeopleBase):
    """People's boxes say what they do: a login's enabled box, and a person's building box pointed at."""

    def test_what_a_person_has_is_listed_as_inventory_lists_it(self):
        """A person's equipment: the count says how many, the columns are called what Inventory's are (Name,
        Quantity), and one is drawn where a row says something: how many of what they carry (a device on the map
        says nothing there), a size or a note where one of theirs has any; with Edit on, where what they carry has
        the boxes for them."""
        self.client.force_login(self.it)
        heads = lambda page: re.findall(r'title="Sort by ([a-z ]+)"', page.partition('id="equipment"')[2].partition('</thead>')[0])
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        self.assertIn('<b>1</b> item</p>', page)
        self.assertEqual(heads(page), ['name', 'location'])                    # (the iPad alone: no number, no size, no note)
        self.assertNotIn('data-label="Quantity"', page)
        self.client.cookies[cookie('editing')] = '1'
        self.assertEqual(heads(self.client.get(f'/people/{self.bob.pk}/').content.decode()), ['name', 'location'])          # (a device has no boxes here)
        self.give_bob_a_laptop()
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        self.assertEqual(heads(page), ['name', 'quantity', 'location', 'specs', 'notes'])          # (what they carry: boxes for each)
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        self.assertIn('<b>2</b> items</p>', page)
        self.assertEqual(heads(page), ['name', 'quantity', 'location', 'notes'])          # (its note; neither has a size)
        self.assertIn('<td class="n" data-label="Quantity"></td>', page)          # (the iPad's)
        self.assertNotIn('Qty', page)

    def test_a_logins_enabled_box_says_what_clearing_it_does(self):
        self.email_login(self.bob)
        self.client.force_login(self.it)
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()                # (Edit on: base.py)
        self.assertIn('Clear the box to disable: they are logged out at once.', page)
        self.assertNotIn('Disabled, they cannot log in', page)                          # (under a box that stands checked)

    def test_a_box_in_a_row_asks_for_the_room_of_what_it_says(self):
        """A list being edited keeps the columns it is read in: each box of a row has the size of its words (the chars
        filter: no fewer letters than its least, no more than forty, or the sixty-four of notes), not a browser's twenty
        for every box. (A box that folds, {% grows %}, asks by its cols.)"""
        from inventory.templatetags.assets import chars
        self.assertEqual([chars(''), chars(None), chars('abc', 10), chars('Kindergarten Teacher'), chars('x' * 90), chars('x' * 90, 4, 64)], [4, 4, 10, 20, 40, 64])
        self.bob.role = 'Technology Coordinator'
        self.bob.save()
        table = self.client.get('/people/').content.decode().partition('<table class="list stack')[2].partition('</table>')[0]             # (Edit on: base.py)
        self.assertRegex(table, rf'<textarea name="p{self.bob.pk}-role" rows="1" cols="22"[^>]*>\nTechnology Coordinator</textarea>')
        typed = [box for box in re.findall(r'<(?:input type="text"|textarea)[^>]*>', table) if 'class="addchip"' not in box]
        self.assertTrue(typed)
        self.assertEqual([box for box in typed if not re.search(r' (size|cols)="\d', box)], [])
        self.fill_the_cart()
        table = self.client.get('/inventory/?view=list').content.decode().partition('<table class="list stack')[2].partition('</table>')[0]
        self.assertRegex(table, rf'<textarea name="d{self.pad.pk}-name" rows="1" cols="10"[^>]*>\nBob iPad</textarea>')
        typed = [box for box in re.findall(r'<(?:input type="text"|textarea)[^>]*>', table) if 'inputmode="numeric"' not in box]           # (a quantity's box has its own width)
        self.assertTrue(any('-inote"' in box for box in typed) and any('-ip"' in box for box in typed))
        self.assertEqual([box for box in typed if not re.search(r' (size|cols)="\d', box)], [])

    def test_a_persons_building_box_says_the_whole_name_when_pointed_at(self):
        page = self.client.get('/people/').content.decode()                         # (Edit on: base.py)
        self.assertIn(f'aria-label="Building of {self.bob.name}" title="Northgate">', page)


class LongListTests(PeopleBase):
    def test_lists_longer_than_one_question_to_the_database_may_name(self):
        """The database takes only so many values in one question. A list drawn whole, sorted by something that has
        to be read for everyone, or exported, is longer than that in a large installation: it is read by the batch."""
        import sqlite3

        from django.db import connection

        Device.objects.bulk_create(Device(floor=self.floor, room=self.room, type=self.ap, name=f'AP {n:04d}', x=1, y=1) for n in range(700))
        people = Person.objects.bulk_create(Person(first_name='Pat', last_name=f'Person{n:04d}') for n in range(700))
        Item.objects.bulk_create(Item(person=person, name='Laptop', quantity=1) for person in people)
        people[0].rooms.add(self.room)
        if not hasattr(connection.connection, 'setlimit'):
            self.skipTest('this Python (before 3.11) cannot lower the limit to try it')
        was = connection.connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 600)         # (fewer than there are rows, more than a batch)
        self.addCleanup(connection.connection.setlimit, sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, was)
        for url, rows in (('/inventory/?view=list&rows=5000', 1401), ('/inventory/?view=list&where=person&rows=5000', 700), ('/people/?rows=5000', 702),
                          ('/people/?view=cards&rows=5000', 702), ('/people/?sort=building', 100), ('/people/?sort=room', 100)):
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, url)
            self.assertEqual(page.content.decode().count('<tr class="removable" data-row>') + page.content.decode().count('<article class="card'), rows, url)
        for url, lines in (('/inventory/?export=csv', 1402), ('/inventory/?export=csv&where=person', 701), ('/people/?export=csv', 703)):
            got = self.client.get(url)
            self.assertEqual(got.status_code, 200, url)
            self.assertEqual(len(got.content.decode().strip().split('\n')), lines, url)                # (its heading, and a line each)


class PagesWithoutScriptsTests(Base):
    """The list pages' filters are real links: they narrow the list even where the page's script does not run."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        Device.objects.create(floor=self.floor, type=self.ap, name='AP-1', x=1, y=1)
        Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=2, y=2)

    def test_a_long_list_is_drawn_a_hundred_rows_at_a_time_and_exported_whole(self):
        self.client.force_login(self.it)
        Person.objects.bulk_create(Person(first_name='Pat', last_name=f'Person{n:03d}') for n in range(450))
        Device.objects.bulk_create(Device(floor=self.floor, type=self.ap, name=f'AP {n:03d}', x=1, y=1) for n in range(448))        # 450 with the two already here
        row, card = '<tr class="removable" data-row>', '<article class="card'
        for editing in ('0', '1'):
            self.client.cookies[cookie('editing')] = editing
            for url, mark in (('/people/', row), ('/people/?view=cards', card), ('/inventory/?view=list', row)):
                join = '&' if '?' in url else '?'
                page = self.client.get(url).content.decode()
                self.assertEqual(page.count(mark), 100, url)
                counted = ' rows' if 'inventory' in url else ''                      # (Inventory's own count, at the top, is of items by their quantities: its foot says rows)
                self.assertIn(f'Showing the first 100 of 450{counted}.', page)
                self.assertIn('rows=200', page)                                      # Show more
                self.assertIn('rows=450', page)                                      # Show all
                more = self.client.get(f'{url}{join}rows=400').content.decode()
                self.assertEqual(more.count(mark), 400, url)
                self.assertIn(f'Showing the first 400 of 450{counted}.', more)
                everything = self.client.get(f'{url}{join}rows=450').content.decode()
                self.assertEqual(everything.count(mark), 450, url)
                self.assertNotIn('Showing the first', everything)
        self.assertNotIn('Showing the first', self.client.get('/people/?q=Person00').content.decode())      # narrowed to a few, they are all drawn
        self.assertEqual(len(self.client.get('/people/?export=csv').content.decode().strip().splitlines()), 451)        # an export is of all of them
        self.assertEqual(len(self.client.get('/inventory/?view=list&export=csv').content.decode().strip().splitlines()), 451)
        self.assertContains(self.client.get('/people/'), '<b>450</b> people')                    # and so is the count

    def test_one_page_draws_so_many_rows_at_the_most_whatever_its_address_asks(self):
        """A list of thousands drawn whole is seconds of the server's time and a page of megabytes, for any login that
        asks: a page draws pages.MOST rows at the most, offers that many under a longer list, and says there how the
        others are reached. A list no longer than that is still offered whole, by the one button that would do it."""
        from unittest import mock
        from inventory import pages
        self.assertEqual(pages.some(list(range(5000)), {'rows': '999999'})[1:], (5000, 0))
        self.assertEqual(len(pages.some(list(range(5000)), {'rows': '999999'})[0]), pages.MOST)
        self.assertEqual(pages.some(list(range(5000)), {'rows': str(pages.MOST - 50)})[2], pages.MOST)          # (Show more goes as far as a page does)
        self.assertEqual([len(pages.some(list(range(5000)), {'rows': '3000'}, whole=True)[0]), pages.some(list(range(5000)), {'rows': '3000'}, whole=True)[2]], [3000, 3100])          # (a file being imported is read to its end)
        Device.objects.bulk_create(Device(floor=self.floor, type=self.ap, name=f'AP {n:03d}', x=1, y=1) for n in range(448))        # 450 with the two already here
        Person.objects.bulk_create(Person(first_name='Pat', last_name=f'Person{n:03d}') for n in range(150))
        row = '<tr class="removable" data-row>'
        with mock.patch.object(pages, 'MOST', 300):
            page = self.client.get('/inventory/?view=list').content.decode()
            for seen in ('Showing the first 100 of 450 rows.', 'data-set="rows=200" data-keep>Show more</a>', 'data-set="rows=300" data-keep>Show 300</a>'):
                self.assertIn(seen, page)
            self.assertNotIn('Show all', page)
            page = self.client.get('/inventory/?view=list&rows=250').content.decode()
            self.assertEqual((page.count(row), 'Show more' in page, 'data-set="rows=300" data-keep>Show 300</a>' in page), (250, False, True))          # (the one button: both would draw as many)
            for asked in ('300', '450', '999999999'):
                page = self.client.get(f'/inventory/?view=list&rows={asked}').content.decode()
                self.assertEqual(page.count(row), 300, asked)
                self.assertIn('Showing the first 300 of 450 rows, the most on one page. Search, filter or sort the list to see the others.', page)
                self.assertNotIn('data-set="rows=', page)
            self.assertEqual(len(self.client.get('/inventory/?view=list&export=csv').content.decode().strip().splitlines()), 451)          # (an export is still of all of them)
            page = self.client.get('/people/').content.decode()          # 150 people: under the most
            self.assertEqual(('Show more' in page, 'data-set="rows=150" data-keep>Show all 150</a>' in page), (False, True))

    def test_a_file_of_a_large_installation_says_what_every_other_cable_runs_to(self):
        """A district has more than a thousand streaming boxes on HDMI. (The SQLite inside the binary refuses a
        question that names more than a thousand things one by one; the build runs this with that SQLite.)"""
        self.client.force_login(self.it)
        screens = Device.objects.bulk_create(Device(floor=self.floor, type=self.ap, name=f'Screen {n:04d}', x=1, y=1) for n in range(1100))
        boxes = Device.objects.bulk_create(Device(floor=self.floor, type=self.ap, name=f'Box {n:04d}', x=2, y=1) for n in range(1100))
        Cable.objects.bulk_create(Cable(device=box, kind='hdmi', to_device=screen) for box, screen in zip(boxes, screens))
        for kind in ('csv', 'xlsx'):
            self.assertEqual(self.client.get(f'/inventory/?view=list&export={kind}').status_code, 200, kind)
        lines = self.client.get('/inventory/?view=list&export=csv').content.decode()
        self.assertEqual(lines.count('HDMI to Screen '), 1100)
        self.assertEqual(self.client.get('/people/?export=csv').status_code, 200)

    def test_a_file_reads_its_devices_by_the_batch_whatever_their_number_and_says_all_each_mentions(self):
        """A whole district's file is read a few hundred devices at a time as bare columns: neither the questions it asks
        the database nor the devices it makes as objects grow with the devices (read as objects, with all they mention,
        they took most of its time). Each row still says everything about its device, and leaves out a switch the reader
        is not shown, and what a cable runs to there."""
        import csv
        import io
        from unittest import mock

        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from inventory.models import Drop, Floor, SwitchPort
        upstairs = Floor.objects.create(building=self.floor.building, name='2nd floor', level=1)
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-MDF', x=0, y=0)
        jack = Drop.objects.create(floor=self.floor, room=self.room, label='22-A1', x=3, y=3, switch_port=SwitchPort.objects.create(switch=switch, name='12'))
        ap = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-22', x=5, y=5, ip='10.0.0.9', subnet='255.255.255.0', gateway='10.0.0.1',
                                   mac='aa:bb:cc:dd:ee:ff', serial='S1', memory='8 GB', notes='by the door', drop=jack, connection='wired',
                                   product=Product.objects.create(maker='Aruba', name='AP-515', kind='Access Point'), person=Person.objects.create(first_name='Bob', last_name='Ray'))
        Cable.objects.create(device=ap, kind='hdmi', to_device=switch)
        Cable.objects.create(device=ap, kind='phone', to_jack=jack)
        Device.objects.create(floor=upstairs, type=self.ap, name='AP-201', x=1, y=1, dhcp=True, connection='wifi')
        rows = lambda: list(csv.reader(io.StringIO(self.client.get('/inventory/?view=list&export=csv').content.decode('utf-8-sig'))))
        named = lambda: {row[3]: row for row in rows()}
        self.client.force_login(self.it)
        made = lambda: mock.patch.object(Device, 'from_db', wraps=Device.from_db)
        with CaptureQueriesContext(connection) as few, made() as objects:
            told = named()
        few_made = objects.call_count
        self.assertEqual(told['AP-22'], ['Northgate', '22 – Lab', 'Access Point', 'AP-22', '1', 'Aruba AP-515', 'Bob Ray', '8 GB', '', 'Wired', '10.0.0.9',
                                         '255.255.255.0', '10.0.0.1', 'aa:bb:cc:dd:ee:ff', 'S1', '22-A1', 'SW-MDF', '12', 'HDMI to SW-MDF; Phone line to jack 22-A1', 'by the door'])
        self.assertEqual(told['AP-201'][:2] + told['AP-201'][9:11], ['Northgate', '2nd floor', 'Wi-Fi', 'DHCP'])         # (outside any room, on its floor)
        Device.objects.bulk_create(Device(floor=self.floor, type=self.ap, name=f'AP {n:03d}', x=1, y=1) for n in range(450))       # (and still one batch)
        with CaptureQueriesContext(connection) as many, made() as objects:
            self.assertEqual(len(rows()), 1 + 5 + 450)             # (its heading; the two devices every test here has, and three more)
        self.assertEqual((len(many), objects.call_count), (len(few), few_made))
        self.keep_types(self.viewer, self.sw)           # (shown the wiring, not the switches)
        self.client.force_login(self.viewer)
        self.assertEqual(named()['AP-22'][15:19], ['22-A1', '', '', 'Phone line to jack 22-A1'])

    def test_a_count_reads_right_whatever_the_kind_is_called(self):
        page = self.client.get('/inventory/?view=list&kind=Switch').content.decode()
        self.assertIn('<h2>Switch</h2><p class="sub">1 item</p>', page)              # (the type is a level of the panel's stack, under every building's)
        self.assertIn('filename="switch-', self.client.get('/inventory/?export=csv&kind=Switch')['Content-Disposition'])

    def test_an_export_whose_title_has_letters_outside_latin_1_is_named_as_browsers_read_it(self):
        for path in ('/inventory/?export=csv&q=太郎', '/inventory/?export=pdf&q=太郎', '/people/?export=xlsx&q=太郎', '/people/?export=vcf&q=太郎'):
            named = self.client.get(path)['Content-Disposition']
            self.assertTrue(named.startswith("attachment; filename*=utf-8''"), (path, named))
            self.assertIn('%E5%A4%AA%E9%83%8E', named)          # (the two letters, as an address writes them)
            self.assertTrue(named.isascii())
        self.assertIn('attachment; filename="people-', self.client.get('/people/?export=csv')['Content-Disposition'])          # (a plain title, plainly)

    def test_a_pdf_prints_accented_greek_and_cyrillic_names_as_they_are(self):
        """The PDF's own typeface (exports.typeface): in the fonts a reader has, every letter outside Windows-1252 was a
        black square. Read back as a reader copies it out, each name is whole, and that typeface, carried inside the
        PDF, is the only one it names: the title and the headings in its bold."""
        names = ['José Núñez', 'Zoltán Erdős', 'Łukasz Wróbel', 'Ελένη Παπαδοπούλου', 'Дмитрий Иванов']
        for name in names:
            first, last = name.split()
            Person.objects.create(first_name=first, last_name=last, role='Υπεύθυνη' if first == 'Ελένη' else '')
        Device.objects.create(floor=self.floor, type=self.ap, name='Αίθουσα Ω-1 · Кабинет 12', x=1, y=1)
        squeezed = lambda text: re.sub(r'\s+', '', text)          # (a long name in a narrow column is broken over two lines)
        for path, wanted in (('/people/?export=pdf', [*names, 'Υπεύθυνη', 'Name']), ('/inventory/?view=list&export=pdf', ['Αίθουσα Ω-1 · Кабинет 12']),
                             ('/people/?export=pdf&q=Дмитрий', ['People matching "Дмитрий"', 'Дмитрий Иванов'])):
            pdf = self.client.get(path).content
            text = pdf_text(pdf)
            for said in wanted:
                self.assertIn(squeezed(said), squeezed(text), path)
            self.assertNotIn('■', text)
            self.assertEqual({re.sub(rb'^[A-Z]{6}\+', b'', font) for font in re.findall(rb'/BaseFont /(\S+)', pdf)}, {b'DejaVuSans', b'DejaVuSans-Bold'}, path)
            self.assertEqual(pdf.count(b'/FontFile2'), pdf.count(b'/BaseFont'), path)          # (each carried in it: a reader has none of its own)

    def test_what_a_file_was_made_with_goes_back_to_the_system_once_it_is_made(self):
        """A whole district's file is made with a hundred megabytes or more: once it is made, the C library is asked to
        give back what Python has let go of (exports._give_back), or a server that has made one stays that much larger."""
        from unittest import mock

        from inventory import exports
        self.client.force_login(self.it)
        with mock.patch.object(exports, '_give_back') as given:
            self.client.get('/inventory/?view=list')
            self.client.get('/people/')
            self.assertFalse(given.called)                  # (a page is no file)
            for url in ('/inventory/?view=list&export=pdf', '/people/?export=xlsx'):
                self.client.get(url)
        self.assertEqual(given.call_args_list, [mock.call(0)] * 2)

    def test_a_file_asked_for_with_a_mark_comes_with_it_as_a_cookie(self):
        """The export menu says that a file is being made until it begins to come (ui.js): the file comes with a cookie
        of the mark it was asked for with, to a login that may take lists away as files, of a mark that could be one."""
        made = cookie('made')
        self.client.force_login(self.it)
        for url in ('/inventory/?view=list&export=pdf&made=k3x9', '/people/?export=xlsx&made=k3x9', '/people/?export=vcf&made=k3x9'):
            answer = self.client.get(url)
            self.assertEqual((answer.cookies[made].value, answer.cookies[made]['max-age']), ('k3x9', 60), url)
        for url in ('/inventory/?view=list&export=csv', '/inventory/?view=list&made=k3x9', '/inventory/?view=list&export=csv&made=%3Cb%3E', '/inventory/?export=csv&made=' + 'a' * 25):
            self.assertNotIn(made, self.client.get(url).cookies, url)
        self.staff_may(exports=False)
        self.client.force_login(self.viewer)
        self.assertNotIn(made, self.client.get('/inventory/?view=list&export=csv&made=k3x9').cookies)

    def test_a_long_pdf_lays_out_its_pages_as_one_table_of_every_row_would(self):
        """A district's PDF is given to its pages a window of rows at a time (exports.WINDOW), and only a cell that has
        to be broken over lines is a Paragraph: every page (its heading, the rows on it, where a long one is broken) is
        what one table of every row makes with a Paragraph in every cell, as the PDF was made before."""
        from unittest import mock

        import reportlab.platypus
        from inventory import exports
        notes = ['', 'by the door', 'Moved here from the old library when the wing was rebuilt, with its cart and its charger']
        rows = [['Northgate', f'Room {n % 40}', 'AP', f'AP-{n:04d}', 1, 'Aruba AP-515' if n % 3 else 'Aruba Instant On AP22 (RW) Access Point',
                 '', '', '', 'Wired', f'10.0.{n // 250}.{n % 250}', '', '', '', '', '', 'SW-1', str(n % 48), '', notes[n % 3]] for n in range(700)]
        real, texts = reportlab.platypus.Paragraph, []
        with mock.patch('reportlab.platypus.Paragraph', side_effect=lambda text, *more, **named: texts.append(text) or real(text, *more, **named)):
            ours = exports.as_pdf(rows, 'Inventory').content
        self.assertIn(notes[2], texts)                              # (broken over lines)
        self.assertFalse({'AP-0005', 'Wired', '10.0.0.5', 'by the door'} & set(texts))         # (each on one line of its column: written as it is)
        with mock.patch.object(exports, 'WINDOW', 10 ** 6), mock.patch('reportlab.pdfbase.pdfmetrics.stringWidth', return_value=10 ** 6):
            whole = exports.as_pdf(rows, 'Inventory').content          # (one window of every row, and every cell too wide to be anything but a Paragraph)
        with mock.patch.object(exports, 'WINDOW', 2):
            narrow = exports.as_pdf(rows, 'Inventory').content         # (a window that a page holds whole is made larger)
        laid = lambda pdf: (len(re.findall(rb'/Type /Page[^s]', pdf)), re.sub(r'\s+', '', pdf_text(pdf)))
        self.assertGreater(laid(ours)[0], 15)
        self.assertEqual(laid(ours), laid(whole))
        self.assertEqual(laid(narrow), laid(whole))

    def test_the_list_sorts_by_its_headings_and_exports_in_the_same_order(self):
        self.client.cookies[cookie('editing')] = '0'                                                # (looking: while editing, the names are boxes)
        names = lambda query: re.findall(r'title="Show on the map">([^<]+)</a>', self.client.get('/inventory/?view=list' + query).content.decode())
        up, down = names('&sort=name'), names('&sort=-name')
        self.assertEqual((up, down, len(up) > 1), (sorted(up, key=str.lower), up[::-1], True))
        self.assertEqual(names(''), names('&sort=type'))                                    # by type unless asked
        page = self.client.get('/inventory/?view=list&sort=-name').content.decode()
        for seen in ('data-set="sort=name"', '<th class="third" aria-sort="descending">', 'Sort: Name</span>', 'href="?view=list&amp;sort=location"', 'data-set="sort=ip"'):
            self.assertIn(seen, page)
        lines = self.client.get('/inventory/?export=csv&sort=-name').content.decode().splitlines()[1:]
        self.assertEqual([line.split(',')[3] for line in lines], down)
        self.client.force_login(self.viewer)                                                # addresses, and sorting by them, are for admins
        self.assertNotIn('data-set="sort=ip"', self.client.get('/inventory/?view=list').content.decode())

    def test_a_filter_link_keeps_the_other_filters_and_drops_export(self):
        page = self.client.get('/inventory/?q=1&view=list&export=nonsense').content.decode()
        self.assertIn('href="?q=1&amp;view=list&amp;kind=Switch"', page)            # narrow to one kind, keeping the rest
        self.assertIn('href="?q=1&amp;kind=Switch&amp;view=list"', self.client.get('/inventory/?q=1&kind=Switch').content.decode())
        only = self.client.get('/inventory/?q=1&view=list&kind=Switch')
        self.assertContains(only, 'SW-1')
        self.assertNotContains(only, 'AP-1')
        self.assertIn('href="?q=1&amp;view=list"', only.content.decode())             # "Everything" lets go of the kind
        self.assertIn('href="?q=1&amp;view=list&amp;kind=Switch&amp;export=csv"', only.content.decode())
        people = self.client.get('/people/?q=x').content.decode()
        self.assertIn(f'href="?q=x&amp;building={self.floor.building_id}"', people)

    def test_a_model_with_cards_under_two_kinds_is_changed_on_the_first_only(self):
        book = Product.objects.create(maker='Asus', name='Chromebook CR1', kind='Chromebook')
        Device.objects.create(floor=self.floor, type=self.ap, name='Front desk', x=3, y=3, product=book)           # one on the map, as an access point
        cart = Device.objects.create(floor=self.floor, type=self.sw, name='Cart', x=4, y=4)
        Item.objects.create(device=cart, product=book, name=book.label, quantity=30)                              # thirty held, as Chromebooks
        page = self.client.get('/inventory/').content.decode()
        self.assertEqual(page.count(f'href="/inventory/models/{book.pk}/" title="Open Asus Chromebook CR1"'), 2)   # two cards
        self.assertEqual(page.count(f'name="m{book.pk}-name"'), 1)                                                # one set of boxes


class AddEquipmentTests(PeopleBase):
    """Add equipment on a person's page needs no Edit: with Edit off it is a form of its own, sent to a path of its own
    that adds one line and nothing else (the page's Save with Edit on sends every line they have, and takes off any it
    does not send)."""

    def setUp(self):
        super().setUp()
        self.give_bob_a_laptop()                                                # (a line he has already: "serial C02XYZ")
        self.had = Item.objects.get(person=self.bob)
        self.client.cookies[cookie('editing')] = '0'
        self.p = f'p{self.bob.pk}'

    def add(self, **line):
        """Add equipment pressed with Edit off, as its form sends it: what the server answered."""
        line = {'id': '', 'qty': '', 'what': '', 'mem': '', 'sto': '', 'inote': '', **line}
        sent = {f'{self.p}-{key}': as_typed(*value if isinstance(value, list) else [value]) if key == 'what' else value for key, value in line.items()}
        return self.client.post(f'/people/{self.bob.pk}/equipment/', sent, headers={'X-Requested-With': 'fetch'})

    def lines(self):
        return [(i.quantity, i.label, i.memory, i.storage, i.notes) for i in Item.objects.filter(person=self.bob)]

    def test_with_edit_off_the_page_offers_it_as_a_form_of_its_own(self):
        from .forms import Form, Page
        page = Page(self.client.get(f'/people/{self.bob.pk}/').content.decode())
        form = next(node for node in page.root.all() if node.tag == 'form' and node.attrs.get('id') == 'addequipment')
        self.assertEqual((form.attrs['action'], 'data-track' in form.attrs), (f'/people/{self.bob.pk}/equipment/', True))
        self.assertEqual(sorted(box.name for box in Form(form, page).boxes if box.type != 'hidden'), [f'{self.p}-{key}' for key in ('inote', 'mem', 'qty', 'sto', 'what')])
        self.assertTrue(all(box.adds for box in Form(form, page).boxes if box.type != 'hidden'))         # (in the list's Add menu, over the list)
        self.assertEqual(page.problems, [])                                                          # (no form inside a form)
        self.assertNotIn(f'name="{self.p}-id" value="{self.had.pk}"', self.client.get(f'/people/{self.bob.pk}/').content.decode())     # the lines there are only read
        self.client.cookies[cookie('editing')] = '1'                                    # with Edit on, it is a part of the page's one form, as ever
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        self.assertNotIn('id="addequipment"', page)
        self.assertIn(f'name="{self.p}-id" value="{self.had.pk}"', page)

    def test_it_adds_one_line_and_leaves_the_others_as_they_were(self):
        self.assertEqual(self.add(qty='2', what='asus chromebook cr1', mem='8', sto='64gb', inote='spares').json(), {'ok': True})
        self.assertEqual(self.lines(), [(1, 'Apple MacBook Air (M1, 2020)', '', '', 'serial C02XYZ'), (2, 'Asus Chromebook CR1', '8 GB', '64 GB', 'spares')])
        self.assertEqual(Item.objects.filter(person=self.bob).first().pk, self.had.pk)          # the line he had is the line it was
        self.assertEqual(Item.objects.filter(person=self.bob).last().product, self.cr1)          # (a model's name ties it to the model)
        self.assertEqual(self.add(what='Charger').json(), {'ok': True})                          # (one, unless said; a name the catalog does not have, as typed)
        self.assertEqual(self.lines()[-1], (1, 'Charger', '', '', ''))

    def test_it_is_said_and_logged_as_other_adds_are(self):
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            r = self.client.post(f'/people/{self.bob.pk}/equipment/', {f'{self.p}-qty': '3', f'{self.p}-what': as_typed('Asus Chromebook CR1')}, follow=True)
        self.assertEqual(' '.join(str(m) for m in r.context['messages']), 'Saved. Added 3 × Asus Chromebook CR1 to Big Bob.')
        self.assertEqual([line.getMessage() for line in log.records], ['it changed people: Added 3 × Asus Chromebook CR1 to Big Bob.'])
        self.assertEqual(r.request['PATH_INFO'], f'/people/{self.bob.pk}/')                      # (and back to their page)

    def test_what_the_whole_list_save_refuses_it_refuses_and_it_changes_no_line_there_is(self):
        for line, said in (({}, 'Select a model to add.'), ({'qty': '2'}, 'Select a model to add.'), ({'what': 'Dock', 'qty': 'lots'}, 'Enter a quantity for "Dock".'),
                           ({'what': 'Dock', 'qty': '-1'}, 'Enter a quantity from 0 to 100,000 for "Dock".'), ({'what': 'Dock', 'qty': '100001'}, 'Enter a quantity from 0 to 100,000 for "Dock".'),
                           ({'what': 'Dock', 'inote': 'x' * 201}, 'The notes on "Dock" are 201 characters; the maximum is 200.'),
                           ({'what': 'Dock', 'id': str(self.had.pk)}, 'Add one new line at a time.'), ({'what': ['Dock', 'Bag'], 'id': ['', '']}, 'Add one new line at a time.'),
                           ({'what': 'Dock', 'mem': '9' * 20}, 'Ensure this value has at most 20 characters (it has 23).')):
            self.assertEqual(self.add(**line).json(), {'ok': False, 'message': said}, line)
        self.assertEqual(self.add(what='Dock', qty='0').json(), {'ok': True})                    # (0 is a count, of none left)
        self.assertEqual(self.lines(), [(1, 'Apple MacBook Air (M1, 2020)', '', '', 'serial C02XYZ'), (0, 'Dock', '', '', '')])
        self.assertEqual(self.client.get(f'/people/{self.bob.pk}/equipment/').status_code, 405)

    def test_someone_deleted_as_it_is_added_to_them_is_said_in_words(self):
        """Truly at once: the request reads who it adds to, then waits its turn to write while another save deletes them.
        The line would be nobody's: refused in the app's words, not Django's ("person instance with id 279 is not a valid
        choice.")."""
        from unittest import mock
        from inventory import people_page
        save = people_page.save_from

        def late(request, *args):
            Person.objects.filter(pk=self.bob.pk).delete()              # (the other save's turn came first)
            return save(request, *args)
        with mock.patch.object(people_page, 'save_from', late):
            self.assertEqual(self.add(what='Dock').json(), {'ok': False, 'message': 'Big Bob was deleted while you were adding to them.'})
        self.assertFalse(Item.objects.filter(name='Dock').exists())

    def test_it_needs_the_pages_csrf_token(self):
        from django.test import Client
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.it)
        sent = {f'{self.p}-what': as_typed('Dock')}
        refused = browser.post(f'/people/{self.bob.pk}/equipment/', sent)
        self.assertEqual((refused.status_code, b'Request not accepted' in refused.content), (403, True))
        token = browser.get(f'/people/{self.bob.pk}/').cookies[cookie('csrftoken')].value
        self.assertEqual(browser.post(f'/people/{self.bob.pk}/equipment/', {**sent, 'csrfmiddlewaretoken': 'x' * 32}).status_code, 403)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(browser.post(f'/people/{self.bob.pk}/equipment/', {**sent, 'csrfmiddlewaretoken': token}).status_code, 302)
        self.assertEqual(len(self.lines()), 2)

    def test_only_a_login_that_edits_people_and_is_shown_who_has_what_adds(self):
        self.client.force_login(self.viewer)                                    # People to look at
        self.assertNotIn('Add equipment', self.client.get(f'/people/{self.bob.pk}/').content.decode())
        self.assertEqual(self.add(what='Dock').status_code, 403)
        self.staff_may(people='edit', equipment=False)                          # changes People, is not shown who has what
        self.assertNotIn('Add equipment', self.client.get(f'/people/{self.bob.pk}/').content.decode())
        self.assertEqual(self.add(what='Dock').json(), {'ok': False, 'message': 'Your account is not shown who has what, so it cannot add equipment.'})
        self.staff_may(equipment=True, details=False)                           # shown who has what, not the details: a new line has none
        self.assertIn('Add equipment', self.client.get(f'/people/{self.bob.pk}/').content.decode())
        self.assertEqual(self.add(what='Dock', mem='16', inote='a note').json(), {'ok': True})
        self.assertEqual(self.lines()[-1], (1, 'Dock', '', '', ''))
        Building.objects.filter(pk=self.floor.building_id).update(hidden=True)      # Big Bob is based in a hidden building now: to the guest,
        Role.objects.filter(key='guest').update(people='edit', equipment=True)       # given what adding takes, he is not there
        self.client.force_login(access.set_guest(True))
        self.assertEqual(self.add(what='Bag').status_code, 404)
        self.assertEqual(len(self.lines()), 2)
        # One's own page (a profile) is not People to change: an email login adds nothing to itself.
        self.client.force_login(self.email_login(self.bob))
        self.assertEqual(self.add(what='Bag').status_code, 403)
        self.assertEqual(len(self.lines()), 2)

    def test_on_ones_own_page_a_login_that_changes_people_adds_and_saves_wherever_it_is_based(self):
        """(Its own person based in a building it is not shown, a hidden one: its own page is its profile all the same,
        where it adds equipment as on anyone's, and its Save with Edit on goes through.)"""
        from inventory.models import Role
        me = self.email_login(self.bob)
        Role.objects.filter(accounts__user=me).update(people='edit', equipment=True)
        Building.objects.filter(pk=self.floor.building_id).update(hidden=True)
        self.client.force_login(me)
        self.assertEqual(self.client.get(f'/people/{self.bob.pk}/').status_code, 200)
        self.assertNotContains(self.client.get(f'/people/{self.garner.pk}/'), 'Northgate')          # (anyone else there is based nowhere, to it)
        self.assertEqual(self.add(what='Bag').json(), {'ok': True})
        self.assertEqual(self.lines()[-1], (1, 'Bag', '', '', ''))
        self.client.cookies[cookie('editing')] = '1'
        r = self.client.post(f'/people/{self.bob.pk}/', {f'{self.p}-first': 'Bigger', f'{self.p}-last': 'Bob'}, headers={'X-Requested-With': 'fetch'})
        self.assertEqual(r.json(), {'ok': True})
        self.assertEqual(Person.objects.get(pk=self.bob.pk).first_name, 'Bigger')


class ListAddTests(PeopleBase):
    """The People list's Add box needs no Edit either: with Edit off a login that edits People and is shown who has
    what is offered it in every row and card, and it is saved as soon as a model is picked (data-sends), sending that
    box alone (its row is a data-row: nothing in it was changed but the box), which adds the line and changes nothing
    else of the person."""

    def setUp(self):
        super().setUp()
        self.client.cookies[cookie('editing')] = '0'

    def test_with_edit_off_each_row_and_card_offers_it_to_a_login_that_adds(self):
        for view in ('list', 'cards'):
            page = self.client.get(f'/people/?view={view}').content.decode()
            self.assertRegex(page, rf'name="p{self.garner.pk}-add"[^>]*data-sends', view)          # (Garner carries nothing yet: the box is there all the same)
            self.assertIn('<tr class="removable" data-row>' if view == 'list' else '<article class="card" data-row>', page)     # (only what was changed in a row is sent)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/people/').content.decode()
        self.assertIn(f'name="p{self.garner.pk}-add"', page)
        self.assertNotRegex(page, rf'name="p{self.garner.pk}-add"[^>]*data-sends')                  # (with Edit on it goes with the page's Save)
        self.client.cookies[cookie('editing')] = '0'
        self.assertNotIn('-add"', self.as_staff('/people/').content.decode())                        # a login that only looks at People: none
        self.staff_may(people='edit', equipment=False)
        self.assertNotIn('-add"', self.as_staff('/people/').content.decode())                        # nor one not shown who has what

    def test_the_box_alone_adds_the_line_and_nothing_else_of_them_changes(self):
        was = (self.garner.first_name, self.garner.last_name, self.garner.role, self.garner.email, list(self.garner.rooms.all()))
        said = self.client.post('/people/', {f'p{self.garner.pk}-add': as_typed('asus chromebook cr1')}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.garner.refresh_from_db()
        self.assertEqual((self.garner.first_name, self.garner.last_name, self.garner.role, self.garner.email, list(self.garner.rooms.all())), was)
        self.assertEqual([(line.quantity, line.product) for line in self.garner.items.all()], [(1, self.cr1)])
