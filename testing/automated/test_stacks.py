"""Stacks: any device standing by itself, other than a rack, a cart or a shelf, becomes a stack's top
when another is dropped on it; the devices under it keep an order of their own (Device.place, 1 just under the top),
stand where the top stands and move with it. One level only. Every change is a step on the map, tried by the server
and saved with Save."""
from django.core.exceptions import ValidationError

from inventory import mapfile
from inventory.models import Building, Device, DeviceType, Room
from .base import Base, differing


class StackBase(Base):
    def setUp(self):
        super().setUp()
        self.display = DeviceType.objects.create(name='Display / TV', icon='display')
        self.box_type = DeviceType.objects.create(name='Apple TV', icon='appletv')
        self.rack_type = DeviceType.objects.create(name='Rack', role='rack', icon='rack')
        self.office = Room.objects.create(floor=self.floor, number='23', name='Office', points=[[30, 0], [50, 0], [50, 20], [30, 20]])
        made = lambda name, kind, x, y: Device.objects.create(floor=self.floor, room=self.room, type=kind, name=name, x=x, y=y)
        self.tv, self.box, self.bar, self.cam = made('Display 22', self.display, 5, 5), made('Apple TV 22', self.box_type, 8, 8), \
            made('Soundbar 22', self.ap, 9, 9), made('Speaker 22', self.ap, 12, 4)
        self.rack = Device.objects.create(floor=self.floor, type=self.rack_type, name='Rack A', x=15, y=15)
        self.client.force_login(self.it)

    def names(self, top):
        """The stack a device tops, top first, as it is saved."""
        return [d.name for d in Device.objects.get(pk=top.pk).stack()]

    def sent(self):
        """The floor's devices as the map is sent them, by id."""
        return {d['id']: d for d in self.client.get(f'/api/floors/{self.floor.pk}/').json()['devices']}

    def refused(self, then, says):
        answer = self.send('post', f'/api/floors/{self.floor.pk}/try/', {'pending': {}, 'then': then})
        self.assertEqual(answer.status_code, 400, answer.content)
        self.assertIn(says, answer.json()['error'])

    def steps(self, *thens):
        """Several steps on the map, each tried with those before it pending (nothing saved), then one Save."""
        saved = self.client.get(f'/api/floors/{self.floor.pk}/').json()
        pending = differing(saved, saved)
        for then in thens:
            answer = self.send('post', f'/api/floors/{self.floor.pk}/try/', {'pending': pending, 'then': then})
            self.assertEqual(answer.status_code, 200, answer.content)
            pending = differing(saved, answer.json()['floor'])
        self.assertEqual(self.names(self.tv), ['Display 22'])          # (nothing of it is saved yet)
        return self.send('post', f'/api/floors/{self.floor.pk}/changes/', pending)

    def same(self, *thens):
        """Steps on the map as the login now in, each tried with those before it pending, then Save: what is saved is
        what the last try showed (what is in what, in which place with its gaps, standing where), and every stack
        stands as the rules have it. Returns every stack on the floor, by name, top first."""
        saved = self.client.get(f'/api/floors/{self.floor.pk}/').json()
        pending = differing(saved, saved)
        for then in thens:
            answer = self.send('post', f'/api/floors/{self.floor.pk}/try/', {'pending': pending, 'then': then})
            self.assertEqual(answer.status_code, 200, answer.content)
            shown, pending = answer.json()['floor'], differing(saved, answer.json()['floor'])
        self.assertEqual(self.send('post', f'/api/floors/{self.floor.pk}/changes/', pending).status_code, 200)
        where = lambda floor: {d['id']: (d['holder'], d['place'], d['x'], d['y']) for d in floor['devices']}
        self.assertEqual(where(self.client.get(f'/api/floors/{self.floor.pk}/').json()), where(shown))
        stacks = []
        for top in Device.objects.filter(held__isnull=False, holder=None).exclude(type__role__in=DeviceType.HOLDERS).distinct():
            under = list(top.held.order_by('place'))
            self.assertEqual([(d.place, d.x, d.y, d.room_id, d.held.exists()) for d in under], [(n, top.x, top.y, top.room_id, False) for n in range(1, len(under) + 1)])
            stacks.append([d.name for d in top.stack()])
        return sorted(stacks)


