"""The search in the bar: what comes first, and that each result shows what it was found by."""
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
        names = [r['name'] for r in self.found('lab')]
        # First what is named so, kind by kind as ever (a device, a model, a room); then the devices found by a serial number and by a model.
        self.assertEqual(names[:3], ['Lab AP', 'Okidata Labelwriter 4', '22 – Lab'])
        self.assertEqual(sorted(names[3:]), ['AP-1', 'Front desk'])

    def test_what_is_called_that_is_not_lost_to_the_cut_each_kind_is_held_to(self):
        """A kind of thing is listed to its first twenty: of two dozen devices found by their model and one found by
        its name, the one by its name is among those listed, and first."""
        from inventory.models import Person, Room
        zed = Product.objects.create(maker='Zed', name='Model 5', kind='Laptop')
        Device.objects.bulk_create(Device(floor=self.floor, room=self.room, type=self.ap, name=f'AA-{n:02d}', product=zed, x=1, y=1) for n in range(25))
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Zed core switch', x=2, y=2)
        self.client.force_login(self.it)
        devices = [r['name'] for r in self.found('zed') if r['kind'] == 'device']
        self.assertEqual((len(devices), devices[0]), (20, 'Zed core switch'))
        # Rooms likewise: found by who is in them, or by their name, the one named so first.
        for n in range(16):
            Room.objects.create(floor=self.floor, number=f'9{n:02d}', name='Office', points=[[0, 0], [1, 0], [1, 1]]).people.add(Person.objects.create(first_name='Zed', last_name=f'Person{n}'))
        Room.objects.create(floor=self.floor, number='Z1', name='Zed Hall', points=[[0, 0], [1, 0], [1, 1]])
        rooms = [r['name'] for r in self.found('zed') if r['kind'] == 'room']
        self.assertEqual((len(rooms), rooms[0]), (15, 'Z1 – Zed Hall'))

    def test_a_device_found_by_something_other_than_its_name_says_by_what(self):
        self.client.force_login(self.it)
        where = {r['name']: r['where'] for r in self.found('lab') if r['kind'] == 'device'}
        self.assertEqual(where['Lab AP'], 'Northgate, 22 – Lab')             # found by its name: only where it is
        self.assertEqual(where['AP-1'], 'Serial XLAB-0042 · Northgate, 22 – Lab')
        self.assertEqual(where['Front desk'], 'Okidata Labelwriter 4 · Northgate, 22 – Lab')
        by_mac = self.found('1a:b0')
        self.assertEqual([(r['name'], r['where']) for r in by_mac], [('AP-2', 'MAC AA:BB:CC:1A:B0:01 · Northgate, 22 – Lab')])
        by_address = self.found('10.0.0.2')                                  # an address is already at the end of the line: nothing more to say
        self.assertEqual([(r['name'], r['where'], r['detail']) for r in by_address], [('AP-2', 'Northgate, 22 – Lab', '10.0.0.2')])

    def test_a_building_found_is_opened_as_one_chosen_on_the_map(self):
        """By its address, which opens it on the floor last looked at there (map_view), not by one floor of it."""
        from inventory.models import Floor
        Floor.objects.create(building=self.floor.building, name='Upper', level=2)
        self.client.force_login(self.it)
        self.assertEqual([(r['url'], r['where']) for r in self.found('northgate') if r['kind'] == 'building'], [(f'/?building={self.floor.building_id}', 'Building · 2 floors')])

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
        self.assertEqual(self.client.get('/api/search/', {'q': 'x' * 60000}).json(), {'results': []})
        self.assertEqual(self.found('labelwriter' + ' ' * 200 + 'nothing-is-called-this'), self.found('labelwriter'))
        self.assertEqual(len(self.found('labelwriter')), 2)                 # (the model, and the device that is one)
        for page in ('/people/', '/inventory/', '/downloads/', '/'):
            self.assertEqual(self.client.get(page, {'q': 'x' * 60000}).status_code, 200, page)

    def test_what_a_login_may_not_search_by_it_is_not_told_either(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.found('1a:b0'), [])                            # staff: no MAC addresses
        self.assertEqual({r['name']: r['where'] for r in self.found('xlab')}, {'AP-1': 'Serial XLAB-0042 · Northgate, 22 – Lab'})
        Building.objects.update(hidden=False)
        self.client.force_login(access.set_guest(True))
        self.assertEqual(self.found('xlab'), [])                             # a guest: no serial numbers, no models
        self.assertEqual(self.found('labelwriter'), [])
