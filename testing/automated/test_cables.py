"""Kinds of cable: a wall jack of any kind, and what else is plugged into a device besides its place on the network."""
import json

from django.core.files.uploadedfile import SimpleUploadedFile

from inventory.models import Building, Cable, Device, DeviceType, Drop, Room
from .base import Base


class CableTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        kind = lambda name, **more: DeviceType.objects.create(name=name, **more)
        put = lambda kind, name, x, y, **more: Device.objects.create(floor=self.floor, room=self.room, type=kind, name=name, x=x, y=y, **more)
        self.player = put(kind('Apple TV', default_connection='wifi'), 'Lab Apple TV', 4, 4, connection='wifi')
        self.projector = put(kind('Projector', default_connection='none'), 'Lab projector', 10, 10, connection='none')
        self.phone = put(kind('Phone', default_connection='none'), 'Lab phone', 16, 4, connection='none')
        self.block = put(kind('Phone Block', role='panel'), 'Phone block', 2, 18, port_count=24)
        self.system = put(kind('Phone System', role='switch'), 'Phone system', 4, 18)

    def cables(self, device, *rows):
        return self.send('patch', f'/api/devices/{device.id}/', {'cables': list(rows)})

    def detail(self, device):
        return self.client.get(f'/api/devices/{device.id}/').json()

    def floor_json(self):
        return self.client.get(f'/api/floors/{self.floor.id}/').json()

    def test_hdmi_from_a_player_to_its_projector_is_read_from_both_ends(self):
        r = self.cables(self.player, {'kind': 'hdmi', 'to_device': self.projector.id, 'notes': '  in the ceiling,  \r\nover the door '})
        self.assertEqual(r.status_code, 200, r.content)
        cable = Cable.objects.get()
        self.assertEqual(r.json()['cables'], [{'id': cable.id, 'kind': 'hdmi', 'notes': 'in the ceiling,\nover the door', 'drawn': False, 'to_device': self.projector.id,
                                               'to_jack': None, 'name': 'Lab projector', 'floor': self.floor.id, 'via': None}])
        self.assertEqual(self.detail(self.projector)['cables_in'], [{'id': cable.id, 'kind': 'hdmi', 'device': self.player.id, 'name': 'Lab Apple TV', 'floor': self.floor.id}])
        self.assertEqual(self.floor_json()['cables'], [{'id': cable.id, 'kind': 'hdmi', 'device': self.player.id, 'to_device': self.projector.id, 'to_jack': None, 'route': []}])
        # It is on the network by Wi-Fi all the same: the two are separate things.
        self.assertEqual((self.detail(self.player)['connection'], self.detail(self.player)['traced']), ('wifi', True))
        row = next(line for line in self.client.get('/inventory/?export=csv').content.decode().splitlines() if 'Lab Apple TV' in line)
        self.assertIn('HDMI to Lab projector', row)
        self.assertIn('Other cables', self.client.get('/inventory/?export=csv').content.decode().splitlines()[0])

    def test_a_phone_line_to_a_new_jack_is_traced_through_the_block(self):
        r = self.cables(self.phone, {'kind': 'phone', 'new_jack': ''})
        self.assertEqual(r.status_code, 200, r.content)
        jack = Drop.objects.get()
        self.assertEqual((jack.kind, jack.label, jack.room, (jack.x, jack.y), jack.state), ('phone', 'A', self.room, (18, 4), 'unknown'))     # beside the phone, lettered like any jack
        self.assertEqual((r.json()['cables'][0]['to_jack'], r.json()['cables'][0]['name']), (jack.id, 'A'))
        saved = self.typed('jacks', jack.id, {'wiring': {'state': 'on', 'panel': self.block.id, 'panel_port': '12', 'switch': self.system.id, 'port': '5'}})
        wired = self.client.get(f'/api/jacks/{jack.id}/').json()
        self.assertEqual((saved.status_code, wired['state'], wired['devices'][0]['name']), (200, 'on', 'Lab phone'))
        via = self.detail(self.phone)['cables'][0]['via']
        self.assertEqual((via['panel'], via['panel_port'], via['state'], via['uplink']['switch'], via['uplink']['port']), ('Phone block', '12', 'on', 'Phone system', '5'))
        # The block and the phone system each list the phone on its port, and their cables light with it.
        row = next(p for p in self.detail(self.block)['panel_ports'] if p['port'] == '12')
        self.assertEqual((row['jack'], [d['name'] for d in row['devices']], row['uplink']['port']), ('A', ['Lab phone'], '5'))
        port = self.detail(self.system)['ports'][0]
        self.assertEqual((port['port'], [(d['name'], d['by']) for d in port['devices']], port['jacks']), ('5', [('Lab phone', 'phone')], ['A']))
        self.assertEqual(sorted(port), ['devices', 'enabled', 'id', 'jacks', 'port', 'unknown', 'vlan'])          # (the jacks by name: the map reads no more of them in a port's row)
        # What lights with the phone system is the jack, and the phone's line into it: not the phone's own network
        # cable, which (if it had one) would go somewhere else.
        self.assertEqual((self.detail(self.system)['feeds'], self.detail(self.system)['feeds_jacks']), ([], [jack.id]))
        self.assertEqual([(d['name'], d['by']) for d in self.client.get(f'/api/jacks/{jack.id}/').json()['devices']], [('Lab phone', 'phone')])
        on_it = self.client.get(f'/inventory/?view=list&export=csv&switch={self.system.id}').content.decode()
        self.assertEqual((on_it.count('Lab phone'), 'Phone line to jack A' in on_it, len(on_it.splitlines())), (1, True, 2))        # the list of what is on the phone system
        # Not being on the network, the phone is nothing to trace there.
        self.assertTrue(self.detail(self.phone)['traced'])

    def test_a_cable_and_its_jack_are_of_one_kind_and_the_network_takes_a_network_jack(self):
        self.cables(self.phone, {'kind': 'phone', 'new_jack': 'P1'})
        jack = Drop.objects.get()
        self.assertContains(self.cables(self.player, {'kind': 'hdmi', 'to_jack': jack.id}), 'is not an HDMI jack', status_code=400)
        self.assertContains(self.send('patch', f'/api/devices/{self.player.id}/', {'connection': 'wired', 'wiring': {'jack_id': jack.id}}),
                            'is a Phone line jack', status_code=400)
        self.assertContains(self.send('patch', f'/api/devices/{self.player.id}/', {'connection': 'wired', 'wiring': {'jack': 'P1'}}), 'is a Phone line jack', status_code=400)
        # What kind a jack is cannot change under what is plugged into it.
        self.assertContains(self.typed('jacks', jack.id, {'kind': 'hdmi'}), 'has something plugged into it', status_code=400)
        self.typed('jacks', jack.id, {'wiring': {'state': 'on', 'panel': self.block.id, 'panel_port': '3', 'switch': self.system.id, 'port': '9'}})
        self.assertEqual(self.cables(self.phone).status_code, 200)
        saved = self.typed('jacks', jack.id, {'kind': 'hdmi'})
        now = self.client.get(f'/api/jacks/{jack.id}/').json()
        # ...and a panel port is no place for an HDMI run to end: where it ran is forgotten with its kind.
        self.assertEqual((saved.status_code, now['kind'], now['panel'], now['panel_port'], now['switch'], now['state']),
                         (200, 'hdmi', None, '', None, 'unknown'))
        self.assertEqual(self.typed('jacks', jack.id, {'kind': 'telegraph'}).status_code, 400)

    def test_lines_are_kept_changed_and_removed_as_the_form_lists_them(self):
        self.cables(self.player, {'kind': 'hdmi', 'to_device': self.projector.id}, {'kind': 'usb', 'to_device': self.phone.id})
        hdmi, usb = Cable.objects.order_by('id')
        Cable.objects.filter(pk=hdmi.pk).update(route=[[4, 10], [10, 10]])
        r = self.cables(self.player, {'id': hdmi.id, 'kind': 'hdmi', 'to_device': self.projector.id, 'notes': 'white cable'})
        self.assertEqual(r.status_code, 200, r.content)
        kept = Cable.objects.get()
        self.assertEqual((kept.pk, kept.notes, kept.route), (hdmi.pk, 'white cable', [[4, 10], [10, 10]]))        # the same cable, its path with it
        # Run somewhere else, the path drawn for it no longer leads there.
        self.cables(self.player, {'id': hdmi.id, 'kind': 'hdmi', 'to_device': self.phone.id})
        self.assertEqual(Cable.objects.get().route, [])
        for wrong, why in (([{'kind': 'hdmi', 'to_device': self.phone.id}] * 2, 'listed twice'), ([{'kind': 'hdmi', 'to_device': self.player.id}], 'cannot be connected to itself'),
                           ([{'kind': 'hdmi'}], 'Select what the HDMI cable connects to'), ([{'kind': 'network', 'to_device': self.phone.id}], 'not a valid choice'),
                           ([{'kind': 'hdmi', 'to_device': self.phone.id}] * 25, 'Bad request')):
            self.assertContains(self.cables(self.player, *wrong), why, status_code=400)
        self.assertContains(self.cables(self.phone, {'kind': 'hdmi', 'to_device': self.player.id}), 'already lists an HDMI cable', status_code=400)       # the same cable, from its other end
        self.assertEqual(self.cables(self.phone, {'kind': 'usb', 'to_device': self.player.id}).status_code, 200)             # (another kind is another cable)
        self.cables(self.phone)
        upstairs = Device.objects.create(floor=self.floor.building.floors.create(name='Second floor', level=2), type=self.ap, name='Upstairs', x=1, y=1)
        self.assertEqual(self.cables(self.player, {'kind': 'hdmi', 'to_device': upstairs.id}).status_code, 404)
        self.assertEqual([c.to_device for c in Cable.objects.all()], [self.phone])          # a refused save changed nothing
        # Either end going takes the cable with it.
        self.send('delete', f'/api/devices/{self.phone.id}/')
        self.assertFalse(Cable.objects.exists())

    def test_an_hdmi_plate_runs_to_a_device_and_is_on_once_it_is_known_which(self):
        plate = {'floor': self.floor.id, 'x': 12, 'y': 1, 'kind': 'hdmi', 'label': 'H1'}
        loose = self.send('post', '/api/jacks/', plate)
        self.assertEqual((loose.status_code, loose.json()['kind'], loose.json()['state']), (201, 'hdmi', 'unknown'))
        r = self.typed('jacks', loose.json()['id'], {'wiring': {'state': 'on', 'panel': self.projector.id, 'panel_port': 'HDMI 1', 'switch': self.system.id, 'port': '2'}})
        told = self.client.get(f'/api/jacks/{loose.json()["id"]}/').json()
        self.assertEqual((r.status_code, told['state'], told['panel_name'], told['panel_port'], told['switch']), (200, 'on', 'Lab projector', 'HDMI 1', None))     # nothing is patched anywhere
        shown = self.detail(self.projector)
        self.assertEqual((shown['runs_here'], shown['feeds_jacks'], shown['panel_ports']),
                         ([{'jack_id': told['id'], 'label': 'H1', 'kind': 'hdmi', 'port': 'HDMI 1', 'floor': self.floor.id}], [told['id']], []))
        # A device plugs into it with a cable of its kind, and the plate lists it.
        self.assertEqual(self.cables(self.player, {'kind': 'hdmi', 'to_jack': told['id']}).status_code, 200)
        self.assertEqual([d['name'] for d in self.client.get(f'/api/jacks/{told["id"]}/').json()['devices']], ['Lab Apple TV'])
        # Building wiring still ends on a patch panel, and nowhere else.
        self.assertContains(self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 1, 'y': 1, 'wiring': {'panel': self.projector.id}}), 'is not a patch panel', status_code=400)

    def test_jacks_of_one_kind_on_a_plate_share_a_path_and_the_others_keep_theirs(self):
        add = lambda **more: self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 12, 'y': 1, **more}).json()
        data = add(route=[[12, 18], [2, 18]])
        voice = add(kind='phone')
        self.assertEqual(voice['route'], [])                                        # not the network jack's way to the closet
        self.send('post', f'/api/floors/{self.floor.id}/changes/', {'jacks': {voice['id']: {'route': [[12, 5]]}}})
        second = add()
        self.assertEqual((second['route'], Drop.objects.get(pk=data['id']).route), ([[12, 18], [2, 18]], [[12, 18], [2, 18]]))
        # Auto-route draws for the jacks of the one kind asked for.
        Drop.objects.update(route=[])
        drew = self.auto_route({'jack': voice['id']})
        self.assertEqual((drew['drawn'], [bool(j.route) for j in Drop.objects.order_by('id')]), (1, [False, True, False]))
        # A jack that becomes a phone jack goes the way the plate's phone jacks go, and theirs is left as it was.
        Drop.objects.filter(pk=data['id']).update(route=[[12, 18], [2, 18]])
        Drop.objects.filter(pk=voice['id']).update(route=[[12, 5]], route_notes='down the pipe')
        self.typed('jacks', second['id'], {'kind': 'phone'})
        joined = self.client.get(f'/api/jacks/{second["id"]}/').json()
        self.assertEqual((joined['route'], joined['route_notes'], Drop.objects.get(pk=voice['id']).route, Drop.objects.get(pk=data['id']).route),
                         ([[12, 5]], 'down the pipe', [[12, 5]], [[12, 18], [2, 18]]))
        # Jacks that run straight to a device each have a path of their own: two HDMI jacks may run to two screens.
        one = add(kind='hdmi', label='H1', wiring={'panel': self.projector.id})
        two = add(kind='hdmi', label='H2', wiring={'panel': self.player.id})
        self.send('post', f'/api/floors/{self.floor.id}/changes/', {'jacks': {one['id']: {'route': [[12, 10], [10, 10]]}}})
        self.assertEqual(Drop.objects.get(pk=two['id']).route, [])
        self.auto_route({'jack': two['id']})
        self.assertEqual((Drop.objects.get(pk=one['id']).route, Drop.objects.get(pk=two['id']).route[-1]), ([[12, 10], [10, 10]], [4, 4]))
        self.assertEqual(self.auto_route()['drawn'], 0)         # (nothing is left without a path)
        # The plate itself moves as one, whatever is on it: looked at first, where nothing is saved, then saved.
        ahead = self.send('post', f'/api/floors/{self.floor.id}/try/', {'then': {'jack': data['id'], 'x': 14, 'y': 1}}).json()['floor']
        self.assertEqual(({(j['x'], j['y']) for j in ahead['jacks']}, {(j.x, j.y) for j in Drop.objects.all()}), ({(14, 1)}, {(12, 1)}))
        self.tried({'jack': data['id'], 'x': 14, 'y': 1})
        self.assertEqual({(j.x, j.y) for j in Drop.objects.all()}, {(14, 1)})

    def test_a_drawn_cable_follows_what_it_runs_between_and_can_be_put_back(self):
        self.cables(self.player, {'kind': 'hdmi', 'to_device': self.projector.id})
        cable = Cable.objects.get()
        save = lambda **places: self.send('post', f'/api/floors/{self.floor.id}/changes/', places)         # the map's Save: where things stand and run
        drawn = save(cables={cable.id: {'route': [[4, 10], [10, 10]]}})
        self.assertEqual((drawn.status_code, Cable.objects.get().route, self.detail(self.player)['cables'][0]['drawn']), (200, [[4, 10], [10, 10]], True))
        self.tried({'device': self.projector.id, 'x': 12, 'y': 10})         # the far end moves: the cable's end goes with it
        self.assertEqual(Cable.objects.get().route, [[4, 10], [12, 10]])
        # Its own device moves: the corner slides to stay under it. Looked at first, nothing is saved; and what
        # was changed before and not yet saved is counted in.
        ahead = self.send('post', f'/api/floors/{self.floor.id}/try/', {'pending': {'cables': {cable.id: {'route': [[4, 12], [12, 12], [12, 10]]}}},
                                                                    'then': {'device': self.player.id, 'x': 6, 'y': 4}}).json()['floor']
        self.assertEqual(([c['route'] for c in ahead['cables']], Cable.objects.get().route, Device.objects.get(pk=self.player.pk).x), ([[[6, 12], [12, 12], [12, 10]]], [[4, 10], [12, 10]], 4))
        self.tried({'device': self.player.id, 'x': 6, 'y': 4})
        self.assertEqual(Cable.objects.get().route, [[6, 10], [12, 10]])
        # Several things are saved together, and what is no longer there is passed over; a path that is no path is refused.
        back = save(devices={self.player.id: {'x': 4, 'y': 4}}, cables={cable.id: {'route': [[4, 10], [12, 10]]}, 999: {'route': []}})
        self.assertEqual((back.status_code, Cable.objects.get().route, Device.objects.get(pk=self.player.pk).x), (200, [[4, 10], [12, 10]], 4))
        self.assertEqual(save(cables={cable.id: {'route': 'over there'}}).status_code, 400)
        self.assertEqual((save(cables={cable.id: {'route': []}}).status_code, Cable.objects.get().route), (200, []))
        # Drawn automatically, it runs from its device to what it is plugged into.
        self.assertEqual(self.auto_route({'cable': cable.id}), {'drawn': 1, 'guessed': 0, 'skipped': 0})
        self.assertEqual(Cable.objects.get().route[-1], [12, 10])
        self.client.force_login(self.viewer)
        self.assertEqual((save(cables={cable.id: {'route': []}}).status_code, self.send('post', f'/api/floors/{self.floor.id}/try/', {'then': {'autoroute': {}}}).status_code), (403, 403))

    def test_cables_are_for_the_logins_shown_the_wiring_between_what_they_see(self):
        self.cables(self.player, {'kind': 'hdmi', 'to_device': self.projector.id}, {'kind': 'usb', 'to_device': self.phone.id})
        self.cables(self.phone, {'kind': 'phone', 'new_jack': 'P1'})
        jack = Drop.objects.get()
        self.typed('jacks', jack.id, {'wiring': {'panel': self.block.id, 'panel_port': '1'}})
        self.client.force_login(self.viewer)
        # Not shown the wiring: no cable is listed or drawn, and no jack is named.
        self.staff_may(wiring=False)
        self.assertEqual((self.detail(self.phone)['cables'], self.detail(self.player)['cables'], self.floor_json()['cables']), ([], [], []))
        row = next(line for line in self.client.get('/inventory/?export=csv').content.decode().splitlines() if 'Lab phone' in line)
        self.assertNotIn('P1', row)
        # Shown it: every cable between what the login sees, from either end, the one into a wall jack too.
        self.staff_may(wiring=True)
        self.assertEqual(sorted(c['kind'] for c in self.floor_json()['cables']), ['hdmi', 'phone', 'usb'])
        self.assertEqual([c['name'] for c in self.detail(self.player)['cables']], ['Lab projector', 'Lab phone'])
        # A cable to gear it is not shown is not shown either, from either end.
        kinds = {t.name: t for t in DeviceType.objects.all()}
        self.keep_from_staff(kinds['Projector'])
        self.assertEqual([c['name'] for c in self.detail(self.player)['cables']], ['Lab phone'])
        self.assertEqual(sorted(c['kind'] for c in self.floor_json()['cables']), ['phone', 'usb'])
        self.keep_from_staff(kinds['Projector'], kinds['Apple TV'])
        self.assertEqual(self.detail(self.phone)['cables_in'], [])
        # The phone's line, but not the block it runs to, if that is kept from it.
        self.keep_from_staff(kinds['Projector'], kinds['Apple TV'], kinds['Phone Block'])
        told = self.detail(self.phone)['cables'][0]
        self.assertEqual((told['name'], told['via']['panel'], told['via']['panel_id']), ('P1', '', None))
        # Guests, as they start, are shown no wiring of any kind, whatever types they are shown.
        from inventory import access
        access.set_guest(True)
        Building.objects.update(hidden=False)
        self.show_guests(*DeviceType.objects.all())
        self.client.logout()
        self.client.post('/accounts/login/', {'guest': '1'})
        shown = self.detail(self.player)
        self.assertEqual((shown['cables'], shown['cables_in'], shown['runs_here'], self.floor_json()['cables']), ([], [], [], []))

    def test_a_map_file_carries_kinds_and_cables(self):
        self.cables(self.player, {'kind': 'hdmi', 'to_device': self.projector.id, 'notes': 'in the ceiling'})
        self.cables(self.phone, {'kind': 'phone', 'new_jack': 'P1'})
        Cable.objects.filter(kind='hdmi').update(route=[[4, 10], [10, 10]])
        self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 12, 'y': 1, 'kind': 'hdmi', 'label': 'H1', 'wiring': {'panel': self.projector.id, 'panel_port': 'HDMI 1'}})
        saved = self.client.get(f'/mapfiles/{self.floor.building_id}/export/')
        self.assertContains(self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', saved.content), 'replace': 'on'}, follow=True), 'Imported Northgate')
        hdmi, line = Cable.objects.get(kind='hdmi'), Cable.objects.get(kind='phone')
        self.assertEqual((hdmi.device.name, hdmi.to_device.name, hdmi.notes, hdmi.route), ('Lab Apple TV', 'Lab projector', 'in the ceiling', [[4, 10], [10, 10]]))
        self.assertEqual((line.device.name, line.to_jack.label, line.to_jack.kind), ('Lab phone', 'P1', 'phone'))
        plate = Drop.objects.get(label='H1')
        self.assertEqual((plate.kind, plate.panel.name, plate.panel_port, plate.state), ('hdmi', 'Lab projector', 'HDMI 1', 'on'))
        # A file that plugs a cable into a jack of another kind, or lists more than a device could have, is refused whole.
        data = json.loads(saved.content)
        apple = next(d for d in data['floors'][0]['devices'] if d['name'] == 'Lab Apple TV')
        apple['cables'][0].update(to_device=None, to_jack=Drop.objects.get(label='P1').pk and next(j['id'] for j in data['floors'][0]['jacks'] if j['label'] == 'P1'))
        refused = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), 'replace': 'on'}, follow=True)
        self.assertContains(refused, 'is not an HDMI jack')
        apple['cables'], apple['jack'] = [], next(j['id'] for j in data['floors'][0]['jacks'] if j['label'] == 'P1')
        self.assertContains(self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), 'replace': 'on'}, follow=True), 'is not a network jack')
        apple['jack'] = None
        apple['cables'] = [{'kind': 'usb', 'to_device': apple['id']}] * 25
        self.assertContains(self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), 'replace': 'on'}, follow=True), 'more than 24 cables')
        self.assertEqual((Cable.objects.count(), Room.objects.count()), (2, 1))
