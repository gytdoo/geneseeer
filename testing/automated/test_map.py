"""The map and the JSON it talks to: rooms, devices, cables, view cones, photos, and the Edit switch."""
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile

from inventory.models import Building, Device, DeviceType, Drop, Floor, Person, Room, SwitchPort
from .base import Base, cookie, differing, picture, seen_of, taken_in


class AccessTests(Base):
    def test_everything_needs_a_login(self):
        self.assertEqual(self.client.get('/').status_code, 302)
        self.assertEqual(self.client.get('/inventory/?view=list').status_code, 302)
        self.assertEqual(self.client.get(f'/api/floors/{self.floor.id}/').status_code, 401)

    def test_viewer_can_look_but_not_change(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.client.get(f'/api/floors/{self.floor.id}/').status_code, 200)
        r = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': self.ap.id,
                                                'name': 'x', 'x': 1, 'y': 1})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.typed('rooms', self.room.id, {'name': 'x'}).status_code, 403)
        self.assertEqual(self.client.delete(f'/api/rooms/{self.room.id}/').status_code, 403)
        self.assertEqual(Device.objects.count(), 0)
        self.assertTrue(Room.objects.filter(pk=self.room.id, name='Lab').exists())


class OpensOnTests(Base):
    """The map page comes with the floor it opens on, drawn before it is painted (map_view, config.opens)."""

    def test_the_floor_asked_for_else_the_last_one_looked_at_else_the_first(self):
        from inventory.models import Building, Floor
        other = Floor.objects.create(building=Building.objects.create(name='Southgate'))
        self.client.force_login(self.it)
        opens = lambda url='/': self.client.get(url).context['config']['opens']
        self.assertEqual((opens()['id'], opens()['floor']['id']), (self.floor.id, self.floor.id))
        self.assertEqual(opens(f'/?floor={other.id}')['id'], other.id)
        self.assertEqual(opens(f'/?building={other.building_id}')['id'], other.id)
        self.client.cookies[cookie('mapfloor')] = str(other.id)
        self.assertEqual(opens()['id'], other.id)
        self.client.cookies[cookie('mapfloor')] = '99999'                  # (one that is not there, or not shown: the first)
        self.assertEqual(opens()['id'], self.floor.id)

    def test_a_building_opens_on_the_floor_last_looked_at_there(self):
        """There is always a building and a floor: a building asked for by its address (its chip, a search, its row in
        Settings) opens on the floor last looked at there, as the map keeps it (the cookie "mapfloors": one floor of each
        building with several), else on its first; and so does the first building, where nothing else is asked for."""
        from inventory.models import Building, Floor
        school = Building.objects.create(name='Westgate')
        first, second = (Floor.objects.create(building=school, name=name, level=n) for n, name in ((1, '1st floor'), (2, '2nd floor')))
        self.client.force_login(self.it)
        opens = lambda url='/': self.client.get(url).context['config']['opens']['id']
        self.assertEqual(opens(f'/?building={school.pk}'), first.id)
        self.client.cookies[cookie('mapfloors')] = f'{self.floor.id}.{second.id}'
        self.assertEqual((opens(f'/?building={school.pk}'), opens(f'/?floor={first.id}')), (second.id, first.id))          # (a floor asked for is that floor)
        for kept in (f'99999.{self.floor.id}', 'x.²', ''):          # (one gone, one of another building, nonsense: the first)
            self.client.cookies[cookie('mapfloors')] = kept
            self.assertEqual(opens(f'/?building={school.pk}'), first.id)
        annex = Building.objects.create(name='Annex')              # (the first building, by name, and nothing else asked for or kept)
        ground, upper = (Floor.objects.create(building=annex, name=name, level=n) for n, name in ((1, 'Ground'), (2, 'Upper')))
        self.assertEqual(opens(), ground.id)
        self.client.cookies[cookie('mapfloors')] = str(upper.id)
        self.assertEqual(opens(), upper.id)

    def test_an_address_is_read_by_its_last_value_and_its_digits(self):
        """As the map reads it as it starts (map.js), so that the page comes with the floor the map opens on: of a name
        given twice the last; a floor by its number exactly as written, a building by a whole number in digits;
        anything else as if it were not there."""
        from inventory.models import Building, Floor
        other = Floor.objects.create(building=Building.objects.create(name='Southgate'))
        self.client.force_login(self.it)
        opens = lambda url: self.client.get(url).context['config']['opens']['id']
        self.assertEqual(opens(f'/?floor={self.floor.id}&floor={other.id}'), other.id)
        self.assertEqual(opens(f'/?building={self.floor.building_id}&building={other.building_id}'), other.id)
        self.assertEqual(opens(f'/?building=0{other.building_id}'), other.id)
        for odd in (f'/?floor={other.id}.0', f'/?floor=0{other.id}', f'/?floor={other.id}&floor=x', f'/?building={other.building_id}.0', '/?building=%EF%BC%92'):
            self.assertEqual(opens(odd), self.floor.id, odd)          # (the first building's: nothing else asked for or kept)

    def test_a_floor_the_login_is_not_shown_is_never_sent(self):
        from inventory.models import Building, Floor
        hidden = Floor.objects.create(building=Building.objects.create(name='Vault', hidden=True))
        self.client.force_login(self.viewer)
        config = self.client.get(f'/?floor={hidden.id}').context['config']
        self.assertNotIn(hidden.id, [f['id'] for f in config['floors']])
        self.assertNotEqual(config['opens']['id'], hidden.id)


class EditingTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def add(self, **extra):
        data = {'floor': self.floor.id, 'type': self.ap.id, 'name': 'AP-22', 'x': 5, 'y': 5, **extra}
        return self.send('post', '/api/devices/', data)

    def test_a_cart_a_shelf_or_a_panel_is_never_on_the_network(self):
        """What a cart or a shelf is for is what it holds, and a panel's ports are what its jacks run to: none of them
        is on the network, whatever its type was made to start with, or the device was before it was given that type."""
        from inventory.models import Device
        made = DeviceType(name='Book Cart', role='cart', default_connection='wired', web='http')
        made.full_clean()
        self.assertEqual((made.default_connection, made.web), ('none', ''))
        made.save()
        r = self.add(name='AP-9', ip='10.9.9.9', mac='AA:BB:CC:DD:EE:FF', connection='wired')
        self.assertEqual(r.status_code, 201, r.content)
        self.send('patch', f'/api/devices/{r.json()["id"]}/', {'type': made.id})           # (an access point made a cart)
        cart = Device.objects.get(pk=r.json()['id'])
        self.assertEqual((cart.connection, cart.ip, cart.mac, cart.links), ('none', None, '', None))
        self.send('patch', f'/api/devices/{cart.id}/', {'connection': 'wired', 'ip': '10.9.9.9'})
        cart.refresh_from_db()
        self.assertEqual((cart.connection, cart.ip), ('none', None))
        self.assertEqual(self.add(name='AP-10', ip='10.9.9.9').status_code, 201)             # (the address it no longer keeps is free)

    def test_device_lands_in_the_room_it_is_dropped_on(self):
        r = self.add()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()['room'], self.room.id)
        r = self.send('patch', f'/api/devices/{r.json()["id"]}/', {'x': 50, 'y': 50})
        self.assertIsNone(r.json()['room'])


    def test_duplicate_and_bad_ip_are_rejected(self):
        self.assertEqual(self.add(ip='10.0.0.5').status_code, 201)
        self.assertEqual(self.add(name='AP-23', ip='10.0.0.5').status_code, 400)
        self.assertEqual(self.add(name='AP-24', ip='not-an-ip').status_code, 400)
        self.assertEqual(self.add(name='AP-25', ip='').status_code, 201)
        self.assertEqual(self.add(name='AP-26', ip='').status_code, 201)   # blank is not a duplicate

    def test_room_create_edit_delete(self):
        d = self.add(x=105, y=105).json()
        r = self.send('post', '/api/rooms/', {'floor': self.floor.id, 'name': 'New',
                                             'points': [[100, 100], [110, 100], [110, 110], [100, 110]]})
        self.assertEqual(r.status_code, 201)
        rid = r.json()['id']
        self.assertEqual(Device.objects.get(pk=d['id']).room_id, rid)
        self.assertEqual(self.send('post', '/api/rooms/', {'floor': self.floor.id, 'points': [[0, 0]]}).status_code, 400)
        self.typed('rooms', rid, {'number': '40'})
        self.assertEqual(self.room_told(rid)['label'], '40 – New')
        self.assertEqual(self.client.delete(f'/api/rooms/{rid}/').status_code, 200)
        self.assertIsNone(Device.objects.get(pk=d['id']).room_id)

    def test_the_log_says_what_went_with_a_device_deleted(self):
        """A device's own files, the lines recorded in a cart and a switch's ports go with it: its question on the map says
        so before, and the activity log's line says what went, by name and by number."""
        from django.core.files.base import ContentFile
        from inventory.models import Download, Item
        ap1 = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP 1', x=4, y=4)
        for name in ('running-config.txt', 'notes.txt'):
            f = Download(filename=name, device=ap1, size=5, added_by='it')
            f.file.save(name, ContentFile(b'hello'), save=False)
            f.save()
        cart = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Cart', role='cart'), name='Cart 1', x=12, y=12)
        Item.objects.create(device=cart, name='Chromebook', quantity=25), Item.objects.create(device=cart, name='Chargers', quantity=5)
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='SW-1', x=3, y=2)
        self.send('patch', f'/api/devices/{switch.id}/', {'port_count': 8})
        self.send('patch', f'/api/devices/{ap1.id}/', {'wiring': {'switch': switch.id, 'port': '3'}})
        plain = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP 9', x=14, y=4)
        said = {}
        for device in (switch, ap1, cart, plain):
            with self.assertLogs('geneseeer.change', 'INFO') as noted, self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(f'/api/devices/{device.id}/').status_code, 200)
            said[device.name] = noted.output[-1].partition('it deleted ')[2]
        self.assertEqual(said, {
            'SW-1': 'the device "SW-1", and with it its 8 ports (1 device recorded on them)',
            'AP 1': 'the device "AP 1", and with it its 2 files: notes.txt, running-config.txt',
            'Cart 1': 'the device "Cart 1", and with it the 2 lines recorded in it (30 things in all)',
            'AP 9': 'the device "AP 9"'})

    def test_wiring_chain_and_switch_listing(self):
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-MDF-1', x=0, y=0)
        port = SwitchPort.objects.create(switch=switch, name='12', enabled=True, vlan='20')
        drop = Drop.objects.create(floor=self.floor, room=self.room, label='22-A1', panel_port='7', switch_port=port)
        ap = Device.objects.create(floor=self.floor, type=self.ap, name='AP-22', x=5, y=5, ip='10.0.0.9', drop=drop)
        untraced = Device.objects.create(floor=self.floor, type=self.ap, name='AP-99', x=6, y=6)

        w = self.client.get(f'/api/devices/{ap.id}/').json()['wiring']
        self.assertEqual((w['jack'], w['panel_port'], w['uplink']['switch'], w['uplink']['port'], w['uplink']['enabled']),
                         ('22-A1', '7', 'SW-MDF-1', '12', True))
        self.assertIsNone(self.client.get(f'/api/devices/{untraced.id}/').json()['wiring']['uplink'])

        ports = self.client.get(f'/api/devices/{switch.id}/').json()['ports']
        self.assertEqual(ports[0]['devices'][0]['ip'], '10.0.0.9')

        page = self.client.get(f'/inventory/?switch={switch.id}').content.decode()
        self.assertIn('AP-22', page)
        self.assertNotIn('AP-99', page)

    def test_exports(self):
        Device.objects.create(floor=self.floor, type=self.ap, name='=cmd', x=5, y=5, ip='10.0.0.9', notes='<b>hi</b>')
        with self.assertLogs('geneseeer', 'INFO') as noted:
            csv = self.client.get('/inventory/?export=csv')
        self.assertRegex(noted.output[0], r'it exported "Inventory.*" as csv \(\d+ rows\)')        # a list taken away as a file is noted, with who took it
        self.assertTrue(csv.content.startswith('\ufeffBuilding,'.encode()))                             # (marked as UTF-8, for Excel)
        self.assertIn("'=cmd", csv.content.decode())
        self.assertIn('10.0.0.9', csv.content.decode())
        xlsx = self.client.get('/inventory/?export=xlsx&kind=Access%20Point')
        self.assertEqual(xlsx.content[:2], b'PK')
        self.assertIn('filename="access-point-', xlsx['Content-Disposition'])
        pdf = self.client.get('/inventory/?export=pdf')
        self.assertEqual(pdf.content[:4], b'%PDF')

    def test_search(self):
        self.add(ip='10.0.0.5')
        hits = self.client.get('/api/search/?q=10.0.0').json()['results']
        self.assertEqual(hits[0]['where'], 'Northgate, 22 – Lab')
        # A building is found by its name, and leads to its map (on the floor last looked at there); one this login may not see is not.
        hidden = Building.objects.create(name='North annex', hidden=True)
        Floor.objects.create(building=hidden)
        found = lambda: [(h['kind'], h['name'], h['url']) for h in self.client.get('/api/search/?q=north').json()['results'] if h['kind'] == 'building']
        self.assertEqual(found(), [('building', 'North annex', f'/?building={hidden.pk}'), ('building', 'Northgate', f'/?building={self.floor.building_id}')])
        self.client.force_login(self.viewer)
        self.assertEqual(found(), [('building', 'Northgate', f'/?building={self.floor.building_id}')])
        self.client.force_login(self.it)

    def test_several_occupants_in_a_room(self):
        self.typed('rooms', self.room.id, {'occupants': ['Mercer - IC', 'Stone', '  ']})
        self.assertEqual([(o['name'], o['note']) for o in self.room_told(self.room.id)['occupants']], [('Mercer', 'IC'), ('Stone', '')])
        other = Room.objects.create(floor=self.floor, number='20', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        self.typed('rooms', other.id, {'occupants': ['Mercer']})
        hits = [h for h in self.client.get('/api/search/?q=mercer').json()['results'] if h['kind'] == 'room']
        self.assertEqual(sorted(h['name'] for h in hits), ['20', '22 – Lab'])
        self.assertEqual(Person.objects.filter(last_name='Mercer').count(), 1)      # one Mercer, in two rooms
        self.typed('rooms', self.room.id, {'occupants': []})
        self.assertEqual(self.room.people.count(), 0)
        # Mercer is still in room 20 and has a role, so stays; Stone was in no other room and had nothing else: gone.
        self.assertEqual(sorted(p.name for p in Person.objects.all()), ['Mercer'])

    def test_someone_deleted_by_a_rooms_save_is_said_and_logged(self):
        """Taken out of their last room with nothing but a name recorded, someone is deleted from People (a typing slip,
        as a rule): the Save says so, and the activity log has a line for it, with who saved."""
        self.typed('rooms', self.room.id, {'occupants': ['Mercer - IC', 'Stone']})
        with self.assertLogs('geneseeer.change', 'INFO') as noted, self.captureOnCommitCallbacks(execute=True):
            saved = self.typed('rooms', self.room.id, {'occupants': ['Mercer']})
        self.assertEqual((saved.status_code, saved.json()['said']), (200, ['Stone was deleted from People: nothing but their name was recorded.']))
        self.assertTrue(any('it deleted Stone from People, by taking them out of "22 – Lab"' in line for line in noted.output), noted.output)
        self.assertFalse(Person.objects.filter(last_name='Stone').exists())
        with self.captureOnCommitCallbacks(execute=True):           # (someone with more recorded is only taken out of the room, and nothing is said)
            self.assertNotIn('said', self.typed('rooms', self.room.id, {'occupants': []}).json())
        self.assertTrue(Person.objects.filter(last_name='Mercer').exists())

    def test_a_room_whose_people_changed_elsewhere_refuses_a_panel_opened_before(self):
        """A room's panel shows who is based in it and saves them whole. Whatever else changes who is in the room (People,
        a move to another building, a merge, someone deleted) marks the room as changed, so a panel opened before is told
        that someone else changed it rather than taking out whoever was put there since."""
        from inventory import people
        self.typed('rooms', self.room.id, {'occupants': ['Ada Mercer']})
        mercer = Person.objects.get(last_name='Mercer')
        other = Room.objects.create(floor=self.floor, number='20', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        stamp = lambda: self.room_told(self.room.id)['stamp']
        drawn = stamp()                                                     # the panel, as a page drew it
        stone = Person.objects.create(first_name='Bea', last_name='Stone', building=self.floor.building)
        people.set_rooms(stone, ['22 – Lab'], people.room_labels((False, True)))          # People gives Bea the room
        self.assertNotEqual(stamp(), drawn)
        stale = self.typed('rooms', self.room.id, {'occupants': [{'id': mercer.id}, 'Cy Jones'], 'seen': drawn})
        self.assertEqual((stale.status_code, sorted(p.last_name for p in self.room.people.all())), (409, ['Mercer', 'Stone']))
        self.assertIn('changed by someone else', stale.json()['error'])
        # Every other road by which someone comes into the room or leaves it marks it likewise.
        elsewhere = Building.objects.create(name='Annex')
        for road in (lambda: other.people.add(stone), lambda: people.move(stone, elsewhere), lambda: self.room.people.add(mercer),
                     lambda: mercer.rooms.clear(), lambda: self.room.people.add(mercer), lambda: Person.objects.filter(pk=mercer.pk).delete()):
            before = stamp(), self.room_told(other.id)['stamp']
            road()
            self.assertNotEqual((stamp(), self.room_told(other.id)['stamp']), before)
        fresh = self.typed('rooms', self.room.id, {'occupants': ['Cy Jones'], 'seen': stamp()})      # (and a panel drawn since is saved as ever)
        self.assertEqual((fresh.status_code, [p.last_name for p in self.room.people.all()]), (200, ['Jones']))

    def test_a_cable_is_a_reasonable_number_of_points_within_reach(self):
        url = f'/api/devices/{self.add().json()["id"]}/'
        self.assertEqual(self.send('patch', url, {'route': [[1, 1]] * 500}).status_code, 200)
        self.assertEqual(self.send('patch', url, {'route': [[1, 1]] * 501}).status_code, 400)
        self.assertEqual(self.send('patch', url, {'route': [[1, 900000]]}).status_code, 400)

    def test_the_map_is_sent_a_color_for_every_kind_of_room(self):
        config = self.client.get('/').context['config']
        self.assertEqual([kind[0] for kind in config['kinds']][:4], ['classroom', 'office', 'common', 'hallway'])

    def test_rooms_cannot_overlap_but_can_share_walls(self):
        def make(pts):
            return self.send('post', '/api/rooms/', {'floor': self.floor.id, 'points': pts})
        self.assertEqual(make([[20, 0], [40, 0], [40, 20], [20, 20]]).status_code, 201)       # shares a wall
        self.assertEqual(make([[40, 20], [50, 20], [50, 30], [40, 30]]).status_code, 201)     # touches a corner
        for pts in ([[10, 10], [30, 10], [30, 30], [10, 30]],      # partial overlap
                    [[5, 5], [15, 5], [15, 15], [5, 15]],          # fully inside
                    [[0, 0], [20, 0], [20, 20], [0, 20]],          # identical
                    [[-5, 8], [45, 8], [45, 12], [-5, 12]]):       # a strip straight through
            r = make(pts)
            self.assertEqual(r.status_code, 400, pts)
            self.assertIn('overlap', r.json()['error'])
        r = self.typed('rooms', self.room.id, {'points': [[0, 0], [25, 0], [25, 20], [0, 20]]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Room.objects.get(pk=self.room.id).points, [[0, 0], [20, 0], [20, 20], [0, 20]])
        # an L-shaped room wrapped around another is fine
        self.assertEqual(make([[0, 20], [20, 20], [20, 30], [10, 30], [10, 40], [0, 40]]).status_code, 201)
        self.assertEqual(make([[10, 30], [20, 30], [20, 40], [10, 40]]).status_code, 201)

    def test_a_wall_between_rooms_moves_for_all_of_them_or_none(self):
        other = Room.objects.create(floor=self.floor, number='23', points=[[20, 0], [40, 0], [40, 20], [20, 20]])
        third = Room.objects.create(floor=self.floor, number='24', points=[[40, 0], [60, 0], [60, 20], [40, 20]])
        outline = lambda room: Room.objects.get(pk=room.pk).points
        move = lambda to, also=None: self.send('post', f'/api/floors/{self.floor.id}/changes/', {'rooms': {
            self.room.id: [[0, 0], [to, 0], [to, 20], [0, 20]], other.id: [[to, 0], [40, 0], [40, 20], [to, 20]], **(also or {})}})
        # The wall they share goes five feet into the second room. Saved one at a time, the first would be refused
        # for overlapping the second as it still stood; together they are judged as they will both stand.
        r = move(25)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {})          # (nothing to say besides: the map fetches its floor again after a Save)
        self.assertEqual((outline(self.room), outline(other)), ([[0, 0], [25, 0], [25, 20], [0, 20]], [[25, 0], [40, 0], [40, 20], [25, 20]]))
        # One of them would end up over a third room: neither is changed.
        r = move(22, {third.id: [[30, 0], [60, 0], [60, 20], [30, 20]]})
        self.assertEqual(r.status_code, 400)
        self.assertIn('overlap', r.json()['error'])
        self.assertEqual((outline(self.room), outline(third)), ([[0, 0], [25, 0], [25, 20], [0, 20]], [[40, 0], [60, 0], [60, 20], [40, 20]]))
        # Things on the floor are then in the room they now stand in; a room that is gone is passed over.
        ap = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', x=22, y=5)
        self.assertEqual(move(21, {999999: [[90, 0], [95, 0], [95, 5], [90, 5]]}).status_code, 200)
        self.assertEqual(Device.objects.get(pk=ap.pk).room, other)
        # Not for a view-only login, and not with something other than outlines.
        self.assertEqual(self.send('post', f'/api/floors/{self.floor.id}/changes/', {'rooms': [[0, 0]]}).status_code, 400)
        self.assertEqual(self.send('post', f'/api/floors/{self.floor.id}/changes/', {'rooms': {self.room.id: 'here'}}).status_code, 400)
        self.client.force_login(self.viewer)
        self.assertEqual(move(20).status_code, 403)
        self.assertEqual(outline(self.room), [[0, 0], [21, 0], [21, 20], [0, 20]])

    def test_room_corners_snap_to_half_feet(self):
        r = self.send('post', '/api/rooms/', {'floor': self.floor.id, 'points': [[60.24, 0.26], [70.8, 0], [70.76, 9.9], [60, 10.2]]})
        self.assertEqual(r.json()['points'], [[60.0, 0.5], [71.0, 0.0], [71.0, 10.0], [60.0, 10.0]])


class ConnectionTests(Base):
    def test_a_new_device_on_wifi_starts_with_its_address_assigned_automatically(self):
        self.client.force_login(self.it)
        def placed(name, starts, web='', **said):
            kind = DeviceType.objects.create(name=name, default_connection=starts, web=web)
            made = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': kind.id, 'name': name, 'x': 5, 'y': 5, **said}).json()
            return made['connection'], made['dhcp']
        self.assertEqual(placed('Laptop on Wi-Fi', 'wifi'), ('wifi', True))
        self.assertEqual(placed('Printer on Wi-Fi', 'wifi', 'http'), ('wifi', False))            # (its type links to its address: one to be kept)
        self.assertEqual(placed('Desk phone', 'wired'), ('wired', False))
        self.assertEqual(placed('Tablet on Wi-Fi', 'wifi', dhcp=False), ('wifi', False))         # (said, it is as said)
        self.assertEqual(placed('Sensor', 'wifi', connection='wired'), ('wired', False))

    def test_wifi_and_offline_devices(self):
        self.client.force_login(self.it)
        tv_type = DeviceType.objects.create(name='Apple TV', default_connection='wifi')
        tv = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': tv_type.id, 'name': 'TV-22', 'x': 5, 'y': 5}).json()
        self.assertEqual((tv['connection'], tv['traced']), ('wifi', True))       # starts on Wi-Fi; no cable to trace
        url = f'/api/devices/{tv["id"]}/'
        self.assertEqual(self.send('patch', url, {'dhcp': True}).json()['dhcp'], True)
        self.assertIn(b'Wi-Fi,DHCP', self.client.get('/inventory/?export=csv').content)

        # This one turns out to be on a cable: wire it, then flip it back and the port is freed again.
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=3, y=2)
        wired = self.send('patch', url, {'connection': 'wired', 'wiring': {'switch': switch.id, 'port': '4'}}).json()
        self.assertEqual((wired['traced'], wired['wiring']['uplink']['port']), (True, '4'))
        back = self.send('patch', url, {'connection': 'wifi'}).json()
        self.assertIsNone(back['wiring']['uplink'])
        self.assertEqual(SwitchPort.objects.get(switch=switch, name='4').connected_devices(), [])
        self.assertEqual(self.send('patch', url, {'connection': 'carrier pigeon'}).status_code, 400)


class CableFollowTests(Base):
    def test_cables_stretch_when_either_end_is_moved(self):
        self.client.force_login(self.it)
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=18, y=2)
        # AP at (4, 10): right along y=10 to x=18, then down to the switch.
        ap = Device.objects.create(floor=self.floor, type=self.ap, name='AP-1', x=4, y=10, route=[[18, 10], [18, 2]])
        route = lambda: Device.objects.get(pk=ap.pk).route

        self.send('patch', f'/api/devices/{ap.id}/', {'x': 6, 'y': 14})       # move the AP: its run follows it up
        self.assertEqual(route(), [[18, 14], [18, 2]])
        self.send('patch', f'/api/devices/{switch.id}/', {'x': 12, 'y': 4})   # move the switch: the far end follows
        self.assertEqual(route(), [[12, 14], [12, 4]])

        # A cable that goes straight to its target gets a corner when the target moves out of line.
        Device.objects.filter(pk=ap.pk).update(x=2, y=4, route=[[12, 4]])
        self.send('patch', f'/api/devices/{switch.id}/', {'x': 12, 'y': 8})
        self.assertEqual(route(), [[12, 4], [12, 8]])

        # A freeform stretch is left as drawn; only its end moves.
        Device.objects.filter(pk=ap.pk).update(x=2, y=2, route=[[7, 5], [12, 8]])
        self.send('patch', f'/api/devices/{switch.id}/', {'x': 15, 'y': 8})
        self.assertEqual(route(), [[7, 5], [15, 8]])

        # A cable with as many points as one may have is not given more by something moving (it could then never be saved again).
        # (Its last stretch runs level into the switch; the switch moving out of line would add a corner to it.)
        zigzag = [[2.2 + (i % 2) * 0.5, 2.1 + i * 0.03] for i in range(498)] + [[10, 8], [15, 8]]
        Device.objects.filter(pk=ap.pk).update(x=2, y=2, route=zigzag)
        self.send('patch', f'/api/devices/{switch.id}/', {'x': 15, 'y': 12})
        self.assertEqual((len(route()), route()[-1]), (500, [15, 12]))
        self.assertEqual(self.send('patch', f'/api/devices/{ap.id}/', {'notes': 'still saves'}).status_code, 200)
        Device.objects.filter(pk=ap.pk).update(x=4, y=14, route=[[18, 14], [18, 2]])
        self.send('patch', f'/api/devices/{switch.id}/', {'x': 12, 'y': 4})

        # Undo puts back a place and the cables as they were, exactly: nothing is fitted again on the way.
        r = self.send('post', f'/api/floors/{self.floor.id}/changes/', {
            'devices': {switch.id: {'x': 18, 'y': 2}, ap.id: {'x': 4, 'y': 10, 'route': [[18, 10], [18, 2]], 'aim': None}}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(route(), [[18, 10], [18, 2]])
        self.assertEqual(list(Device.objects.filter(pk__in=[switch.pk, ap.pk]).order_by('name').values_list('x', 'y')), [(4.0, 10.0), (18.0, 2.0)])
        refused = self.send('post', f'/api/floors/{self.floor.id}/changes/', {'devices': {switch.id: {'x': 12, 'y': 4}, ap.id: {'x': 'left'}}})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(Device.objects.get(pk=switch.pk).x, 18)             # all of it or none

        # A jack's own cable follows the jack too.
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 4, 'y': 16}).json()
        self.send('post', f'/api/floors/{self.floor.id}/changes/', {'jacks': {jack['id']: {'route': [[15, 16], [15, 8]]}}})
        self.tried({'jack': jack['id'], 'x': 4, 'y': 18})
        self.assertEqual(Drop.objects.get(pk=jack['id']).route, [[15, 18], [15, 8]])
        self.send('post', f'/api/floors/{self.floor.id}/changes/', {'jacks': {jack['id']: {'x': 4, 'y': 16, 'route': [[15, 16], [15, 8]]}}})
        self.assertEqual(list(Drop.objects.filter(pk=jack['id']).values_list('x', 'y', 'route')), [(4.0, 16.0, [[15, 16], [15, 8]])])
        self.assertEqual(self.send('post', f'/api/floors/{self.floor.id}/changes/', {'jacks': {jack['id']: {'x': 9e9}}}).status_code, 400)


