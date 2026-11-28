"""How things are plugged in: switch ports, patch panels, wall jacks, carts."""
from inventory.models import Device, DeviceType, Drop, SwitchPort
from .base import Base


class WiringFormTests(Base):
    """What a device is plugged into, as the map's wiring form sends it."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.ap1 = Device.objects.create(floor=self.floor, type=self.ap, name='AP-22', x=10, y=10)
        self.panel = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Patch Panel', role='panel'), name='Panel 1', x=2, y=2)
        self.switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=3, y=2)
        self.url = f'/api/devices/{self.ap1.id}/'

    def wire(self, device, **wiring):
        return self.send('patch', f'/api/devices/{device.id}/', {'wiring': wiring})

    def through_the_panel(self):
        return self.wire(self.ap1, panel=self.panel.id, panel_port='7', switch=self.switch.id, port='12')

    def test_the_form_offers_this_buildings_panels_and_switches(self):
        choices = self.client.get(self.url + '?edit=1').json()['choices']
        self.assertEqual((choices['panels'], choices['switches']), ([[self.panel.id, 'Panel 1']], [[self.switch.id, 'SW-1']]))

    def test_ceiling_ap_through_panel_to_switch_with_a_drawn_cable(self):
        r = self.send('patch', self.url, {
            'wiring': {'jack': '', 'panel': self.panel.id, 'panel_port': '7', 'switch': self.switch.id, 'port': '12', 'enabled': True, 'vlan': '20'},
            'route': [[10, 15], [2, 15], [2, 2]], 'route_notes': 'above the hall ceiling'})
        self.assertEqual(r.status_code, 200, r.content)
        w = r.json()['wiring']
        self.assertEqual((w['panel'], w['panel_port'], w['uplink']['switch'], w['uplink']['port'], w['uplink']['enabled'], w['uplink']['vlan']),
                         ('Panel 1', '7', 'SW-1', '12', True, '20'))
        self.assertEqual((r.json()['route'], r.json()['traced']), ([[10, 15], [2, 15], [2, 2]], True))
        self.assertEqual(self.client.get(f'/api/devices/{self.switch.id}/').json()['ports'][0]['devices'][0]['name'], 'AP-22')
        rows = self.client.get(f'/api/devices/{self.panel.id}/').json()['panel_ports']
        self.assertEqual((rows[0]['port'], rows[0]['devices'][0]['name'], rows[0]['uplink']['port']), ('7', 'AP-22', '12'))

    def test_a_new_jack_is_made_in_the_devices_own_room_whatever_other_rooms_call_theirs(self):
        from inventory.models import Room
        lab2 = Room.objects.create(floor=self.floor, number='24', name='Lab 2', points=[[20, 0], [40, 0], [40, 20], [20, 20]])
        far = Device.objects.create(floor=self.floor, room=lab2, type=self.ap, name='AP-24', x=30, y=10)
        a22 = Drop.objects.create(floor=self.floor, room=self.room, label='A', x=5, y=5, panel=self.panel, panel_port='3')
        got = self.wire(far, jack='A').json()                    # "New jack next to this device", lettered A as every room's first is
        made = Drop.objects.exclude(pk=a22.pk).get()
        self.assertEqual((got['wiring']['jack_id'], made.room, got['wiring']['panel']), (made.pk, lab2, ''))     # its own A, not room 22's
        self.assertTrue(lab2.contains(made.x, made.y))
        self.assertEqual(Device.objects.get(pk=far.pk).drop, made)
        # Against the room's east wall, the new jack goes to the device's other side rather than into the next room.
        edge = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-edge', x=19, y=10)
        self.wire(edge, jack='B')
        b = Drop.objects.get(label='B')
        self.assertEqual((b.room, b.x), (self.room, 17))
        # And a label typed where the room already has that jack plugs into it.
        self.assertEqual(self.wire(self.ap1, jack='A').json()['wiring']['jack_id'], a22.pk)

    def test_a_devices_own_cable_is_not_in_its_own_way(self):
        self.assertEqual(self.through_the_panel().status_code, 200)
        straight = self.wire(self.ap1, switch=self.switch.id, port='12')                     # the same switch port, now without the panel
        self.assertEqual((straight.status_code, straight.json()['wiring']['uplink']['port'], straight.json()['wiring']['panel']), (200, '12', ''))
        self.assertEqual(Drop.objects.count(), 0)                                           # and the record of the old run went with it
        self.through_the_panel()
        labeled = self.wire(self.ap1, jack='C', panel=self.panel.id, panel_port='7', switch=self.switch.id, port='12')      # the same ports, now through a jack
        self.assertEqual((labeled.status_code, labeled.json()['wiring']['jack']), (200, 'C'))
        self.assertEqual(Drop.objects.count(), 1)

    def test_a_ports_own_settings_change_only_when_the_form_sends_them(self):
        self.wire(self.ap1, switch=self.switch.id, port='5', enabled=True, vlan='30')
        self.wire(self.ap1, switch=self.switch.id, port='5')                                # a form that says nothing of them
        port = SwitchPort.objects.get(switch=self.switch, name='5')
        self.assertEqual((port.enabled, port.vlan), (True, '30'))
        self.wire(self.ap1, switch=self.switch.id, port='5', enabled=None, vlan='')         # one that does
        port.refresh_from_db()
        self.assertEqual((port.enabled, port.vlan), (None, ''))

    def test_a_port_set_in_the_switchs_table_marks_what_is_on_it_as_changed(self):
        """A switch port's state is set in the switch's own table of ports, at once. What is on the port shows that state in
        a form of its own, which saves its wiring whole: it is marked as changed, so that such a form, opened before, is
        refused when it is saved rather than putting the old state back. The page that set it is told the new stamps."""
        self.wire(self.ap1, switch=self.switch.id, port='5', enabled=True)
        port = SwitchPort.objects.get(switch=self.switch, name='5')
        drawn = self.client.get(self.url).json()['stamp']                   # the device's form, as a page drew it
        told = self.send('patch', f'/api/ports/{port.id}/', {'enabled': False}).json()
        now = self.client.get(self.url).json()['stamp']
        self.assertEqual((told['enabled'], told['stamps'], now != drawn), (False, {f'devices{self.ap1.id}': now}, True))
        stale = self.send('patch', self.url, {'wiring': {'switch': self.switch.id, 'port': '5', 'enabled': True, 'vlan': '30'}, 'seen': drawn})
        port.refresh_from_db()
        self.assertEqual((stale.status_code, port.enabled, port.vlan), (409, False, ''))
        # A form that says only what was changed in it (map.js: a port's state and VLAN are sent only where they were) leaves the state as it was set.
        self.assertEqual(self.send('patch', self.url, {'wiring': {'switch': self.switch.id, 'port': '5', 'vlan': '30'}, 'seen': now}).status_code, 200)
        port.refresh_from_db()
        self.assertEqual((port.enabled, port.vlan), (False, '30'))

    def test_a_run_patched_at_the_panel_marks_the_device_on_it_as_changed(self):
        """A device's own cable run is patched to another switch port from the patch panel's table. The device's form shows
        that run and saves it whole: opened before, it is refused when it is saved rather than putting the old patching back."""
        self.through_the_panel()
        drawn = self.client.get(self.url).json()['stamp']                   # the device's form, as a page drew it
        at_the_panel = self.send('patch', f'/api/devices/{self.panel.id}/', {'panel_port': {'port': '7', 'state': 'on', 'switch': self.switch.id, 'switch_port': '14'}})
        self.assertEqual((at_the_panel.status_code, Drop.objects.get().switch_port.name), (200, '14'))
        self.assertNotEqual(self.client.get(self.url).json()['stamp'], drawn)
        stale = self.send('patch', self.url, {'wiring': {'panel': self.panel.id, 'panel_port': '7', 'switch': self.switch.id, 'port': '12', 'vlan': '30'}, 'seen': drawn})
        self.assertEqual((stale.status_code, Drop.objects.get().switch_port.name), (409, '14'))

    def test_jacks_that_came_to_share_a_label_can_still_be_edited_and_a_jack_needs_a_place(self):
        a = Drop.objects.create(floor=self.floor, room=self.room, label='A', x=5, y=5)
        twin = Drop.objects.create(floor=self.floor, room=self.room, label='A', x=8, y=5)     # as when two rooms are made one
        self.assertEqual(self.typed('jacks', twin.pk, {'notes': 'by the door'}).status_code, 200)
        self.assertEqual(self.typed('jacks', twin.pk, {'label': 'B'}).status_code, 200)
        self.assertIn('already exists', self.typed('jacks', twin.pk, {'label': 'A'}).json()['error'])
        self.assertIn('needs a place', self.send('post', '/api/jacks/', {'floor': self.floor.id}).json()['error'])
        self.assertEqual(Drop.objects.count(), 2)
        self.assertEqual(a.label, 'A')

    def test_jacks_on_a_panel_with_no_port_recorded_each_get_a_row(self):
        for n, label in enumerate('ABC'):
            Drop.objects.create(floor=self.floor, room=self.room, label=label, x=5 + n, y=5, panel=self.panel)
        rows = self.client.get(f'/api/devices/{self.panel.id}/').json()['panel_ports']
        self.assertEqual(sorted(r['jack'] for r in rows if r['jack']), ['A', 'B', 'C'])
        self.assertEqual(len(self.client.get(f'/api/devices/{self.panel.id}/').json()['feeds_jacks']), 3)

    def test_straight_into_a_switch_and_unplugged_again(self):
        r = self.wire(self.ap1, switch=self.switch.id, port='13').json()
        self.assertEqual((r['wiring']['jack'], r['wiring']['uplink']['port'], Drop.objects.count()), ('', '13', 0))
        r = self.wire(self.ap1).json()
        self.assertEqual((r['wiring']['uplink'], r['traced']), (None, False))

    def test_a_port_not_known_yet_is_shared_and_counts_as_untraced(self):
        other = Device.objects.create(floor=self.floor, type=self.ap, name='AP-9', x=14, y=10)
        for device, typed in ((self.ap1, ''), (other, 'N/A')):
            r = self.wire(device, switch=self.switch.id, port=typed)
            self.assertEqual((r.status_code, r.json()['wiring']['uplink']['port'], r.json()['traced']), (200, 'n/a', False))
        self.assertEqual(SwitchPort.objects.filter(switch=self.switch, name='n/a').count(), 1)

    def test_network_details_are_tidied_and_bad_ones_refused(self):
        r = self.send('patch', self.url, {'ip': '10.20.252.20', 'subnet': '/24', 'gateway': '10.20.252.1'})
        self.assertEqual((r.json()['subnet'], r.json()['gateway']), ('255.255.255.0', '10.20.252.1'))
        self.assertEqual(self.client.get(self.url + '?edit=1').json()['known'], {'subnets': ['255.255.255.0'], 'gateways': ['10.20.252.1']})
        self.assertEqual(self.send('patch', self.url, {'subnet': '255.0.255.0'}).status_code, 400)
        self.assertEqual(self.send('patch', self.url, {'gateway': ''}).json()['gateway'], '')
        self.assertEqual(self.send('patch', self.url, {'route': [[1, 'x']]}).status_code, 400)
        self.assertEqual(Device.objects.get(pk=self.ap1.pk).subnet, '255.255.255.0')            # the refusals changed nothing

    def test_one_cable_per_port(self):
        self.through_the_panel()
        other = Device.objects.create(floor=self.floor, type=self.ap, name='AP-23', x=12, y=10)
        taken = self.wire(other, switch=self.switch.id, port='12')
        self.assertEqual(taken.status_code, 400)
        self.assertIn('is already used by', taken.json()['error'])
        self.assertEqual(self.wire(other, panel=self.panel.id, panel_port='7').status_code, 400)
        self.assertFalse(Drop.objects.filter(label='AP-23').exists())
        self.assertIsNone(Device.objects.get(pk=other.pk).uplink())

    def test_a_switch_is_given_its_ports_and_the_free_ones_are_offered(self):
        self.through_the_panel()
        detail = self.send('patch', f'/api/devices/{self.switch.id}/', {'port_count': 24}).json()
        self.assertEqual([p['port'] for p in detail['ports']][:3], ['1', '2', '3'])
        self.assertEqual(len(detail['ports']), 24)
        self.assertEqual(detail['feeds'], [self.ap1.id])
        free = self.client.get(self.url + '?edit=1').json()['choices']['free'][str(self.switch.id)]
        self.assertNotIn('12', free)
        self.assertIn('2', free)
        port = SwitchPort.objects.get(switch=self.switch, name='2')
        self.assertEqual(self.send('patch', f'/api/ports/{port.id}/', {'enabled': False}).json()['enabled'], False)
        self.assertIs(SwitchPort.objects.get(pk=port.pk).enabled, False)

    def test_staff_cannot_rewire(self):
        self.through_the_panel()
        self.client.force_login(self.viewer)
        self.assertEqual(self.wire(self.ap1).status_code, 403)
        self.assertEqual(Device.objects.get(pk=self.ap1.pk).uplink().name, '12')


class JackTests(Base):
    """Wall jacks on the map: where they are wired, whether they are on, and what is plugged into them."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.panel = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Patch Panel', role='panel'), name='Panel 1', x=2, y=2)
        self.switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=3, y=2)

    def test_a_panel_port_sent_with_the_maps_one_save_is_recorded_with_it_or_not_at_all(self):
        changes = lambda data, **places: self.send('post', f'/api/floors/{self.floor.id}/changes/', {'typed': {'kind': 'devices', 'id': self.panel.id, 'data': data}, **places})
        port = {'port': '9', 'state': 'on', 'switch': self.switch.id, 'switch_port': '4'}
        # Refused for something that comes after the port in the same request (a place that is none): the port, recorded by then, is taken back with the rest.
        refused = changes({'panel_port': port, 'notes': 'Rack 2'}, devices={str(self.switch.id): {'x': 'left'}})
        self.assertEqual((refused.status_code, Drop.objects.filter(panel=self.panel).count(), Device.objects.get(pk=self.panel.pk).notes), (400, 0, ''))
        self.assertEqual(changes({'panel_port': port, 'notes': 'Rack 2'}).status_code, 200)
        self.assertEqual(Drop.objects.filter(panel=self.panel).count(), 1)
        row = next(r for r in self.client.get(f'/api/devices/{self.panel.id}/').json()['panel_ports'] if r['port'] == '9')
        self.assertEqual((row['uplink']['switch'], row['uplink']['port'], Device.objects.get(pk=self.panel.pk).notes), ('SW-1', '4', 'Rack 2'))

    def jack(self, on=True, label='22-A1'):
        """A jack in the lab, wired to panel port 3 and (when on) patched to switch port 5."""
        wiring = {'panel': self.panel.id, 'panel_port': '3', **({'switch': self.switch.id, 'port': '5', 'enabled': True} if on else {'state': 'off'})}
        made = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 5, 'y': 5, 'label': label, 'wiring': wiring})
        self.assertEqual(made.status_code, 201, made.content)
        return made.json()

    def device(self, name, **wiring):
        d = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name=name, x=7, y=7)
        return d, self.send('patch', f'/api/devices/{d.id}/', {'wiring': wiring})

    def test_a_port_name_too_long_to_be_one_is_refused(self):
        _, answer = self.device('AP-9', panel=self.panel.id, panel_port='7' * 40)
        self.assertEqual(answer.status_code, 400)
        alone = self.send('patch', f'/api/devices/{self.panel.id}/', {'panel_port': {'port': '8' * 40, 'state': 'off'}})
        self.assertEqual(alone.status_code, 400)
        self.assertFalse(Drop.objects.exists())

    def test_recording_a_panel_port_leaves_the_switch_port_as_it_is_set(self):
        """The panel's own form says which switch port a panel port is patched to, and nothing of whether that
        port is enabled or what VLAN it carries: those stay as they are."""
        port = SwitchPort.objects.create(switch=self.switch, name='12', enabled=True, vlan='20')
        done = self.send('patch', f'/api/devices/{self.panel.id}/', {'panel_port': {'port': '7', 'state': 'on', 'switch': self.switch.id, 'switch_port': '12'}})
        self.assertEqual(done.status_code, 200, done.content)
        port.refresh_from_db()
        self.assertEqual((port.enabled, port.vlan, Drop.objects.get(panel_port='7').switch_port), (True, '20', port))

    def test_a_port_set_in_the_switchs_table_marks_the_jack_patched_to_it_and_what_is_plugged_in(self):
        """A jack patched to a switch port shows that port's state in its own form, and so does a device plugged into the
        jack: both are marked as changed when the state is set in the switch's table, the jack's form opened before is
        refused when it is saved, and the page that set the state is told their new stamps."""
        jack = self.jack()
        lamp, _ = self.device('Lamp', jack='22-A1')
        port = SwitchPort.objects.get(switch=self.switch, name='5')
        floor = lambda: self.client.get(f'/api/floors/{self.floor.id}/').json()
        stamps = lambda: {f'jacks{jack["id"]}': next(j['stamp'] for j in floor()['jacks'] if j['id'] == jack['id']),
                          f'devices{lamp.id}': next(d['stamp'] for d in floor()['devices'] if d['id'] == lamp.id)}
        drawn = stamps()
        told = self.send('patch', f'/api/ports/{port.id}/', {'enabled': False}).json()
        self.assertEqual(told['stamps'], stamps())
        self.assertTrue(all(drawn[key] != told['stamps'][key] for key in drawn))
        stale = self.typed('jacks', jack['id'], {'wiring': {'state': 'on', 'panel': self.panel.id, 'panel_port': '3', 'switch': self.switch.id, 'port': '5', 'enabled': True, 'vlan': '20'},
                                                 'seen': drawn[f'jacks{jack["id"]}']})
        port.refresh_from_db()
        self.assertEqual((stale.status_code, port.enabled, port.vlan), (409, False, ''))

    def test_a_panel_that_goes_takes_the_records_of_ports_that_stood_alone(self):
        self.jack()                                                         # a jack on the map, wired to port 3
        self.send('patch', f'/api/devices/{self.panel.id}/', {'panel_port': {'port': '9', 'state': 'off'}})         # port 9, recorded on its own
        self.assertEqual(Drop.objects.count(), 2)
        self.send('delete', f'/api/devices/{self.panel.id}/')
        self.assertEqual([(j.label, j.panel) for j in Drop.objects.all()], [('22-A1', None)])        # the jack stays, wired to no panel

    def test_a_new_jack_is_lettered_in_its_room(self):
        made = [self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': x, 'y': 5}).json() for x in (5, 6)]
        self.assertEqual([(j['label'], j['room']) for j in made], [('A', self.room.id), ('B', self.room.id)])       # lettered like a wall plate

    def test_wired_to_a_panel_and_patched_to_a_switch(self):
        wired = self.jack()
        self.assertEqual((wired['panel_name'], wired['panel_port'], wired['uplink']['port'], wired['state']), ('Panel 1', '3', '5', 'on'))

    def test_off_keeps_its_panel_port_and_its_cable(self):
        jack = self.jack()
        url = f'/api/jacks/{jack["id"]}/'
        self.typed('jacks', jack['id'], {'wiring': {'state': 'off', 'panel': self.panel.id, 'panel_port': '3'}, 'route_notes': 'up the wall, over the lab'},
                   jacks={jack['id']: {'route': [[5, 2], [2, 2]]}})
        off = self.client.get(url).json()
        self.assertEqual((off['state'], off['panel_name'], off['panel_port'], off['uplink']), ('off', 'Panel 1', '3', None))
        self.assertEqual(off['route'], [[5, 2], [2, 2]])
        row = self.client.get(f'/api/devices/{self.panel.id}/').json()
        self.assertEqual((row['panel_ports'][0]['state'], row['feeds_jacks']), ('off', [jack['id']]))
        self.typed('jacks', jack['id'], {'wiring': {'state': 'unknown', 'panel': self.panel.id, 'panel_port': '3'}})
        self.assertEqual(self.client.get(url).json()['state'], 'unknown')

    def test_a_device_on_a_jack_that_is_off_counts_as_traced(self):
        self.jack(on=False)
        _, r = self.device('Lamp', jack='22-A1')
        self.assertEqual((r.json()['wiring']['jack_state'], r.json()['traced']), ('off', True))

    def test_picking_a_jack_replaces_the_devices_own_cable(self):
        jack = self.jack()
        tv, _ = self.device('TV', panel=self.panel.id, panel_port='9')
        self.assertTrue(Drop.objects.filter(panel=self.panel, panel_port='9').exists())
        picked = self.send('patch', f'/api/devices/{tv.id}/', {'wiring': {'jack_id': jack['id']}}).json()['wiring']
        self.assertEqual((picked['jack_id'], picked['panel'], picked['panel_port']), (jack['id'], 'Panel 1', '3'))
        self.assertFalse(Drop.objects.filter(panel=self.panel, panel_port='9').exists())

    def test_a_device_that_names_a_jack_inherits_its_wiring_and_does_not_wipe_it(self):
        jack = self.jack()
        _, r = self.device('PC-1', jack='22-A1')
        w = r.json()['wiring']
        self.assertEqual((w['panel'], w['uplink']['port'], w['jack_id']), ('Panel 1', '5', jack['id']))
        seen = self.client.get(f'/api/jacks/{jack["id"]}/').json()
        self.assertEqual((seen['devices'][0]['name'], seen['uplink']['port']), ('PC-1', '5'))
        self.assertEqual(len(self.client.get(f'/api/floors/{self.floor.id}/').json()['jacks']), 1)

    def test_typing_a_new_label_on_a_device_makes_a_jack_beside_it(self):
        pc, _ = self.device('PC-1', jack='22-B2', panel=self.panel.id, panel_port='4')
        new = Drop.objects.get(label='22-B2')
        self.assertEqual((new.x, new.y, new.panel_port, Device.objects.get(pk=pc.pk).drop_id), (9, 7, '4', new.pk))

    def test_a_port_or_a_label_already_taken_is_refused(self):
        self.jack()
        other = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 9, 'y': 9, 'label': '22-B2'}).json()
        self.assertEqual(self.typed('jacks', other['id'], {'wiring': {'panel': self.panel.id, 'panel_port': '3'}}).status_code, 400)
        self.assertEqual(self.typed('jacks', other['id'], {'label': '22-A1'}).status_code, 400)
        self.assertEqual(self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 4, 'y': 4, 'label': 'C', 'wiring': {
            'panel': self.panel.id, 'panel_port': '3'}}).status_code, 400)
        kept = Drop.objects.get(pk=other['id'])
        self.assertEqual((kept.label, kept.panel_id, Drop.objects.filter(label='C').count()), ('22-B2', None, 0))       # nothing half-done

    def test_search_finds_a_jack_and_a_deleted_one_is_gone(self):
        jack = self.jack()
        found = self.client.get('/api/search/?q=22-A').json()['results']
        self.assertEqual([(r['kind'], r['id'], r['name']) for r in found], [('jack', jack['id'], 'Jack 22-A1')])
        self.assertEqual(self.send('delete', f'/api/jacks/{jack["id"]}/').status_code, 200)
        self.assertEqual(self.client.get('/api/search/?q=22-A').json()['results'], [])

    def test_staff_cannot_add_a_jack(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 1, 'y': 1}).status_code, 403)
        self.assertEqual(Drop.objects.count(), 0)


