"""Map files and the catalog through a round trip: exported and loaded back, on this copy or another, every detail
comes back as it was, namesakes and two switches of one name included, and odd input is refused rather than cut."""
import io
import json
from datetime import timedelta
from pathlib import Path

from django.contrib.auth.hashers import make_password
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from inventory import downloads
from inventory.models import Building, Cable, Device, DeviceType, Download, Drop, Floor, Item, Person, Product, Room, SwitchPort
from .base import Base, picture

ODD = 'Rm "A", 1\n2nd line 🎒 =SUM(A1) +x -y @z'


def normalized(data):
    """A map file with each id replaced by where its thing stands in the file, so two files of one building compare."""
    ids = {}
    for kind in ('rooms', 'devices', 'ports', 'jacks'):
        for fi, floor in enumerate(data['floors']):
            for n, o in enumerate(floor[kind]):
                ids[(kind, o['id'])] = (kind, fi, n)
    refs = {'room': 'rooms', 'jack': 'jacks', 'switch_port': 'ports', 'switch': 'devices', 'panel': 'devices', 'to_device': 'devices', 'to_jack': 'jacks'}

    def fix(o):
        if isinstance(o, dict):
            return {k: '#' if k in ('id', 'person_id') else ids.get((refs[k], v), v) if k in refs and isinstance(v, int) else fix(v) for k, v in o.items()}
        if isinstance(o, list):
            return [fix(v) for v in o]
        return o
    return fix(data)