class PlateTests(Base):
    def test_jack_labels_repeat_between_rooms_and_plates_share_a_spot(self):
        self.client.force_login(self.it)
        other = Room.objects.create(floor=self.floor, number='24', name='Class', points=[[20, 0], [40, 0], [40, 20], [20, 20]])
        a1 = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 5, 'y': 5}).json()
        a2 = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 25, 'y': 5}).json()
        self.assertEqual((a1['label'], a2['label']), ('A', 'A'))                    # an "A" in each room
        # A second jack on the same plate: same spot, next letter, same cable path.
        save = lambda **places: self.send('post', f'/api/floors/{self.floor.id}/changes/', places)         # the map's Save: where things stand and run
        save(jacks={a1['id']: {'route': [[5, 18], [2, 18]]}})
        b = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 5, 'y': 5, 'route': [[5, 18], [2, 18]]}).json()
        self.assertEqual((b['label'], b['x'], b['y'], b['route']), ('B', 5, 5, [[5, 18], [2, 18]]))
        self.assertEqual(self.typed('jacks', b['id'], {'label': 'A'}).status_code, 400)   # not twice in one room
        # A device picks "A" and gets the one in its own room.
        pc = Device.objects.create(floor=self.floor, room=other, type=self.ap, name='PC-24', x=30, y=10)
        got = self.send('patch', f'/api/devices/{pc.id}/', {'wiring': {'jack': 'A'}}).json()
        self.assertEqual(got['wiring']['jack_id'], a2['id'])

        # One cable path for the whole plate: the map redraws it on every jack of the plate, the notes typed for it on
        # one of them go to all, and a jack added later picks the path up by itself.
        save(jacks={a1['id']: {'route': [[5, 12], [2, 12]]}, b['id']: {'route': [[5, 12], [2, 12]]}})
        self.typed('jacks', b['id'], {'route_notes': 'above the ceiling'})
        self.assertEqual((Drop.objects.get(pk=a1['id']).route, Drop.objects.get(pk=a1['id']).route_notes), ([[5, 12], [2, 12]], 'above the ceiling'))
        c = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 5, 'y': 5}).json()
        self.assertEqual((c['label'], c['route'], c['route_notes']), ('C', [[5, 12], [2, 12]], 'above the ceiling'))


    def test_a_wall_plate_moves_whole_or_not_at_all(self):
        self.client.force_login(self.it)
        hall = Room.objects.create(floor=self.floor, number='H', kind='hallway', points=[[20, 0], [30, 0], [30, 20], [20, 20]])
        make = lambda x, y, label: self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': x, 'y': y, 'label': label}).json()['id']
        a, b = make(4, 4, 'A'), make(4, 4, 'B')
        make(24, 4, 'B')                                  # the hall already has a jack B
        places = lambda: sorted(Drop.objects.filter(pk__in=[a, b]).values_list('label', 'x', 'y', 'room__number'))
        # Dragged into the hall (looked at first, as the map does): B would be the second of that name there, so A does not go either.
        r = self.tried({'jack': a, 'x': 26, 'y': 10})
        self.assertEqual(r.status_code, 400)
        self.assertIn('already exists', r.json()['error'])
        self.assertEqual(places(), [('A', 4.0, 4.0, '22'), ('B', 4.0, 4.0, '22')])
        # Elsewhere in its own room: both go, and are saved there.
        self.assertEqual(self.tried({'jack': a, 'x': 10, 'y': 12}).status_code, 200)
        self.assertEqual(places(), [('A', 10.0, 12.0, '22'), ('B', 10.0, 12.0, '22')])
        self.assertEqual(hall.drops.count(), 1)

    def test_a_jack_says_which_floor_its_panel_is_on(self):
        self.client.force_login(self.it)
        upstairs = Floor.objects.create(building=self.floor.building, name='Second floor', level=2)
        panel = Device.objects.create(floor=upstairs, type=DeviceType.objects.create(name='Patch panel', role='panel'), name='PP-2', x=5, y=5)
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 4, 'y': 4}).json()
        self.typed('jacks', jack['id'], {'wiring': {'panel': panel.id, 'panel_port': '7', 'state': 'off'}})
        told = self.client.get(f'/api/jacks/{jack["id"]}/').json()
        self.assertEqual((told['panel_name'], told['panel_floor']), ('PP-2', upstairs.id))


