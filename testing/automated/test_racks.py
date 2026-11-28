"""Racks: a device in a rack, a cart or a shelf stands where that does, moves with it, and has no marker
of its own; in a rack it has a position, so many units high. What may hold what, how the map puts things in and
takes them out (a step, saved with Save), who is shown what, and what a map file keeps of it. (Stacks: test_stacks.)"""
from django.core.exceptions import ValidationError

from inventory import mapfile
from inventory.models import Building, Device, DeviceType, Floor
from .base import Base


class RackBase(Base):
    def setUp(self):
        super().setUp()
        self.rack_type = DeviceType.objects.create(name='Rack', role='rack', icon='rack')
        self.cart_type = DeviceType.objects.create(name='Chromebook Cart', role='cart', icon='cart')
        self.rack = Device.objects.create(floor=self.floor, type=self.rack_type, name='Rack A', x=10, y=10)
        self.core = Device.objects.create(floor=self.floor, type=self.sw, name='CORE-1', x=4, y=4)
        self.edge = Device.objects.create(floor=self.floor, type=self.sw, name='EDGE-1', x=5, y=5)
        self.client.force_login(self.it)

    def put(self, device, holder, **more):
        device.holder = holder
        for key, value in more.items():
            setattr(device, key, value)
        device.full_clean()
        device.save()
        return device


class WhatHoldsWhatTests(RackBase):
    def test_a_device_in_a_rack_stands_where_the_rack_does_at_its_position(self):
        self.put(self.core, self.rack, slot=40, units=2)
        self.core.refresh_from_db()
        self.assertEqual((self.core.x, self.core.y, self.core.holder, self.core.slot, self.core.tall), (10, 10, self.rack, 40, 2))
        self.assertEqual((self.rack.tall, self.rack.holds, self.core.holds), (42, True, False))

    def test_a_position_is_within_the_rack_and_no_two_take_one_unit(self):
        self.put(self.core, self.rack, slot=40, units=2)            # U40 and U41
        for slot, units, says in ((41, 1, 'U41 of Rack A is already taken'), (42, 2, 'goes in U1 to U41'), (0, 1, 'goes in U1')):
            with self.assertRaisesMessage(ValidationError, says):
                self.put(self.edge, self.rack, slot=slot, units=units)
        self.put(self.edge, self.rack, slot=39, units=1)
        with self.assertRaisesMessage(ValidationError, 'cannot be shorter'):
            self.rack.units = 40
            self.rack.full_clean()

    def test_what_holds_devices_is_in_nothing_and_holds_only_on_its_own_floor(self):
        cart = Device.objects.create(floor=self.floor, type=self.cart_type, name='Cart 3', x=2, y=2)
        with self.assertRaisesMessage(ValidationError, 'holds devices itself'):
            self.put(cart, self.rack)
        upstairs = Floor.objects.create(building=self.floor.building, name='2nd floor')
        far = Device.objects.create(floor=upstairs, type=self.sw, name='SW-2', x=1, y=1)
        with self.assertRaisesMessage(ValidationError, 'on another floor'):
            self.put(far, self.rack)
        self.put(self.edge, cart, slot=5)              # (a cart holds things with no positions)
        self.assertEqual((self.edge.holder, self.edge.slot, self.edge.place), (cart, None, None))

    def test_a_holder_moved_takes_what_it_holds_along_and_deleted_leaves_it_there(self):
        self.put(self.core, self.rack, slot=1)
        moved = self.send('patch', f'/api/devices/{self.rack.pk}/', {'x': 15, 'y': 12})
        self.assertEqual(moved.status_code, 200, moved.content)
        self.core.refresh_from_db()
        self.assertEqual((self.core.x, self.core.y, self.core.room), (15, 12, self.room))
        self.client.delete(f'/api/devices/{self.rack.pk}/')
        self.core.refresh_from_db()
        self.assertEqual((self.core.holder, self.core.slot, self.core.x, self.core.y), (None, None, 15, 12))         # (in nothing: no position)

    def test_a_holder_given_a_type_that_holds_nothing_is_refused_while_it_holds_something(self):
        self.put(self.core, self.rack)
        self.rack.type = self.ap
        with self.assertRaisesMessage(ValidationError, 'take them out first'):
            self.rack.full_clean()


class OnTheMapTests(RackBase):
    def test_put_in_and_taken_out_as_steps_saved_with_save(self):
        looked = self.tried({'device': self.core.pk, 'holder': self.rack.pk})
        self.assertEqual(looked.status_code, 200, looked.content)
        told = {d['id']: d for d in looked.told['floor']['devices']} if 'floor' in looked.told else None
        self.core.refresh_from_db()
        self.assertEqual((self.core.holder, self.core.x), (self.rack, 10))           # (saved, as the map's Save sends it)
        self.assertIsNone(told)
        self.tried({'device': self.core.pk, 'slot': 12, 'units': 2})
        self.core.refresh_from_db()
        self.assertEqual((self.core.slot, self.core.units), (12, 2))
        self.tried({'device': self.core.pk, 'holder': None, 'x': 14, 'y': 10})       # (taken out: beside it, where the map says)
        self.core.refresh_from_db()
        self.assertEqual((self.core.holder, self.core.slot, self.core.x), (None, None, 14))
        refused = self.send('post', f'/api/floors/{self.floor.pk}/try/', {'pending': {}, 'then': {'device': self.rack.pk, 'holder': self.rack.pk}})
        self.assertEqual(refused.status_code, 400)

    def test_a_device_is_made_in_a_holder(self):
        made = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.sw.pk, 'x': 0, 'y': 0, 'name': 'SW-9', 'holder': self.rack.pk})
        self.assertEqual(made.status_code, 201, made.content)
        self.assertEqual((made.json()['holder'], made.json()['x']), (self.rack.pk, 10))

    def test_a_holder_one_is_not_shown_does_not_hide_what_is_in_it(self):
        self.put(self.core, self.rack, slot=3)
        self.keep_from_staff(self.rack_type)
        self.client.force_login(self.viewer)
        sent = {d['id']: d for d in self.client.get(f'/api/floors/{self.floor.pk}/').json()['devices']}
        self.assertEqual((self.rack.pk in sent, sent[self.core.pk]['holder'], sent[self.core.pk]['slot']), (False, None, None))
        found = [r for r in self.client.get('/api/search/?q=CORE').json()['results'] if r['kind'] == 'device']
        self.assertNotIn('Rack A', found[0]['where'])             # (nor is it named in search)

    def test_search_says_what_a_device_is_in(self):
        self.put(self.core, self.rack)
        found = [r for r in self.client.get('/api/search/?q=CORE').json()['results'] if r['kind'] == 'device']
        self.assertIn('in Rack A', found[0]['where'])