class PanelAndCartTests(Base):
    def test_panel_ports_recorded_without_a_jack_then_claimed_by_one(self):
        self.client.force_login(self.it)
        ptype = DeviceType.objects.create(name='Patch Panel', role='panel')
        made = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': ptype.id, 'name': 'Panel 1',
                                                   'x': 2, 'y': 2, 'port_count': 24}).json()
        self.assertEqual(len(made['panel_ports']), 24)
        sw = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': self.sw.id, 'name': 'SW-1',
                                                 'x': 3, 'y': 2, 'port_count': 12}).json()
        self.assertEqual(len(sw['ports']), 12)
        panel = f'/api/devices/{made["id"]}/'

        # Seen at the panel: port 7 is patched to switch port 3, port 8 is unpatched. No jack known for either.
        r = self.send('patch', panel, {'panel_port': {'port': '7', 'state': 'on', 'switch': sw['id'], 'switch_port': '3'}})
        self.assertEqual(r.status_code, 200, r.content)
        self.send('patch', panel, {'panel_port': {'port': '8', 'state': 'off'}})
        rows = {p['port']: p for p in self.client.get(panel).json()['panel_ports']}
        self.assertEqual((rows['7']['uplink']['port'], rows['7']['jack'], rows['8']['state'], rows['9']['state']),
                         ('3', '', 'off', 'unknown'))
        self.assertEqual(self.client.get(f'/api/floors/{self.floor.id}/').json()['jacks'], [])     # nothing new on the map
        choices = self.client.get(f'/api/devices/{sw["id"]}/?edit=1').json()['choices']
        self.assertIn('7', choices['free_panel'][str(made['id'])])        # still free for a jack to claim
        other = Device.objects.create(floor=self.floor, type=self.ap, name='AP-1', x=9, y=9)
        self.assertNotIn('3', self.client.get(f'/api/devices/{other.id}/?edit=1').json()['choices']['free'][str(sw['id'])])
        clash = self.send('patch', panel, {'panel_port': {'port': '9', 'state': 'on', 'switch': sw['id'], 'switch_port': '3'}})
        self.assertEqual(clash.status_code, 400)

        # The jack for port 7 is found later: it takes over what was recorded, and the record goes away.
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 5, 'y': 5}).json()
        self.typed('jacks', jack['id'], {'wiring': {'panel': made['id'], 'panel_port': '7'}})
        got = self.client.get(f'/api/jacks/{jack["id"]}/').json()
        self.assertEqual((got['state'], got['uplink']['port']), ('on', '3'))
        self.assertEqual(Drop.objects.count(), 2)
        self.assertNotIn('7', self.client.get(f'/api/devices/{sw["id"]}/?edit=1').json()['choices']['free_panel'][str(made['id'])])

        # Clearing a bare record removes it; shrinking a switch keeps ports that are in use.
        self.send('patch', panel, {'panel_port': {'port': '8', 'state': 'unknown'}})
        self.assertEqual(Drop.objects.count(), 1)
        shrunk = self.send('patch', f'/api/devices/{sw["id"]}/', {'port_count': 2}).json()
        self.assertEqual([p['port'] for p in shrunk['ports']], ['1', '2', '3'])

    def test_cart_contents(self):
        self.client.force_login(self.it)
        cart = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Chromebook Cart', role='cart'),
                                     name='Cart A', x=4, y=4)
        r = self.send('patch', f'/api/devices/{cart.id}/', {'contents': [{'quantity': 30, 'name': 'Chromebooks'}, {'quantity': '30', 'name': 'Chargers'}, {'name': 'Label printer'}]})
        self.assertEqual([(i['quantity'], i['name']) for i in r.json()['contents']], [(30, 'Chromebooks'), (30, 'Chargers'), (1, 'Label printer')])
        self.assertIn(b'Chromebooks,30,', self.client.get('/inventory/?export=csv').content)
        saved = self.client.get(f'/mapfiles/{self.floor.building_id}/export/').json()
        self.assertEqual(saved['floors'][0]['devices'][0]['contents'][0], {'name': 'Chromebooks', 'quantity': 30, 'memory': '', 'storage': '', 'notes': ''})