class MakingStacksTests(StackBase):
    def test_a_device_dropped_on_another_goes_under_it_at_the_bottom_and_the_floor_says_its_place(self):
        for device in (self.box, self.bar):
            self.assertEqual(self.tried({'device': device.pk, 'holder': self.tv.pk}).status_code, 200)
        self.assertEqual(self.names(self.tv), ['Display 22', 'Apple TV 22', 'Soundbar 22'])
        sent = self.sent()
        self.assertEqual([(sent[d.pk]['holder'], sent[d.pk]['place'], sent[d.pk]['x'], sent[d.pk]['room']) for d in (self.tv, self.box, self.bar)],
                         [(None, None, 5, self.room.pk), (self.tv.pk, 1, 5, self.room.pk), (self.tv.pk, 2, 5, self.room.pk)])
        self.tried({'device': self.cam.pk, 'holder': self.rack.pk})           # (in a rack: no place in a stack)
        self.assertEqual((self.sent()[self.cam.pk]['holder'], self.sent()[self.cam.pk]['place']), (self.rack.pk, None))

    def test_dropped_on_a_device_in_a_stack_it_goes_at_the_bottom_of_that_stack_and_on_its_own_stack_it_stays(self):
        self.tried({'device': self.box.pk, 'holder': self.tv.pk})
        self.tried({'device': self.bar.pk, 'holder': self.box.pk})
        self.assertEqual(self.names(self.tv), ['Display 22', 'Apple TV 22', 'Soundbar 22'])
        for then in ({'device': self.box.pk, 'holder': self.tv.pk}, {'device': self.tv.pk, 'holder': self.bar.pk}):
            self.assertEqual(self.tried(then).status_code, 200)
            self.assertEqual(self.names(self.tv), ['Display 22', 'Apple TV 22', 'Soundbar 22'])

    def test_a_stacks_top_dropped_on_a_device_takes_its_whole_stack_under_that_one_in_its_order(self):
        self.tried({'device': self.bar.pk, 'holder': self.box.pk})
        self.tried({'device': self.cam.pk, 'holder': self.tv.pk})
        self.tried({'device': self.box.pk, 'holder': self.tv.pk})
        self.assertEqual(self.names(self.tv), ['Display 22', 'Speaker 22', 'Apple TV 22', 'Soundbar 22'])
        self.bar.refresh_from_db()
        self.assertEqual((self.bar.holder, self.bar.place, self.bar.x, self.bar.y), (self.tv, 3, 5, 5))

    def test_a_device_made_on_a_device_is_at_the_bottom_of_its_stack(self):
        self.tried({'device': self.box.pk, 'holder': self.tv.pk})
        made = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'x': 0, 'y': 0, 'name': 'Mic 22', 'holder': self.box.pk})
        self.assertEqual(made.status_code, 201, made.content)
        self.assertEqual((made.json()['holder'], made.json()['place'], made.json()['x']), (self.tv.pk, 2, 5))
        self.assertEqual(self.names(self.tv), ['Display 22', 'Apple TV 22', 'Mic 22'])


