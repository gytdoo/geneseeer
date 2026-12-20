"""Room types are each copy's own: a list Settings changes, which the map, the cables and a map file all follow."""
import json

from inventory import mapfile
from inventory.models import Building, Cable, Device, DeviceType, Floor, Product, Room, RoomType
from .base import Base


class RoomTypeTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def save(self, **fields):
        return self.client.post('/settings/buildings/', fields, headers={'X-Requested-With': 'fetch'}).json()

    def test_a_copy_starts_with_the_usual_types_and_rooms_take_one(self):
        self.assertEqual(list(RoomType.objects.values_list('key', 'role'))[:4], [('classroom', ''), ('office', ''), ('common', ''), ('hallway', 'hallway')])
        kinds = self.client.get('/').context['config']['kinds']
        self.assertEqual(kinds[3], ['hallway', 'Hallway', '#f6f7f9', 'hallway'])
        # A room drawn with no type said takes the first there is; one of a type there is not is refused.
        made = self.send('post', '/api/rooms/', {'floor': self.floor.id, 'points': [[30, 0], [40, 0], [40, 10], [30, 10]]})
        self.assertEqual((made.status_code, made.json()['kind']), (201, 'classroom'))
        wrong = self.send('post', '/api/rooms/', {'floor': self.floor.id, 'kind': 'ballroom', 'points': [[50, 0], [60, 0], [60, 10], [50, 10]]})
        self.assertEqual((wrong.status_code, 'does not exist' in wrong.json()['error']), (400, True))
        # Nor is a room there already given some other type than the one asked for (a type deleted since the map was opened).
        changed = self.typed('rooms', made.json()['id'], {'kind': 'ballroom', 'name': 'Dance'})
        self.assertEqual((changed.status_code, Room.objects.get(pk=made.json()['id']).name), (400, ''))
        self.typed('rooms', made.json()['id'], {'kind': 'office'})
        self.assertEqual(self.room_told(made.json()['id'])['kind'], 'office')

    def test_settings_adds_renames_and_deletes_types(self):
        self.assertTrue(self.save(**{'newroomtype-name': 'Walk-in Cooler', 'newroomtype-color': '#bfe3f3', 'newroomtype-role': ''})['ok'])
        cooler = RoomType.objects.get(name='Walk-in Cooler')
        self.assertEqual((cooler.key, cooler.color), ('walk-in-cooler', '#bfe3f3'))
        room = self.send('post', '/api/rooms/', {'floor': self.floor.id, 'kind': cooler.key, 'points': [[30, 0], [40, 0], [40, 10], [30, 10]]}).json()
        # Renamed, it is the same type: rooms of it are untouched. A second of the same name is refused, as is a color that is none.
        self.assertTrue(self.save(**{f'rtype{cooler.pk}-name': 'Cold storage'})['ok'])
        self.assertEqual((RoomType.objects.get(pk=cooler.pk).key, Room.objects.get(pk=room['id']).kind), ('walk-in-cooler', 'walk-in-cooler'))
        self.assertFalse(self.save(**{'newroomtype-name': 'Cold storage'})['ok'])
        self.assertFalse(self.save(**{'newroomtype-name': 'Freezer', 'newroomtype-color': 'blue'})['ok'])
        # One that rooms are of cannot be deleted, and says how many; an unused one can.
        told = self.save(**{f'rtype{cooler.pk}-remove': 'on'})
        self.assertEqual((told['ok'], 'still used by 1 room' in told['message']), (False, True))
        closet = RoomType.objects.get(key='closet')
        self.assertTrue(self.save(**{f'rtype{closet.pk}-remove': 'on'})['ok'])
        self.assertFalse(RoomType.objects.filter(key='closet').exists())
        page = self.client.get('/settings/types/rooms/').content.decode()
        self.assertIn('value="Cold storage"', page)
        self.assertNotIn(f'name="rtype{cooler.pk}-remove"', page)          # (not offered for one in use)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post('/settings/buildings/', {'newroomtype-name': 'Mine'}).status_code, 403)

    def test_cables_follow_what_a_type_behaves_as(self):
        """A type of a copy's own that behaves as a hallway is where cables run; one that is outdoors is not crossed."""
        self.save(**{'newroomtype-name': 'Corridor', 'newroomtype-role': 'hallway'})
        self.save(**{'newroomtype-name': 'Patio', 'newroomtype-role': 'outdoor'})
        Room.objects.create(floor=self.floor, name='Service corridor', kind='corridor', points=[[0, 20], [60, 20], [60, 29], [0, 29]])
        far = Room.objects.create(floor=self.floor, number='30', kind='office', points=[[40, 0], [60, 0], [60, 20], [40, 20]])
        Room.objects.create(floor=self.floor, name='Patio', kind='patio', points=[[20, 0], [40, 0], [40, 20], [20, 20]])
        Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Switch', x=10, y=10)
        ap = Device.objects.create(floor=self.floor, room=far, type=self.ap, name='AP', x=50, y=5)
        self.assertEqual(self.auto_route()['drawn'], 1)
        ap.refresh_from_db()
        self.assertEqual(ap.route, [[50, 21.5], [10, 21.5], [10, 10]])      # around by the corridor, not straight across the patio

    def test_a_map_file_brings_the_types_its_rooms_are_of(self):
        self.save(**{'newroomtype-name': 'Kitchen', 'newroomtype-color': '#f7c59f'})
        Room.objects.create(floor=self.floor, name='Kitchen', kind='kitchen', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        data = json.loads(json.dumps(mapfile.dump_building(self.floor.building)))
        self.assertIn({'key': 'kitchen', 'name': 'Kitchen', 'color': '#f7c59f', 'role': ''}, data['room_types'])
        # In a copy that has no such type (and has given its name to another), the file's type comes along.
        Building.objects.all().delete()
        RoomType.objects.filter(key='kitchen').delete()
        RoomType.objects.create(key='galley', name='Kitchen')
        building = mapfile.load_building(data)
        self.assertEqual(building.name, 'Northgate')                        # (the type's name is the type's, not the building's)
        self.assertEqual(Room.objects.get(floor__building=building, name='Kitchen').kind, 'kitchen')
        self.assertEqual((RoomType.objects.get(key='kitchen').name, RoomType.objects.get(key='kitchen').color), ('Kitchen (2)', '#f7c59f'))
        # A file from before there were types to carry: its rooms keep the kinds this copy knows, and the rest take the first.
        Building.objects.all().delete()
        del data['room_types']
        data['floors'][0]['rooms'][0]['kind'] = 'ballroom'
        building = mapfile.load_building(data)
        self.assertEqual(sorted(Room.objects.filter(floor__building=building).values_list('kind', flat=True)), ['classroom', 'kitchen'])


class OutsideAndOtherCableTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Switch', x=10, y=10)

    def test_a_camera_on_an_outside_wall_is_cabled_through_it(self):
        camera = lambda name, x, y: Device.objects.create(floor=self.floor, type=self.ap, name=name, x=x, y=y)
        wall, corner, pole = camera('On the wall', 22.5, 5), camera('Off the corner', 21.5, 21.5), camera('On a pole', 60, 5)
        self.assertEqual(self.auto_route(), {'drawn': 2, 'guessed': 2, 'skipped': 1})
        for device in (wall, corner, pole):
            device.refresh_from_db()
        self.assertEqual(wall.route, [[19.5, 5], [19.5, 10], [10, 10]])     # straight in through the wall, then as any cable goes
        self.assertEqual((corner.route[0], corner.route[-1], pole.route), ([19.5, 19.5], [10, 10], []))

    def test_other_cables_are_drawn_with_the_rest_and_not_before(self):
        next_door = Room.objects.create(floor=self.floor, number='23', points=[[20, 0], [40, 0], [40, 20], [20, 20]])
        tv = DeviceType.objects.create(name='Display', default_connection='none')
        put = lambda name, room, x, y: Device.objects.create(floor=self.floor, room=room, type=tv, name=name, x=x, y=y, connection='none')
        player, beside, across = put('Player', self.room, 4, 4), put('Screen beside it', self.room, 6, 4), put('Screen next door', next_door, 30, 10)
        short = Cable.objects.create(device=player, kind='hdmi', to_device=beside)
        long = Cable.objects.create(device=player, kind='hdmi', to_device=across)
        # Recorded, a cable is not drawn: nothing is on the map that nobody asked for.
        self.assertEqual([c['route'] for c in self.client.get(f'/api/floors/{self.floor.id}/').json()['cables']], [[], []])
        self.assertEqual(self.auto_route(), {'drawn': 2, 'guessed': 0, 'skipped': 0})
        short.refresh_from_db(); long.refresh_from_db()
        self.assertEqual((short.route, long.route[-1]), ([[6, 4]], [30, 10]))      # two things side by side: one run, as the cable lies
        # Erased, it is recorded still, and the floor's Auto-route would draw it again.
        self.send('post', f'/api/floors/{self.floor.id}/changes/', {'cables': {short.id: {'route': []}}})
        self.assertEqual(self.auto_route()['drawn'], 1)
        # One to a wall jack in another room goes up and over like the rest, not straight through the wall.
        Room.objects.create(floor=self.floor, name='Hall', kind='hallway', points=[[0, 20], [40, 20], [40, 29], [0, 29]])
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'kind': 'hdmi', 'label': 'H1', 'x': 38, 'y': 18}).json()
        cable = Cable.objects.create(device=player, kind='hdmi', to_jack_id=jack['id'])
        self.assertEqual(self.auto_route({'cable': cable.id})['drawn'], 1)
        cable.refresh_from_db()
        self.assertEqual((len(cable.route) > 2, cable.route[-1]), (True, [38, 18]))

    def test_a_guess_goes_to_the_nearer_of_two_closets_in_one_room(self):
        hall = Room.objects.create(floor=self.floor, name='Long hall', kind='hallway', points=[[0, 20], [300, 20], [300, 30], [0, 30]])
        end = Room.objects.create(floor=self.floor, number='90', points=[[280, 0], [300, 0], [300, 20], [280, 20]])
        panel = DeviceType.objects.create(name='Patch Panel', role='panel')
        Device.objects.create(floor=self.floor, room=hall, type=panel, name='West panel', x=5, y=25)
        east = Device.objects.create(floor=self.floor, room=hall, type=panel, name='East panel', x=295, y=25)
        beside = Device.objects.create(floor=self.floor, room=hall, type=panel, name='East panel 2', x=297, y=25)
        ap = Device.objects.create(floor=self.floor, room=end, type=self.ap, name='Far AP', x=290, y=10)
        self.assertEqual(self.auto_route({'device': ap.id}), {'drawn': 1, 'guessed': 1, 'skipped': 0})
        ap.refresh_from_db()
        self.assertEqual(ap.route[-1], [east.x, east.y])
        # Recorded as running to the panel beside it, it ends exactly there (the one search serves both).
        self.send('patch', f'/api/devices/{ap.id}/', {'wiring': {'panel': beside.id, 'panel_port': '1'}})
        self.auto_route({'device': ap.id})
        ap.refresh_from_db()
        self.assertEqual(ap.route[-1], [beside.x, beside.y])


