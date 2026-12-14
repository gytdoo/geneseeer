"""The search in the bar: what comes first, in its parts and among them, and that each result shows what it is and what it
was found by."""
from inventory import access
from inventory.models import Building, Device, Product
from .base import Base


class SearchTests(Base):
    def setUp(self):
        super().setUp()
        laser = Product.objects.create(maker='Okidata', name='Labelwriter 4', kind='Printer')
        # (In the order they would be found: by serial number, by model, by MAC address, and one by its name.)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', serial='XLAB-0042', x=3, y=3)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Front desk', product=laser, x=5, y=5)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-2', mac='AA:BB:CC:1A:B0:01', ip='10.0.0.2', x=7, y=7)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Lab AP', ip='10.0.0.9', x=9, y=9)

    def found(self, q):
        return self.client.get('/api/search/', {'q': q}).json()['results']

    def test_what_is_called_that_comes_before_what_was_found_by_something_else(self):
        self.client.force_login(self.it)
        # A part to each kind, what answers best first: the room called Lab; then the devices (one's name begins so), in
        # whose part that one stands before those found by a serial number and by a model; then the model whose name does.
        self.assertEqual([(r['kind'], r['name']) for r in self.found('lab')],
                         [('room', '22 – Lab'), ('device', 'Lab AP'), ('device', 'AP-1'), ('device', 'Front desk'), ('model', 'Okidata Labelwriter 4')])

    def test_a_number_typed_finds_the_room_before_the_devices_named_for_it(self):
        """Found in the 1.2 look: "101" listed twelve devices, and under them, out of sight, the rooms 101."""
        from inventory.models import Room
        Room.objects.create(floor=self.floor, number='101', name='Kindergarten', points=[[0, 0], [1, 0], [1, 1]])
        Room.objects.create(floor=self.floor, number='1010', points=[[0, 0], [1, 0], [1, 1]])
        for name in ('101-PC', 'AP-101', 'AP-1011', 'X101'):
            Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name=name, x=1, y=1)
        self.client.force_login(self.it)
        self.assertEqual([r['name'] for r in self.found('101')], ['101 – Kindergarten', '1010', '101-PC', 'AP-101', 'AP-1011', 'X101'])       # (called that; begins so; has it in its name)
        self.assertEqual([r['name'] for r in self.found('ap 101')], ['AP-101', 'AP-1011'])        # (each word typed, wherever in the name)

    def test_a_room_is_found_as_it_is_said_and_by_the_school_it_is_in(self):
        """Found in the last look at 1.2: "room 111" listed a restroom and no room 111, "room b112" nothing, and of thirty
        libraries the one meant could not be reached, as the school's name typed with it found none."""
        from inventory.models import Floor, Person, Room
        south = Floor.objects.create(building=Building.objects.create(name='Southgate'), name='1st floor')
        for floor, number, name in ((self.floor, '111', 'Human Resources'), (self.floor, '111', 'Boys Restroom'), (self.floor, 'B112', ''), (self.floor, '9', 'Library'), (south, '9', 'Library'), (south, '10', 'Gatehouse')):
            Room.objects.create(floor=floor, number=number, name=name, points=[[0, 0], [1, 0], [1, 1]])
        office = Room.objects.get(name='Human Resources')
        Device.objects.create(floor=self.floor, room=office, type=self.ap, name='Copier', x=1, y=1)
        office.people.add(Person.objects.create(first_name='Pat', last_name='Lee', building=self.floor.building))
        self.client.force_login(self.it)
        rooms = lambda q: [(r['name'], r['where']) for r in self.found(q) if r['kind'] == 'room']
        for q in ('room 111', 'Rm 111', 'rm. 111', '111'):
            self.assertEqual(sorted(rooms(q)), [('111 – Boys Restroom', 'Northgate'), ('111 – Human Resources', 'Northgate')], q)
        self.assertEqual(rooms('room b112'), [('B112', 'Northgate')])
        self.assertEqual(self.found('room b112')[0]['kind'], 'room')
        self.assertEqual(rooms('restroom'), [('111 – Boys Restroom', 'Northgate')])
        self.assertEqual(rooms('room'), [('111 – Boys Restroom', 'Northgate')])            # (the word alone is looked for as it is)
        self.assertEqual(rooms('library south'), [('9 – Library', 'Southgate')])
        self.assertEqual(rooms('southgate 9'), [('9 – Library', 'Southgate')])
        for page, who in (('/inventory/', 'Copier'), ('/people/', 'Pat')):                # (and the lists it leads on to find what is in the room said so)
            listed = self.client.get(page, {'view': 'list', 'q': 'room 111'}).content.decode()
            self.assertTrue(who in listed and 'No results' not in listed, page)
        self.assertEqual(rooms('southgate'), [])                                          # (a building is found as a building: its rooms are not all listed under it)
        Building.objects.filter(name='Southgate').update(hidden=True)
        self.client.force_login(self.viewer)
        self.assertEqual(rooms('library south'), [])

    def test_devices_are_found_by_what_they_are(self):
        """Found in the last look at 1.2: "switch" listed files and models, and not one of three hundred switches."""
        for n in range(3):
            Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name=f'CORE-{n}', x=1, y=1)
        self.client.force_login(self.it)
        found = [(r['name'], r['type'], r['by']) for r in self.found('switch') if r['kind'] == 'device']
        self.assertEqual(found, [(f'CORE-{n}', 'Switch', '') for n in range(3)])
        self.keep_types(self.viewer, self.sw)           # (a login not shown switches)
        self.client.force_login(self.viewer)
        self.assertEqual([r for r in self.found('switch') if r['kind'] == 'device'], [])

    def test_each_result_has_its_own_mark_and_says_what_it_is(self):
        """A thing is drawn here as it is in the panel and in the lists: the room in its type's color, a person by their
        face or initials, a device by its badge, square where it holds others; each with its type beside its name."""
        from inventory.models import DeviceType, Person, RoomType
        cart = DeviceType.objects.create(name='Tall cart', icon='cart', role='cart', color='#0f766e')
        Device.objects.create(floor=self.floor, type=cart, name='Lab cart', x=1, y=1)
        Person.objects.create(first_name='Lab', last_name='Keeper', role='Lab Technician', building=self.floor.building)
        lab = RoomType.objects.create(name='Science lab', color='#c5e1a5')
        type(self.room).objects.filter(pk=self.room.pk).update(kind=lab.key)
        self.client.force_login(self.it)
        found = {r['name']: r for r in self.found('lab')}
        said = {name: r['type'] for name, r in found.items()}
        self.assertEqual((said['22 – Lab'], said['Lab cart'], said['Lab Keeper'], said['Okidata Labelwriter 4']), ('Science lab', 'Tall cart', 'Lab Technician', 'Printer'))
        self.assertIn('class="tile-icon tinted" style="--tint:#c5e1a5"', found['22 – Lab']['mark'])
        self.assertIn('class="minidev big holder" style="--tint:#0f766e"', found['Lab cart']['mark'])
        self.assertIn(f'class="minidev big" style="--tint:{self.ap.color}"', found['Lab AP']['mark'])
        self.assertEqual(found['Lab Keeper']['mark'], '<span class="avatar">LK</span>')
        self.assertEqual(found['Lab Keeper']['where'], 'Northgate')
        self.assertEqual(found['Okidata Labelwriter 4']['detail'], '1 item')           # (how many there are of it)

    def test_what_is_called_that_is_not_lost_to_the_cut_each_kind_is_held_to(self):
        """A kind of thing is listed to its first twenty: of two dozen devices found by their model and one found by
        its name, the one by its name is among those listed, and first."""
        from inventory.models import Person, Room
        answer = lambda: self.client.get('/api/search/', {'q': 'zed'}).json()
        zed = Product.objects.create(maker='Zed', name='Model 5', kind='Laptop')
        Device.objects.bulk_create(Device(floor=self.floor, room=self.room, type=self.ap, name=f'AA-{n:02d}', product=zed, x=1, y=1) for n in range(25))
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Zed core switch', x=2, y=2)
        self.client.force_login(self.it)
        devices = [r['name'] for r in self.found('zed') if r['kind'] == 'device']
        self.assertEqual((len(devices), devices[0]), (20, 'Zed core switch'))
        self.assertEqual(answer()['more'], ['device'])              # (and it is said that the part was cut: 20+)
        # Rooms likewise: found by who is in them, or by their name, the one named so first.
        for n in range(21):
            Room.objects.create(floor=self.floor, number=f'9{n:02d}', name='Office', points=[[0, 0], [1, 0], [1, 1]]).people.add(Person.objects.create(first_name='Zed', last_name=f'Person{n}'))
        Room.objects.create(floor=self.floor, number='Z1', name='Zed Hall', points=[[0, 0], [1, 0], [1, 1]])
        rooms = [r['name'] for r in self.found('zed') if r['kind'] == 'room']
        self.assertEqual((len(rooms), rooms[0]), (20, 'Z1 – Zed Hall'))
        self.assertEqual(sorted(answer()['more']), ['device', 'person', 'room'])

    def test_the_model_called_exactly_that_is_not_lost_among_those_we_have(self):
        """Found in the last look at 1.2: "Model 7 Pro" typed in full listed twenty models with a "pro" to them that the
        place has, and not that one."""
        for n in range(25):
            Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name=f'D{n}', x=1, y=1, product=Product.objects.create(maker='Ockham', name=f'Model 7 Pro Max {n:02d}', kind='Laptop'))
        Product.objects.create(maker='Zeta', name='Model 7 Pro', kind='Printer')
        self.client.force_login(self.it)
        found = [r['name'] for r in self.found('model 7 pro') if r['kind'] == 'model']
        self.assertEqual((len(found), found[:2]), (20, ['Zeta Model 7 Pro', 'Ockham Model 7 Pro Max 00']))

    def test_the_database_is_asked_as_much_for_many_people_as_for_one(self):
        """Those found by what they carry, each with their rooms and where those are."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from inventory.models import Item, Person
        charger = Product.objects.create(maker='Voltage', name='Brick 65', kind='Charger')
        def carried_by(n):
            person = Person.objects.create(first_name=f'Pat{n}', last_name='Lee', building=self.floor.building)
            person.rooms.add(self.room)
            Item.objects.create(person=person, product=charger, quantity=1)
        def asked():
            with CaptureQueriesContext(connection) as said:
                found = [r for r in self.found('brick') if r['kind'] == 'person']
            return len(found), len(said)
        self.client.force_login(self.it)
        carried_by(0)
        self.assertEqual(self.found('brick')[-1]['where'], 'Northgate, 22 – Lab')
        one = asked()
        for n in range(1, 13):
            carried_by(n)
        self.assertEqual((one[0], asked()), (1, (13, one[1])))

    def test_a_device_found_by_something_other_than_its_name_says_by_what(self):
        self.client.force_login(self.it)
        here = 'Northgate, 22 – Lab'
        said = {r['name']: (r['by'], r['where']) for r in self.found('lab') if r['kind'] == 'device'}
        self.assertEqual(said, {'Lab AP': ('', here), 'AP-1': ('Serial XLAB-0042', here), 'Front desk': ('Okidata Labelwriter 4', here)})       # (found by its name: only where it is)
        by_mac = self.found('1a:b0')
        self.assertEqual([(r['name'], r['by'], r['where']) for r in by_mac], [('AP-2', 'MAC AA:BB:CC:1A:B0:01', here)])
        by_address = self.found('10.0.0.2')                                  # an address is already at the end of the line: nothing more to say
        self.assertEqual([(r['name'], r['by'], r['where'], r['detail']) for r in by_address], [('AP-2', '', here, '10.0.0.2')])

    def test_a_building_found_is_opened_as_one_chosen_on_the_map(self):
        """By its address, which opens it on the floor last looked at there (map_view), not by one floor of it."""
        from inventory.models import Floor
        Floor.objects.create(building=self.floor.building, name='Upper', level=2)
        self.client.force_login(self.it)
        self.assertEqual([(r['url'], r['where']) for r in self.found('northgate') if r['kind'] == 'building'], [(f'/?building={self.floor.building_id}', '2 floors')])

    def test_a_pasted_page_is_searched_by_its_first_words(self):
        """Thousands of words typed into the box are searched as their first eight (pages.words), as the lists are: each
        word was a condition of its own, and twelve thousand were more than the database takes (an error, for anyone
        logged in to cause)."""
        self.staff_may(inventory='view')
        self.client.force_login(self.viewer)
        answer = self.client.get('/api/search/', {'q': ' '.join(['label'] * 12000)})
        self.assertEqual(answer.status_code, 200)
        self.assertEqual([r['name'] for r in answer.json()['results']], ['Okidata Labelwriter 4'])       # (a model, found word by word)
        eight = 'okidata labelwriter 4 ' * 2 + 'okidata labelwriter'
        self.assertEqual([r['name'] for r in self.found(eight + ' nothing-is-called-this')], ['Okidata Labelwriter 4'])        # (the ninth word on: not looked for)

    def test_one_endless_word_is_searched_by_its_start(self):
        """Nor is one word as long as an address can be more than the database takes (its patterns have a length they may
        not pass): what is typed is searched by its first two hundred characters, in the bar's search and in the lists."""
        self.staff_may(inventory='view', people='view')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/api/search/', {'q': 'x' * 60000}).json(), {'results': [], 'more': []})
        self.assertEqual(self.found('labelwriter' + ' ' * 200 + 'nothing-is-called-this'), self.found('labelwriter'))
        self.assertEqual(len(self.found('labelwriter')), 2)                 # (the model, and the device that is one)
        for page in ('/people/', '/inventory/', '/downloads/', '/'):
            self.assertEqual(self.client.get(page, {'q': 'x' * 60000}).status_code, 200, page)

    def test_what_a_login_may_not_search_by_it_is_not_told_either(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.found('1a:b0'), [])                            # staff: no MAC addresses
        self.assertEqual({r['name']: (r['by'], r['where']) for r in self.found('xlab')}, {'AP-1': ('Serial XLAB-0042', 'Northgate, 22 – Lab')})
        Building.objects.update(hidden=False)
        self.client.force_login(access.set_guest(True))
        self.assertEqual(self.found('xlab'), [])                             # a guest: no serial numbers, no models
        self.assertEqual(self.found('labelwriter'), [])