class MapFileRoundTrips(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def export(self, building=None):
        building = Building.objects.get(name=building.name if building else 'Northgate')       # (as it now stands: a replace makes it anew)
        r = self.client.get(f'/mapfiles/{building.pk}/export/')
        self.assertEqual(r.status_code, 200)
        return r.content

    def load(self, raw, replace=True):
        raw = raw if isinstance(raw, bytes) else json.dumps(raw).encode()
        r = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', raw), **({'replace': 'on'} if replace else {})}, follow=True)
        return r.content.decode()

    def test_a_building_whose_device_has_a_file_over_a_megabyte_loads_back_from_its_own_file(self):
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        f = Download(device=switch, filename='fw.bin', size=1_500_000)
        f.file.save('fw.bin', ContentFile(b'x' * 1_500_000), save=False)
        f.save()
        said = self.load(self.export())
        self.assertNotIn('could not be read as a map file', said)
        self.assertIn('Imported Northgate', said)
        self.assertEqual(Download.objects.get().device.name, 'SW-1')

    def test_two_people_of_one_name_keep_their_own_rooms_and_devices_through_a_replace(self):
        office = Room.objects.create(floor=self.floor, number='23', name='Office', points=[[30, 0], [50, 0], [50, 20], [30, 20]])
        first = Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade')
        second = Person.objects.create(first_name='Maria', last_name='Garcia', role='Nurse')
        first.rooms.add(self.room)
        second.rooms.add(office)
        Device.objects.create(floor=self.floor, room=office, type=self.ap, name='Nurse laptop', x=35, y=5, person=second)
        self.assertIn('Imported Northgate', self.load(self.export()))
        self.assertEqual(Person.objects.count(), 2)
        self.assertEqual(list(Room.objects.get(number='23').people.all()), [second])
        self.assertEqual(Device.objects.get(name='Nurse laptop').person, second)

    def test_a_namesake_in_another_building_does_not_take_the_room_and_devices_of_one_based_in_the_building_put_back(self):
        elsewhere = Floor.objects.create(building=Building.objects.create(name='Southside'))
        across = Room.objects.create(floor=elsewhere, number='5', name='Office', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        namesake = Person.objects.create(first_name='Maria', last_name='Garcia', role='Counselor')        # at Southside, here first
        namesake.rooms.add(across)
        maria = Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade')
        maria.rooms.add(self.room)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Her laptop', x=3, y=3, person=maria)
        self.assertIn('Imported Northgate', self.load(self.export()))
        self.assertEqual((list(maria.rooms.all()), Device.objects.get(name='Her laptop').person), ([Room.objects.get(number='22')], maria))
        self.assertEqual(list(namesake.rooms.all()), [across])

    def test_someone_renamed_since_the_file_was_made_is_the_same_person_through_a_replace(self):
        maria = Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade')
        maria.rooms.add(self.room)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Her laptop', x=3, y=3, person=maria)
        saved = self.export()
        Person.objects.filter(pk=maria.pk).update(last_name='Lopez')            # (renamed since: the file knows her by her number here)
        said = self.load(saved)
        self.assertIn('Imported Northgate', said)
        self.assertNotIn('Added to People', said)
        self.assertEqual([(p.pk, p.name) for p in Person.objects.all()], [(maria.pk, 'Maria Lopez')])
        self.assertEqual((list(Room.objects.get(number='22').people.all()), Device.objects.get(name='Her laptop').person), ([maria], maria))

    def test_a_number_issued_again_since_is_not_taken_for_the_files_person(self):
        maria = Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade')
        maria.rooms.add(self.room)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Her laptop', x=3, y=3, person=maria)
        saved = self.export()
        # As after a restore to an older database: her number is someone else's by now, who is based in another building.
        annex = Floor.objects.create(building=Building.objects.create(name='Annex'))
        desk = Room.objects.create(floor=annex, number='1', name='Desk', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        Device.objects.filter(name='Her laptop').update(person=None)
        maria.rooms.clear()
        Person.objects.filter(pk=maria.pk).update(first_name='Otto', last_name='Other', role='Clerk', building=annex.building)
        otto = Person.objects.get(pk=maria.pk)
        otto.rooms.add(desk)
        said = self.load(saved)
        self.assertIn('Added to People: Maria Garcia.', said)           # (the name decides: nobody here is called that)
        self.assertNotIn('Otto Other', said)
        otto = Person.objects.get(pk=otto.pk)
        self.assertEqual((otto.building.name, [r.label for r in otto.rooms.all()], otto.devices.count()), ('Annex', ['1 – Desk'], 0))
        hers = Person.objects.get(last_name='Garcia')
        self.assertEqual((list(Room.objects.get(number='22').people.all()), Device.objects.get(name='Her laptop').person), ([hers], hers))

    def test_a_replace_says_whom_it_added_to_people_and_what_went_with_the_building_as_it_was(self):
        maria = Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade')
        maria.rooms.add(self.room)
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        self.client.post('/api/files/', {'device': switch.pk, 'for': 'device', 'file': [SimpleUploadedFile('sw1.cfg', b'hostname SW-1')]})
        saved = self.export()
        self.assertNotIn('Deleted with the building', self.load(saved))           # (put back as it is: nothing went, nobody was added)
        self.assertNotIn('Added to People', self.load(saved))
        # Since the file was made: she left and was deleted, and a file and a photo were added to the switch.
        Person.objects.get(pk=maria.pk).delete()
        switch = Device.objects.get(name='SW-1')
        self.client.post('/api/files/', {'device': switch.pk, 'for': 'device', 'file': [SimpleUploadedFile('later.cfg', b'hostname LATER')]})
        switch.photo = picture()
        switch.save()
        later, photo = Download.objects.get(filename='later.cfg').file.path, switch.photo.path
        said = self.load(saved)
        self.assertIn('Deleted with the building as it was, as the file does not name them: 1 file kept with its devices (later.cfg) and 1 picture.', said)
        self.assertIn('Added to People: Maria Garcia.', said)
        self.assertEqual(([p.name for p in Room.objects.get(number='22').people.all()], sorted(Download.objects.values_list('filename', flat=True))), (['Maria Garcia'], ['sw1.cfg']))
        self.assertFalse(Path(later).exists() or Path(photo).exists())

    def two_switches_of_one_name(self):
        model = Product.objects.create(maker='Cisco', name='Catalyst 9200L', kind='Switch')
        a = Device.objects.create(floor=self.floor, type=self.sw, product=model, name='Cisco Catalyst 9200L', x=5, y=5, ip='10.0.0.2')     # (named by its model)
        b = Device.objects.create(floor=self.floor, type=self.sw, product=model, name='Cisco Catalyst 9200L', x=8, y=5, ip='10.0.0.3')
        south = Floor.objects.create(building=Building.objects.create(name='Southside'))
        return SwitchPort.objects.create(switch=a, name='1'), SwitchPort.objects.create(switch=b, name='1'), south

    def test_links_from_another_building_go_back_to_their_own_switch_when_the_switches_building_is_put_back(self):
        pa, pb, south = self.two_switches_of_one_name()
        Device.objects.create(floor=south, type=self.ap, name='South AP', x=3, y=3, switch_port=pa)
        self.assertIn('Imported Northgate', self.load(self.export()))
        self.assertEqual(Device.objects.get(name='South AP').switch_port.switch.ip, '10.0.0.2')

    def test_links_to_another_building_go_back_to_their_own_switch_when_their_building_is_put_back(self):
        pa, pb, south = self.two_switches_of_one_name()
        Device.objects.create(floor=south, type=self.ap, name='South AP', x=3, y=3, switch_port=pb)
        self.assertIn('Imported Southside', self.load(self.export(south.building)))
        self.assertEqual(Device.objects.get(name='South AP').switch_port.switch.ip, '10.0.0.3')

    def test_a_replace_keeps_who_added_each_device_file_and_when(self):
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        self.client.post('/api/files/', {'device': switch.pk, 'file': [SimpleUploadedFile('sw1.cfg', b'hostname SW-1')], 'for': 'device'})
        Download.objects.update(added=timezone.now() - timedelta(days=200))
        was = Download.objects.get()
        self.assertEqual(was.uploader, self.it)
        self.assertIn('Imported Northgate', self.load(self.export()))
        now = Download.objects.get()
        self.assertEqual((now.uploader, now.added), (self.it, was.added))

    def test_a_replace_keeps_who_each_device_files_link_lets_in(self):
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        self.client.post('/api/files/', {'device': switch.pk, 'for': 'device', 'file': [SimpleUploadedFile(name, b'hostname SW-1') for name in ('sw1.cfg', 'secrets.cfg', 'notes.txt')]})
        Download.objects.filter(filename='secrets.cfg').update(access='admins', inside=True)          # (admins only, and kept in the network)
        Download.objects.filter(filename='notes.txt').update(access='password', password=make_password('a long password'), inside=False)
        was = sorted(Download.objects.values_list('filename', 'access', 'inside', 'password'))
        self.assertEqual([row[:3] for row in was], [('notes.txt', 'password', False), ('secrets.cfg', 'admins', True), ('sw1.cfg', '', None)])
        self.assertIn('Imported Northgate', self.load(self.export()))
        self.assertEqual(sorted(Download.objects.values_list('filename', 'access', 'inside', 'password')), was)
        # A login that is no admin, given Devices & models, is handed the admins' file no more than before.
        self.staff_may(device_files='view')
        self.client.force_login(self.viewer)
        self.assertEqual([f.filename for f in downloads.shown(self.viewer).filter(device__name='SW-1').order_by('filename')], ['notes.txt', 'sw1.cfg'])

    def test_every_detail_comes_back_the_same_through_a_replace(self):
        self.full_building()
        before = normalized(json.loads(self.export()))
        number = Building.objects.get(name='Northgate').pk
        said = self.load(self.export())
        self.assertIn('Imported Northgate', said)
        after = normalized(json.loads(self.export()))
        self.maxDiff = None
        self.assertEqual(after, before)
        self.assertEqual(Building.objects.get(name='Northgate').pk, number)            # (the same building: its address, and what backups compare it by)

    def test_every_detail_but_pictures_and_files_comes_to_an_empty_copy(self):
        self.full_building()
        raw = self.export()
        before = normalized(json.loads(raw))
        Building.objects.all().delete()                 # as on another copy: none of its buildings, people, models or types
        Person.objects.all().delete()
        Product.objects.all().delete()
        DeviceType.objects.exclude(pk__in=[self.ap.pk, self.sw.pk]).delete()
        said = self.load(raw, replace=False)
        self.assertIn('Imported Northgate', said)
        after = normalized(json.loads(self.export()))
        unpictured = lambda o: {k: unpictured(v) for k, v in o.items() if k not in ('photo', 'underlay')} if isinstance(o, dict) else [unpictured(v) for v in o] if isinstance(o, list) else o
        self.maxDiff = None
        self.assertEqual(unpictured(after), unpictured(before))

    def test_a_building_put_back_after_its_device_type_was_renamed_keeps_its_devices_of_that_type(self):
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-22', x=4, y=4)
        raw = self.export()
        DeviceType.objects.filter(pk=self.ap.pk).update(name='Wireless access point')        # renamed in Settings since the file was saved
        self.assertIn('Imported Northgate', self.load(raw))
        self.assertEqual((Device.objects.get(name='AP-22').type_id, DeviceType.objects.filter(name__icontains='access point').count()), (self.ap.pk, 1))

    def test_a_file_from_another_copy_names_its_types_by_name_alone(self):
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-22', x=4, y=4)
        data = json.loads(self.export())
        data['copy'] = 'another copy'
        for t in data['device_types']:
            t['id'] = self.sw.pk if t['name'] == 'Access Point' else t['id']           # (there, the access points' type had the switches' number here)
        self.assertIn('Imported Northgate', self.load(data))
        self.assertEqual(Device.objects.get(name='AP-22').type_id, self.ap.pk)

    def test_a_device_carried_to_another_copy_keeps_its_model_and_is_not_given_a_longer_one(self):
        family = Product.objects.create(maker='HP', name='LaserJet Pro', kind='Printer')
        Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Printer'), name='Office printer', x=4, y=4, product=family)
        raw = self.export()
        Building.objects.all().delete()
        family.delete()                     # as on another copy, whose catalog has only a model with more to its name
        Product.objects.create(maker='HP', name='LaserJet Pro M404n', kind='Printer')
        self.assertIn('Imported Northgate', self.load(raw, replace=False))
        self.assertEqual(Device.objects.get(name='Office printer').model, 'HP LaserJet Pro')

    def test_a_model_carried_to_another_copy_keeps_its_manufacturer_its_name_and_its_kind(self):
        panel = Product.objects.create(maker='CommScope', name='SYSTIMAX 360 48-Port', kind='Patch Panel')         # (a manufacturer the copy it comes to has never met)
        desktop = Product.objects.create(maker='Dell', name='OptiPlex 7020', kind='Desktop')
        held = Product.objects.create(maker='Kantech', name='KT-400', kind='Door Controller')
        Device.objects.create(floor=self.floor, type=self.sw, name='PP-1', x=4, y=4, product=panel)
        Device.objects.create(floor=self.floor, type=self.ap, name='PC-1', x=6, y=6, product=desktop)
        cart = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Cart', role='cart', default_connection='none'), name='Cart 1', x=8, y=8, connection='none')
        Item.objects.create(device=cart, product=held, name=held.label, quantity=3)
        Item.objects.create(device=cart, name='Chargers', quantity=5)
        uids = sorted(str(p.uid) for p in (panel, desktop, held))
        raw = self.export()
        Building.objects.all().delete()
        Product.objects.all().delete()          # as on another copy, with no catalog yet
        self.assertIn('Imported Northgate', self.load(raw, replace=False))
        self.assertEqual(sorted(Product.objects.values_list('maker', 'name', 'kind')),
                         [('CommScope', 'SYSTIMAX 360 48-Port', 'Patch Panel'), ('Dell', 'OptiPlex 7020', 'Desktop'), ('Kantech', 'KT-400', 'Door Controller')])
        self.assertEqual(sorted(str(u) for u in Product.objects.values_list('uid', flat=True)), uids)
        self.assertEqual([(i.label, i.product_id is not None, i.quantity) for i in Item.objects.order_by('pk')], [('Kantech KT-400', True, 3), ('Chargers', False, 5)])
        # A file with only a model's whole name (written by hand, say) is read by that name.
        data = json.loads(raw)
        for d in data['floors'][0]['devices']:
            for key in ('model_maker', 'model_name', 'model_kind'):
                d.pop(key, None)
        Building.objects.all().delete()
        Product.objects.all().delete()
        self.assertIn('Imported Northgate', self.load(data, replace=False))
        self.assertEqual(Product.objects.get(devices__name='PP-1').label, 'CommScope SYSTIMAX 360 48-Port')

    def test_a_line_typed_freely_is_not_tied_by_a_replace_to_a_model_added_since(self):
        cart = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Chromebook Cart', role='cart', default_connection='none'), connection='none', name='Cart 22', x=4, y=4)
        self.send('patch', f'/api/devices/{cart.id}/', {'contents': [{'quantity': '30', 'name': 'Chargers'}]})
        Product.objects.create(maker='Anker', name='USB-C Chargers 65W', kind='Charger')
        self.assertIn('Imported Northgate', self.load(self.export()))
        line = Item.objects.get()
        self.assertEqual((line.label, line.product), ('Chargers', None))

    def test_a_new_copys_buildings_keep_their_links_between_sites_whichever_loads_first(self):
        from inventory import mapfile
        core = Device.objects.create(floor=self.floor, type=self.sw, name='Core', x=5, y=5)
        port = SwitchPort.objects.create(switch=core, name='24')
        adams = Floor.objects.create(building=Building.objects.create(name='Adams Elementary'))
        Device.objects.create(floor=adams, type=self.ap, name='Adams uplink', x=3, y=3, switch_port=port)
        files = {name: json.loads(self.export(Building.objects.get(name=name))) for name in ('Adams Elementary', 'Northgate')}
        Building.objects.all().delete()                         # as on a new copy, which loads its start/ files by name
        loaded = [mapfile.load_building(files[name]) for name in sorted(files)]
        self.assertIn('Load Northgate first, then this file again with Replace', ' '.join(loaded[0].left_out))
        self.assertEqual(mapfile.trace([gap for b in loaded for gap in b.untraced]), [])
        self.assertEqual(str(Device.objects.get(name='Adams uplink').uplink()), 'Core port 24')

    def test_a_new_copy_says_only_what_is_still_untraced_once_all_its_files_are_loaded(self):
        """Its start/ files load one after another, and a link to a building whose file comes later is traced once all
        are in: the copy's first start says of it only that it was traced, not "Load that building first". A link to a
        building that has no file there is said once at the end, with the file that has it."""
        from pathlib import Path
        from unittest import mock

        from config import cli, hosting
        core = Device.objects.create(floor=self.floor, type=self.sw, name='Core', x=5, y=5)
        adams = Floor.objects.create(building=Building.objects.create(name='Adams Elementary'))
        Device.objects.create(floor=adams, type=self.ap, name='Adams uplink', x=3, y=3, switch_port=SwitchPort.objects.create(switch=core, name='24'))
        lincoln = Floor.objects.create(building=Building.objects.create(name='Lincoln'))
        far = Device.objects.create(floor=lincoln, type=self.sw, name='Lincoln core', x=2, y=2)
        Device.objects.create(floor=adams, type=self.ap, name='Adams far', x=4, y=4, switch_port=SwitchPort.objects.create(switch=far, name='1'))
        files = {name: self.export(Building.objects.get(name=name)) for name in ('Adams Elementary', 'Northgate')}
        Building.objects.all().delete()                         # as on a new copy, with no file for Lincoln among its start/ files
        start = Path(hosting.DATA) / 'start'
        start.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (start / f'{name}.json').write_bytes(data)
        with mock.patch('django.core.management.call_command'), mock.patch.object(cli.os, 'chmod'), mock.patch('builtins.print') as printed:
            cli.bring_up_to_date()
        said = [' '.join(map(str, c.args)) for c in printed.call_args_list]
        self.assertNotIn('Load Northgate first', ' '.join(said))
        self.assertIn('Traced 1 link between buildings once all of them were loaded.', said)
        self.assertIn('Adams Elementary.json: Adams far ran to Lincoln core port 1 in Lincoln, which is not on this server: left untraced. '
                      'Load Lincoln first, then this file again with Replace.', said)
        self.assertEqual(str(Device.objects.get(name='Adams uplink').uplink()), 'Core port 24')

    def test_a_picture_the_file_names_that_cannot_be_used_is_said_as_a_file_is(self):
        Floor.objects.filter(pk=self.floor.pk).update(underlay='underlays/not-on-this-server.png')
        said = self.load(self.export())
        self.assertIn('Imported Northgate', said)
        self.assertIn('1 picture the file names (tracing pictures and photos) could not be used, and was left out', said)

    def full_building(self):
        from inventory.models import RoomType
        b = self.floor.building
        office = RoomType.objects.get(key='office').key
        Building.objects.filter(pk=b.pk).update(notes=ODD, hidden=True)
        Floor.objects.filter(pk=self.floor.pk).update(level=-1, underlay_width=812.5, underlay_x=-120.25, underlay_y=-0.5)
        self.floor.refresh_from_db()
        self.floor.underlay = picture('plan.png')
        self.floor.save()
        Room.objects.filter(pk=self.room.pk).update(notes=ODD, measured=True, open=True, name='Lab "A", 🎒', kind=office)
        Room.objects.create(floor=self.floor, number='-1', name='=Basement', points=[[-40, -40], [-20, -40], [-20, -20], [-40, -20]], notes='+x', kind=office)
        upstairs = Floor.objects.create(building=b, name='2nd "floor"', level=2)
        Room.objects.create(floor=upstairs, number='201', name='@Office', points=[[0, 0], [10, 0], [10, 10], [0, 10]], kind=office)
        zoe = Person.objects.create(first_name='=Zoë', last_name="O'Brien-Stone, Jr.", role='-IC', email='zoe@elsewhere.example', phone='+1 555 0100', notes=ODD)
        zoe.rooms.add(self.room)
        Item.fill(zoe, [{'name': 'MacBook "Air", 13"', 'quantity': 1, 'memory': '8gb', 'storage': '256', 'notes': '-serial, "C02"'}])
        model = Product.objects.create(maker='Axis', name='P3245 "dome", 🎥', kind='Camera')
        cam_type = DeviceType.objects.create(name='Camera', role='camera')
        cam = Device(floor=self.floor, room=self.room, type=cam_type, name='=Cam, "north" 🎥', x=0.125, y=19.875, connection='wired', dhcp=True, ip='10.0.0.9',
                     subnet='255.255.255.0', gateway='10.0.0.1', mac='00:11:22:33:44:55', product=model, serial='-SN,1', memory='8 GB', storage='1 TB',
                     notes=ODD, route=[[0.125, 19.875], [5, 5]], route_notes=ODD, aim=123.4, spread=90, reach=45.5,
                     links=[{'label': '@ui', 'at': ':8443/ui'}], person=zoe)
        cam.photo = picture('cam.png')
        cam.full_clean()
        cam.save()
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5, port_count=48, links=[])
        port = SwitchPort.objects.create(switch=switch, name='Gi1/0/12', enabled=False, vlan='+20, "voice"')
        panel = Device.objects.create(floor=upstairs, type=DeviceType.objects.create(name='Patch Panel', role='panel', default_connection='none'), name='PP-A', x=2, y=2, connection='none')
        jack = Drop.objects.create(floor=self.floor, room=self.room, label='22-A1 "x"', kind='network', x=1.5, y=0.5, panel=panel, panel_port='-3', live=True,
                                   route=[[1.5, 0.5], [5, 5]], route_notes=ODD, notes=ODD, switch_port=port)
        Device.objects.filter(pk=cam.pk).update(drop=jack)
        bare = Drop.objects.create(floor=self.floor, label='SW-1', switch_port=port)          # a cable with no jack, filed under its device's name
        Device.objects.filter(pk=switch.pk).update(drop=bare)
        hdmi = Drop.objects.create(floor=self.floor, room=self.room, label='H1', kind='hdmi', x=10, y=1)
        proj = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Projector, "east"', x=10, y=10, connection='none')
        Cable.objects.create(device=proj, kind='hdmi', to_jack=hdmi, route=[[10, 10], [10, 1]], notes='=behind "board", ok')
        Cable.objects.create(device=proj, kind='usb', to_device=cam, notes='+usb')
        cart = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Chromebook Cart', role='cart', default_connection='none'), connection='none', name='Cart, 22', x=4, y=4)
        Item.fill(cart, [{'name': 'Chromebook "CR1", 🎒', 'quantity': 28, 'memory': '4', 'storage': '32', 'notes': '=two cracked, "bad"'}])


class CatalogRoundTrip(Base):
    def test_a_catalog_file_brings_every_model_back_as_it_was(self):
        from inventory import catalog
        toner = Product.objects.create(maker='HP', name='26A "Black", toner 🖨', kind='Toner', notes='=CF226A, +x')
        printer = Product(maker='HP', name='LaserJet Pro M402n', kind='Printer', notes='-M402n', links=[{'label': '@Manual', 'url': 'https://example.com/a?b=1,2'}])
        printer.picture = picture('m402.png')
        printer.save()
        printer.supplies.add(toner)
        Product.objects.create(maker='', name='Spare chargers', kind='')
        said = lambda: sorted((p.maker, p.name, p.kind, p.notes, p.links, bool(p.picture), sorted(s.label for s in p.supplies.all())) for p in Product.objects.all())
        before = said()
        out = io.BytesIO()
        catalog.save_to(out)
        Product.objects.all().delete()
        out.seek(0)
        self.assertEqual(catalog.bring_in(out), (3, 0))
        self.assertEqual(said(), before)


class ExportTexts(Base):
    def test_an_excel_export_keeps_text_as_typed_and_counts_as_numbers(self):
        from openpyxl import load_workbook
        self.client.force_login(self.it)
        cart = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Chromebook Cart', role='cart', default_connection='none'), connection='none', name='Cart 22', x=4, y=4,
                                     notes='- needs a new lock')
        Item.fill(cart, [{'name': 'Chromebooks', 'quantity': 28}, {'name': 'Spare', 'quantity': 1, 'notes': '=HYPERLINK("http://example.com")'}])
        sheet = load_workbook(io.BytesIO(self.client.get('/inventory/?export=xlsx').content)).active
        rows = list(sheet.iter_rows(values_only=True))
        head = rows[0]
        line = next(r for r in rows if r[head.index('Name')] == 'Cart 22')
        held = next(r for r in rows if r[head.index('Name')] == 'Chromebooks')
        self.assertEqual((line[head.index('Notes')], held[head.index('Qty')]), ('- needs a new lock', 28))     # text as typed (a text cell runs no formula), and a count Excel can add up
        spare = next(cells for cells in sheet.iter_rows() if cells[head.index('Name')].value == 'Spare')
        self.assertEqual((spare[head.index('Notes')].value, spare[head.index('Notes')].data_type, spare[head.index('Notes')].quotePrefix),
                         ('=HYPERLINK("http://example.com")', 's', True))         # (kept as text: nothing runs, even once edited)


class OddInput(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.pc = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Computer', role='computer'), name='Lab PC', x=4, y=4)
        self.cart = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Chromebook Cart', role='cart', default_connection='none'), connection='none', name='Cart 22', x=6, y=6)

    def test_a_memory_or_storage_too_long_to_keep_is_refused_not_cut(self):
        typed = '512 GB SSD + 1 TB HDD'                    # 21 letters
        r = self.send('patch', f'/api/devices/{self.pc.id}/', {'storage': typed})
        self.pc.refresh_from_db()
        self.assertTrue(r.status_code >= 400 or self.pc.storage == typed, (r.status_code, self.pc.storage))