class AutoRouteTests(Base):
    def test_cables_follow_the_hall_ceiling(self):
        Room.objects.create(floor=self.floor, name='Hall', kind='hallway', points=[[0, 20], [60, 20], [60, 29], [0, 29]])
        far = Room.objects.create(floor=self.floor, number='30', points=[[40, 0], [60, 0], [60, 20], [40, 20]])
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Switch', x=10, y=10)
        ap = Device.objects.create(floor=self.floor, room=far, type=self.ap, name='AP', x=50, y=5)
        near = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Near', x=4, y=6)
        url = f'/api/floors/{self.floor.id}/try/'
        self.client.force_login(self.viewer)
        self.assertEqual(self.send('post', url, {'then': {'autoroute': {}}}).status_code, 403)
        self.client.force_login(self.it)
        # Asked for as the map asks, the routes come back and nothing is saved until Save.
        ahead = self.send('post', url, {'then': {'autoroute': {}}}).json()
        self.assertEqual((ahead['drawn'], sum(1 for d in ahead['floor']['devices'] if d['route']), Device.objects.exclude(route=[]).count()), (2, 2, 0))
        # Nothing is recorded about where they go, so both run to the only closet there is.
        self.assertEqual(self.auto_route(), {'drawn': 2, 'guessed': 2, 'skipped': 0})
        ap.refresh_from_db(); near.refresh_from_db(); switch.refresh_from_db()
        self.assertEqual(ap.route, [[50, 21.5], [10, 21.5], [10, 10]])      # out to the hall, along its near side, in
        self.assertEqual((near.route, switch.route), ([[10, 6], [10, 10]], []))   # same room: straight there
        # Asking again leaves drawn cables alone; asking for one device redraws it.
        self.assertEqual(self.auto_route()['drawn'], 0)
        Device.objects.filter(pk=ap.pk).update(route=[[1, 1]])
        self.assertEqual(self.auto_route({'device': ap.id})['drawn'], 1)
        ap.refresh_from_db()
        self.assertEqual(ap.route[-1], [10, 10])

    def test_nobody_waits_on_the_working_out_and_what_moved_meanwhile_keeps_its_cable(self):
        """The paths are worked out between two looks at the floor, with nothing held: what is needed is read first,
        and the long part asks the database nothing. Something another save moved meanwhile keeps the cable it had."""
        from inventory import autoroute
        Room.objects.create(floor=self.floor, name='Hall', kind='hallway', points=[[0, 20], [60, 20], [60, 29], [0, 29]])
        far = Room.objects.create(floor=self.floor, number='30', points=[[40, 0], [60, 0], [60, 20], [40, 20]])
        Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Switch', x=10, y=10)
        ap = Device.objects.create(floor=self.floor, room=far, type=self.ap, name='AP', x=50, y=5)
        near = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Near', x=4, y=6)
        read = autoroute.survey(self.floor, autoroute.missing(self.floor))
        with self.assertNumQueries(0):
            found, counts = autoroute.work_out(*read)
        self.assertEqual(counts, {'drawn': 2, 'guessed': 2, 'skipped': 0})
        Device.objects.filter(pk=near.pk).update(x=5, y=7)                  # (someone else's save, between the two looks)
        autoroute.keep(found)
        ap.refresh_from_db(); near.refresh_from_db()
        self.assertEqual((ap.route, near.route), ([[50, 21.5], [10, 21.5], [10, 10]], []))
        # Asked for as the map asks: while the paths are worked out, no transaction of the request's own is open
        # (the test's own one is: as many are open then as before the request was made).
        from unittest import mock

        from django.db import connection
        open_then, real = [], autoroute.work_out
        self.client.force_login(self.it)
        with mock.patch.object(autoroute, 'work_out', side_effect=lambda *read: (open_then.append(len(connection.atomic_blocks)), real(*read))[1]):
            before = len(connection.atomic_blocks)
            self.assertEqual(self.send('post', f'/api/floors/{self.floor.id}/try/', {'then': {'autoroute': {}}}).status_code, 200)
        self.assertEqual(open_then, [before])

    def test_grounds_do_not_count_toward_how_large_a_floor_may_be(self):
        """A field drawn a long way out is no reason not to draw the building's cables: nothing is cabled across it."""
        Room.objects.create(floor=self.floor, name='Ball Fields', kind='outdoor', points=[[900, 900], [1500, 900], [1500, 1400], [900, 1400]])
        Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Switch', x=10, y=10)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Near', x=4, y=6)
        self.client.force_login(self.it)
        self.assertEqual(self.auto_route()['drawn'], 1)
        # A building that large is still refused, and the map is told why.
        Room.objects.create(floor=self.floor, name='Annex', points=[[1600, 900], [1620, 900], [1620, 920], [1600, 920]])
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Other', x=6, y=6)
        answer = self.send('post', f'/api/floors/{self.floor.id}/try/', {'then': {'autoroute': {}}})
        self.assertEqual(answer.status_code, 400)
        self.assertIn('too large an area', answer.json()['error'])


class EditSwitchTests(Base):
    def test_pages_are_for_looking_until_edit_is_switched_on(self):
        """Admins get a switch in the header on every page. Off, nothing that is there offers to be changed (adding
        needs no Edit: the Add menus stay); on, it does."""
        from inventory.models import Person, Product
        person, product = Person.objects.create(last_name='Bobson'), Product.objects.create(maker='Aruba', name='AP-515')
        self.client.force_login(self.it)
        pages = ['/people/', f'/people/{person.pk}/', '/inventory/', f'/inventory/models/{product.pk}/',
                 '/settings/buildings/', '/settings/types/', '/settings/', '/settings/server/', '/settings/backups/']
        self.client.cookies[cookie('editing')] = '0'
        from .forms import Form, Page
        for path in pages:
            page = self.client.get(path).content.decode()
            self.assertIn('id="editmode"', page, path)
            self.assertIn('id="savebtn"', page, path)                 # the header's Save and Undo, for every page
            drawn = Page(page)
            boxes = [box for node in drawn.root.all() if node.tag == 'form' and 'data-track' in node.attrs for box in Form(node, drawn).boxes]
            self.assertEqual([box.name for box in boxes if not (box.disabled or box.adds or box.type in ('hidden', 'file'))], [], path)       # (no box of anything there: what adds alone, and Add files)
        from unittest import mock

        from config import hosting
        with mock.patch.object(hosting, 'MODE', 'server'):                  # (as when started by the geneseeer command)
            page = self.client.get('/settings/server/').content.decode()
            for only_edit in ('value="restart"', 'value="stop"'):              # (what Edit alone can use is not drawn grayed, where a phone has no title to say why: the panel's note says what Edit is for)
                self.assertNotIn(only_edit, page)
            self.assertIn('<button type="button" class="link" data-edit-on>Turn on Edit</button> to change them, or to restart or shut down the server.', page)
            self.client.cookies[cookie('editing')] = '1'
            page = self.client.get('/settings/server/').content.decode()
            for there in ('value="restart" title="A restart takes a few seconds, and no work is lost"', 'value="stop" class="danger"'):
                self.assertIn(there, page)
            self.assertNotIn(' disabled', page.split('value="restart"')[1].split('>')[0] + page.split('value="stop"')[1].split('>')[0])
            self.client.cookies[cookie('editing')] = '0'
        self.assertContains(self.client.get('/settings/'), 'Editing is off')
        self.assertNotContains(self.client.get(f'/people/{person.pk}/'), f'p{person.pk}-last')
        self.assertContains(self.client.get('/'), 'id="editmode"')
        self.client.cookies[cookie('editing')] = '1'
        for path in pages:
            page = self.client.get(path).content.decode()
            self.assertIn('data-track', page, path)
            self.assertNotIn('<fieldset class="flow" disabled>', page, path)
            self.assertNotIn('Editing is off', page, path)
        self.assertContains(self.client.get('/'), 'id="editmode" checked')
        # The switch stands last in its group, after Undo and Save, so that it does not move when they come.
        bar = self.client.get('/people/').content.decode()
        self.assertLess(bar.index('id="undobtn"'), bar.index('id="savebtn"'))
        self.assertLess(bar.index('id="savebtn"'), bar.index('id="editmode"'))
        # A page drawn again because the switch was just turned on or off says so (Undo and Save slide out on it, or
        # back in), and says it of nothing else: a page come to by a link, or one for staff.
        drawn = lambda: 'switched ' in self.client.get('/people/').content.decode().split('<body class="')[1].split('"')[0]
        self.assertFalse(drawn())
        self.client.cookies[cookie('switched')] = '1'
        self.assertTrue(drawn())
        self.client.cookies[cookie('editing')] = '0'
        self.assertTrue(drawn())
        self.client.cookies[cookie('editing')] = '1'
        # (The bar says whether Undo and Save are out, as the page is drawn: they are while editing.)
        self.assertIn('class="topbar out"', self.client.get('/people/').content.decode())
        self.client.cookies[cookie('editing')] = '0'
        self.assertIn('class="topbar"', self.client.get('/people/').content.decode())
        self.client.cookies[cookie('editing')] = '1'
        # Staff have no switch, and the cookie alone gives them nothing.
        self.client.force_login(self.viewer)
        page = self.client.get(f'/people/{person.pk}/')
        self.assertNotContains(page, 'id="editmode"')
        self.assertNotContains(page, 'data-track')
        self.assertNotContains(page, 'id="savebtn"')
        self.assertFalse(drawn())