class CatalogMakerTests(Base):
    def test_a_model_typed_on_the_map_is_filed_under_a_maker_the_catalog_knows(self):
        Product.objects.create(maker='Cisco Meraki', name='MR36', kind='Access Point')
        made = Product.named('Cisco Meraki MX68', 'Router / Firewall')
        self.assertEqual((made.maker, made.name), ('Cisco Meraki', 'MX68'))
        self.assertEqual((Product.named('Cisco Catalyst 9300').maker, Product.named('Cisco Catalyst 9300').name), ('Cisco', 'Catalyst 9300'))
        self.assertEqual((Product.named('Frobnitz 9000').maker, Product.named('Frobnitz 9000').name), ('', 'Frobnitz 9000'))


class ChoicesAtScaleTests(Base):
    def test_only_network_equipment_is_offered_the_switches_of_other_buildings(self):
        self.client.force_login(self.it)
        here = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Core', x=2, y=2)
        self.send('patch', f'/api/devices/{here.id}/', {'port_count': 4})
        other = Floor.objects.create(building=Building.objects.create(name='Southside'))
        there = Device.objects.create(floor=other, type=self.sw, name='Far core', x=2, y=2)
        ap = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP', x=5, y=5)
        panel = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Patch Panel', role='panel'), name='PP', x=3, y=3, port_count=4)
        form = lambda device: self.client.get(f'/api/devices/{device.id}/?edit=1').json()['choices']
        self.assertEqual(form(ap)['switches'], [[here.id, 'Core']])
        self.assertEqual(form(here)['switches'], [[there.id, 'Far core (Southside)']])
        # What it is plugged into already stays in its list, wherever that is. Ports and panel ports in use are not offered.
        self.send('patch', f'/api/devices/{ap.id}/', {'wiring': {'switch': there.id, 'port': '7'}})
        self.assertEqual(form(ap)['switches'], [[here.id, 'Core'], [there.id, 'Far core (Southside)']])
        self.send('patch', f'/api/devices/{ap.id}/', {'wiring': {'panel': panel.id, 'panel_port': '2', 'switch': here.id, 'port': '3'}})
        self.send('patch', f'/api/devices/{panel.id}/', {'panel_port': {'port': '4', 'state': 'off'}})         # a bare record of a port does not take it
        told = form(Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Another', x=6, y=6))
        self.assertEqual((told['free'][str(here.id)], told['free_panel'][str(panel.id)]), (['1', '2', '4'], ['1', '3', '4']))
        # A panel's own form offers every switch its ports are patched to, wherever they are: a port patched to
        # another building's switch can be recorded again as it stands.
        self.send('patch', f'/api/devices/{panel.id}/', {'panel_port': {'port': '1', 'state': 'on', 'switch': there.id, 'switch_port': '9'}})
        self.assertEqual(form(panel)['switches'], [[here.id, 'Core'], [there.id, 'Far core (Southside)']])
        again = self.send('patch', f'/api/devices/{panel.id}/', {'panel_port': {'port': '1', 'state': 'on', 'switch': there.id, 'switch_port': '9', 'enabled': True}})
        self.assertEqual(again.status_code, 200)