class OrderTests(StackBase):
    def setUp(self):
        super().setUp()
        for device in (self.box, self.bar):
            self.tried({'device': device.pk, 'holder': self.tv.pk})
        self.tv.refresh_from_db()
        self.tv.x, self.tv.y = 6, 7
        self.tv.save()              # (and what is under it with it)

    def test_a_new_order_puts_the_first_on_top_where_the_stack_stood_and_the_rest_under_it(self):
        self.assertEqual(self.tried({'stack': self.tv.pk, 'order': [self.bar.pk, self.tv.pk, self.box.pk]}).status_code, 200)
        self.assertEqual(self.names(self.bar), ['Soundbar 22', 'Display 22', 'Apple TV 22'])
        self.bar.refresh_from_db()
        self.assertEqual((self.bar.holder, self.bar.place, self.bar.x, self.bar.y, self.bar.room), (None, None, 6, 7, self.room))
        self.tried({'stack': self.bar.pk, 'order': [self.bar.pk, self.box.pk, self.tv.pk]})          # (the top kept, the rest in another order)
        self.assertEqual(self.names(self.bar), ['Soundbar 22', 'Apple TV 22', 'Display 22'])

    def test_a_stack_turned_upside_down_saves_as_it_was_tried_whatever_order_its_devices_were_made_in(self):
        # (Its middle device keeps its place under a new top, so Save does not send its place: it keeps it.)
        self.tried({'stack': self.tv.pk, 'order': [self.bar.pk, self.box.pk, self.tv.pk]})
        shown = sorted((d for d in self.sent().values() if d['holder'] == self.bar.pk), key=lambda d: d['place'])
        self.assertEqual((self.names(self.bar), [d['name'] for d in shown]), (['Soundbar 22', 'Apple TV 22', 'Display 22'], ['Apple TV 22', 'Display 22']))
        late = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Mic 22', x=1, y=1)        # (made last, on top)
        self.tried({'device': self.cam.pk, 'holder': late.pk})
        self.tried({'device': self.box.pk, 'holder': late.pk})
        self.assertEqual(self.names(late), ['Mic 22', 'Speaker 22', 'Apple TV 22'])
        self.tried({'stack': late.pk, 'order': [self.box.pk, self.cam.pk, late.pk]})
        self.assertEqual(self.names(self.box), ['Apple TV 22', 'Speaker 22', 'Mic 22'])
        self.tried({'device': self.tv.pk, 'x': 7, 'y': 8})              # (and the next step leaves it so)
        self.assertEqual(self.names(self.box), ['Apple TV 22', 'Speaker 22', 'Mic 22'])

    def test_an_order_that_is_not_exactly_the_stacks_devices_is_refused(self):
        says = 'The new order must list each device in the stack once, the top first.'
        for order in ([self.tv.pk, self.box.pk], [self.tv.pk, self.box.pk, self.bar.pk, self.bar.pk], [self.tv.pk, self.box.pk, self.cam.pk],
                      [self.tv.pk, self.box.pk, True], str(self.tv.pk), None):
            self.refused({'stack': self.tv.pk, 'order': order}, says)
        self.refused({'stack': self.box.pk, 'order': [self.box.pk, self.tv.pk, self.bar.pk]}, '"Apple TV 22" is not the top of a stack.')
        self.assertEqual(self.names(self.tv), ['Display 22', 'Apple TV 22', 'Soundbar 22'])

    def test_taken_out_a_device_stands_where_it_is_let_go_and_the_stack_closes_up(self):
        self.tried({'device': self.box.pk, 'holder': None, 'x': 12, 'y': 3})
        self.box.refresh_from_db()
        self.assertEqual((self.box.holder, self.box.place, self.box.x, self.box.y), (None, None, 12, 3))
        self.assertEqual(self.names(self.tv), ['Display 22', 'Soundbar 22'])
        self.assertEqual(Device.objects.get(pk=self.bar.pk).place, 1)
        self.tried({'device': self.bar.pk, 'holder': None})                  # (no place said: beside the stack)
        self.bar.refresh_from_db()
        self.assertEqual((self.bar.holder, self.bar.x, self.bar.y, self.names(self.tv)), (None, 9, 7, ['Display 22']))

    def test_its_top_taken_out_leaves_the_next_on_top_where_the_stack_stood(self):
        self.tried({'device': self.tv.pk, 'holder': None, 'x': 40, 'y': 10})
        self.tv.refresh_from_db()
        self.assertEqual((self.tv.x, self.tv.y, self.tv.room, self.names(self.tv)), (40, 10, self.office, ['Display 22']))
        self.assertEqual(self.names(self.box), ['Apple TV 22', 'Soundbar 22'])
        self.box.refresh_from_db()
        self.assertEqual((self.box.holder, self.box.place, self.box.x, self.box.y), (None, None, 6, 7))

    def test_moved_on_its_own_it_comes_out_and_from_a_rack_or_its_panel_it_goes_in_at_the_bottom(self):
        self.tried({'device': self.box.pk, 'x': 1, 'y': 1})              # (dragged by itself, not by its top)
        self.box.refresh_from_db()
        self.assertEqual((self.box.holder, self.box.x, self.names(self.tv), Device.objects.get(pk=self.bar.pk).place), (None, 1, ['Display 22', 'Soundbar 22'], 1))
        self.tried({'device': self.cam.pk, 'holder': self.rack.pk, 'slot': 3})
        self.tried({'device': self.cam.pk, 'holder': self.tv.pk})
        self.cam.refresh_from_db()
        self.assertEqual((self.cam.holder, self.cam.slot, self.cam.place), (self.tv, None, 2))
        said = self.send('patch', f'/api/devices/{self.box.pk}/', {'holder': self.bar.pk})         # (In, in its panel: that stack)
        self.assertEqual((said.status_code, said.json()['holder'], said.json()['place']), (200, self.tv.pk, 3), said.content)

    def test_its_top_moved_takes_the_stack_into_its_new_room(self):
        self.tried({'device': self.tv.pk, 'x': 40, 'y': 10})
        for device in (self.box, self.bar):
            device.refresh_from_db()
            self.assertEqual((device.holder, device.x, device.y, device.room), (self.tv, 40, 10, self.office))
        moved = self.send('patch', f'/api/devices/{self.tv.pk}/', {'x': 7, 'y': 7})         # (from its panel too)
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(Device.objects.get(pk=self.bar.pk).room, self.room)

    def test_deleting_its_top_leaves_the_next_on_top_and_deleting_another_closes_the_stack_up(self):
        self.tried({'device': self.cam.pk, 'holder': self.tv.pk})
        self.assertEqual(self.client.delete(f'/api/devices/{self.tv.pk}/').status_code, 200)
        self.assertEqual(self.names(self.box), ['Apple TV 22', 'Soundbar 22', 'Speaker 22'])
        self.box.refresh_from_db()
        self.assertEqual((self.box.holder, self.box.place, self.box.x, self.box.y), (None, None, 6, 7))
        self.client.delete(f'/api/devices/{self.bar.pk}/')
        self.assertEqual((self.names(self.box), Device.objects.get(pk=self.cam.pk).place), (['Apple TV 22', 'Speaker 22'], 1))