class ViewAndPhotoTests(Base):
    """What a camera sees, drawn as a cone, and a photo of the real thing on a room, a device or a wall jack."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.cam = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Camera', icon='camera', role='camera'),
                                         name='Hall camera', x=5, y=5)
        self.show_guests(self.cam.type)
        Building.objects.update(hidden=False)

    def test_a_room_can_be_marked_an_open_area_and_is_sent_as_one(self):
        """What a camera sees across is worked out on the map, from this: a room is as closed as any other until
        its box is ticked. Everyone who is shown the room is told, since it shapes what the map draws."""
        self.client.force_login(self.it)
        sent = lambda: next(r for r in self.client.get(f'/api/floors/{self.floor.id}/').json()['rooms'] if r['id'] == self.room.id)
        self.assertIs(sent()['open'], False)
        self.assertEqual(self.typed('rooms', self.room.id, {'open': True}).status_code, 200)
        self.assertIs(sent()['open'], True)
        self.assertIs(Room.objects.get(pk=self.room.id).open, True)
        self.assertEqual(self.typed('rooms', self.room.id, {'name': 'Kitchen'}).status_code, 200)        # (a save that says nothing of it leaves it)
        self.assertIs(sent()['open'], True)
        self.assertEqual(self.typed('rooms', self.room.id, {'open': 'perhaps'}).status_code, 400)
        self.client.force_login(self.viewer)
        self.assertIs(sent()['open'], True)
        self.assertEqual(self.typed('rooms', self.room.id, {'open': False}).status_code, 403)

    def test_a_camera_is_given_a_view_pointed_and_taken_off_again(self):
        url = f'/api/devices/{self.cam.id}/'
        self.assertEqual((self.cam.aim, self.cam.spread, self.cam.reach), (None, 60, 130))           # none to begin with, and where one starts from
        got = self.send('patch', url, {'aim': 405, 'spread': 70, 'reach': 40}).json()
        self.assertEqual((got['aim'], got['spread'], got['reach']), (45, 70, 40))               # a full turn too many is the same way
        for wrong in ({'spread': 400}, {'reach': 0}, {'aim': 'north'}):
            self.assertEqual(self.send('patch', url, wrong).status_code, 400)
        in_floor = lambda: next(d for d in self.client.get(f'/api/floors/{self.floor.id}/').json()['devices'] if d['id'] == self.cam.id)
        self.assertEqual(in_floor()['aim'], 45)
        from inventory import mapfile
        self.assertEqual(mapfile.dump_building(self.floor.building)['floors'][0]['devices'][0]['aim'], 45)      # it travels in a map file
        from inventory import access
        self.client.force_login(access.set_guest(True))                                         # what a camera can see is not a guest's business
        self.assertIsNone(in_floor()['aim'])
        self.client.force_login(self.it)
        self.assertIsNone(self.send('patch', url, {'aim': None}).json()['aim'])

    def test_a_photo_of_the_real_thing_is_kept_shown_and_taken_off(self):
        from inventory import access
        jack = Drop.objects.create(floor=self.floor, label='A', x=3, y=3)
        stamp = Device.objects.get(pk=self.cam.pk).updated
        urls = {}
        for what, thing in (('devices', self.cam), ('rooms', self.room), ('jacks', jack)):
            url = urls[what] = self.client.post(f'/api/photos/{what}/{thing.pk}/', {'photo': picture('as-found.png', (3000, 2000))}).json()['photo']
            self.assertRegex(url, r'^/media/photos/as-found-\w{7}\.webp$')
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(Device.objects.get(pk=self.cam.pk).updated, stamp)                     # a form open on the device is still current
        floor = self.client.get(f'/api/floors/{self.floor.id}/').json()
        self.assertTrue(floor['devices'][0]['photo'] and floor['rooms'][0]['photo'] and floor['jacks'][0]['photo'])
        from PIL import Image
        self.assertLessEqual(max(Image.open(Device.objects.get(pk=self.cam.pk).photo.path).size), 1600)
        self.assertEqual(self.client.post(f'/api/photos/devices/{self.cam.pk}/', {'photo': SimpleUploadedFile('x.png', b'not a picture')}).status_code, 400)
        self.client.force_login(self.viewer)                                                    # staff see it and change nothing
        self.assertEqual(self.client.delete(f'/api/photos/devices/{self.cam.pk}/').status_code, 403)
        # A photo is sent to those who are shown the thing itself, and photos: not the wall jacks of a login not shown
        # the wiring, nor a building or a type of device it is not shown.
        self.staff_may(wiring=False)
        self.assertEqual([self.client.get(urls[what]).status_code for what in ('devices', 'rooms', 'jacks')], [200, 200, 404])
        self.staff_may(wiring=True)
        self.assertEqual(self.client.get(urls['jacks']).status_code, 200)
        self.keep_from_staff(self.cam.type)
        self.assertEqual([self.client.get(urls[what]).status_code for what in ('devices', 'rooms')], [404, 200])
        Building.objects.update(hidden=True)
        self.assertEqual([self.client.get(urls[what]).status_code for what in ('devices', 'rooms', 'jacks')], [404, 404, 404])
        self.assertEqual(self.client.get('/media/photos/no-such-thing.webp').status_code, 404)
        self.staff_may(details=False, all_types=True)
        Building.objects.update(hidden=False)
        self.assertEqual([self.client.get(urls[what]).status_code for what in ('devices', 'rooms', 'jacks')], [404, 404, 404])      # (not shown photos)
        Building.objects.update(hidden=False)
        self.client.force_login(access.set_guest(True))                                         # guests get neither the photo nor word of it
        self.assertEqual([self.client.get(urls[what]).status_code for what in ('devices', 'rooms', 'jacks')], [404, 404, 404])
        floor = self.client.get(f'/api/floors/{self.floor.id}/').json()
        self.assertEqual((floor['devices'][0]['photo'], floor['rooms'][0]['photo']), ('', ''))
        self.client.force_login(self.it)
        path = Device.objects.get(pk=self.cam.pk).photo.path
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f'/api/photos/devices/{self.cam.pk}/').json(), {'photo': ''})
        self.assertFalse(Path(path).exists())


class SaveFromTheMapTests(Base):
    """Nothing done on the map is saved until Save, which sends what was typed and what was moved together."""
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.ap1 = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP 1', x=4, y=4)
        self.url = f'/api/floors/{self.floor.id}/'

    def test_a_floor_of_more_devices_than_the_database_takes_at_once_opens_and_saves(self):
        """The database takes only so many values in one question (32,766 in the binary's SQLite): a floor's devices are
        never named to it one by one, or a floor of more than half that many would not open. (The limit is lowered
        here, to try it with a few hundred.)"""
        import sqlite3

        from django.db import connection
        connection.ensure_connection()
        if not hasattr(connection.connection, 'setlimit'):
            self.skipTest('this Python (before 3.11) cannot lower the limit to try it')
        rack = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Rack', role='rack'), name='Rack', x=3, y=3)
        Device.objects.bulk_create(Device(floor=self.floor, room=self.room, type=self.ap, name=f'AP {n}', x=2, y=2) for n in range(300))
        held = Device.objects.create(floor=self.floor, type=self.ap, name='In the rack', x=3, y=3, holder=rack, slot=1)
        was = connection.connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 200)          # (once they are made: a row of a device is many values)
        self.addCleanup(connection.connection.setlimit, sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, was)
        for url in (self.url, f'/?floor={self.floor.pk}'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        saved = self.send('post', self.url + 'changes/', {'devices': {rack.pk: {'x': 5, 'y': 5}}})
        self.assertEqual(saved.status_code, 200, saved.content)
        held.refresh_from_db()
        self.assertEqual((held.x, held.y), (5, 5))

    def test_a_save_of_many_moves_writes_each_once_and_moves_their_stamps_on(self):
        """A map's Save of many moves asks the database one question of each thing, its writing: of each only what the
        Save says is checked (its floor, its type, its model and its room are not looked up again, nor its address
        asked of every other). Each one's stamp moves on, as any save's does: a form left open on one is refused."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        devices = Device.objects.bulk_create(Device(floor=self.floor, room=self.room, type=self.ap, name=f'AP {n}', x=1 + n % 15, y=2, ip=f'10.0.0.{n + 10}') for n in range(60))
        jacks = Drop.objects.bulk_create(Drop(floor=self.floor, room=self.room, label=f'J{n}', x=3, y=1 + n % 15) for n in range(20))
        stamps = {d['id']: d['stamp'] for d in self.client.get(self.url).json()['devices']}
        with CaptureQueriesContext(connection) as asked:
            saved = self.send('post', self.url + 'changes/', {'devices': {d.pk: {'x': 4, 'y': 3} for d in devices}, 'jacks': {j.pk: {'x': 5, 'y': 4} for j in jacks}})
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertLess(len(asked), 60 + 20 + 30)               # (a few besides, whatever the number: the floor, the login, what is read whole)
        now = {d['id']: d for d in self.client.get(self.url).json()['devices']}
        self.assertEqual({(now[d.pk]['x'], now[d.pk]['y']) for d in devices}, {(4, 3)})
        self.assertEqual({(j.x, j.y) for j in Drop.objects.filter(pk__in=[j.pk for j in jacks])}, {(5, 4)})
        self.assertFalse([d.pk for d in devices if now[d.pk]['stamp'] == stamps[d.pk]])
        refused = self.send('patch', f'/api/devices/{devices[0].pk}/', {'name': 'AP renamed', 'seen': stamps[devices[0].pk]})
        self.assertEqual(refused.status_code, 409)

    def test_what_stands_in_a_rooms_bounds_and_not_in_its_outline_is_put_in_the_room_it_stands_in(self):
        """Floor.settle tries a room's outline only on what stands within the room's bounds: an L-shaped room's bounds
        take in the corner it leaves out, and what stands there is in the room drawn in that corner, or in none."""
        ell = Room.objects.create(floor=self.floor, number='30', points=[[30, 0], [60, 0], [60, 10], [40, 10], [40, 30], [30, 30]])
        nook = Room.objects.create(floor=self.floor, number='31', points=[[45, 15], [55, 15], [55, 25], [45, 25]])
        put = lambda name, x, y: Device.objects.create(floor=self.floor, type=self.ap, name=name, x=x, y=y)
        things = {'in the L': put('in the L', 35, 25), 'in its arm': put('in its arm', 55, 5), 'in the nook': put('in the nook', 50, 20),
                  'in the corner, in nothing': put('in the corner, in nothing', 58, 28), 'in the Lab': put('in the Lab', 10, 10), 'out': put('out', 80, 80)}
        jack = Drop.objects.create(floor=self.floor, label='A', x=50, y=24)
        self.floor.settle()
        rooms = {name: Device.objects.get(pk=d.pk).room_id for name, d in things.items()}
        self.assertEqual(rooms, {'in the L': ell.pk, 'in its arm': ell.pk, 'in the nook': nook.pk, 'in the corner, in nothing': None,
                                 'in the Lab': self.room.pk, 'out': None})
        self.assertEqual(Drop.objects.get(pk=jack.pk).room_id, nook.pk)

    def test_a_look_ahead_saves_nothing_and_a_refused_one_says_why(self):
        ahead = self.send('post', self.url + 'try/', {'then': {'device': self.ap1.id, 'x': 30, 'y': 5}})
        moved = next(d for d in ahead.json()['floor']['devices'] if d['id'] == self.ap1.id)
        self.assertEqual(((moved['x'], moved['y'], moved['room']), Device.objects.get(pk=self.ap1.pk).x), ((30, 5, None), 4))       # out of its room, in the answer only
        Room.objects.create(floor=self.floor, number='23', points=[[20, 0], [40, 0], [40, 20], [20, 20]])
        over = self.send('post', self.url + 'try/', {'then': {'rooms': {self.room.id: [[0, 0], [30, 0], [30, 20], [0, 20]]}}})
        self.assertEqual((over.status_code, 'overlap' in over.json()['error']), (400, True))
        fits = self.send('post', self.url + 'try/', {'then': {'rooms': {self.room.id: [[0, 0], [19.8, 0], [19.8, 20], [0, 20]]}}})
        self.assertEqual(next(r for r in fits.json()['floor']['rooms'] if r['id'] == self.room.id)['points'][1], [20, 0])        # snapped to the grid, as a save would
        self.assertEqual(Room.objects.get(pk=self.room.pk).points[1], [20, 0])

    def test_the_scripts_that_save_as_the_map_does_send_what_its_save_sends(self):
        """What a map's Save sends of where each kind of thing stands and runs is map.js's SENT. The scripted visitor
        (testing/visitor.py, which walk.py saves the map with) and these tests' own helpers send the same, and the server
        sets the same (PLACE): none of them leaves out what the map sends, a device's place in a rack or a stack."""
        import importlib.util
        import json
        import re
        from inventory import map_page
        from .base import SENT
        root = Path(__file__).resolve().parents[2]
        said = re.search(r'const SENT = (\{.*?\});', (root / 'inventory/static/inventory/map.js').read_text()).group(1)
        sent = json.loads(re.sub(r'(\w+):', r'"\1":', said).replace("'", '"'))
        spec = importlib.util.spec_from_file_location('visitor', root / 'testing' / 'visitor.py')
        visitor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(visitor)
        self.assertEqual(visitor.SENT, sent)
        self.assertEqual(SENT, sent)
        self.assertEqual({kind: set(fields) for kind, fields in map_page.PLACE.items()}, {kind: set(fields) for kind, fields in sent.items()})
        # (and differing, the visitor's, sends a device put in a rack: its holder and its unit)
        rack = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Rack', role='rack'), name='Rack 1', x=5, y=5)
        saved = self.client.get(self.url).json()
        now = json.loads(json.dumps(saved))
        next(d for d in now['devices'] if d['id'] == self.ap1.id).update(holder=rack.id, slot=3)
        self.assertEqual(visitor.differing(saved, now)['devices'], {str(self.ap1.id): {'holder': rack.id, 'slot': 3}})

    def test_what_someone_else_saved_since_is_never_sent_back_as_this_pages_change(self):
        """A page drawn before someone else's save takes that save in with its next look ahead. The look says which things
        its own changes come to (mine); everything else in its answer is as it is saved, and the map takes it so. Its Save
        then sends its own changes and nobody else's: what the other saved later stands."""
        ap2 = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP 2', x=10, y=10)
        cam = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Camera', role='camera'), name='CAM 1', x=2, y=2, aim=0, reach=30)
        hall = Room.objects.create(floor=self.floor, number='H', points=[[30, 0], [50, 0], [50, 10], [30, 10]])
        save = lambda **places: self.send('post', self.url + 'changes/', places)
        page = self.client.get(self.url).json()                             # this page, drawn now
        # Someone else moves AP 2, reshapes the hall, draws a cable and aims the camera, and saves.
        theirs = {'devices': {ap2.id: {'x': 11, 'y': 11, 'route': [[11, 11], [11, 3]]}, cam.id: {'aim': 90}}, 'rooms': {hall.id: [[30, 0], [49, 0], [49, 10], [30, 10]]}}
        self.assertEqual(save(**theirs).status_code, 200)
        # This page drags AP 1. The answer holds their work, and says that only AP 1 is this page's own.
        ahead = self.send('post', self.url + 'try/', {'pending': differing(page, page), 'then': {'device': self.ap1.id, 'x': 6, 'y': 6}}).json()
        self.assertEqual(ahead['mine'], {'rooms': [], 'devices': [self.ap1.id], 'jacks': [], 'cables': []})
        self.assertEqual(next((d['x'], d['route']) for d in ahead['floor']['devices'] if d['id'] == ap2.id), (11, [[11, 11], [11, 3]]))
        held = taken_in(page, ahead)                                        # (what the map now holds as saved)
        mine = differing(held, ahead['floor'])
        self.assertEqual(mine, {'rooms': {}, 'devices': {self.ap1.id: {'x': 6, 'y': 6}}, 'jacks': {}, 'cables': {}})
        # They go on: AP 2 again, the hall again, the cable, the camera. Then this page saves.
        again = {'devices': {ap2.id: {'x': 12, 'y': 12, 'route': [[12, 12], [12, 3]]}, cam.id: {'aim': 180}}, 'rooms': {hall.id: [[30, 0], [48, 0], [48, 10], [30, 10]]}}
        self.assertEqual(save(**again).status_code, 200)
        self.assertEqual(save(**mine, seen=seen_of(held, mine)).status_code, 200)
        ap2.refresh_from_db(), cam.refresh_from_db(), hall.refresh_from_db(), self.ap1.refresh_from_db()
        self.assertEqual(((ap2.x, ap2.y, ap2.route), cam.aim, hall.points[1], (self.ap1.x, self.ap1.y)), ((12, 12, [[12, 12], [12, 3]]), 180, [48, 0], (6, 6)))
        # What this page had moved and not saved is its own in every later look, with whatever follows from it; a look
        # that changes nothing has nothing of its own.
        ahead = self.send('post', self.url + 'try/', {'pending': {'devices': {ap2.id: {'x': 14, 'y': 14}}}, 'then': {'device': cam.id, 'x': 3, 'y': 3}}).json()
        self.assertEqual(sorted(ahead['mine']['devices']), sorted([ap2.id, cam.id]))
        still = self.send('post', self.url + 'try/', {'pending': {}, 'then': {'device': cam.id, 'x': cam.x, 'y': cam.y}}).json()
        self.assertEqual(still['mine'], {'rooms': [], 'devices': [], 'jacks': [], 'cables': []})

    def test_what_was_typed_stands_where_the_map_had_the_same_thing_another_way(self):
        """A room dragged and then given a size by typing, a camera aimed by its handle and then by a typed
        direction: Save sends both, and what was typed is what is kept. A cable given another end in the form
        does not get back the path drawn to its old one."""
        typed_shape, dragged_shape = [[0, 0], [14, 0], [14, 20], [0, 20]], [[0, 0], [18, 0], [18, 20], [0, 20]]
        sent = {'rooms': {self.room.id: dragged_shape}, 'typed': {'kind': 'rooms', 'id': self.room.id, 'data': {'points': typed_shape, 'measured': True}}}
        self.assertEqual(self.send('post', self.url + 'changes/', sent).status_code, 200)
        room = Room.objects.get(pk=self.room.pk)
        self.assertEqual((room.points, room.measured), (typed_shape, True))
        cam = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Camera', role='camera'), name='CAM 1', x=2, y=2, aim=0, reach=30)
        sent = {'devices': {cam.id: {'aim': 10, 'reach': 44, 'x': 3}}, 'typed': {'kind': 'devices', 'id': cam.id, 'data': {'aim': 200}}}
        self.assertEqual(self.send('post', self.url + 'changes/', sent).status_code, 200)
        cam.refresh_from_db()
        self.assertEqual((cam.aim, cam.reach, cam.x), (200, 44, 3))                 # the typed direction; the dragged reach and place, which nothing typed spoke of
        screen = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Screen', x=6, y=6)
        other = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Other screen', x=8, y=8)
        self.send('patch', f'/api/devices/{cam.id}/', {'cables': [{'kind': 'hdmi', 'to_device': screen.id}]})
        cable = cam.cables.get()
        sent = {'cables': {cable.id: {'route': [[3, 2], [6, 2], [6, 6]]}},
                'typed': {'kind': 'devices', 'id': cam.id, 'data': {'cables': [{'id': cable.id, 'kind': 'hdmi', 'to_device': other.id}]}}}
        self.assertEqual(self.send('post', self.url + 'changes/', sent).status_code, 200)
        cable.refresh_from_db()
        self.assertEqual((cable.to_device, cable.route), (other, []))               # it runs to the other screen now, and the path to the first is not put back
        sent = {'cables': {cable.id: {'route': [[3, 2], [8, 2], [8, 8]]}}, 'typed': {'kind': 'devices', 'id': cam.id, 'data': {'notes': 'by the door'}}}
        self.assertEqual(self.send('post', self.url + 'changes/', sent).status_code, 200)
        cable.refresh_from_db()
        self.assertEqual(cable.route, [[3, 2], [8, 2], [8, 8]])                     # (a path drawn for a cable whose ends were left alone is kept)

    def test_a_save_refused_after_what_was_typed_says_nothing_of_it_in_the_log(self):
        sent = {'typed': {'kind': 'devices', 'id': self.ap1.id, 'data': {'notes': 'above the door'}}, 'rooms': {self.room.id: [[0, 0], [1, 1]]}}
        with self.assertNoLogs('geneseeer.change', 'INFO'), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.send('post', self.url + 'changes/', sent).status_code, 400)
        self.assertEqual(Device.objects.get(pk=self.ap1.pk).notes, '')

    def test_a_thing_moved_here_and_saved_by_someone_else_since_refuses_the_whole_save(self):
        """A map's Save says which saved version it last saw of each thing it moves. One that someone else has saved since
        is theirs: the Save is refused, all of it, naming it and saying which things, never put over their work in silence.
        A device, a room's outline, a wall jack, a cable's route, a camera's aim and a place in a rack alike."""
        rack = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Rack', role='rack'), name='Rack A', x=15, y=15)
        cam = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Camera', role='camera'), name='CAM 1', x=2, y=2, aim=0, reach=30)
        screen = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Screen', x=6, y=6)
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 2, 'y': 12, 'label': 'A'}).json()
        self.send('patch', f'/api/devices/{cam.id}/', {'cables': [{'kind': 'hdmi', 'to_device': screen.id}]})
        cable = cam.cables.get()
        save = lambda **sent: self.send('post', self.url + 'changes/', sent)
        cases = [('devices', self.ap1.id, {'x': 9, 'y': 9}, {'x': 7, 'y': 7}, '"AP 1"'),                          # a drag
                 ('rooms', self.room.id, [[0, 0], [20, 0], [20, 19], [0, 19]], [[0, 0], [20, 0], [20, 18], [0, 18]], '"22 – Lab"'),      # an outline
                 ('jacks', jack['id'], {'x': 3, 'y': 12}, {'x': 4, 'y': 12}, '"Jack A"'),
                 ('cables', cable.id, {'route': [[2, 2], [6, 2], [6, 6]]}, {'route': [[2, 2], [2, 6], [6, 6]]}, '"A cable of CAM 1"'),      # a route
                 ('devices', cam.id, {'aim': 90}, {'aim': 270}, '"CAM 1"'),                                         # a camera's aim
                 ('devices', screen.id, {'holder': rack.id, 'slot': 3, 'x': 15, 'y': 15}, {'holder': rack.id, 'slot': 7, 'x': 15, 'y': 15}, '"Screen"')]       # a place in a rack
        for kind, pk, theirs, mine, named in cases:
            page = self.client.get(self.url).json()                         # this page, drawn now
            self.assertEqual(save(**{kind: {pk: theirs}}).status_code, 200, (kind, pk))          # someone else saves it
            stood = self.client.get(self.url).json()
            sent = {kind: {pk: mine}, 'devices': {**({pk: mine} if kind == 'devices' else {}), **({} if pk == self.ap1.id else {self.ap1.id: {'y': 1}})}}
            refused = save(**sent, seen=seen_of(page, sent))
            self.assertEqual((refused.status_code, refused.json().get('theirs')), (409, {kind: [pk]}), (kind, refused.content))
            self.assertIn(f'{named} was changed by someone else', refused.json()['error'])
            self.assertEqual(self.client.get(self.url).json(), stood, kind)                      # nothing of the Save was kept, the other move with it
            self.assertEqual(save(**sent, seen=seen_of(stood, sent)).status_code, 200, kind)      # from a page that has seen their version, it is saved
        # Two of them at once are both named. A save that says nothing of what it saw (a script's) is let through.
        page = self.client.get(self.url).json()
        self.assertEqual(save(devices={self.ap1.id: {'x': 1}, cam.id: {'x': 1}}).status_code, 200)
        sent = {'devices': {self.ap1.id: {'x': 2}, cam.id: {'x': 2}}}
        both = save(**sent, seen=seen_of(page, sent))
        self.assertEqual((both.status_code, sorted(both.json()['theirs']['devices'])), (409, sorted([self.ap1.id, cam.id])))
        self.assertIn('and 1 more were changed by someone else', both.json()['error'])
        self.assertEqual(save(**sent).status_code, 200)

    def test_what_a_login_was_sent_blank_is_not_taken_for_someone_elses_change(self):
        """A login not shown some gear is sent blank what would lead to it (map_page.as_told, access.hide_jack_ends): a
        device's route where its cable ends at a switch it is not shown, what a device is in and where where that is not
        shown it, and a wall jack's route where it runs to that switch. Its page's Save says it saw them so, and is met
        as they were sent: saved, never refused as someone else's change. A move by someone else since still is."""
        from inventory.models import Role
        cart = DeviceType.objects.create(name='Cart', role='cart')
        port = SwitchPort.objects.create(switch=Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='SW 1', x=1, y=1, port_count=8), name='5')
        Device.objects.filter(pk=self.ap1.pk).update(connection='wired', switch_port=port, route=[[4, 4], [1, 4], [1, 1]])
        tv = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Display / TV'), name='TV 1', x=8, y=8)
        under = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Under the TV', x=8, y=8, holder=tv, place=1)
        loaners = Device.objects.create(floor=self.floor, room=self.room, type=cart, name='Loaners', x=12, y=12)
        jack = Drop.objects.create(floor=self.floor, room=self.room, label='J1', x=2, y=12, switch_port=port, route=[[2, 12], [1, 12], [1, 1]])
        _, mapper = self.role('Mapper', map='edit', wiring=True, all_types=False, hidden_buildings=True)
        Role.objects.get(accounts__user=mapper).types.set([self.ap, cart])
        self.client.force_login(mapper)
        page = self.client.get(self.url).json()
        told = {d['id']: d for d in page['devices']}
        self.assertEqual((told[self.ap1.pk]['route'], told[under.pk]['holder'], told[under.pk]['place'], page['jacks'][0]['route']), ([], None, None, []))
        save = lambda **moves: self.send('post', self.url + 'changes/', {**moves, 'seen': seen_of(page, moves)})
        for moves in ({'devices': {self.ap1.pk: {'x': 6, 'y': 4}}}, {'devices': {under.pk: {'holder': loaners.pk}}}, {'jacks': {jack.pk: {'x': 3, 'y': 12}}}):
            saved = save(**moves)
            self.assertEqual(saved.status_code, 200, (moves, saved.content))
        ap, under, jack = Device.objects.get(pk=self.ap1.pk), Device.objects.get(pk=under.pk), Drop.objects.get(pk=jack.pk)
        self.assertEqual(((ap.x, ap.y), bool(ap.route), (under.holder_id, under.place), (jack.x, jack.y), bool(jack.route)), ((6, 4), True, (loaners.pk, None), (3, 12), True))
        # Someone else's move since this page was drawn is met, as ever.
        page = self.client.get(self.url).json()
        self.client.force_login(self.it)
        self.assertEqual(self.send('post', self.url + 'changes/', {'devices': {self.ap1.pk: {'x': 7, 'y': 4}}}).status_code, 200)
        self.client.force_login(mapper)
        refused = save(devices={self.ap1.pk: {'x': 9, 'y': 4}})
        self.assertEqual((refused.status_code, refused.json().get('theirs')), (409, {'devices': [self.ap1.pk]}))

    def hidden_from(self, *types):
        """A login that edits the map and its wiring, shown every device type but these."""
        from inventory.models import Role
        _, login = self.role('Mapper', map='edit', wiring=True, all_types=False, hidden_buildings=True)
        Role.objects.get(accounts__user=login).types.set(DeviceType.objects.exclude(pk__in=[t.pk for t in types]))
        return login

    def dragged(self, then, seen_from=None):
        """A step on the map and its Save, as the map sends them (seen: as the page last took it, seen_from if given)."""
        saved = self.client.get(self.url).json()
        tried = self.send('post', self.url + 'try/', {'pending': {}, 'then': then})
        self.assertEqual(tried.status_code, 200, tried.content)
        sent = differing(saved, tried.json()['floor'])
        return self.send('post', self.url + 'changes/', {**sent, 'seen': seen_of(seen_from or saved, sent)})

    def as_an_admin(self, then):
        """What the same step comes to for a login shown everything: the floor its look ahead shows, nothing saved."""
        self.client.force_login(self.it)
        floor = self.send('post', self.url + 'try/', {'pending': {}, 'then': then}).json()['floor']
        return {kind: {o['id']: o for o in floor[kind]} for kind in ('devices', 'jacks')}

    def cabled_to_a_hidden_switch(self):
        """AP 1 and a wall jack, each with a route drawn to a switch, and a login not shown switches: both routes are
        sent it blank. Returns (that login, the jack)."""
        port = SwitchPort.objects.create(switch=Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='SW 1', x=1, y=1, port_count=8), name='5')
        Device.objects.filter(pk=self.ap1.pk).update(connection='wired', switch_port=port, route=[[4, 1], [1, 1]])
        return self.hidden_from(self.sw), Drop.objects.create(floor=self.floor, room=self.room, label='J1', x=2, y=12, switch_port=port, route=[[2, 1], [1, 1]])

    def test_what_a_login_drags_pulls_the_routes_it_is_not_sent_along_as_for_anyone(self):
        """What a login drags pulls routes it is not sent along as they are pulled for a login shown them, whose map
        sends them fitted: its Save fits them, a device's and a wall plate's."""
        mapper, jack = self.cabled_to_a_hidden_switch()
        for then, kind, pk in (({'device': self.ap1.pk, 'x': 6, 'y': 4}, 'devices', self.ap1.pk), ({'jack': jack.pk, 'x': 3, 'y': 12}, 'jacks', jack.pk)):
            fitted = self.as_an_admin(then)[kind][pk]['route']
            self.client.force_login(mapper)
            self.assertEqual(self.dragged(then).status_code, 200)
            self.assertEqual(((Device if kind == 'devices' else Drop).objects.get(pk=pk).route, fitted != [[4, 1], [1, 1]]), (fitted, True), kind)

    def test_someone_elses_redraw_of_a_route_a_login_is_not_sent_is_fitted_when_it_drags_and_kept(self):
        """Someone else redraws a route this login is sent blank; it then drags the device from a page drawn before
        that: their route stands, pulled along as it would be for anyone, not put back as it was."""
        mapper, _ = self.cabled_to_a_hidden_switch()
        self.client.force_login(mapper)
        page = self.client.get(self.url).json()
        self.client.force_login(self.it)
        redrawn = [[4, 2], [2, 2], [1, 1]]
        self.assertEqual(self.send('post', self.url + 'changes/', {'devices': {self.ap1.pk: {'route': redrawn}}}).status_code, 200)
        fitted = self.as_an_admin({'device': self.ap1.pk, 'x': 8, 'y': 4})['devices'][self.ap1.pk]['route']
        self.client.force_login(mapper)
        self.assertEqual(self.dragged({'device': self.ap1.pk, 'x': 8, 'y': 4}, seen_from=page).status_code, 200)
        self.assertEqual((Device.objects.get(pk=self.ap1.pk).route, fitted != redrawn, fitted[1:]), (fitted, True, redrawn[1:]))

    def test_a_route_a_login_is_not_sent_is_not_its_to_draw(self):
        """A route a login is sent blank is not its to draw: drawn on a page drawn before someone else's redraw, its
        Save lets it go, theirs stands, and the login is still sent it blank."""
        mapper, _ = self.cabled_to_a_hidden_switch()
        self.client.force_login(mapper)
        page = self.client.get(self.url).json()
        self.client.force_login(self.it)
        self.assertEqual(self.send('post', self.url + 'changes/', {'devices': {self.ap1.pk: {'route': [[8, 3], [1, 3], [1, 1]]}}}).status_code, 200)
        self.client.force_login(mapper)
        drawn = {'devices': {self.ap1.pk: {'route': [[9, 5], [9, 9]]}}}
        self.assertEqual(self.send('post', self.url + 'changes/', {**drawn, 'seen': seen_of(page, drawn)}).status_code, 200)
        self.assertEqual(Device.objects.get(pk=self.ap1.pk).route, [[8, 3], [1, 3], [1, 1]])
        self.assertEqual({d['id']: d for d in self.client.get(self.url).json()['devices']}[self.ap1.pk]['route'], [])

    def test_a_device_in_a_rack_a_login_is_not_shown_leaves_it_when_dragged_as_it_would_for_anyone(self):
        """In a rack a login is not shown, a device stands alone on its map: dragged away, it leaves the rack, as it does
        when a login shown the rack drags it."""
        rack = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Rack', role='rack'), name='Rack A', x=10, y=10)
        Device.objects.filter(pk=self.ap1.pk).update(holder=rack, slot=4, x=10, y=10)
        then = {'device': self.ap1.pk, 'x': 15, 'y': 10}
        theirs = self.as_an_admin(then)['devices'][self.ap1.pk]
        self.client.force_login(self.hidden_from(rack.type))
        told = {d['id']: d for d in self.client.get(self.url).json()['devices']}[self.ap1.pk]
        self.assertEqual((told['holder'], told['slot']), (None, None))
        self.assertEqual(self.dragged(then).status_code, 200)
        ap = Device.objects.get(pk=self.ap1.pk)
        self.assertEqual((ap.holder_id, ap.slot, ap.x, ap.y), (theirs['holder'], theirs['slot'], theirs['x'], theirs['y']))
        self.assertEqual((ap.holder_id, ap.x), (None, 15))

    def test_only_a_move_by_someone_else_refuses_a_move_saved_here(self):
        """What a Save sends of what it moves is where each thing stood as the page last took it as saved, and only a move
        of the same thing since meets it. Someone else renaming a device and writing its notes, setting the state of the
        switch port it is on, or basing someone in a room (each of which marks the thing as changed, for its forms) does
        not refuse this page's move of it, which is saved as it was made, their work kept beside it. A move of theirs does."""
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='SW 1', x=1, y=1)
        self.assertEqual(self.send('patch', f'/api/devices/{self.ap1.id}/', {'wiring': {'switch': switch.id, 'port': '5'}}).status_code, 200)
        save = lambda **sent: self.send('post', self.url + 'changes/', sent)
        mine = {'devices': {self.ap1.id: {'x': 9, 'y': 9}}, 'rooms': {self.room.id: [[0, 0], [20, 0], [20, 19], [0, 19]]}}
        page = self.client.get(self.url).json()                             # this page, drawn now
        marks = (Device.objects.get(pk=self.ap1.pk).updated, Room.objects.get(pk=self.room.pk).updated)
        self.assertEqual(save(typed={'kind': 'devices', 'id': self.ap1.id, 'data': {'name': 'Lobby AP', 'notes': 'checked'}}).status_code, 200)
        self.assertEqual(self.send('patch', f'/api/ports/{SwitchPort.objects.get(switch=switch, name="5").pk}/', {'enabled': False}).status_code, 200)
        self.client.post('/people/', {'new-first': 'Sam', 'new-last': 'Lee', 'new-building': self.floor.building_id, 'new-room': '22 – Lab'}, HTTP_X_REQUESTED_WITH='fetch')
        now = (Device.objects.get(pk=self.ap1.pk).updated, Room.objects.get(pk=self.room.pk).updated)
        self.assertTrue(now[0] != marks[0] and now[1] != marks[1])          # (each marked as changed, for a form opened before)
        saved = save(**mine, seen=seen_of(page, mine))
        self.assertEqual(saved.status_code, 200, saved.content)
        ap, room = Device.objects.get(pk=self.ap1.pk), Room.objects.get(pk=self.room.pk)
        self.assertEqual(((ap.x, ap.y), ap.name, ap.notes, room.points[2], [p.name for p in room.people.all()]),
                         ((9, 9), 'Lobby AP', 'checked', [20, 19], ['Sam Lee']))
        # From that same picture of the floor, a move by someone else since is met, and named.
        self.assertEqual(save(devices={self.ap1.id: {'x': 11, 'y': 11}}).status_code, 200)
        moved = {'devices': {self.ap1.id: {'x': 12, 'y': 12}}}
        refused = save(**moved, seen=seen_of(page, moved))
        self.assertEqual((refused.status_code, refused.json().get('theirs')), (409, {'devices': [self.ap1.id]}))
        self.assertEqual(Device.objects.get(pk=self.ap1.pk).x, 11)

    def test_what_a_save_changes_itself_is_no_one_elses_change(self):
        """What a Save holds is judged against what the page saw before any of it is written: something typed that marks
        another thing as changed (a jack's wiring, for what is plugged into it), or the very thing that is also moved,
        does not refuse the Save's own moves."""
        panel = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Patch Panel', role='panel'), name='Panel 1', x=2, y=2)
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 2, 'y': 12, 'label': 'A'}).json()
        self.assertEqual(self.send('patch', f'/api/devices/{self.ap1.id}/', {'wiring': {'jack_id': jack['id']}}).status_code, 200)
        page = self.client.get(self.url).json()
        sent = {'devices': {self.ap1.id: {'x': 5, 'y': 5}}, 'jacks': {jack['id']: {'x': 3, 'y': 12}},
                'typed': {'kind': 'jacks', 'id': jack['id'], 'data': {'wiring': {'state': 'off', 'panel': panel.id, 'panel_port': '4'}, 'seen': page['jacks'][0]['stamp']}}}
        saved = self.send('post', self.url + 'changes/', {**sent, 'seen': seen_of(page, sent)})
        self.assertEqual(saved.status_code, 200, saved.content)
        self.ap1.refresh_from_db()
        self.assertEqual(((self.ap1.x, self.ap1.y), Drop.objects.get(pk=jack['id']).panel_port), ((5, 5), '4'))

    def test_a_move_of_something_deleted_meanwhile_is_said(self):
        """Moved on a page drawn before someone else deleted it, a thing is passed over by the Save, which says so rather
        than answering as if all of it had been saved; the rest is saved."""
        gone = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP 2', x=10, y=10)
        hall = Room.objects.create(floor=self.floor, number='H', points=[[30, 0], [50, 0], [50, 10], [30, 10]])
        page = self.client.get(self.url).json()
        self.assertEqual((self.client.delete(f'/api/devices/{gone.id}/').status_code, self.client.delete(f'/api/rooms/{hall.id}/').status_code), (200, 200))
        sent = {'devices': {gone.id: {'x': 11, 'y': 11}, self.ap1.id: {'x': 8, 'y': 8}}, 'rooms': {hall.id: [[30, 0], [49, 0], [49, 10], [30, 10]]}}
        saved = self.send('post', self.url + 'changes/', {**sent, 'seen': seen_of(page, sent)})
        self.assertEqual((saved.status_code, saved.json()['said']), (200, ['2 things you moved are no longer there: someone else deleted them, so those moves were not saved.']))
        self.assertEqual(Device.objects.get(pk=self.ap1.pk).x, 8)
        one = self.send('post', self.url + 'changes/', {'devices': {gone.id: {'x': 12, 'y': 12}}})
        self.assertEqual(one.json()['said'], ['1 thing you moved is no longer there: someone else deleted it, so that move was not saved.'])
        self.assertNotIn('said', self.send('post', self.url + 'changes/', {'devices': {self.ap1.id: {'x': 9}}}).json())

    def test_save_takes_what_was_typed_and_what_was_moved_together_or_neither(self):
        sent = {'devices': {self.ap1.id: {'x': 8, 'y': 9}}, 'typed': {'kind': 'devices', 'id': self.ap1.id, 'data': {'name': 'Lobby AP', 'notes': 'above the door'}}}
        with self.assertLogs('geneseeer', 'INFO') as noted, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.send('post', self.url + 'changes/', sent).status_code, 200)
        ap = Device.objects.get(pk=self.ap1.pk)
        self.assertEqual((ap.name, ap.notes, ap.x, ap.y), ('Lobby AP', 'above the door', 8, 9))
        self.assertIn('changed the device "Lobby AP" (name, notes)', noted.output[0])
        # What is typed is refused: nothing of the save is kept, the move included.
        bad = {'devices': {self.ap1.id: {'x': 1, 'y': 1}}, 'typed': {'kind': 'devices', 'id': self.ap1.id, 'data': {'ip': 'not an address'}}}
        self.assertEqual(self.send('post', self.url + 'changes/', bad).status_code, 400)
        self.assertEqual(Device.objects.get(pk=self.ap1.pk).x, 8)
        # A room and a jack are typed into the same way; someone else's change since is met as it is anywhere.
        room = self.send('post', self.url + 'changes/', {'typed': {'kind': 'rooms', 'id': self.room.id, 'data': {'name': 'Science lab'}}})
        self.assertEqual((room.status_code, Room.objects.get(pk=self.room.pk).name), (200, 'Science lab'))
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 2, 'y': 2}).json()
        self.assertEqual(self.send('post', self.url + 'changes/', {'typed': {'kind': 'jacks', 'id': jack['id'], 'data': {'label': 'A-12'}}}).status_code, 200)
        stale = self.send('post', self.url + 'changes/', {'typed': {'kind': 'rooms', 'id': self.room.id, 'data': {'name': 'Mine', 'seen': 'long ago'}}})
        self.assertEqual((stale.status_code, Room.objects.get(pk=self.room.pk).name), (409, 'Science lab'))
        self.client.force_login(self.viewer)
        self.assertEqual(self.send('post', self.url + 'changes/', {'typed': {'kind': 'rooms', 'id': self.room.id, 'data': {'name': 'Theirs'}}}).status_code, 403)