class MapFileTests(RackBase):
    def test_a_map_file_keeps_what_is_in_what_and_where(self):
        self.put(self.core, self.rack, slot=40, units=2)
        data = mapfile.dump_building(self.floor.building)
        data['building']['name'] = 'Northgate copy'
        copy = mapfile.load_building(data)
        moved = {d.name: d for d in Device.objects.filter(floor__building=copy)}
        self.assertEqual((moved['CORE-1'].holder, moved['CORE-1'].slot, moved['CORE-1'].units), (moved['Rack A'], 40, 2))
        self.assertEqual(Building.objects.count(), 2)


class RackGuardsTests(RackBase):
    """Two devices trade places in one save, a holder moved to starts with no position, and a login not shown a rack can
    neither put anything in it nor learn what is in it."""

    def save(self, devices):
        return self.send('post', f'/api/floors/{self.floor.pk}/changes/', {'rooms': {}, 'devices': {str(k): v for k, v in devices.items()}, 'jacks': {}, 'cables': {}})

    def test_two_devices_trade_places_in_one_save_and_a_rack_shrinks_round_what_moved(self):
        self.put(self.core, self.rack, slot=2)
        self.put(self.edge, self.rack, slot=5)
        said = self.save({self.core.pk: {'slot': 5}, self.edge.pk: {'slot': 2}})
        self.assertEqual(said.status_code, 200, said.content)
        self.put(self.core, self.rack, slot=40)
        said = self.save({self.core.pk: {'slot': 10}, self.rack.pk: {'units': 24}})
        self.assertEqual(said.status_code, 200, said.content)
        self.assertEqual([(d.name, d.slot) for d in Device.objects.filter(holder=self.rack).order_by('slot')], [('EDGE-1', 2), ('CORE-1', 10)])
        said = self.save({self.core.pk: {'slot': 2}})              # (a real clash is still refused)
        self.assertEqual((said.status_code, 'already taken' in said.json()['error']), (400, True))

    def test_another_holder_starts_with_no_position_and_one_moved_on_its_own_comes_out(self):
        other = Device.objects.create(floor=self.floor, type=self.rack_type, name='Rack B', x=2, y=2, units=24)
        self.put(self.core, self.rack, slot=40)
        self.tried({'device': self.core.pk, 'holder': other.pk})
        self.core.refresh_from_db()
        self.assertEqual((self.core.holder, self.core.slot), (other, None))
        self.tried({'device': self.core.pk, 'x': 18, 'y': 18})
        self.core.refresh_from_db()
        self.assertEqual((self.core.holder, self.core.x, self.core.y), (None, 18, 18))

    def test_a_login_not_shown_a_rack_cannot_put_anything_in_it_nor_learn_what_is_in_it(self):
        secret = DeviceType.objects.create(name='Camera', role='camera')
        cam = Device.objects.create(floor=self.floor, type=secret, name='SECRET-CAM', x=1, y=1)
        self.put(cam, self.rack, slot=10, units=2)
        self.keep_from_staff(self.rack_type, secret)
        self.staff_may(map='edit')
        self.client.force_login(self.viewer)
        refused = self.send('post', f'/api/floors/{self.floor.pk}/try/', {'pending': {}, 'then': {'device': self.core.pk, 'holder': self.rack.pk}})
        self.assertEqual(refused.status_code, 400)
        self.assertNotIn('SECRET', refused.content.decode())
        self.keep_from_staff(secret)                   # (the rack shown, the camera in it not: its units taken, unnamed)
        sent = {d['id']: d for d in self.client.get(f'/api/floors/{self.floor.pk}/').json()['devices']}
        self.assertEqual((sent[self.rack.pk].get('taken'), cam.pk in sent), ([[10, 2]], False))
        said = self.send('post', f'/api/floors/{self.floor.pk}/try/', {'pending': {}, 'then': {'device': self.core.pk, 'holder': self.rack.pk, 'slot': 11}})
        self.assertEqual((said.status_code, 'SECRET' in said.content.decode(), 'already taken' in said.content.decode()), (400, False, True))

    def test_search_by_what_a_device_holds_names_no_holder_the_login_is_not_shown(self):
        from inventory.models import Item
        self.put(self.core, self.rack)
        Item.objects.create(device=self.core, name='Spare SFP module', quantity=2)
        self.keep_from_staff(self.rack_type)
        self.client.force_login(self.viewer)
        found = [r for r in self.client.get('/api/search/?q=SFP').json()['results'] if r['kind'] == 'device']
        self.assertEqual((len(found), 'Rack A' in found[0]['where']), (1, False))