class RulesTests(StackBase):
    def test_racks_carts_and_shelves_are_never_in_a_stack_nor_is_anything_stacked_on_what_is_in_one(self):
        self.refused({'device': self.rack.pk, 'holder': self.tv.pk}, 'Rack holds devices itself, so it cannot go in a stack.')
        self.assertEqual(self.tried({'device': self.box.pk, 'holder': self.rack.pk}).status_code, 200)      # (dropped on a rack: in it, as ever)
        self.box.refresh_from_db()
        self.assertEqual((self.box.holder, self.box.place), (self.rack, None))
        self.refused({'device': self.bar.pk, 'holder': self.box.pk}, '"Apple TV 22" is in "Rack A", so nothing can be stacked on it.')
        self.tried({'device': self.bar.pk, 'holder': self.tv.pk})
        self.refused({'device': self.tv.pk, 'holder': self.rack.pk}, '"Display 22" tops a stack, so it cannot go in "Rack A".')
        self.refused({'device': self.rack.pk, 'holder': self.rack.pk}, 'A device cannot be put in itself.')
        self.assertEqual(self.tried({'device': self.tv.pk, 'holder': self.tv.pk}).status_code, 200)        # (let go on itself: as it was)
        self.assertEqual(self.names(self.tv), ['Display 22', 'Soundbar 22'])

    def test_a_save_that_says_only_where_a_stacked_device_goes_writes_the_place_it_lets_go_of(self):
        """A Save that names only a device's new holder (as a script's does, or a page not shown the stack's top): its
        place in the stack goes, as judging it lets go of it, put in a cart or in nothing, and is written so: the cart
        it went into is then no stack's top, and saves from its own panel."""
        for device in (self.box, self.bar):
            self.tried({'device': device.pk, 'holder': self.tv.pk})
        cart = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Cart', role='cart'), name='Cart 1', x=20, y=5)
        for device, holder in ((self.box, cart.pk), (self.bar, None)):
            saved = self.send('post', f'/api/floors/{self.floor.pk}/changes/', {'devices': {str(device.pk): {'holder': holder}}})
            self.assertEqual(saved.status_code, 200, saved.content)
            device.refresh_from_db()
            self.assertEqual((device.holder_id, device.slot, device.place), (holder, None, None))
        self.assertEqual(self.send('patch', f'/api/devices/{cart.pk}/', {'notes': 'from its panel'}).status_code, 200)
        self.assertEqual(self.names(self.tv), ['Display 22'])

    def test_one_level_only_as_the_model_judges_it(self):
        put = lambda device, holder: (setattr(device, 'holder', holder), device.full_clean(), device.save())
        put(self.box, self.tv)
        with self.assertRaisesMessage(ValidationError, '"Apple TV 22" is in a stack, so nothing can be stacked on it'):
            put(self.bar, Device.objects.get(pk=self.box.pk))
        put(self.cam, Device.objects.get(pk=self.bar.pk))
        with self.assertRaisesMessage(ValidationError, 'one stack is never in another'):
            put(Device.objects.get(pk=self.bar.pk), self.tv)

    def test_retyping_to_a_rack_cart_or_shelf_is_refused_while_in_a_stack_or_topping_one(self):
        self.tried({'device': self.box.pk, 'holder': self.tv.pk})
        for device, says in ((self.box, '"Apple TV 22" is in a stack, so it cannot be made a Rack. Take it out of the stack first.'),
                             (self.tv, '"Display 22" tops a stack, so it cannot be made a Rack.')):
            answer = self.send('patch', f'/api/devices/{device.pk}/', {'type': self.rack_type.pk})
            self.assertEqual((answer.status_code, says in answer.json()['error']), (400, True), answer.content)
        self.display.role = 'storage'               # (nor is their type given such a role in Settings)
        with self.assertRaisesMessage(ValidationError, 'are in stacks'):
            self.display.full_clean()
        self.tried({'device': self.cam.pk, 'holder': self.rack.pk})
        self.rack_type.role = ''
        with self.assertRaisesMessage(ValidationError, 'hold other devices'):
            self.rack_type.full_clean()

    def test_a_refusal_names_nothing_the_login_is_not_shown(self):
        self.tried({'device': self.box.pk, 'holder': self.rack.pk})
        self.tried({'device': self.cam.pk, 'holder': self.tv.pk})
        self.keep_from_staff(self.rack_type, self.display)
        self.staff_may(map='edit')
        self.client.force_login(self.viewer)
        # (Each stands alone on its map, in a rack or a stack it is not shown: neither is named, nor what kind of thing it is.)
        for then, says in (({'device': self.bar.pk, 'holder': self.box.pk}, 'Nothing can be stacked on "Apple TV 22".'),
                           ({'device': self.bar.pk, 'holder': self.cam.pk}, 'Nothing can be stacked on "Speaker 22".')):
            self.refused(then, says)
            made = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'x': 0, 'y': 0, 'name': 'Mic 22', 'holder': then['holder']})
            moved = self.send('patch', f'/api/devices/{self.bar.pk}/', {'holder': then['holder']})
            self.assertEqual([(r.status_code, r.json()['error']) for r in (made, moved)], [(400, says)] * 2)
        self.assertEqual(self.names(self.tv), ['Display 22', 'Speaker 22'])

    def test_one_save_changes_several_stacks_together(self):
        said = self.steps({'device': self.box.pk, 'holder': self.tv.pk}, {'device': self.bar.pk, 'holder': self.cam.pk},
                          {'stack': self.tv.pk, 'order': [self.box.pk, self.tv.pk]}, {'device': self.cam.pk, 'holder': self.box.pk})
        self.assertEqual(said.status_code, 200, said.content)
        self.assertEqual(self.names(self.box), ['Apple TV 22', 'Display 22', 'Speaker 22', 'Soundbar 22'])
        for device in Device.objects.filter(holder=self.box):
            self.assertEqual((device.x, device.y, device.room), (5, 5, self.room))
        said = self.steps({'device': self.tv.pk, 'holder': None, 'x': 40, 'y': 10}, {'stack': self.box.pk, 'order': [self.bar.pk, self.box.pk, self.cam.pk]})
        self.assertEqual((said.status_code, self.names(self.bar)), (200, ['Soundbar 22', 'Apple TV 22', 'Speaker 22']), said.content)
        self.assertEqual(Device.objects.get(pk=self.tv.pk).room, self.office)

    def test_what_a_login_is_not_shown_is_saved_as_its_try_showed_and_it_is_not_told_of(self):
        from inventory.models import stack_up
        arrange = lambda *devices: stack_up([Device.objects.get(pk=d.pk) for d in devices], (5, 5, self.room.pk))
        arrange(self.tv, self.box, self.bar)
        self.keep_from_staff(self.box_type)
        self.staff_may(map='edit')
        self.client.force_login(self.viewer)
        sent = self.sent()
        self.assertEqual((self.box.pk in sent, sent[self.bar.pk]['place']), (False, 2))           # (a gap where it is)
        self.refused({'stack': self.tv.pk, 'order': [self.bar.pk, self.box.pk, self.tv.pk]}, 'The new order must list each device')
        # (What the login is not shown goes just after the device it was under, wherever that goes; and where a
        # stack's top is taken off it, it stays with the stack.)
        self.assertIn(['Soundbar 22', 'Display 22', 'Apple TV 22'], self.same({'stack': self.tv.pk, 'order': [self.bar.pk, self.tv.pk]}))
        arrange(self.tv, self.bar, self.box)
        self.assertIn(['Speaker 22', 'Display 22', 'Soundbar 22', 'Apple TV 22'], self.same({'device': self.tv.pk, 'holder': self.cam.pk}))
        self.assertIn(['Display 22', 'Soundbar 22', 'Apple TV 22'], self.same({'device': self.cam.pk, 'holder': None, 'x': 40, 'y': 10}))
        self.assertEqual((Device.objects.get(pk=self.box.pk).x, Device.objects.get(pk=self.box.pk).y), (12, 4))          # (where the stack stood)
        arrange(self.tv, self.bar, self.box)
        stacks = self.same({'device': self.tv.pk, 'x': 25, 'y': 5}, {'device': self.bar.pk, 'holder': None, 'x': 5, 'y': 5})
        self.assertIn(['Soundbar 22', 'Apple TV 22'], stacks)          # (moved, then one put back where it stood: as a top taken off)

    def test_a_stack_partly_hidden_from_the_login_saves_as_its_try_showed_it_after_several_steps(self):
        """(The case: the three under a display hidden from the login; the display dropped on a box, which tops
        them all, then put back on top. What its try shows, Save brings out, the box among the hidden three where the
        try put it.)"""
        from inventory.models import stack_up
        unseen = DeviceType.objects.create(name='Media Player', icon='other')
        hid = [Device.objects.create(floor=self.floor, room=self.room, type=unseen, name=f'Player {n}', x=5, y=5) for n in range(3)]
        stack_up([self.tv, *hid], (5, 5, self.room.pk))
        self.keep_from_staff(unseen)
        self.staff_may(map='edit')
        self.client.force_login(self.viewer)
        stacks = self.same({'device': self.tv.pk, 'holder': self.box.pk}, {'stack': self.box.pk, 'order': [self.tv.pk, self.box.pk]})
        self.assertIn('Apple TV 22', next(s for s in stacks if s[0] == 'Display 22'))


class ChainTests(StackBase):
    def test_a_chain_sent_in_one_save_comes_up_as_one_stack_whatever_its_depth(self):
        """Three deep (Display under the Apple TV, under the Soundbar, under the Speaker), sent by hand in one Save as
        no map sends it: one stack under the Speaker, all of it standing there, nothing two deep."""
        saved = self.client.get(f'/api/floors/{self.floor.pk}/').json()
        after = {**saved, 'devices': [{**d, 'holder': {self.tv.pk: self.box.pk, self.box.pk: self.bar.pk, self.bar.pk: self.cam.pk}.get(d['id'], d['holder'])}
                                      for d in saved['devices']]}
        self.assertEqual(self.send('post', f'/api/floors/{self.floor.pk}/changes/', differing(saved, after)).status_code, 200)
        self.assertEqual(self.names(self.cam), ['Speaker 22', 'Soundbar 22', 'Apple TV 22', 'Display 22'])
        self.cam.refresh_from_db()
        for d in Device.objects.filter(pk__in=[self.tv.pk, self.box.pk, self.bar.pk]):
            self.assertEqual((d.holder_id, d.x, d.y, d.held.exists()), (self.cam.pk, self.cam.x, self.cam.y, False), d.name)


class ElsewhereTests(StackBase):
    def setUp(self):
        super().setUp()
        for device in (self.box, self.bar):
            self.tried({'device': device.pk, 'holder': self.tv.pk})
        self.tried({'stack': self.tv.pk, 'order': [self.tv.pk, self.bar.pk, self.box.pk]})

    def test_a_map_file_keeps_each_stack_and_its_order(self):
        data = mapfile.dump_building(self.floor.building)
        data['building']['name'] = 'Northgate copy'
        copy = mapfile.load_building(data)
        tv = Device.objects.get(floor__building=copy, name='Display 22')
        self.assertEqual(self.names(tv), ['Display 22', 'Soundbar 22', 'Apple TV 22'])
        self.assertEqual(Building.objects.count(), 2)

    def test_a_map_file_with_a_type_this_version_does_not_have_reads_it_as_a_plain_one(self):
        data = mapfile.dump_building(self.floor.building)
        data['building']['name'] = 'Northgate copy'
        data['device_types'].append({'id': 999, 'name': 'Stack', 'color': '#5b6472', 'icon': 'stack', 'default_connection': 'none', 'role': 'stack', 'web': ''})
        for d in data['floors'][0]['devices']:
            if d['name'] == 'Display 22':
                d['type'] = 'Stack'
        copy = mapfile.load_building(data)
        kind = DeviceType.objects.get(name='Stack')
        self.assertEqual((kind.role, kind.icon), ('', 'other'))
        self.assertEqual(self.names(Device.objects.get(floor__building=copy, name='Display 22')), ['Display 22', 'Soundbar 22', 'Apple TV 22'])

    def test_search_says_a_device_is_in_its_tops_stack(self):
        found = [r for r in self.client.get('/api/search/?q=Apple').json()['results'] if r['kind'] == 'device']
        self.assertIn("in Display 22's stack", found[0]['where'])
