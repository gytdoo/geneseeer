"""Things that went wrong once and are kept fixed. Each says what in its
name; they are together only because they are about everything."""
import argparse
import gc
import hashlib
import io
import json
import os
import random
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TransactionTestCase

from config import hosting, web
from inventory import access, exports, mapfile, people, pictures, security
from inventory.map_page import listed_people
from inventory.models import Account, Building, Device, DeviceType, Download, Drop, Floor, Person, Product, Role, Room, SwitchPort
from .base import Base, PeopleBase, cookie, picture
from .test_logins import LoginsBase
from .test_public_links import LinksBase


class RegressionTests(Base):
    def test_renamed_device_can_resave_its_wiring(self):
        self.client.force_login(self.it)
        panel = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Patch Panel', role='panel'),
                                      name='Panel 1', x=2, y=2, port_count=24)
        ap = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-22', x=10, y=10)
        url = f'/api/devices/{ap.id}/'
        first = self.send('patch', url, {'wiring': {'panel': panel.id, 'panel_port': '7'}}).json()
        self.assertEqual(first['wiring']['jack'], '')                  # a ceiling cable has no jack label to show
        self.send('patch', url, {'name': 'AP-22 ceiling'})
        again = self.send('patch', url, {'wiring': {'panel': panel.id, 'panel_port': '7'}})
        self.assertEqual(again.status_code, 200, again.content)
        self.assertEqual(Drop.objects.count(), 1)                      # still the one cable record

    def test_map_file_keeps_everything(self):
        self.client.force_login(self.it)
        panel = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Patch Panel', role='panel'),
                                      name='Panel 1', x=2, y=2, port_count=24, connection='none')
        cart = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Chromebook Cart', role='cart'), name='Cart',
                                     x=6, y=6, connection='none')
        self.send('patch', f'/api/devices/{cart.id}/', {'contents': [{'quantity': 30, 'name': 'Chromebooks'}]})
        tv = Device.objects.create(floor=self.floor, type=self.ap, name='TV', x=12, y=6, connection='wifi', dhcp=True,
                                   subnet='255.255.255.0', gateway='10.0.0.1')
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 5, 'y': 15, 'route': [[5, 2], [2, 2]],
                                                 'route_notes': 'ceiling', 'wiring': {'state': 'off', 'panel': panel.id, 'panel_port': '3'}}).json()
        saved = self.client.get(f'/mapfiles/{self.floor.building_id}/export/')
        self.assertContains(self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', saved.content), 'replace': 'on'}, follow=True),
                            'Imported Northgate')
        back = Drop.objects.get(label=jack['label'])
        self.assertEqual((back.state, back.panel.name, back.panel_port, back.route, back.route_notes, back.x),
                         ('off', 'Panel 1', '3', [[5, 2], [2, 2]], 'ceiling', 5))
        tv = Device.objects.get(name='TV')
        self.assertEqual((tv.connection, tv.dhcp, tv.subnet, tv.gateway), ('wifi', True, '255.255.255.0', '10.0.0.1'))
        self.assertEqual(str(Device.objects.get(name='Cart').items.get()), '30 × Chromebooks')
        self.assertEqual(Device.objects.get(name='Panel 1').port_count, 24)
        # A file with nonsense in it changes nothing.
        bad = json.loads(saved.content)
        bad['floors'][0]['jacks'][0]['route'] = 'not a route'
        r = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(bad).encode()), 'replace': 'on'}, follow=True)
        self.assertContains(r, '<strong>Not imported.</strong>')
        self.assertEqual(Drop.objects.count(), 1)


class HardeningTests(Base):
    """What holds under odd input and strain."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW1', x=5, y=5)

    def test_media_is_judged_by_its_real_path(self):
        from django.conf import settings
        folder = Path(settings.MEDIA_ROOT)
        from inventory.models import Product
        for sub in ('people', 'underlays', 'models'):
            (folder / sub).mkdir(parents=True)
            (folder / sub / 'x.png').write_bytes(b'png')
        Person.objects.create(last_name='Bob', photo='people/x.png')            # each picture is somebody's or something's
        Product.objects.create(name='AP-515', picture='models/x.png')
        self.assertEqual(self.client.get('/media/people/x.png').status_code, 200)
        self.assertEqual(self.client.get('/media/underlays/x.png').status_code, 404)        # no floor shows it
        self.floor.underlay = 'underlays/x.png'
        self.floor.save()
        self.assertEqual(self.client.get('/media/underlays/x.png').status_code, 200)
        self.staff_may(people='')
        self.client.force_login(self.viewer)
        for path in ('/media/people/x.png', '/media//people/x.png', '/media/./people/x.png', '/media/models/../people/x.png'):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        self.assertEqual(self.client.get('/media/models/x.png').status_code, 200)
        Building.objects.update(hidden=True)
        self.assertEqual(self.client.get('/media/underlays/x.png').status_code, 404)        # a building they may not see

    def test_one_bad_setting_does_not_reset_the_rest(self):
        from config import hosting
        hosting.save({'throttle_tries': 9, 'email_domain': 'schools.example.org'})
        saved = json.loads(hosting.file().read_text())
        for bad in ({'port': '80a'}, {'hosts': 5}, {'listen': []}, {'backup_every': None}):
            hosting.file().write_text(json.dumps({**saved, **bad}))
            hosting._read['stamp'] = None
            now = hosting.load()
            self.assertEqual((now['throttle_tries'], now['email_domain']), (9, 'schools.example.org'), bad)
        hosting.file().write_text(json.dumps(saved))
        hosting._read['stamp'] = None

    def test_a_backup_must_be_one_this_version_can_run(self):
        import sqlite3
        from inventory import backups
        fake = Path(tempfile.mkdtemp()) / 'fake.sqlite3'
        self.addCleanup(shutil.rmtree, fake.parent, ignore_errors=True)
        db = sqlite3.connect(fake)
        db.executescript('create table inventory_device(a); create table inventory_room(a); create table auth_user(a);')
        db.close()
        with self.assertRaises(ValueError):
            backups.check(fake)

    def test_only_ordinary_numbers(self):
        raw = lambda method, url, text: getattr(self.client, method)(url, text, content_type='application/json')
        new = '{"floor": %d, "type": %d, "name": "zz", "x": %%s, "y": 5}' % (self.floor.pk, self.ap.pk)
        for bad in ('1e999', 'NaN', 'Infinity', '1e300'):
            self.assertEqual(raw('post', '/api/devices/', new % bad).status_code, 400, bad)
        self.assertFalse(Device.objects.filter(name='zz').exists())
        for points in ('[[0,0],[1e999,0],[5,5]]', '[[30,0],[40,0],[50,0]]', '[[30,0],[30,0],[30,0]]'):
            self.assertEqual(raw('post', f'/api/floors/{self.floor.pk}/changes/', '{"rooms": {"%d": %s}}' % (self.room.pk, points)).status_code, 400, points)
        self.assertEqual(raw('post', '/api/rooms/', '[' * 100000).status_code, 400)
        self.assertEqual(self.send('post', f'/api/floors/{self.floor.pk}/changes/', {'rooms': {self.room.pk: [[i, i * i] for i in range(201)]}}).status_code, 400)

    def test_a_refused_change_leaves_nothing_behind(self):
        from inventory.models import Product
        r = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'name': 'AP', 'x': 1, 'y': 1,
                                                'model': 'Zzz Orphan 9000', 'ip': 'bad'})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Product.objects.filter(name__contains='Orphan').exists())
        r = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'name': 'AP', 'x': 1, 'y': 1, 'model': None})
        self.assertEqual((r.status_code, Product.objects.count()), (201, 0))

    def test_a_device_that_goes_frees_its_port(self):
        panel = Device.objects.create(floor=self.floor, type=DeviceType.objects.create(name='Patch Panel', role='panel'), name='PP', x=6, y=6, port_count=24)
        wiring = {'wiring': {'panel': panel.pk, 'panel_port': '5', 'switch': self.switch.pk, 'port': '2'}}
        for leave in ('delete', 'wifi'):
            ap = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'name': leave, 'x': 1, 'y': 1}).json()
            self.assertEqual(self.send('patch', f'/api/devices/{ap["id"]}/', wiring).status_code, 200)
            if leave == 'delete':
                self.client.delete(f'/api/devices/{ap["id"]}/')
            else:
                self.send('patch', f'/api/devices/{ap["id"]}/', {'connection': 'wifi'})
        other = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'name': 'next', 'x': 2, 'y': 2}).json()
        self.assertEqual(self.send('patch', f'/api/devices/{other["id"]}/', wiring).status_code, 200)
        self.assertEqual(Drop.objects.filter(x=None).count(), 1)
        # Ports are only made on gear that has them.
        r = self.send('patch', f'/api/devices/{other["id"]}/', {'wiring': {'switch': other['id'] and Device.objects.get(name='wifi').pk, 'port': '1'}})
        self.assertEqual(r.status_code, 400)

    def test_jacks_follow_rooms(self):
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.pk, 'x': 50, 'y': 50}).json()
        self.assertIsNone(Drop.objects.get(pk=jack['id']).room)
        room = self.send('post', '/api/rooms/', {'floor': self.floor.pk, 'name': 'New', 'points': [[40, 40], [60, 40], [60, 60], [40, 60]]}).json()
        self.assertEqual(Drop.objects.get(pk=jack['id']).room_id, room['id'])
        self.send('post', f'/api/floors/{self.floor.pk}/changes/', {'rooms': {room['id']: [[140, 40], [160, 40], [160, 60], [140, 60]]}})       # (moved away on the map, and saved)
        self.assertIsNone(Drop.objects.get(pk=jack['id']).room)
        self.assertEqual(self.send('post', '/api/jacks/', {'floor': self.floor.pk, 'x': 1, 'y': 1, 'label': 'L' * 80}).status_code, 400)

    def test_awkward_text_does_not_break_exports(self):
        Device.objects.create(floor=self.floor, type=self.ap, name='AP', x=1, y=1, notes='pasted\x0bfrom word ' + 'long ' * 400)
        for kind in ('csv', 'xlsx', 'pdf'):
            self.assertEqual(self.client.get(f'/inventory/?view=list&export={kind}').status_code, 200, kind)
        from inventory import exports
        self.assertEqual(exports.safe_cell('\t=1+1')[0], "'")

    def test_filters_take_anything_typed(self):
        huge = '9' * 23
        for url in (f'/people/?building={huge}', f'/inventory/?building={huge}', f'/inventory/?switch={huge}',
                    '/inventory/?view=list&q=' + '+'.join(['word'] * 40), '/people/?q=' + '+'.join(['word'] * 40)):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_staff_exports_say_nothing_about_hidden_gear(self):
        self.keep_from_staff(self.sw)
        self.switch.name = 'SecretSwitch'
        self.switch.save()
        ap = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'name': 'AP', 'x': 1, 'y': 1}).json()
        self.send('patch', f'/api/devices/{ap["id"]}/', {'wiring': {'switch': self.switch.pk, 'port': '7', 'vlan': '99'}})
        self.client.force_login(self.viewer)
        out = self.client.get(f'/inventory/?view=list&export=csv&switch={self.switch.pk}')
        self.assertNotIn('secretswitch', out['Content-Disposition'].lower())
        self.assertNotIn('SecretSwitch', self.client.get('/inventory/?view=list&export=csv').content.decode())
        self.assertNotContains(self.client.get(f'/inventory/?switch={self.switch.pk}'), 'SecretSwitch')
        up = self.client.get(f'/api/devices/{ap["id"]}/').json()['wiring']['uplink']
        self.assertEqual((up['switch'], up['switch_id'], up['port'], up['vlan'], up['hidden']), ('a switch', None, '', '', True))          # (said as not shown, not as a port still to be found)

    def test_settings_are_all_or_nothing_and_the_log_is_one_line_each(self):
        import logging
        self.assertEqual(self.client.post('/settings/', {'newbuilding': 'Half', 'throttle_tries': 'abc'}).status_code, 302)
        self.assertFalse(Building.objects.filter(name='Half').exists())
        seen = []
        handler = logging.Handler()
        handler.emit = lambda record: seen.append(record.getMessage())
        logger = logging.getLogger('geneseeer')
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(logger.setLevel, logger.level)
        logger.setLevel(logging.INFO)
        self.client.logout()
        self.client.post('/accounts/login/', {'username': 'x\n2026-11-12 23:00:00  Logged in: boss (admin)', 'password': 'no'})
        self.assertTrue(seen and all('\n' not in line for line in seen))

    def test_a_refused_save_keeps_the_photo_and_a_map_file_cannot_borrow_one(self):
        from django.conf import settings
        from inventory import mapfile
        photo = Path(settings.MEDIA_ROOT) / 'people' / 'ann.png'
        photo.parent.mkdir(parents=True)
        photo.write_bytes(b'png')
        ann = Person.objects.create(first_name='Ann', last_name='Lee', photo='people/ann.png', email='ann@example.org')
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post('/people/', {f'p{ann.pk}-last': 'Lee', f'p{ann.pk}-remove': '1', 'new-first': 'OnlyFirst'})
        self.assertTrue(Person.objects.filter(pk=ann.pk).exists() and photo.exists())
        mapfile.load_building({'format': mapfile.FORMAT, 'version': mapfile.VERSION, 'building': {'name': 'Borrower'}, 'floors': [
            {'name': 'G', 'underlay': 'people/ann.png', 'rooms': [
                {'id': 1, 'name': 'R', 'points': [[0, 0], [5, 0], [5, 5], [0, 5]],
                 'occupants': [{'name': 'Ann Lee', 'email': 'changed@example.org', 'notes': 'rewritten'}]}]}]})
        self.assertFalse(Floor.objects.get(building__name='Borrower').underlay)
        ann.refresh_from_db()
        self.assertEqual((ann.email, ann.notes), ('ann@example.org', ''))
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post('/people/', {f'p{ann.pk}-last': 'Lee', f'p{ann.pk}-remove': '1'})
        self.assertFalse(photo.exists())

    def test_a_type_works_as_what_settings_say_not_what_it_is_called(self):
        self.sw.name = 'Core'
        self.sw.save()
        heater = DeviceType.objects.create(name='Panel heater')
        ap = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'name': 'AP', 'x': 1, 'y': 1}).json()
        self.assertEqual(self.send('patch', f'/api/devices/{ap["id"]}/', {'wiring': {'switch': self.switch.pk, 'port': '3'}}).status_code, 200)
        detail = self.client.get(f'/api/devices/{ap["id"]}/?edit=1').json()
        self.assertEqual(([c[1] for c in detail['choices']['switches']], detail['choices']['panels']), (['SW1'], []))
        warm = Device.objects.create(floor=self.floor, type=heater, name='Heater', x=3, y=3)
        self.assertEqual(self.send('patch', f'/api/devices/{ap["id"]}/', {'wiring': {'panel': warm.pk, 'panel_port': '1'}}).status_code, 400)
        self.client.post('/settings/types/', {f'type{heater.pk}-name': 'Panel heater', f'type{heater.pk}-icon': 'other', f'type{heater.pk}-color': '#1f6feb',
                                              f'type{heater.pk}-connection': 'wired', f'type{heater.pk}-role': 'panel'})
        self.assertEqual(DeviceType.objects.get(pk=heater.pk).role, 'panel')

    def test_two_people_editing_one_thing_do_not_overwrite_each_other(self):
        mine = self.client.get(f'/api/devices/{self.switch.pk}/').json()['stamp']
        # Someone else saves it; a drag by them does not count, nor would one by me.
        self.assertEqual(self.send('patch', f'/api/devices/{self.switch.pk}/', {'notes': 'theirs', 'seen': mine}).status_code, 200)
        r = self.send('patch', f'/api/devices/{self.switch.pk}/', {'notes': 'mine', 'seen': mine})
        self.assertEqual((r.status_code, 'someone else' in r.json()['error']), (409, True))
        self.assertEqual(Device.objects.get(pk=self.switch.pk).notes, 'theirs')
        self.assertEqual(self.send('patch', f'/api/devices/{self.switch.pk}/', {'x': 9, 'y': 9}).status_code, 200)       # no "seen": a drag or an undo
        room = self.client.get(f'/api/floors/{self.floor.pk}/').json()['rooms'][0]
        self.assertEqual(self.typed('rooms', room['id'], {'name': 'Theirs', 'seen': room['stamp']}).status_code, 200)
        self.assertEqual(self.typed('rooms', room['id'], {'name': 'Mine', 'seen': room['stamp']}).status_code, 409)
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.pk, 'x': 2, 'y': 2}).json()
        self.assertEqual(self.typed('jacks', jack['id'], {'notes': 'theirs', 'seen': jack['stamp']}).status_code, 200)
        self.assertEqual(self.typed('jacks', jack['id'], {'notes': 'mine', 'seen': jack['stamp']}).status_code, 409)


class GuardsKeptTests(Base):
    """What a login is told and the log says, numbers and names taken as they are, and settings and saves that hold."""

    def setUp(self):
        super().setUp()
        self.panel_type = DeviceType.objects.create(name='Patch Panel', role='panel')
        self.switch = Device.objects.create(floor=self.floor, type=self.sw, name='SECRET-SW', x=5, y=5, port_count=4)
        self.panel = Device.objects.create(floor=self.floor, type=self.panel_type, name='PP1', x=6, y=5, port_count=4)
        self.client.force_login(self.it)

    def test_staff_learn_nothing_of_hidden_gear_through_what_it_is_wired_to(self):
        jack = self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': 3, 'y': 3, 'label': 'A', 'wiring': {
            'state': 'on', 'panel': self.panel.id, 'panel_port': '1', 'switch': self.switch.id, 'port': '2', 'vlan': '20'}}).json()
        self.keep_from_staff(self.sw)
        self.client.force_login(self.viewer)
        seen = json.dumps(self.client.get(f'/api/devices/{self.panel.id}/').json())         # the panel's own table of ports
        self.assertNotIn('SECRET-SW', seen)
        self.assertNotIn('"vlan": "20"', seen)
        self.keep_from_staff(self.sw, self.panel_type)                                     # and a jack on a hidden panel
        seen = self.client.get(f'/api/jacks/{jack["id"]}/').json()
        self.assertEqual((seen['panel'], seen['panel_name'], seen['panel_port']), (None, '', ''))

    def test_guests_are_not_told_roles_by_search(self):
        self.room.people.add(Person.objects.create(first_name='Big', last_name='Bob', role='SECRETROLE'))
        Building.objects.update(hidden=False)
        self.assertIn('SECRETROLE', json.dumps(self.client.get('/api/search/?q=Bob').json()))
        self.client.force_login(access.set_guest(True))
        found = json.dumps(self.client.get('/api/search/?q=Bob').json())
        self.assertNotIn('Big Bob', found)              # (not given People, as it starts: nobody's name, nor the room found by it)
        self.assertNotIn('SECRETROLE', found)

    def test_places_are_ordinary_numbers_and_a_cable_with_no_jack_is_not_a_jack(self):
        for bad in ('nan', 'inf', True, None, 1e9):
            self.assertEqual(self.send('post', '/api/jacks/', {'floor': self.floor.id, 'x': bad, 'y': 3}).status_code, 400, bad)
            if bad is not True:             # a device's place is read as a number, so true is 1 there
                self.assertEqual(self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': self.ap.id, 'name': 'X', 'x': bad, 'y': 3}).status_code, 400, bad)
        self.assertEqual((Drop.objects.count(), Device.objects.filter(name='X').count()), (0, 0))
        ap = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': self.ap.id, 'name': 'AP-1', 'x': 2, 'y': 2}).json()
        self.send('patch', f'/api/devices/{ap["id"]}/', {'wiring': {'panel': self.panel.id, 'panel_port': '3'}})
        row = next(line for line in self.client.get('/inventory/?export=csv').content.decode().splitlines() if 'AP-1' in line)
        self.assertEqual(row.count('AP-1'), 1)              # its name, and not again in the Jack column

    def test_a_building_with_only_jacks_is_not_empty_and_people_are_found_word_by_word(self):
        other = Building.objects.create(name='Annex')
        Drop.objects.create(floor=Floor.objects.create(building=other), label='A', x=1, y=1)
        r = self.client.post('/settings/buildings/', {f'b{other.pk}-name': 'Annex', f'b{other.pk}-remove': '1'}, follow=True)
        self.assertContains(r, 'still has rooms, devices or wall jacks')
        self.assertTrue(Building.objects.filter(pk=other.pk).exists())
        Person.objects.create(first_name='Zed', last_name='Quill')
        self.assertContains(self.client.get('/people/?q=zed+quill'), 'Zed Quill')
        self.assertNotContains(self.client.get('/people/?q=zed+bill'), 'Zed Quill')

    def test_a_port_change_is_logged_by_name(self):
        from inventory import security
        port = SwitchPort.objects.create(switch=self.switch, name='7')
        with self.assertLogs(security.log, 'INFO') as logged:
            self.send('patch', f'/api/ports/{port.id}/', {'enabled': True})
        self.assertIn('switch port "7 on SECRET-SW"', logged.output[-1])

    def test_a_hosting_file_that_cannot_be_read_keeps_what_was_in_use(self):
        from config import hosting
        hosting.save({'port': 8123, 'throttle_tries': 9})
        self.assertEqual(hosting.load()['throttle_tries'], 9)
        hosting.file().write_text('{"port": 8123,}')            # a hand edit gone wrong
        now = hosting.load()
        self.assertEqual((now['port'], now['throttle_tries'], bool(hosting.broken())), (8123, 9, True))
        self.assertEqual(hosting.save({'backup_every': 'week'}), (['Schedule'], []))
        using = {**hosting.load(), 'port': 8000}
        self.assertEqual(hosting.save({'port': 8124})[1], ['Port'])
        self.assertEqual(hosting.waiting(using), [('Port', 8000, 8124)])

    def test_two_saves_in_the_same_instant_are_both_seen(self):
        """On many systems a file's time moves in steps of a few thousandths of a second, so two saves can carry
        the same one: the second must be seen all the same. (Found on Ubuntu 24.04, where a save straight after
        another was not; here the clock is held still to make every system that system.)"""
        import os
        from config import hosting
        hosting.save({'port': 8123})
        at = hosting.file().stat().st_mtime_ns
        for port in (8124, 8125, 8126):
            hosting.save({'port': port})
            os.utime(hosting.file(), ns=(at, at))                           # the same time as the save before it, to the nanosecond
            self.assertEqual(hosting.load()['port'], port)

    def test_no_kind_of_line_break_in_a_name_starts_a_new_log_line(self):
        from config import hosting
        from inventory import activity_page, security
        self.client.logout()
        for mark in ('\n', '\r', '\x85', '\u2028', '\u2029'):
            with self.assertLogs(security.log, 'INFO') as logged:
                self.client.post('/accounts/login/', {'username': f'x{mark}2026-11-13 09:00:01  Logged in: boss', 'password': 'nope'})
            self.assertNotIn(mark, logged.output[-1], repr(mark))
            (hosting.DATA / 'geneseeer.log').write_text(f'2026-11-13 09:00:00  Wrong password for x{"" if mark == chr(10) else mark}2026-11-13 09:00:01  Logged in: boss\n')
            self.assertEqual(len(activity_page.log_lines()), 1, repr(mark))

    def test_a_port_something_else_is_using_is_refused_when_saved(self):
        import socket
        from config import hosting
        hosting.port_problem = self.really_try_port             # (this once: against a port the test itself has taken)
        with socket.socket() as taken:
            taken.bind(('', 0))
            taken.listen()
            r = self.client.post('/settings/server/', {'action': 'settings_save', 'port': str(taken.getsockname()[1])}, follow=True)
        self.assertContains(r, 'already in use')

    def test_log_lines_carry_their_kind(self):
        import logging
        from config import hosting
        from inventory import activity_page, security
        kinds = []
        for logger, level, said in ((security.logins, logging.INFO, 'Logged in: it'), (security.logins, logging.WARNING, 'Wrong password for "it"'),
                                    (security.changes, logging.INFO, 'it changed the device "Error cart"'), (security.log, logging.INFO, 'Restarting.'),
                                    (logging.getLogger('django.request'), logging.ERROR, 'Internal Server Error')):
            record = logger.makeRecord(logger.name, level, '', 0, said, (), None)
            security.with_kind(record)
            kinds.append(record.kind)
        self.assertEqual(kinds, ['login', 'login', 'change', 'server', 'problem'])              # a wrong password is part of the login history
        (hosting.DATA / 'geneseeer.log').write_text(
            '2026-11-13 09:00:00  [change] it changed the device "Error cart" (notes)\n'       # a line is filed by its tag, not judged by its words
            '2026-11-13 09:01:00  [problem] Wrong password for "it" from 10.20.2.99\n')
        self.assertEqual([(line['kind'], line['text'][:14]) for line in activity_page.log_lines()],
                         [('problem', 'Wrong password'), ('change', 'it changed the')])


# ---------- the data kept right: files out of sight, merges, thinning, ports, namesakes, a full disk ----------

def upload(name='driver.exe', body=b'MZ\x90\x00 a driver'):
    return SimpleUploadedFile(name, body, content_type='application/octet-stream')

class UnseenFilesTests(Base):
    """A delete by a login that is never shown device and model files takes those files with it, from disk."""

    def setUp(self):
        super().setUp()
        self.model = Product.objects.create(maker='Cisco', name='C9200-48P', kind='Switch')
        self.core = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='CORE-1', x=5, y=5, product=self.model)
        self.client.force_login(self.it)
        r = self.client.post('/api/files/', {'device': self.core.pk, 'file': [upload('core-1-running-config.txt', b'hostname CORE-1\n')], 'for': 'device'})
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.post('/api/files/', {'device': self.core.pk, 'file': [upload('c9200-firmware.bin', b'\x7fELF firmware')], 'for': 'model'})
        self.assertEqual(r.status_code, 201, r.content)
        self.own = Download.objects.get(device=self.core)
        self.firmware = Download.objects.get(product=self.model)
        self.paths = [Path(self.own.file.path), Path(self.firmware.file.path)]
        self.assertTrue(all(p.exists() for p in self.paths))

    def test_a_map_editor_never_shown_device_files_cannot_wipe_a_switchs_configuration_by_deleting_the_switch(self):
        self.staff_may(map='edit', device_files='')               # edits the map; is shown no device or model files at all
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(f'/api/devices/{self.core.pk}/').json()['files'], [])      # (shown no sign of them)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.delete(f'/api/devices/{self.core.pk}/')
        gone = not Device.objects.filter(pk=self.core.pk).exists()
        # Either the delete is refused (the device has files this login may not manage), or the file outlives it.
        self.assertFalse(gone and not self.paths[0].exists(),
                         f'status {r.status_code}: the device and its configuration file (never shown to this login) are both gone')

    def test_an_inventory_editor_never_shown_model_files_cannot_wipe_a_models_firmware_by_deleting_the_model(self):
        self.staff_may(inventory='edit', device_files='')
        self.client.force_login(self.viewer)
        r = self.client.post('/inventory/', {f'm{self.model.pk}-remove': 'on'}, headers={'X-Requested-With': 'fetch'})      # (Base runs what waits for the commit)
        gone = not Product.objects.filter(pk=self.model.pk).exists()
        self.assertFalse(gone and not self.paths[1].exists(), f'{r.json()}: the model and its firmware file (never shown to this login) are both gone')


class MergeTests(PeopleBase):
    """Two entries merged into one: what the one merged away had."""

    def test_a_merge_keeps_the_login_of_the_one_merged_away(self):
        self.bob.email = 'big.bob@school.example'
        self.bob.save()
        with self.captureOnCommitCallbacks(execute=True):
            bob = self.email_login(self.bob, password='Bobs-own-pass-1')
        # An admin gave Bob's login permissions of its own (People: Edit, Inventory: View).
        own = Role.objects.create(key=None, name='', map='view', inventory='view', people='edit', downloads='view', hidden_buildings=False)
        Account.objects.filter(user=bob).update(role=own)
        # Someone with People: Edit (no Settings, never shown logins) merges Bob into the other entry for him.
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        with self.captureOnCommitCallbacks(execute=True):
            said = self.client.post('/people/', {f'p{self.garner.pk}-merge': str(self.bob.pk)}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        User = get_user_model()
        kept = Account.objects.filter(person=self.garner).select_related('user', 'role').first()
        self.assertIsNotNone(kept, 'the merged person has no login at all')
        self.assertTrue(kept.user.check_password('Bobs-own-pass-1'), f'login {kept.user.username} is a new one: Bob\'s own password is gone')
        self.assertEqual(kept.role.people, 'edit', 'the permissions an admin gave Bob\'s login are gone')
        self.assertTrue(User.objects.filter(pk=bob.pk).exists())


    def test_a_merge_that_takes_a_login_someone_set_up_says_so(self):
        """Both entries have a login: the one kept keeps its own, and the other's goes with the entry merged away. Where
        that one was set up (a password someone chose, and whatever an admin gave it), an admin is told, on the page and
        in the log. Of anyone else's merge the log alone says it: logins are the admins' to see."""
        from django.contrib.messages import get_messages

        def merged(user, keep, other):
            """What the page said and the log was given, as this login merges other into keep on keep's page."""
            self.client.force_login(user)
            with self.assertLogs('geneseeer.change', 'INFO') as log, self.captureOnCommitCallbacks(execute=True):
                r = self.client.post(f'/people/{keep.pk}/', {f'p{keep.pk}-merge': str(other.pk)}, headers={'X-Requested-With': 'fetch'})
            self.assertTrue(r.json()['ok'], r.json())
            return str(list(get_messages(r.wsgi_request))[-1]), [line.getMessage() for line in log.records]

        ann, amy, al, abe = (Person.objects.create(first_name=first, last_name=last) for first, last in (('Ann', 'Lee'), ('Amy', 'Ray'), ('Al', 'Poe'), ('Abe', 'Fox')))
        with self.captureOnCommitCallbacks(execute=True):
            for person in (ann, al):
                self.email_login(person, password='Their-own-pass-1')           # (set up; Amy's and Abe's logins have no password yet)
        said = 'Merged Ann Lee into Amy Ray, deleting the login alee@school.example (set up): Amy Ray keeps their own, not set up yet.'
        self.assertEqual(merged(self.it, amy, ann), (f'Saved. {said}', [f'it changed people: {said}']))
        kept = Account.objects.select_related('user').get(person=amy).user
        self.assertEqual((kept.username, kept.has_usable_password(), get_user_model().objects.filter(username='alee@school.example').exists()), ('aray@school.example', False, False))
        # One who edits People and is no admin: the page says the merge, the log what went with it.
        self.staff_may(people='edit')
        self.assertEqual(merged(self.viewer, abe, al), ('Saved. Merged Al Poe into Abe Fox.', [
            'staff merged Al Poe into Abe Fox, deleting the login apoe@school.example (set up): Abe Fox keeps their own, not set up yet', 'staff changed people: Merged Al Poe into Abe Fox.']))
        # A login nobody had set up goes without a word, as before; and where the one kept is set up too, that is all there is to say.
        cy, cora = Person.objects.create(first_name='Cy', last_name='Dunn'), Person.objects.create(first_name='Cora', last_name='Dunne')
        with self.captureOnCommitCallbacks(execute=True):
            self.email_login(cora)
        self.assertEqual(merged(self.it, cora, cy)[0], 'Saved. Merged Cy Dunn into Cora Dunne.')
        with self.captureOnCommitCallbacks(execute=True):
            self.email_login(amy)
        self.assertEqual(merged(self.it, cora, amy)[0], 'Saved. Merged Amy Ray into Cora Dunne, deleting the login aray@school.example (set up): Cora Dunne keeps their own.')


class ThinningTests(Base):
    """Scheduled backups thinned out to as many as are kept."""

    def test_the_backup_just_taken_is_never_the_one_thinned_away(self):
        from inventory import backups
        place = backups.folder()
        later = time.time() + 300 * 86400
        for name in ('geneseeer-20270801-020000', 'geneseeer-20270802-020000'):       # taken while the clock was months ahead
            (place / name).mkdir()
            (place / name / 'db.sqlite3').write_bytes(b'')
            os.utime(place / name, (later, later))
        newest = backups.make(place, backups.new_name(), '', [], lambda target: target.write_bytes(b''))
        backups.thin(place)
        self.assertTrue(newest.exists(), 'the scheduled backup just taken was thinned away at once')
        self.assertTrue(backups.overdue() or newest.exists(), 'and nothing says backups are not being kept')


class PortCountTests(Base):
    """A switch's port count typed lower (a slip: 4 for 48, or the box emptied) on the map's form."""

    def test_lowering_the_port_count_keeps_what_was_recorded_of_its_ports(self):
        from inventory.models import SwitchPort
        switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='IDF-2', x=3, y=3, port_count=48)
        SwitchPort.objects.bulk_create(SwitchPort(switch=switch, name=str(n)) for n in range(1, 49))
        SwitchPort.objects.filter(switch=switch, name__in=['30', '31']).update(vlan='120 Cameras', enabled=False)       # recorded while tracing; nothing plugged in now
        self.client.force_login(self.it)
        r = self.send('patch', f'/api/devices/{switch.pk}/', {'port_count': 4})
        self.assertEqual(r.status_code, 200, r.content)
        self.send('patch', f'/api/devices/{switch.pk}/', {'port_count': 48})          # put right a moment later
        self.assertEqual(sorted(SwitchPort.objects.filter(switch=switch, name__in=['30', '31']).values_list('vlan', 'enabled')),
                         [('120 Cameras', False), ('120 Cameras', False)], 'the VLANs and states recorded for ports 30 and 31 are gone')


class UnseenLinesTests(PeopleBase):
    """A person deleted from the People list by a login that is never shown who has what."""

    def test_a_people_editor_never_shown_who_has_what_cannot_delete_what_someone_carries_with_them(self):
        from inventory.models import Item
        self.give_bob_a_laptop()                                      # (as the admin: Bob carries a MacBook Air)
        self.assertEqual(self.bob.items.count(), 1)
        self.staff_may(people='edit', equipment=False)
        self.client.force_login(self.viewer)
        said = self.client.post('/people/', {f'p{self.bob.pk}-remove': 'on'}, headers={'X-Requested-With': 'fetch'}).json()
        gone = not Person.objects.filter(pk=self.bob.pk).exists()
        self.assertFalse(gone and not Item.objects.filter(name__icontains='macbook').exists(),
                         f'{said}: Bob and the laptop he carries (never shown to this login) are both gone')


class NamesakeTests(PeopleBase):
    """Two people of one name (a district of two thousand has some): a save that names one of them by name."""

    def setUp(self):
        super().setUp()
        from inventory.models import Building, Floor, Room
        south = Floor.objects.create(building=Building.objects.create(name='Southside'))
        self.other_room = Room.objects.create(floor=south, number='4', name='Counseling', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        self.counselor = Person.objects.create(first_name='Maria', last_name='Garcia', role='Counselor')       # made first: first by id
        self.counselor.rooms.add(self.other_room)
        self.teacher = Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade')
        self.teacher.rooms.add(self.room)

    def test_assigning_a_device_by_a_name_two_people_share_is_not_a_guess(self):
        self.client.force_login(self.it)
        said = self.client.post('/inventory/?view=list', {f'd{self.pad.pk}-person': 'Maria Garcia'}, headers={'X-Requested-With': 'fetch'}).json()
        self.pad.refresh_from_db()
        self.assertFalse(said['ok'] and self.pad.person_id is not None,
                         f'{said}: assigned to {self.pad.person} with nothing said, though two people are called Maria Garcia')

    def test_files_for_a_staff_member_named_by_a_shared_name_are_not_filed_under_a_guess(self):
        Account.objects.create(user=self.it, own_files=True)          # (an admin with My files, and another: Users is there, to add someone's in)
        Account.objects.create(user=get_user_model().objects.create_user('second-admin', password='x', is_staff=True), own_files=True)
        self.client.force_login(self.it)
        said = self.client.post('/downloads/people/', {'new-file': [upload('Counseling notes.pdf', b'%PDF private')], 'new-for': 'person', 'new-person': 'Maria Garcia'},
                                headers={'X-Requested-With': 'fetch'}).json()
        f = Download.objects.filter(filename='Counseling notes.pdf').first()
        self.assertFalse(said['ok'] and f is not None, f'{said}: filed for {f.person if f else None} ({f.person.role if f else ""}) with nothing said')


class DiskFullTests(Base):
    """Files let go of as they arrive because the disk is all but full (uploads.OnDisk), on the pages that add files
    beside what else they save: a model's page and a person's."""

    def setUp(self):
        super().setUp()
        self.model = Product.objects.create(maker='Aruba', name='AP-515', kind='Access point')
        self.teacher = Person.objects.create(first_name='Avery', last_name='Collins', role='5th grade')
        self.teacher.rooms.add(self.room)
        self.client.force_login(self.it)

    def post_while_full(self, url, fields):
        from unittest import mock
        from django.test import override_settings
        with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0), mock.patch('inventory.uploads.EVERY', 1), \
                mock.patch('inventory.uploads.shutil.disk_usage', return_value=mock.Mock(free=0)):
            return self.client.post(url, fields, headers={'X-Requested-With': 'fetch'}).json()

    def test_a_models_page_does_not_say_saved_when_its_files_were_dropped(self):
        said = self.post_while_full(f'/inventory/models/{self.model.pk}/', {'new-file': [upload('ap515-firmware.bin', b'fw' * 500)], 'new-for': 'model',
                                                                           'new-model-id': self.model.pk})
        self.assertFalse(said['ok'] and not Download.objects.exists(), f'{said}: the page said it saved, and the firmware was not kept')

    def test_a_persons_page_does_not_say_saved_when_their_files_were_dropped(self):
        said = self.post_while_full(f'/people/{self.teacher.pk}/', {'new-file': [upload('Lesson plans.docx', b'doc' * 500)], 'new-for': 'person',
                                                                   'new-person-id': self.teacher.pk, f'p{self.teacher.pk}-role': '4th grade'})
        self.assertFalse(said['ok'] and not Download.objects.exists(), f'{said}: the page said it saved, and the file was not kept')


class ModelPageTests(Base):
    """A model of which there are thousands: its page draws a hundred to begin with, not every one."""

    def test_a_model_of_which_there_are_many_lists_a_hundred_to_begin_with(self):
        model = Product.objects.create(maker='Aruba', name='AP-515', kind='Access point')
        Device.objects.bulk_create([Device(floor=self.floor, room=self.room, type=self.ap, name=f'AP-{n}', x=1, y=1, product=model) for n in range(130)])
        self.client.force_login(self.it)
        page = self.client.get(f'/inventory/models/{model.pk}/')
        self.assertEqual((len(page.context['rows']), page.context['found'], page.context['more'], page.context['count']), (100, 130, 200, 130))
        self.assertContains(page, 'Show all 130')
        self.assertEqual(len(self.client.get(f'/inventory/models/{model.pk}/?rows=200').context['rows']), 130)


class NamesakesOnTheMapTests(Base):
    """Two people of one name are offered on the map as two, by what tells them apart: never one taken for the other."""

    def test_two_people_of_one_name_are_offered_by_what_tells_them_apart(self):
        Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade')
        Person.objects.create(first_name='Maria', last_name='Garcia', role='Nurse')
        Person.objects.create(first_name='Avery', last_name='Collins', role='Librarian')
        self.client.force_login(self.it)
        offered = {p['name']: p.get('label') for p in self.client.get(f'/api/floors/{self.floor.pk}/').json()['people'] if p['name'] != 'Maria Garcia'}
        labels = sorted(p.get('label') for p in self.client.get(f'/api/floors/{self.floor.pk}/').json()['people'] if p['name'] == 'Maria Garcia')
        self.assertEqual((labels, offered.get('Avery Collins', 'missing')), (['Maria Garcia (5th grade)', 'Maria Garcia (Nurse)'], None))


# ---------- a slow body, and what waits for the save to go through ----------
class SlowBodyTests(SimpleTestCase):
    """web.Turns: a request's body (up to 1 MB) is read while it holds a turn, so three visitors who send theirs a
    byte at a time hold every turn, and nobody else is answered. (It is read by web.Unread, before any turn.)"""

    def test_three_slow_bodies_do_not_keep_everyone_else_waiting(self):
        from config import web
        released = threading.Event()

        class Trickle:                      # a body arriving at a slow sender's pace (here: not until released)
            remaining = 900_000

            def read(self, size=-1):
                released.wait(10)
                self.remaining = 0
                return b''

        def app(environ, start_response):   # as Django does: the body is read (CSRF reads request.POST) before answering
            stream = environ.get('wsgi.input')
            if stream is not None:
                stream.read()
            return [b'ok']

        gated = web.Unread(web.Turns(app))
        slow = [threading.Thread(target=gated, args=({'REQUEST_METHOD': 'POST', 'CONTENT_LENGTH': '900000', 'wsgi.input': Trickle()}, None), daemon=True)
                for _ in range(3)]
        [t.start() for t in slow]
        time.sleep(0.2)
        answered = []
        quick = threading.Thread(target=lambda: answered.append(gated({'REQUEST_METHOD': 'GET'}, None)), daemon=True)
        began = time.time()
        quick.start()
        quick.join(2)
        waited, got = time.time() - began, bool(answered)
        released.set()
        [t.join(5) for t in slow]
        self.assertTrue(got, f'an ordinary GET was still waiting for a turn after {waited:.1f} s, behind three slow uploads of under 1 MB')





class AfterCommitTests(TransactionTestCase):
    """pages.save_from: a 'database is locked' raised by work done once the save has committed (an on_commit hook that
    is not robust: Settings' logins.sync) is answered with BUSY, "save again", though everything was saved."""

    def setUp(self):
        Base.setUp(self)
        self.client.force_login(self.it)

    def test_a_save_that_went_through_is_not_called_busy(self):
        from unittest import mock
        from django.db import OperationalError
        from config import hosting
        from inventory import pages
        hosting.save({'email_domain': 'school.example'})
        with mock.patch('inventory.logins.sync', side_effect=OperationalError('database is locked')):
            said = self.client.post('/settings/', {'email_logins': 'on', 'confirm-password': 'x'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(hosting.load()['email_logins'], 'the setting was not saved after all')
        self.assertNotEqual(said.get('message'), pages.BUSY, 'the setting was saved, and the admin was told the server was busy and to save again')


# ---------- map files and backups ----------




class MapFileAndBackupTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def export(self, name='Northgate'):
        r = self.client.get(f'/mapfiles/{Building.objects.get(name=name).pk}/export/')
        self.assertEqual(r.status_code, 200)
        return json.loads(r.content)

    def load(self, data, replace=True):
        r = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), **({'replace': 'on'} if replace else {})}, follow=True)
        return r.content.decode()

    # 1. The safety backup was decided on by the building's exact name, while the loader replaced the building
    #    whatever its capitals: a Replace whose file said "NORTHGATE" deleted Northgate with no "before replace"
    #    backup taken.
    def test_a_replace_of_a_building_named_with_other_capitals_takes_the_before_replace_backup(self):
        data = self.export()
        data['building']['name'] = 'NORTHGATE'
        self.assertIn('Imported NORTHGATE', self.load(data))
        self.assertEqual(Building.objects.count(), 1)           # (the old one was replaced, as the fix meant)
        self.backups_taken.assert_called_with('before-replace')

    def test_a_file_whose_building_differs_only_in_capitals_is_offered_as_a_replace_of_it(self):
        # (Looked inside first, as the page leads: the building is the one here, so Replace is what it offers, and does.)
        data = self.export()
        data['building']['name'] = 'NORTHGATE'
        looked = self.client.post('/mapfiles/', {'look': '1', 'file': SimpleUploadedFile('n.json', json.dumps(data).encode())}, follow=True).content.decode()
        self.assertIn('name="replace"', looked)
        self.assertIn('Imported NORTHGATE', self.load(data))
        self.assertEqual(Building.objects.count(), 1)

    # 2. `geneseeer map import` read a map file with read_json's default limit of 1,000,000, so a building whose
    #    device has a file over a megabyte failed ("a number is out of range"): only the page had the larger limit.
    def test_the_command_line_loads_a_map_file_whose_device_has_a_file_over_a_megabyte(self):
        from config import cli
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        f = Download(device=switch, filename='fw.bin', size=1_500_000)
        f.file.save('fw.bin', ContentFile(b'x' * 1_500_000), save=False)
        f.save()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cli, 'ready'):
            path = Path(folder) / 'n.json'
            path.write_text(json.dumps(self.export()))
            try:
                cli.map_file(argparse.Namespace(action='import', file=str(path), replace=True, building=None))
            except SystemExit:
                self.fail('geneseeer map import refused its own export')
            path.write_bytes(b'\xef\xbb\xbf' + json.dumps(self.export()).encode())          # (saved by an editor that begins a file with a UTF-8 mark)
            try:
                cli.map_file(argparse.Namespace(action='import', file=str(path), replace=True, building=None))
            except SystemExit:
                self.fail('geneseeer map import refused a map file that begins with a UTF-8 mark')

    # 3. A switch was compared as (ip, mac) with (ip or '', mac or ''), and one with no IP address has ip None, never
    #    '': two same-named switches without addresses but with their MACs were never told apart, and the link from
    #    another building was left untraced.
    def test_two_same_named_switches_without_ip_addresses_are_told_apart_by_their_macs(self):
        model = Product.objects.create(maker='Cisco', name='Catalyst 9200L', kind='Switch')
        Device.objects.create(floor=self.floor, type=self.sw, product=model, name='Cisco Catalyst 9200L', x=5, y=5, mac='00:11:22:33:44:01')
        b = Device.objects.create(floor=self.floor, type=self.sw, product=model, name='Cisco Catalyst 9200L', x=8, y=5, mac='00:11:22:33:44:02')
        SwitchPort.objects.create(switch=Device.objects.get(mac='00:11:22:33:44:01'), name='1')
        south = Floor.objects.create(building=Building.objects.create(name='Southside'))
        Device.objects.create(floor=south, type=self.ap, name='South AP', x=3, y=3, switch_port=SwitchPort.objects.create(switch=b, name='1'))
        self.assertIn('Imported Southside', self.load(self.export('Southside')))
        self.assertIsNotNone(Device.objects.get(name='South AP').switch_port, 'left untraced')
        self.assertEqual(Device.objects.get(name='South AP').switch_port.switch.mac, '00:11:22:33:44:02')

    # 4. Two namesakes in one file, loaded where neither was yet (another copy, or after People were cleared): the
    #    first was made, the second was then "the only one of that name" and was never made, and the nurse's office
    #    and laptop went to the teacher.
    def test_two_namesakes_in_one_file_both_arrive_on_a_copy_that_has_neither(self):
        office = Room.objects.create(floor=self.floor, number='23', name='Office', points=[[30, 0], [50, 0], [50, 20], [30, 20]])
        Person.objects.create(first_name='Maria', last_name='Garcia', role='5th grade', email='mgarcia5@x.example').rooms.add(self.room)
        Person.objects.create(first_name='Maria', last_name='Garcia', role='Nurse', email='mgarcia@x.example').rooms.add(office)
        data = self.export()
        Building.objects.all().delete()
        Person.objects.all().delete()
        self.assertIn('Imported Northgate', self.load(data, replace=False))
        self.assertEqual(Person.objects.count(), 2)

    # 6. A copy with "NORTHGATE" beside "Northgate": Replace from Northgate's own file took the first by name order,
    #    NORTHGATE, deleted it, and then failed on the name Northgate taken. (Safe, the load was undone; but
    #    Northgate could not be put back from its own file.)
    def test_a_replace_from_a_buildings_own_file_works_beside_a_namesake_capitalized_otherwise(self):
        Building.objects.create(name='NORTHGATE')
        said = self.load(self.export())
        self.assertIn('Imported Northgate', said)
        self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['NORTHGATE', 'Northgate'])

    # 5. The trigger check matched type 'trigger' exactly. SQLite takes a schema row whose type is 'TRIGGER' as a
    #    trigger all the same (integrity_check says ok), so a backup with one passed check(), and the trigger fired in
    #    the restored database, trusted_schema off or not.
    def test_a_backup_whose_trigger_is_written_in_capitals_is_refused(self):
        from inventory import backups
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'db.sqlite3'
            copy = sqlite3.connect(path)
            copy.executescript("""
                create table inventory_device (id integer primary key); create table inventory_room (id integer primary key);
                create table auth_user (id integer primary key, username text, is_superuser bool);
                create table django_session (session_key text primary key, session_data text, expire_date text);
                create table django_migrations (id integer primary key, app text, name text, applied text);
                insert into django_migrations (app, name, applied) values ('inventory', '0001_version_1', '2026-01-01');
                insert into auth_user values (1, 'mallory', 0);
                create trigger up after insert on django_session begin update auth_user set is_superuser = 1 where username = 'mallory'; end;
            """)
            copy.commit()
            copy.execute('pragma writable_schema = on')
            copy.execute("update sqlite_master set type = 'TRIGGER' where type = 'trigger'")
            copy.commit()
            copy.close()
            copy = sqlite3.connect(path)
            copy.execute('pragma trusted_schema = off')
            copy.execute("insert into django_session values ('k', 'd', '2030-01-01')")
            copy.commit()
            self.assertEqual(copy.execute("select is_superuser from auth_user where username = 'mallory'").fetchone()[0], 1)     # (it fires)
            copy.close()
            with self.assertRaisesRegex(ValueError, 'triggers'):
                backups.check(path)


# ---------- people, namesakes and the email-login guard ----------


FETCH = {'X-Requested-With': 'fetch'}


class PeopleAndLoginTests(Base):
    def powerful(self, person):
        """An email login given Settings, as an admin gives one to an IT technician."""
        user = self.email_login(person)
        Account.objects.filter(user=user).update(role=Role.objects.create(key=None, name='', settings=True, people='edit', map='edit'))
        return user

    # --- what the guard is for, refused on People, done on the map ---

    def test_a_name_typed_on_the_map_parks_an_email_login_that_has_settings(self):
        hosting.save({'email_domain': 'school.example'})
        alice = Person.objects.create(first_name='Alice', last_name='Arkwright', role='IT director')
        alice.rooms.add(self.room)
        user = self.powerful(alice)
        self.assertEqual(user.username, 'aarkwright@school.example')
        _, clerk = self.role('Clerk', map='edit', people='edit', hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        # Added on People, Alan Arkwright takes nothing of hers: her login holds her address, so it stays hers, and he has none.
        with self.captureOnCommitCallbacks(execute=True):
            said = self.client.post('/people/', {'new-first': 'Alan', 'new-last': 'Arkwright'}, headers=FETCH).json()
        self.assertTrue(said['ok'])
        user.refresh_from_db()
        self.assertEqual(user.username, 'aarkwright@school.example')
        # Typed into a room's occupants on the map, it goes through, and her login is parked (logged out, cannot log in).
        with self.captureOnCommitCallbacks(execute=True):
            r = self.typed('rooms', self.room.id, {'occupants': [{'id': alice.pk}, 'Alan Arkwright']})
        user.refresh_from_db()
        self.assertFalse(user.username.startswith('~'), f'{r.status_code}: her login (with Settings) parked as {user.username} by a login without Settings')

    def test_the_refusal_names_an_admin_the_login_is_not_shown(self):
        from inventory.models import Building, Floor
        hosting.save({'email_domain': 'school.example'})
        vault = Room.objects.create(floor=Floor.objects.create(building=Building.objects.create(name='Annex', hidden=True)),
                                    number='9', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        alice = Person.objects.create(first_name='Alice', last_name='Arkwright')
        alice.rooms.add(vault)
        self.powerful(alice)
        Role.objects.filter(key='guest').update(people='edit', all_types=True)
        clerk = access.set_guest(True)          # (the guest, given People: of those based in the Annex, which is hidden, it is shown nobody)
        self.client.force_login(clerk)
        self.assertFalse(Person.objects.filter(pk=alice.pk, pk__in=people.shown_to(clerk)).exists())
        with self.captureOnCommitCallbacks(execute=True):
            said = self.client.post('/people/', {'new-first': 'Alan', 'new-last': 'Arkwright', 'new-building': self.floor.building_id}, headers=FETCH).json()
        self.assertEqual(said, {'ok': True})          # (her login, which the clerk is not shown, is left as it was: nothing to refuse, nobody named)
        self.assertEqual(Account.objects.get(person=alice).user.username, 'aarkwright@school.example')

    # --- namesakes on the map ---

    def test_two_namesakes_of_one_role_are_offered_under_one_label(self):
        a = Person.objects.create(first_name='John', last_name='Stone', role='Teacher', email='jstone1@school.example')
        b = Person.objects.create(first_name='John', last_name='Stone', role='Teacher', email='jstone2@school.example')
        labels = {p['id']: p.get('label') for p in listed_people(self.it)}
        # map.js finds the person by label: picking the second "John Stone (Teacher)" moves the first one in, unasked.
        self.assertNotEqual(labels[a.pk], labels[b.pk], 'both are offered as the same words')

    def test_a_map_editor_not_given_email_addresses_is_sent_one_in_a_label(self):
        Person.objects.create(first_name='John', last_name='Stone', role='Teacher').rooms.add(self.room)
        Person.objects.create(first_name='John', last_name='Stone', email='jstone.private@home.example').rooms.add(self.room)
        _, mapper = self.role('Mapper', map='edit', people='view', hidden_buildings=True, all_types=True, people_email=False)
        self.client.force_login(mapper)
        sent = self.client.get(f'/api/floors/{self.floor.id}/').content.decode()
        self.assertNotIn('jstone.private@home.example', sent, 'an address this login is not given, sent as the label that tells two apart')

    # --- nothing unseen goes with a delete ---

    def test_a_people_editor_not_shown_who_has_what_takes_devices_off_someone_by_deleting_them(self):
        bob = Person.objects.create(first_name='Bob', last_name='Ray')
        bob.rooms.add(self.room)
        pad = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Bob laptop', x=4, y=4, person=bob)
        _, clerk = self.role('Clerk', people='edit', hidden_buildings=True, all_types=True, equipment=False)
        self.client.force_login(clerk)
        said = self.client.post('/people/', {f'p{bob.pk}-remove': '1'}, headers=FETCH).json()
        pad.refresh_from_db()
        self.assertEqual(pad.person_id, bob.pk, f'the device is nobody\'s now, unseen by this login ({said})')

    def test_a_people_editor_shown_who_has_what_takes_off_a_device_in_a_building_it_is_not_shown(self):
        from inventory.models import Building, Floor
        annex = Floor.objects.create(building=Building.objects.create(name='Annex', hidden=True))
        bob = Person.objects.create(first_name='Bob', last_name='Ray')
        bob.rooms.add(self.room)
        safe = Device.objects.create(floor=annex, type=self.ap, name='Vault laptop', x=4, y=4, person=bob)
        _, clerk = self.role('Clerk', people='edit', hidden_buildings=False, all_types=True, equipment=True)
        self.client.force_login(clerk)
        said = self.client.post('/people/', {f'p{bob.pk}-remove': '1'}, headers=FETCH).json()
        safe.refresh_from_db()
        self.assertEqual(safe.person_id, bob.pk, f'a device this login is not shown is nobody\'s now ({said})')

    # --- map files ---

    def test_two_namesakes_in_a_map_file_become_one_person_on_a_copy_without_them(self):
        hall = Room.objects.create(floor=self.floor, number='23', name='Nurse', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        Person.objects.create(first_name='Alice', last_name='Arkwright', role='Teacher', email='teacher@school.example').rooms.add(self.room)
        Person.objects.create(first_name='Alice', last_name='Arkwright', role='Nurse', email='nurse@school.example').rooms.add(hall)
        data = json.loads(json.dumps(mapfile.dump_building(self.floor.building)))
        self.floor.building.delete()
        Person.objects.all().delete()                   # (as on another copy: a new install, a demo)
        mapfile.load_building(data)
        self.assertEqual(sorted(Person.objects.values_list('role', flat=True)), ['Nurse', 'Teacher'], 'the nurse was taken for the teacher')



# ---------- pictures, item lines, deletes, password steps and the model page ----------




def jpeg(size, exif=None):
    from PIL import Image
    out = io.BytesIO()
    made = Image.new('L', size, 128)
    made.save(out, 'JPEG', quality=50, **({'exif': exif} if exif else {}))
    del made
    gc.collect()
    return io.BytesIO(out.getvalue())


class PicturesLinesAndDeletesTests(Base):
    def test_a_jpeg_floor_plan_scan_kept_at_4000_px_is_refused_though_a_larger_one_is_taken(self):
        # pictures.standard drafts a JPEG toward a SQUARE box (most, most): Pillow then picks a scale at which BOTH
        # sides stay >= most, so a 24 x 36 inch plan scanned at 300 dpi (7200 x 10800, kept at 2667 x 4000) is opened
        # at full size, 77.8 MP > LARGEST, and refused. A larger 10000 x 8000 scan is taken (opened at half size).
        # Before the fixes both were taken. Kept at 4000 px on its longer side, the first could be opened at 1/2.
        pictures.standard(jpeg((10000, 8000)), 4000)            # 80 MP: taken
        try:
            pictures.standard(jpeg((7200, 10800)), 4000)        # 77.8 MP: refused
        except ValidationError as e:
            self.fail(f'a 7200 x 10800 JPEG floor plan, kept at 2667 x 4000, is refused: {e.messages}')

    def test_a_phone_jpeg_that_pillow_calls_mpo_is_not_drafted(self):
        # Many phones and cameras write JPEGs with a second picture in them (MPF: a depth map, an HDR gain map).
        # Pillow opens those as format "MPO", so standard() skips draft() and the 50 MP check is on the full size.
        from PIL import Image
        big, small = Image.new('L', (7200, 7200), 90), Image.new('L', (64, 64), 90)
        mpo = io.BytesIO()
        big.save(mpo, 'MPO', save_all=True, append_images=[small])
        del big
        gc.collect()
        with Image.open(io.BytesIO(mpo.getvalue()), formats=pictures.FORMATS) as opened:
            self.assertEqual(opened.format, 'MPO')
        pictures.standard(jpeg((7200, 7200)), 1600)             # the same photo as a plain JPEG: taken
        try:
            pictures.standard(io.BytesIO(mpo.getvalue()), 1600)
        except ValidationError as e:
            self.fail(f'a 51.8 MP MPO photo kept at 1600 px is refused, as a JPEG it is taken: {e.messages}')

    def test_the_model_page_sorts_only_the_hundred_rows_it_draws(self):
        # model_page now draws 100 rows (pages.some) but its headings are still {% sorter %}, which sorts the rows
        # that are on the page (ui.js), "a list that is all on the page". Sort by Qty or Location on a model with
        # 150 recorded sorts the first 100 and leaves the rest out, with no word that the sort was partial.
        # (Its headings now sort on the server, all of it, as every long list's do: {% th %}.)
        self.client.force_login(self.it)
        laptop = Product.objects.create(name='Chromebook 11')
        Device.objects.bulk_create([Device(floor=self.floor, type=self.ap, name=f'CB {n}', x=1, y=1, product=laptop) for n in range(150)])
        page = self.client.get(f'/inventory/models/{laptop.pk}/').content.decode()
        self.assertIn('Showing the first 100', page)
        table = page[page.index('<table class="list stack">'):]
        table = table[:table.index('</table>')]
        self.assertFalse('role="button" class="sort"' in table, 'client-side sort buttons over a list cut to 100 rows')
        self.assertIn('data-set="sort=-location"', table)

    def test_a_replace_by_a_name_capitalized_otherwise_takes_no_backup_first(self):
        # (The loader finds the building by its name however it is capitalized, and deletes it: the "Before replacing a
        # building" backup must be taken for that same building, not only for one of the very name.)
        import json
        self.client.force_login(self.it)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-22', x=3, y=3)
        data = json.loads(self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content)
        data['building']['name'] = 'NORTHGATE'
        page = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), 'replace': 'on'}, follow=True)
        self.assertContains(page, 'Imported NORTHGATE')
        self.assertEqual(Building.objects.count(), 1)                   # the old Northgate is gone, replaced
        self.backups_taken.assert_called_once_with('before-replace')     # ...with no backup taken before it went


# ---------- settings saved in order, occupants, deletes and the turns ----------

class SettingsSyncOrder(LoginsBase):
    def test_renaming_an_account_and_turning_email_logins_on_in_one_save_makes_the_logins(self):
        # save_accounts calls logins.soon() for the rename, before save_hosted asks for the hosting file to be
        # written; the second logins.soon() (email logins turned on) is then dropped as a duplicate, so the sync runs
        # while the file still says email logins are off.
        self.client.force_login(self.it)
        r = self.client.post('/settings/', {f'user{self.viewer.pk}-username': 'staff2', 'email_logins': 'on',
                                                   'confirm-password': 'x'}, follow=True)
        said = ' '.join(str(m) for m in r.context['messages'])
        self.assertIn('Email logins are on', said)
        self.assertTrue(hosting.load()['email_logins'])
        self.assertEqual(get_user_model().objects.get(pk=self.viewer.pk).username, 'staff2')
        self.assertTrue(Account.objects.filter(person=self.bob).exists(), 'Email logins are on, yet Big Bob has no login')




class OccupantsStillWork(Base):
    """Not a failure: ordinary occupant edits by a login without Settings still go through (both ways the map sends them)."""

    def test_a_clerk_names_a_new_occupant_both_ways(self):
        hosting.save({'email_domain': 'school.example'})
        alice = Person.objects.create(first_name='Alice', last_name='Arkwright', role='IT director')
        alice.rooms.add(self.room)
        user = self.email_login(alice)
        Account.objects.filter(user=user).update(role=Role.objects.create(key=None, name='', settings=True, people='edit', map='edit'))
        _, clerk = self.role('Clerk', map='edit', people='edit', hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.typed('rooms', self.room.id, {'occupants': [{'id': alice.pk}, 'Cal Ruiz']})
        self.assertEqual(r.status_code, 200, r.content[:300])
        stamp = Room.objects.get(pk=self.room.pk).updated.isoformat()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.send('post', f'/api/floors/{self.floor.id}/changes/',
                          {'typed': {'kind': 'rooms', 'id': self.room.id, 'data': {'occupants': [{'id': alice.pk}, 'Dee Ruiz'], 'seen': stamp}}})
        self.assertEqual(r.status_code, 200, r.content[:300])
        self.assertEqual(set(Room.objects.get(pk=self.room.pk).people.values_list('last_name', flat=True)), {'Arkwright', 'Ruiz'})
        user.refresh_from_db()
        self.assertEqual(user.username, 'aarkwright@school.example')




class DeleteStillWorks(PeopleBase):
    """Not a failure: a People editor shown every device can still delete someone who has one."""

    def test_an_editor_shown_everything_deletes_someone_with_a_device(self):
        _, clerk = self.role('Clerk', people='edit', equipment=True, hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        said = self.client.post('/people/', {f'p{self.bob.pk}-remove': 'on'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.assertFalse(Person.objects.filter(pk=self.bob.pk).exists())
        self.assertIsNone(Device.objects.get(pk=self.pad.pk).person)




class TurnsBookkeeping(SimpleTestCase):
    """Not a failure: a turn is given back however the app ends, and one never taken is never given back."""

    def test_turns_balance(self):
        release, inside = threading.Event(), []

        def app(environ, start_response):
            if environ.get('boom'):
                raise RuntimeError('boom')
            if environ.get('hold'):
                inside.append(1)
                release.wait(5)
            return [environ['wsgi.input'].read() if 'wsgi.input' in environ else b'']

        gated = web.Turns(app)
        gated.PATIENCE = 0.2
        for _ in range(5):
            with self.assertRaises(RuntimeError):
                gated({'REQUEST_METHOD': 'GET', 'boom': 1}, None)
        self.assertEqual(gated.gate._value, 3)
        held = [threading.Thread(target=gated, args=({'REQUEST_METHOD': 'GET', 'hold': 1}, None)) for _ in range(3)]
        [t.start() for t in held]
        while len(inside) < 3:
            time.sleep(0.01)
        began = time.time()
        got = gated({'REQUEST_METHOD': 'POST', 'CONTENT_LENGTH': '5', 'wsgi.input': io.BytesIO(b'hello')}, None)
        self.assertEqual(got, [b'hello'])
        self.assertLess(time.time() - began, 2)
        release.set()
        [t.join(5) for t in held]
        self.assertEqual(gated.gate._value, 3)


# ---------- an Excel export's pace, a map file's dates, what a restore says ----------




class ExcelExportScales(Base):
    def test_a_district_size_excel_export_takes_seconds_not_minutes(self):
        # Asked for ws[ws.max_row] after every row, openpyxl works out max_row and max_column by looking at every cell
        # written so far, so an export would grow with the square of its rows: 14,374 rows took 97 s so, and take about
        # 2 s written straight on (openpyxl 3.1.5).
        row = ['Northgate', 'Room 101', 'Laptop', 'Laptop', 1, 'Model X', 'Someone', '8 GB', '256 GB', 'Wired', '10.0.0.1', '255.255.255.0', '',
               'aa:bb:cc:dd:ee:ff', 'SN123', 'Active', 'J1', 'SW1', 'P1', '', '- needs a new lock']
        rows = [[*row[:3], f'Laptop {n}', *row[4:]] for n in range(5000)]
        started = time.monotonic()
        exports.as_xlsx(rows, 'Inventory', exports.COLUMNS, 'Inventory')
        self.assertLess(time.monotonic() - started, 5)          # (before the change: well under a second for these 5,000)

    def test_a_sheet_is_written_as_it_goes_and_says_of_itself_what_it_did(self):
        """A district's sheet is written a row at a time, never held whole as cells (3,000 rows held whole took 24 MB
        on their way out; written as they go, under one), and still has its bold heading kept in sight, its filter over
        every row, its columns as wide as their longest, and counts as numbers."""
        import tracemalloc

        from openpyxl import load_workbook
        row = ['Northgate', 'Room 101', 'Laptop', 'Laptop', 1, 'Model X', 'Someone', '8 GB', '256 GB', 'Wired', '10.0.0.1', '255.255.255.0', '',
               'aa:bb:cc:dd:ee:ff', 'SN123', 'J1', 'SW1', 'P1', '', 'Kept on the cart by the door of the library, with its charger, until the wing reopens']
        rows = [[*row[:3], f'Laptop {n}', *row[4:]] for n in range(3000)]
        tracemalloc.start()
        try:
            made = exports.as_xlsx(rows, 'Inventory', exports.COLUMNS, 'Inventory')
            held = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(held, 5 * 2 ** 20)
        sheet = load_workbook(io.BytesIO(made.content)).active
        self.assertEqual((sheet.title, sheet.freeze_panes, sheet.auto_filter.ref, sheet.max_row), ('Inventory', 'A2', 'A1:T3001', 3001))
        self.assertTrue(all(c.font.b for c in sheet[1]))
        self.assertEqual((sheet['D3001'].value, sheet['E2'].value, sheet.column_dimensions['D'].width, sheet.column_dimensions['T'].width), ('Laptop 2999', 1, 13, 50))


class MapFileDates(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def test_a_device_file_with_an_impossible_added_date_does_not_refuse_the_whole_building(self):
        # Every other odd value a device file's entry may have falls back (an unknown uploader is nobody, an
        # unreadable "added" is now); a date that is well formed but impossible raises ValueError out of
        # parse_datetime, and the whole building is refused with "day is out of range for month".
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        self.client.post('/api/files/', {'device': switch.pk, 'file': [SimpleUploadedFile('sw1.cfg', b'hostname SW-1')], 'for': 'device'})
        self.assertEqual(Download.objects.count(), 1)
        data = json.loads(self.client.get(f'/mapfiles/{Building.objects.get(name="Northgate").pk}/export/').content)
        for floor in data['floors']:
            for d in floor['devices']:
                for f in d['files']:
                    f['added'] = '2026-02-30T10:00:00+00:00'
        r = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), 'replace': 'on'}, follow=True)
        said = r.content.decode()
        notice = said[said.find('<p class="notice'):][:200]
        self.assertTrue('Imported Northgate' in said, notice)          # now: "Failed. day 30 must be in range 1..28 for month 2 in year 2026"
        self.assertEqual(Download.objects.count(), 1)


class RestoreCommandSays(Base):
    def test_the_activity_log_says_settings_came_back_only_when_the_backup_had_them(self):
        # geneseeer restore NAME --with-settings records "with its server settings" whatever happened: the backup
        # may have no hosting.json (backups.restore then passes over it), or one that cannot be read. The page
        # (server_page.backup_restore) says "including server settings" only when the backup has them.
        import argparse
        from pathlib import Path
        from unittest import mock

        from config import cli
        from inventory import backups
        said = []
        with mock.patch.object(cli.hosting, 'running', lambda: False), mock.patch.object(cli, 'django', lambda: None), \
                mock.patch.object(cli, 'record', said.append), mock.patch.object(backups, 'find', return_value=Path('/nowhere/geneseeer-20260101-000000')), \
                mock.patch.object(backups, 'restore', return_value=(None, '', False)):
            cli.restore(argparse.Namespace(file='geneseeer-20260101-000000', with_settings=True))
        self.assertNotIn('with its server settings', said[0])          # (that backup has no hosting.json: none came back)


# ---------- map files: switches of one name, the files a copy starts with, cables to other buildings ----------




class MapFileCornersTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def export(self, name='Northgate'):
        r = self.client.get(f'/mapfiles/{Building.objects.get(name=name).pk}/export/')
        self.assertEqual(r.status_code, 200)
        return json.loads(r.content)

    def load(self, data, replace=True):
        r = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), **({'replace': 'on'} if replace else {})}, follow=True)
        return r.content.decode()

    # which_switch compared (ip or '', mac or '') on both sides: two same-named switches with no addresses at all both
    # matched ('', ''), and the first was taken, silently. Here Southside's AP is on the SECOND such switch; replacing
    # Northgate from its own file must not move it to the first.
    def test_two_same_named_switches_without_any_address_are_not_guessed_between(self):
        a = Device.objects.create(floor=self.floor, type=self.sw, name='SW', x=5, y=5)
        b = Device.objects.create(floor=self.floor, type=self.sw, name='SW', x=8, y=5)
        SwitchPort.objects.create(switch=a, name='1')
        south = Floor.objects.create(building=Building.objects.create(name='Southside'))
        Device.objects.create(floor=south, type=self.ap, name='South AP', x=3, y=3, switch_port=SwitchPort.objects.create(switch=b, name='1'))
        said = self.load(self.export())
        self.assertIn('Imported Northgate', said)
        port = Device.objects.get(name='South AP').switch_port
        self.assertTrue(port is None or port.switch.x == 8,
                        f'the AP was on the switch at x=8; it is now on the one at x={port.switch.x if port else None}, and the load said nothing of a guess')

    # The map files a new copy starts with (the data folder's start/) were read with read_json's default limit of
    # 1,000,000, so one whose device has a file over a megabyte was not loaded at all ("a number is out of range").
    def test_a_starter_map_file_whose_device_has_a_file_over_a_megabyte_is_loaded(self):
        from config import cli, hosting
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        f = Download(device=switch, filename='fw.bin', size=1_500_000)
        f.file.save('fw.bin', ContentFile(b'x' * 10), save=False)
        f.save()
        data = self.export()
        Building.objects.all().delete()
        start = Path(hosting.DATA) / 'start'
        start.mkdir(parents=True, exist_ok=True)
        (start / 'northgate.json').write_text(json.dumps(data), encoding='utf-8')
        with mock.patch('django.core.management.call_command'), mock.patch.object(cli.os, 'chmod'), \
                mock.patch('builtins.print') as printed:
            cli.bring_up_to_date()
        said = ' '.join(' '.join(map(str, c.args)) for c in printed.call_args_list)
        self.assertTrue(Building.objects.filter(name='Northgate').exists(), f'the starter building was not loaded: {said}')


    # A cable to another building was found by that building's exact name, not by the "one way everywhere" lookup
    # (named_building): where Northgate was called NORTHGATE, a replace of Southside from its own file left Southside's
    # AP untraced, though the same file's building name capitalized otherwise was taken as the building here.
    def test_a_cable_to_a_building_capitalized_otherwise_is_traced(self):
        sw = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5, ip='10.0.0.2')
        south = Floor.objects.create(building=Building.objects.create(name='Southside'))
        Device.objects.create(floor=south, type=self.ap, name='South AP', x=3, y=3, switch_port=SwitchPort.objects.create(switch=sw, name='1'))
        data = self.export('Southside')
        Building.objects.filter(name='Northgate').update(name='NORTHGATE')
        self.assertIn('Imported Southside', self.load(data))
        self.assertIsNotNone(Device.objects.get(name='South AP').switch_port, 'left untraced')


# ---------- what may be sent, and how: odd changes, login limits, kept files, pictures, exports, bodies, slow senders ----------

class OddlyShapedChangesTests(Base):
    """api.api: a change whose JSON has a word, a number or a list where names and values were meant (the map's look
    ahead sent {"then": "x"}) was an error of the server's (500), a line among the problems and a traceback for anyone
    who may change the map to cause at will. It is a bad request, as every other unusable change is."""

    def test_a_word_or_a_list_where_names_and_values_were_meant_is_a_bad_request(self):
        self.client.force_login(self.it)
        url = f'/api/floors/{self.floor.id}/try/'
        with self.assertLogs('geneseeer', 'WARNING') as logged:
            for sent in ({'then': 'x'}, {'pending': 'x'}, {'then': {'autoroute': 'x'}}, {'pending': 5}, {'then': [[]]}, {'then': {'autoroute': [1, 2, 3]}}, {'pending': True}):
                answer = self.send('post', url, sent)
                self.assertEqual((answer.status_code, answer.json()['error'][:12]), (400, 'Bad request:'), sent)
        self.assertIn(f'Refused POST {url} from it', logged.output[0])
        self.assertEqual(self.client.post(url, '[1, 2]', content_type='application/json').status_code, 400)        # (not names and values at all)
        self.assertEqual(self.send('post', url, {'pending': {}, 'then': {}}).status_code, 200)                     # (and one that is, as ever)

    def test_the_same_nonsense_over_and_over_is_one_line_of_the_log(self):
        """api.api: each such refusal was a line among the log's problems, with its traceback in errors.log: a login
        that may change the map could push everything else out of both. One line for a login and a kind of request in
        ten minutes; the next one after that says how many more there were."""
        from inventory import security
        self.staff_may(map='edit')
        url, other = f'/api/floors/{self.floor.id}/try/', f'/api/floors/{self.floor.id}/changes/'
        self.client.force_login(self.it)
        with self.assertLogs('geneseeer', 'WARNING') as logged:
            for _ in range(50):
                self.assertEqual(self.send('post', url, {'then': 'x'}).status_code, 400)
            self.assertEqual(self.client.post(other, '[1]', content_type='application/json').status_code, 400)       # another kind of request: a line of its own
            self.client.force_login(self.viewer)
            for _ in range(5):
                self.assertEqual(self.send('post', url, {'then': 'x'}).status_code, 400)                             # and another login: its own
        self.assertEqual([line.split('\n')[0] for line in logged.output],
                         [f'WARNING:geneseeer:Refused POST {url} from it', f'WARNING:geneseeer:Refused POST {other} from it', f'WARNING:geneseeer:Refused POST {url} from staff'])
        key = (self.it.pk, 'POST', 'api/floors/<int:pk>/try/')                 # (the kind of request, whichever floor's)
        self.assertEqual(self.send('post', f'/api/floors/{self.floor.id + 999}/try/', {'then': 'x'}).status_code, 404)
        security.refusals.said[key] = (security.refusals.said[key][0] - security.AGAIN - 1, security.refusals.said[key][1])       # (ten minutes on)
        self.client.force_login(self.it)
        with self.assertLogs('geneseeer', 'WARNING') as logged:
            self.send('post', url, {'then': 'x'})
        self.assertRegex(logged.output[0].split('\n')[0], rf'^WARNING:geneseeer:Refused POST {url} from it \(49 more since \d\d:\d\d\)$')


class LoginSecuritySettingsTests(Base):
    """settings_page.save_all: the pause after wrong passwords and how long a login lasts were saved without the
    admin's password, which every other change to who gets in asks for: a session left open, or a page that sends a
    form for its admin, could set a hundred tries, a one-minute pause and a login that lasts a year."""
    fetch = {'X-Requested-With': 'fetch'}

    def test_login_security_is_changed_with_the_admins_password(self):
        self.client.force_login(self.it)
        before = {key: hosting.load()[key] for key in ('throttle_tries', 'throttle_minutes', 'session_days')}
        for key, value in (('throttle_tries', '100'), ('throttle_minutes', '1'), ('session_days', '365')):
            said = self.client.post('/settings/', {key: value}, headers=self.fetch).json()
            self.assertEqual((said['ok'], said.get('password'), said['message']), (False, True, 'Enter your password to change login security.'), key)
            wrong = self.client.post('/settings/', {key: value, 'confirm-password': 'wrong'}, headers=self.fetch).json()
            self.assertEqual((wrong['ok'], wrong.get('password'), wrong['message']), (False, True, 'Incorrect password. Nothing was changed. Try again.'), key)
        self.assertEqual({key: hosting.load()[key] for key in before}, before)
        said = self.client.post('/settings/', {'throttle_tries': '9', 'session_days': '30', 'confirm-password': 'x'}, headers=self.fetch).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual((hosting.load()['throttle_tries'], hosting.load()['session_days']), (9, 30))

    def test_what_is_sent_unchanged_or_cannot_be_asks_for_none(self):
        self.client.force_login(self.it)
        now = hosting.load()
        same = self.client.post('/settings/', {'throttle_tries': str(now['throttle_tries']), 'session_days': f'0{now["session_days"]}'}, headers=self.fetch).json()
        self.assertTrue(same['ok'], same)                                   # (as it stands: nothing to confirm)
        said = self.client.post('/settings/', {'throttle_tries': '1'}, headers=self.fetch).json()
        self.assertEqual((said['ok'], said.get('password'), '3 to 100' in said['message']), (False, None, True), said)        # (why it cannot be, before any password)
        other = self.client.post('/settings/', {'admin_file_each': '3'}, headers=self.fetch).json()
        self.assertTrue(other['ok'], other)                                 # (an admin's own upload limit is no way in: as ever)


class KeptFilesModeTests(Base):
    """settings: a file kept by Django (one for Downloads, a picture) was readable by every account on the machine
    (mode 644: Django's own choice, whatever the server's umask), and only the data folder's mode stood between it and
    them. Each is for the account that runs Geneseeer alone, and so is the folder made for it."""

    def test_what_is_kept_is_for_the_account_that_runs_it_alone(self):
        from django.core.files.storage import default_storage
        from django.core.files.uploadedfile import TemporaryUploadedFile
        large = TemporaryUploadedFile('video.bin', 'application/octet-stream', 5, 'utf-8')       # (one read onto the disk as it came, and moved into place)
        # Closed as Django closes an upload once its request is done: left for Python to collect, a Python before 3.12
        # says, in the middle of the run, that it could not delete the file (moved away by the save, as it should be).
        self.addCleanup(large.close)
        large.write(b'12345')
        large.seek(0)
        for sent in (ContentFile(b'small', name='note.txt'), large):
            kept = Path(default_storage.path(default_storage.save(f'downloads/kept-modes/{sent.name}', sent)))
            self.assertEqual((oct(stat.S_IMODE(kept.stat().st_mode)), oct(stat.S_IMODE(kept.parent.stat().st_mode))), ('0o600', '0o700'), kept.name)
        self.client.force_login(self.it)
        person = Person.objects.create(first_name='Pat', last_name='Photo')
        with self.captureOnCommitCallbacks(execute=True):
            person.photo.save('pat.png', picture('pat.png'))
        self.assertEqual(oct(stat.S_IMODE(Path(person.photo.path).stat().st_mode)), '0o600')


class PicturesGoWithTheirPagesTests(PeopleBase):
    """access.may_be_sent: a picture was sent to any login that asked for its address and was shown the thing, whether
    or not any page it may open shows it: a floor's tracing image and every model's picture to a login with no part of
    the app at all, a device's and a room's photo to one with Details and nothing else. An address is kept by a
    browser, or by whoever had the permission once."""

    def setUp(self):
        super().setUp()
        from inventory.models import Product
        with self.captureOnCommitCallbacks(execute=True):
            self.floor.underlay.save('plan.png', picture('plan.png'))
            self.room.photo.save('room.png', picture('room.png'))
            self.pad.photo.save('pad.png', picture('pad.png'))
            self.air.picture.save('air.png', picture('air.png'))
            self.bob.photo.save('bob.png', picture('bob.png'))
        self.air = Product.objects.get(pk=self.air.pk)
        self.tracing, self.of_room, self.of_device, self.of_model, self.of_person = (
            f'/media/{x.name}' for x in (self.floor.underlay, self.room.photo, self.pad.photo, self.air.picture, self.bob.photo))

    def test_a_pictures_address_is_only_asked_for(self):
        # (Otherwise, sent a form, or asked what it allows, a picture's address would answer as when it is asked for, with
        # the picture, to anyone it is sent.)
        self.client.force_login(self.it)
        for path in (self.of_person, self.of_model, self.tracing, '/brand/mark-0123456789.svg'):
            self.assertEqual([self.client.get(path).status_code, self.client.head(path).status_code], [200, 200], path)
            for method in ('POST', 'PATCH', 'DELETE', 'OPTIONS'):
                answer = self.client.generic(method, path)
                self.assertEqual((answer.status_code, answer.get('Allow')), (405, 'GET, HEAD'), (method, path))
        self.client.logout()
        self.assertEqual((self.client.post(self.of_person).status_code, self.client.get(self.of_person).status_code), (405, 302))      # (nobody: 405, or asked for, the login page)

    def sent(self, **may):
        """Which of the five a login with these permissions, and no others, is sent."""
        nothing = dict(map='', inventory='', people='', downloads='', device_files='', details=False, wiring=False, addresses=False, equipment=False,
                       people_email=False, people_phone=False, own_files=False, exports=False, hidden_buildings=False, all_types=True)
        self.staff_may(**{**nothing, **may})
        self.client.force_login(self.viewer)
        return [name for name, path in (('tracing', self.tracing), ('room', self.of_room), ('device', self.of_device), ('model', self.of_model), ('person', self.of_person))
                if self.client.get(path).status_code == 200]

    def test_a_picture_is_sent_only_to_a_login_with_a_page_that_shows_it(self):
        self.assertEqual(self.sent(), [])                                           # no part of the app: nothing
        self.assertEqual(self.sent(details=True), [])                               # (shown photos, with no page that has any)
        self.assertEqual(self.sent(downloads='view', details=True, equipment=True), [])
        self.assertEqual(self.sent(map='view'), ['tracing', 'model'])               # the map: its tracing image, and its devices' models
        self.assertEqual(self.sent(map='view', details=True), ['tracing', 'room', 'device', 'model'])
        self.assertEqual(self.sent(inventory='view'), ['model'])
        self.assertEqual(self.sent(inventory='view', details=True), ['room', 'device', 'model'])          # (a device's or a room's photo: the map or Inventory)
        self.assertEqual(self.sent(device_files='view'), ['model'])                 # Downloads' Devices & models
        self.assertEqual(self.sent(people='view'), ['person'])
        self.assertEqual(self.sent(people='view', equipment=True), ['model', 'person'])          # (what they have, beside their name)
        self.client.force_login(self.it)
        self.assertEqual([self.client.get(path).status_code for path in (self.tracing, self.of_room, self.of_device, self.of_model, self.of_person)], [200] * 5)

    def test_ones_own_profile_shows_ones_own_photo_and_what_one_has(self):
        from config import hosting
        from inventory import logins
        self.bob.email = 'big.bob@school.example'
        self.bob.save()
        with self.captureOnCommitCallbacks(execute=True):
            hosting.save({'email_logins': True})
            logins.sync()
        account = Account.objects.get(person=self.bob)
        account.role = Role.objects.create(name='Own page only', map='', downloads='')          # (no part of the app: their profile alone)
        account.save()
        self.client.force_login(account.user)
        self.assertEqual([self.client.get(path).status_code for path in (self.of_person, self.of_model, self.tracing, self.of_device)], [200, 404, 404, 404])
        Role.objects.filter(pk=account.role_id).update(equipment=True)             # (shown what they have: the iPad, and its model's picture beside it)
        self.client.force_login(Account.objects.get(person=self.bob).user)
        self.assertEqual(self.client.get(self.of_model).status_code, 200)


class ExportsAloneSkipTheirTurnTests(PeopleBase):
    """web.Turns: a request with "export=" anywhere in its address took no turn (an export can take a minute), whatever
    page it asked for: "/?export=1" was the map, drawn without waiting, by as many at once as cared to ask; and then a
    list asked for so, by a login with no Exports, the guest too. A list's export steps out of its turn in the app,
    once it is one: the export parameter itself, a file it can be taken away as, a login with Exports
    (exports.out_of_turn). Anything else waits its turn as any page does."""

    def test_no_address_takes_no_turn_but_an_upload_an_admins_page_or_one_of_the_apps_own_scripts(self):
        gated = web.Turns(lambda environ, start_response: [b'ok'])
        long = lambda path, query='', size=0: gated.long({'PATH_INFO': path, 'QUERY_STRING': query}, size)
        for path, query in (('/inventory/', 'export=csv'), ('/people/', 'q=bob&export=vcf'), ('/', 'export=1'), ('/inventory/', '%65xport=xlsx'),
                            ('/media/models/x.webp', ''), ('/downloads/static/', '')):
            self.assertFalse(long(path, query), (path, query))
        self.assertEqual([long('/settings/server/'), long('/mapfiles/'), long('/', size=2_000_000)], [True] * 3)       # (as ever)
        self.assertTrue(long('/static/inventory/map.js'))          # (handed over as it is kept: no work to wait a turn for)

    def stepped(self, path, **may):
        """Whether a list asked for so, by the viewer with these permissions, stepped out of its turn; and what it answered."""
        class Watched(web.Turn):
            out = 0

            def aside(self):
                self.out += 1
                return super().aside()
        self.staff_may(**may)
        self.client.force_login(self.viewer)
        turn = Watched(threading.BoundedSemaphore(1), 1)
        answer = self.client.get(path, **{web.Turns.KEY: turn})
        self.assertTrue(turn.held, path)                                       # (in its turn again, for the rest)
        return turn.out, answer.status_code, answer['Content-Type'].split(';')[0]

    def test_a_lists_export_steps_out_of_its_turn_only_for_a_login_with_exports(self):
        self.assertEqual(self.stepped('/inventory/?export=csv', exports=True), (1, 200, 'text/csv'))
        self.assertEqual(self.stepped('/people/?export=vcf', exports=True), (1, 200, 'text/vcard'))
        self.assertEqual(self.stepped('/people/?q=bob&export=xlsx', exports=True)[0], 1)
        self.assertEqual(self.stepped('/inventory/?export=csv', exports=False), (0, 200, 'text/html'))          # (the page, in its turn)
        for path in ('/inventory/?q=export=csv', '/inventory/?export=', '/inventory/?export=nothing', '/people/?noexport=csv', '/inventory/?view=list'):
            self.assertEqual(self.stepped(path, exports=True), (0, 200, 'text/html'), path)


class BodiesInPiecesTests(Base):
    """web.Unread, security.Limits: a body sent in pieces (Transfer-Encoding: chunked) was refused from a login that only
    looks and let through from one that may send large things. The app reads no such body, so it was answered as if
    nothing had been sent, and the pieces stayed unread on the connection: whatever was sent next on it (another
    visitor's request, behind a proxy that keeps its connections) went unanswered. It is refused from everyone, and the
    connection closed."""

    def test_a_body_in_pieces_is_refused_whoever_sends_it(self):
        for who in (None, self.viewer, self.it):
            if who:
                self.client.force_login(who)
            for path in ('/accounts/login/', '/downloads/', f'/api/floors/{self.floor.id}/changes/', '/settings/server/'):
                self.assertEqual(self.client.generic('POST', path, b'5\r\nhello\r\n0\r\n\r\n', HTTP_TRANSFER_ENCODING='chunked').status_code, 413, (who, path))

    def test_the_web_server_refuses_it_before_the_app_and_hangs_up(self):
        asked, said = [], []

        def app(environ, start_response):
            asked.append(environ['PATH_INFO'])
            start_response('200 OK', [])
            return [b'ok']

        class Request:
            close_connection = False

        class Gateway:
            req = Request()

            def start_response(self, status, headers, exc_info=None):
                said.append(status)

        for method, path in (('POST', '/downloads/'), ('PATCH', '/api/devices/1/'), ('GET', '/'), ('POST', '/settings/backups/')):
            answer = web.Unread(web.Turns(app))({'REQUEST_METHOD': method, 'PATH_INFO': path, 'HTTP_TRANSFER_ENCODING': 'chunked'}, Gateway().start_response)
            self.assertEqual((list(answer), said.pop()[:3]), ([], '413'), (method, path))
        self.assertEqual(asked, [])                                         # the app is never asked
        # (After a 413 the web server hangs up of itself, reading nothing more: test_server's WebServerTests hold it to that.)


class TurnsSteppedOutOfTests(SimpleTestCase):
    """web.Turns, links.tried: a file's password was checked within the request's turn, and a class opening one
    password link together held every turn while everyone else waited. A request steps out of its turn for that
    (web.aside) and takes it again after; links.tried is held to it in test_public_links' PasswordTests."""

    def test_a_turn_is_stepped_out_of_and_taken_again(self):
        gate = threading.BoundedSemaphore(1)
        turn = web.Turn(gate, 0.2)
        with web.aside({web.Turns.KEY: turn}):
            self.assertTrue(gate.acquire(blocking=False))          # another request has it meanwhile
            gate.release()
        self.assertEqual((turn.held, gate.acquire(blocking=False)), (True, False))     # and it is this one's again after
        turn.over()
        gate.acquire()                                             # (a stall: every turn held)
        late = web.Turn(gate, 0.1)                                 # went ahead without one, so it takes none after either
        with web.aside({web.Turns.KEY: late}):
            pass
        self.assertFalse(late.held)
        gate.release()
        with web.aside({}):                                        # (one that took no turn: nothing to step out of)
            pass
        self.assertEqual(gate._value, 1)

    def test_the_turns_balance_when_the_app_steps_out(self):
        def app(environ, start_response):
            with web.aside(environ):
                time.sleep(0.01)
            if environ.get('boom'):
                raise RuntimeError('boom')
            return [b'ok']
        gated = web.Turns(app, most=2)
        threads = [threading.Thread(target=gated, args=({'REQUEST_METHOD': 'GET'}, None)) for _ in range(8)]
        [t.start() for t in threads]
        [t.join(5) for t in threads]
        with self.assertRaises(RuntimeError):
            gated({'REQUEST_METHOD': 'GET', 'boom': 1}, None)
        self.assertEqual(gated.gate._value, 2)


class WorkBesidePagesTests(Base):
    """web.beside, exports.as_pdf and as_xlsx: while a whole district's list was being written as a PDF, a page asked for
    meanwhile could wait twelve seconds (in 1.1.0 too): beside computing that never pauses, every row a page reads cost it
    a wait at Python's lock. Such work stands aside now, and only while a page is being made. Found in the last pass over
    1.2, on a large server with 14,000 devices."""

    def test_it_stands_aside_only_while_a_page_is_made(self):
        now = [100.0]

        def later(seconds):
            now[0] += seconds
            give_way()
        with mock.patch.object(web.Turn, 'working', set()), mock.patch.object(web.time, 'thread_time', lambda: now[0]), mock.patch.object(web.time, 'sleep') as slept:
            give_way = web.beside()
            later(0.04)                                 # nobody else is there
            page = web.Turn(threading.BoundedSemaphore(1), 1)
            later(0.01)                                 # (too little to be worth it yet)
            later(0.02)
            later(3)                                    # (never for long)
            with page.aside():                          # one who has stepped out of their turn waits for nothing, as whoever asked for the file has
                later(0.04)
            later(0.04)
            page.over()
            later(0.04)
        self.assertEqual([round(c.args[0], 3) for c in slept.call_args_list], [0.015, 0.05, 0.02])

    def test_a_long_list_gives_way_from_its_first_row_to_its_last_page(self):
        rows = [['Main', 'Room 101', 'Printer', 'Front desk', 1, 'Maker Model', '', '', '', 'Wired', '10.1.2.3'] + [''] * 9] * 300
        for made, least in ((lambda: exports.as_xlsx(rows, 'Inventory', exports.COLUMNS, 'Inventory'), 300), (lambda: exports.as_pdf(rows, 'Inventory'), 300 + 300 // exports.WINDOW)):
            asked = []
            with mock.patch.object(web, 'beside', lambda: lambda: asked.append(1)):
                made()
            self.assertGreaterEqual(len(asked), least)


class HeadersAloneTests(SimpleTestCase):
    """web.HeadersAlone: asked only what a page is (HEAD), the server sent the page after its headers, and whatever was asked for
    next on the same connection was lost (a browser took the page for the beginning of that answer). Found in the last pass
    over 1.2: a page that asks why a picture did not come asks so."""

    def test_a_page_asked_only_what_it_is_sends_its_headers_and_the_next_answer_is_whole(self):
        import socket
        from unittest import mock
        closed = []

        class Page(list):
            def close(self):
                closed.append(len(self))

        def app(environ, start_response):
            start_response('200 OK', [('Content-Length', '5')])
            return Page([b'hello'])
        with mock.patch.dict(hosting.RUNNING, {'listen': 'local', 'certificate': '', 'certificate_key': '', 'proxy': ''}):
            server, _ = web.build(app, 0)
        threading.Thread(target=server.serve, daemon=True).start()
        self.addCleanup(server.stop)
        with socket.create_connection(server.bind_addr, timeout=10) as line:
            line.sendall(b'HEAD / HTTP/1.1\r\nHost: localhost\r\n\r\n')
            got = b''
            while b'\r\n\r\n' not in got:
                got += line.recv(4096)
            self.assertIn(b'Content-Length: 5', got)
            self.assertTrue(got.endswith(b'\r\n\r\n'), got)
            line.sendall(b'GET / HTTP/1.1\r\nHost: localhost\r\n\r\n')
            got = b''
            while not got.endswith(b'hello'):
                more = line.recv(4096)
                self.assertTrue(more, got)
                got += more
            self.assertTrue(got.startswith(b'HTTP/1.1 200 OK'), got)
        for _ in range(500):                # (its last byte is here a moment before the server lets go of the answer)
            if len(closed) == 2:
                break
            time.sleep(0.01)
        self.assertEqual(closed, [1, 1])            # (each answer is closed, sent or not: a file's is what lets go of it)


class SlowSendersTests(SimpleTestCase):
    """web.InTime: sixty-four connections sending a request's head a byte every few seconds, or a small form's body so,
    held every worker, and nobody else was answered for as long as they went on (the web server only asks that
    something come every ten seconds). A head must arrive within a deadline, and a body within one that grows with its
    size: past it, 408, and the connection closed. An answer taken slowly is not cut, nor a connection kept open between
    requests. (Here the deadline is a second, and the server a real one, on a port of its own.)"""
    https = False

    def setUp(self):
        from unittest import mock
        patch = mock.patch.object(web.InTime, 'DEADLINE', 1)
        patch.start()
        self.addCleanup(patch.stop)

        def app(environ, start_response):        # (what it was sent, back; asked for /big, four megabytes; at /upload, taken in first, as
            if environ['PATH_INFO'] == '/upload':           # security.Limits takes in an upload from a login that may send it)
                environ.get(web.Unread.ARRIVED, lambda: None)()
            body = b'x' * 4 * 1024 * 1024 if environ['PATH_INFO'] == '/big' else environ['wsgi.input'].read()
            start_response('200 OK', [('Content-Length', str(len(body)))])
            return [body]
        using = {'listen': 'local', 'certificate': '', 'certificate_key': '', 'proxy': ''}
        if self.https:
            from .test_server import a_certificate
            made = a_certificate()
            if not made:
                self.skipTest('needs the openssl command, to make a certificate to test with')
            using.update(certificate=made[0], certificate_key=made[1])
        with mock.patch.dict(hosting.RUNNING, using):
            self.server, _ = web.build(app, 0)
        threading.Thread(target=self.server.serve, daemon=True).start()
        self.addCleanup(self.server.stop)

    def connect(self):
        import socket
        import ssl
        line = socket.create_connection(self.server.bind_addr, timeout=10)
        if self.https:
            trusting = ssl.create_default_context()
            trusting.check_hostname, trusting.verify_mode = False, ssl.CERT_NONE
            trusting.maximum_version, trusting.options = ssl.TLSVersion.TLSv1_2, trusting.options | ssl.OP_NO_TICKET     # (so that nothing comes from the server but its
            line = trusting.wrap_socket(line, server_hostname='localhost')                                                  # answer: TLS 1.3 sends tickets after the handshake)
        self.addCleanup(line.close)
        return line

    @staticmethod
    def read(line, size=65536):
        """What comes next on the line: b'' once the server has hung up (over https, maybe without a word of it)."""
        import ssl
        try:
            return line.recv(size)
        except (ssl.SSLEOFError, ConnectionResetError):
            return b''

    def answer(self, line):
        """The status line of what the server says, and whether it then hangs up."""
        got = b''
        while b'\r\n\r\n' not in got:
            more = self.read(line)
            if not more:
                return got.split(b'\r\n')[0].decode(), True
            got += more
        head, _, rest = got.partition(b'\r\n\r\n')
        size = int(next((h.split(b':')[1] for h in head.split(b'\r\n') if h.lower().startswith(b'content-length:')), b'0'))
        while len(rest) < size:
            rest += self.read(line)
        line.settimeout(0.3)
        try:
            gone = self.read(line, 1) == b''
        except OSError:
            gone = False
        line.settimeout(10)
        return head.split(b'\r\n')[0].decode(), gone

    def trickled(self, opening, seconds=5):
        """A request begun, then a byte more every tenth of a second until the server says something (from one thread:
        a line over https is not to be written and read at once): what it said, whether it hung up, and when."""
        import select
        line, began = self.connect(), time.time()
        line.sendall(opening)
        while time.time() - began < seconds and not select.select([line], [], [], 0.1)[0]:
            try:
                line.sendall(b'a')
            except OSError:
                break
        return (*self.answer(line), time.time() - began)

    def sent(self, size, rate, path='/'):
        """A body of size bytes sent at about rate bytes a second (a tenth of a second's worth at a time), until it is all
        sent or the server answers: what it said, whether it hung up, and when."""
        import select
        line, began, sent = self.connect(), time.time(), 0
        line.sendall(b'POST %s HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n' % (path.encode(), size))
        while sent < size and not select.select([line], [], [], 0)[0]:
            try:
                line.sendall(b'y' * min(rate // 10, size - sent))
            except OSError:
                break
            sent += rate // 10
            time.sleep(0.1)
        return (*self.answer(line), time.time() - began)

    def test_a_body_is_given_time_by_its_size_and_a_trickle_is_cut(self):
        # (The same deadline for any body would cut a 900 KB photo from a phone on a poor line, 40 KB a second, at 15 s.)
        with mock.patch.object(web.InTime, 'RATE', 300 * 1024):             # (here: a second, and a second for each 300 KB)
            said, gone, took = self.sent(900 * 1024, 450 * 1024)              # (about two seconds: twice a head's deadline)
            self.assertEqual((said, gone), ('HTTP/1.1 200 OK', False))
            self.assertGreater(took, 1.5)
            said, gone, took = self.sent(900 * 1024, 60 * 1024)               # (a trickle: it would take fifteen)
            self.assertEqual((said, gone), ('HTTP/1.1 408 Request Timeout', True))
            self.assertLess(took, 6)                                          # (at its own deadline, four seconds in)

    def test_a_head_or_a_form_trickled_past_the_deadline_is_answered_408_and_hung_up_on(self):
        for opening in (b'GET / HTTP/1.1\r\nHost: x\r\nX-Slow: ', b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 500\r\n\r\nname='):
            said, gone, took = self.trickled(opening)
            self.assertEqual((said, gone), ('HTTP/1.1 408 Request Timeout', True), opening)
            self.assertLess(took, 3, opening)                               # (at the deadline, not at the ten seconds of a silent read)

    def test_an_upload_taken_in_an_answer_taken_slowly_and_a_connection_kept_open_are_not_cut(self):
        # (A large body keeps its deadline, whoever sends it, a "photo" to Set up your account too, from someone not logged
        # in, unless the app has taken it in, from a login that may send it.)
        size, fast = 2 * 1024 * 1024, mock.patch.object(web.InTime, 'RATE', 4 * 1024 * 1024)        # (more than a form's megabyte: an upload; given a
        fast.start()                                                                               # second and a half)
        self.addCleanup(fast.stop)
        said, gone, took = self.sent(size, size // 3, '/')                   # (three seconds, at no address that takes it in)
        self.assertEqual((said, gone), ('HTTP/1.1 408 Request Timeout', True))
        line = self.connect()
        line.sendall(b'POST /upload HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n' % size)
        for _ in range(8):                                                  # (two seconds: taken in, it takes its time)
            line.sendall(b'y' * (size // 8))
            time.sleep(0.25)
        self.assertEqual(self.answer(line), ('HTTP/1.1 200 OK', False))
        time.sleep(1.5)                                                     # (kept open between requests: no deadline then)
        line.sendall(b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\nhello')
        self.assertEqual(self.answer(line), ('HTTP/1.1 200 OK', False))
        line.sendall(b'GET /big HTTP/1.1\r\nHost: x\r\n\r\n')
        got, began, paused = b'', time.time(), 0
        while len(got) < 4 * 1024 * 1024:                                   # (taken slowly, over twice the deadline: a pause
            more = self.read(line, 256 * 1024)                              # each quarter of a megabyte)
            self.assertTrue(more, 'the answer was cut short')
            got += more
            if len(got) // (256 * 1024) > paused:
                paused += 1
                time.sleep(0.1)
        self.assertGreater(time.time() - began, 1.5)
        self.assertTrue(got.startswith(b'HTTP/1.1 200 OK'))


class SlowSendersOverHttpsTests(SlowSendersTests):
    """The same, over https with a certificate of the server's own (web.LateHandshake)."""
    https = True


class StalledDownloadsTests(SimpleTestCase):
    """web.Patience: a download whose browser stopped taking it for ten seconds (a laptop closed, Wi-Fi lost, Pause
    pressed) was cut, since the web server gives a write the time it gives a read; and behind nginx as it is usually
    set up (it reads a gigabyte ahead, then waits), so was every larger file. A file on its way now waits for its
    browser up to FILE_WAIT; any other answer keeps the usual limit. Whatever comes, cut or whole, is what was sent,
    byte for byte: a write that timed out is written again with the same bytes, which over https, cut in the middle of
    a large piece, OpenSSL requires. (Here the usual limit is half a second and FILE_WAIT two, on a real server of its
    own, sending random bytes a megabyte at a time.)"""
    https = False
    SIZE = 32 * 1024 * 1024                     # (more than both ends' buffers hold, a few megabytes each: the server's writes must wait)
    SENT = random.Random(1234).randbytes(SIZE)

    def setUp(self):
        size, sent = self.SIZE, self.SENT
        left = self.left = threading.Event()   # (set once the test's browser has gone: what /empty and /fails wait for)

        def failing():                          # (an answer that fails as its first piece is asked for, not before)
            raise RuntimeError('failed before its first piece')
            yield b''

        class Body:                             # (given back as it is closed, as downloads.Sent gives back its place)
            def __init__(self, held):
                self.held = held

            def __iter__(self):
                return (sent[at:at + 1024 * 1024] for at in range(0, size, 1024 * 1024))

            def close(self):
                if self.held:
                    web.sending.release()

        def app(environ, start_response):       # (/file takes a place for a file on its way, as downloads.handed_out does; /page none;
            held = environ['PATH_INFO'] == '/file' and web.sending.acquire(blocking=False)         # /export asks as an export does,
            if environ['PATH_INFO'] in ('/export', '/broken', '/empty', '/fails'):                 # and /broken fails after asking;
                web.patient()                                                                      # /empty and /fails, once their
            if environ['PATH_INFO'] == '/broken':                                                  # browser has gone, have nothing
                raise RuntimeError('broken after asking for a place')                              # to send, or fail before their
            if environ['PATH_INFO'] in ('/empty', '/fails'):                                       # first piece)
                left.wait(5)
                start_response('200 OK', [('Content-Length', '0' if environ['PATH_INFO'] == '/empty' else str(size))])
                return [] if environ['PATH_INFO'] == '/empty' else failing()
            start_response('200 OK', [('Content-Length', str(size))])
            return Body(held)
        for patch in (mock.patch.object(web, 'FILE_WAIT', 2), mock.patch.object(web, 'sending', web.Sending(2))):
            patch.start()
            self.addCleanup(patch.stop)
        using = {'listen': 'local', 'certificate': '', 'certificate_key': '', 'proxy': ''}
        if self.https:
            from .test_server import a_certificate
            made = a_certificate()
            if not made:
                self.skipTest('needs the openssl command, to make a certificate to test with')
            using.update(certificate=made[0], certificate_key=made[1])
        with mock.patch.dict(hosting.RUNNING, using):
            self.server, _ = web.build(app, 0)
        self.server.timeout = 0.5               # (the web server's usual limit, for a write as for a read: ten seconds as it runs)
        threading.Thread(target=self.server.serve, daemon=True).start()
        self.addCleanup(self.server.stop)

    def asked(self, path, room=None):
        """A connection to the server (over https if it speaks it), on which `path` has been asked for; room: how many
        bytes this end holds that nothing has read yet (else as many as the system gives it)."""
        import socket
        import ssl
        line = socket.socket()
        line.settimeout(10)
        if room:
            line.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, room)
        line.connect(self.server.bind_addr)
        if self.https:
            trusting = ssl.create_default_context()
            trusting.check_hostname, trusting.verify_mode = False, ssl.CERT_NONE
            line = trusting.wrap_socket(line, server_hostname='localhost')
        self.addCleanup(line.close)
        line.sendall(b'GET %s HTTP/1.1\r\nHost: x\r\n\r\n' % path.encode())
        return line

    def taken(self, path, stop):
        """How much of the answer's body a browser gets that stops taking it for `stop` seconds a megabyte in. Checked
        as it comes: all of it, or as much as came, is what was sent, byte for byte (the SHA-256 of each)."""
        import ssl
        line = self.asked(path)
        head, body, stopped, digest = b'', 0, False, hashlib.sha256()
        while body < self.SIZE:
            try:
                more = line.recv(1 << 20)
            except (ConnectionResetError, TimeoutError, ssl.SSLError):
                more = b''
            if not more:
                break
            if b'\r\n\r\n' not in head:
                head += more
                more = head.partition(b'\r\n\r\n')[2]
            body += len(more)
            digest.update(more)
            if not stopped and body > 1024 * 1024:
                stopped = True
                time.sleep(stop)
        self.assertEqual(digest.hexdigest(), hashlib.sha256(self.SENT[:body]).hexdigest(), f'{path}: what came is not what was sent')
        return body

    def test_a_file_waits_for_its_browser_and_nothing_else_does(self):
        self.assertEqual(self.taken('/file', 1.5), self.SIZE)               # (three times the usual limit: all of it comes, as it was sent)
        self.assertLess(self.taken('/page', 1.5), self.SIZE)                # (an answer that is no file: cut at the usual limit)
        self.assertLess(self.taken('/file', 3.5), self.SIZE)                # (longer than FILE_WAIT: cut)
        self.assertEqual(self.taken('/file', 0), self.SIZE)                 # (each place was given back: there are two)
        for _ in range(20):                                                 # (the last, as the server closes it)
            if web.sending.gate._value == 2:
                break
            time.sleep(0.1)
        self.assertEqual(web.sending.gate._value, 2)

    def test_what_is_taken_slowly_but_steadily_comes(self):
        """The usual limit is on a browser that takes nothing, not on a slow one. Found in review of 1.2: over https a
        write is done only when all of it has gone, so what was written at once had to be taken whole within one limit
        (the map's script, 160 KB, in ten seconds), and on a weak connection the map never opened. (Here a megabyte is
        written at once, and takes two thirds of a second to take, the limit being half of one.)"""
        import socket
        self.server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 32 * 1024)          # (what it sends with, and so each connection it takes)
        line, got = self.asked('/page', room=32 * 1024), 0
        while got < 3 * 1024 * 1024:
            more = line.recv(64 * 1024)
            if not more:
                break
            got += len(more)
            time.sleep(len(more) / (1.5 * 1024 * 1024))
        self.assertGreaterEqual(got, 3 * 1024 * 1024)

    def test_a_stop_gives_up_a_stalled_file_at_the_usual_limit(self):
        # (A stop or a restart waited a file's whole FILE_WAIT for a browser that took nothing, or the fifteen seconds
        # after which stopping gives up: as the server stops, a file waits no longer than anything else written.)
        with mock.patch.object(web, 'FILE_WAIT', 60):
            line, got = self.asked('/file'), 0
            while got < 1024 * 1024:
                got += len(line.recv(1 << 20))
            time.sleep(1)                                                   # (the server's writes now wait on this end)
            began = time.monotonic()
            self.server.stop()
            took = time.monotonic() - began
        self.assertLess(took, 5)                                            # (stopping's own two seconds and one usual limit, not sixty)

    def places_free(self, want, seconds=3.0):
        """How many places for files are free, once it is `want` or `seconds` have gone."""
        end = time.monotonic() + seconds
        while web.sending.gate._value != want and time.monotonic() < end:
            time.sleep(0.05)
        return web.sending.gate._value

    def test_an_answer_that_is_a_file_waits_only_in_a_free_place_and_gives_it_back(self):
        # (A login with Exports that asked for its list as a file a hundred times and stalled each one held a worker for
        # each, five minutes, and nobody else's page was answered. A file that is no download waits so long only in a
        # free place for files, never more of them than there are; with none free, it keeps the usual limit.)
        web.sending.gate.acquire()
        web.sending.gate.acquire()
        self.assertLess(self.taken('/export', 1.5), self.SIZE)              # (every place taken: cut at the usual limit)
        web.sending.gate.release()
        web.sending.gate.release()
        self.assertEqual(self.taken('/export', 1.5), self.SIZE)             # (a place free: waited for)
        self.assertEqual(self.places_free(2), 2)                            # (given back as the answer is closed)
        self.assertEqual(self.taken('/file', 1.5), self.SIZE)               # (a download holds its own place: one, not two)
        self.assertEqual(self.places_free(2), 2)

    def test_a_place_taken_for_a_file_comes_back_on_an_error_and_when_the_browser_leaves(self):
        import socket
        import struct
        line = self.asked('/broken')
        self.assertIn(b' 500 ', line.recv(1024))
        self.assertEqual(self.places_free(2), 2)                            # (the app failed after asking for one)
        line, got = self.asked('/export'), 0
        while got < 1024 * 1024:
            got += len(line.recv(1 << 20))
        time.sleep(1)                                                       # (the server's writes now wait on this end, in its place)
        self.assertEqual(web.sending.gate._value, 1)
        line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        line.close()                                                        # (the browser gone: reset)
        self.assertEqual(self.places_free(2), 2)

    def left_before_anything_went_out(self, path):
        """How many places are free after `path` is asked for, and its browser goes (reset) while the view is at work."""
        import socket
        import struct
        line = self.asked(path)
        self.assertEqual(self.places_free(1), 1, path)                     # (the view at work, holding a place)
        line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        line.close()
        self.left.set()
        return self.places_free(2)

    # (A vCard of nobody, which is empty, or an answer that fails before its first piece, whose browser went while the
    # view was still at work: the web server could not write even its head, and so never closed the answer, and the place
    # it held was gone for good. It comes back as the connection closes.)
    def test_a_place_comes_back_when_the_browser_left_before_an_empty_answer(self):
        self.assertEqual(self.left_before_anything_went_out('/empty'), 2)

    def test_a_place_comes_back_when_the_browser_left_before_an_answer_failed_before_its_first_piece(self):
        self.assertEqual(self.left_before_anything_went_out('/fails'), 2)


class StalledDownloadsOverHttpsTests(StalledDownloadsTests):
    """The same, over https with a certificate of the server's own (web.LateHandshake)."""
    https = True


def asked_to_wait(ask):
    """What `ask` is answered, read to its end, and the wait that answer asked its connection for (web.patient): None if
    it asked for none. (A stand-in for the connection of the request at hand, as web.Patience gives it.)"""
    import types
    written = web._asking.written = types.SimpleNamespace(wait=None)
    try:
        response = ask()
        b''.join(response.streaming_content) if response.streaming else response.content
    finally:
        web._asking.written = None
    return response.status_code, written.wait


class EveryFileWaitsTests(PeopleBase):
    """web.patient: a browser that stops taking a file was given five minutes only for Downloads' files. The logs, the
    catalog, a map file, and a list or contacts taken away as a file kept the web server's ten seconds (a backup too:
    test_server.HostingTests). Each answer that is a file now asks for the wait; a page does not."""

    def test_every_answer_that_is_a_file_waits_for_its_browser_and_no_page_does(self):
        (hosting.DATA / 'geneseeer.log').write_text('2026-01-01 08:00:00 [server] Geneseeer is running.\n')
        files = ['/inventory/?view=list&export=csv', '/inventory/?view=list&export=xlsx', '/inventory/?view=list&export=pdf', '/people/?export=vcf',
                 '/people/?export=google', '/settings/activity/?download', '/mapfiles/catalog/', f'/mapfiles/{self.floor.building.pk}/export/']
        for path in files:
            self.assertEqual(asked_to_wait(lambda: self.client.get(path)), (200, web.FILE_WAIT), path)
        for path in ('/inventory/?view=list', '/people/', '/settings/activity/', '/settings/buildings/', '/'):
            self.assertEqual(asked_to_wait(lambda: self.client.get(path)), (200, None), path)

    def test_with_every_place_for_files_taken_an_answer_that_is_a_file_keeps_the_usual_limit(self):
        taken = [web.sending.acquire(blocking=False) for _ in range(web.FILES)]
        self.addCleanup(lambda: [web.sending.release() for _ in taken])
        self.assertEqual(asked_to_wait(lambda: self.client.get('/inventory/?view=list&export=csv')), (200, None))


class DownloadsWaitTests(LinksBase):
    """web.patient, web.Sending: a file of Downloads, by its link, waits for its browser as it holds its place, and gives
    the place back once it has gone."""

    def test_a_file_by_its_link_waits_for_its_browser_and_holds_its_place(self):
        import types
        self.outsider()
        web.sending = web.Sending(2)
        written = web._asking.written = types.SimpleNamespace(wait=None)
        try:
            got = self.client.get(self.path(self.handbook))
        finally:
            web._asking.written = None
        self.assertEqual((got.status_code, written.wait, web.sending.gate._value), (200, web.FILE_WAIT, 1))       # (its place held while it goes)
        self.assertTrue(self.gave(got, self.handbook))                     # (read to its end, and so closed: its place given back)
        self.assertEqual(web.sending.gate._value, 2)
        self.assertEqual(asked_to_wait(lambda: self.client.head(self.path(self.handbook))), (200, None))      # (what it is: no file goes, and no place is taken)


class FilesSentAtOnceTests(LinksBase):
    """web.sending, downloads.handed_out: sixty-four downloads of one large public file, taken at a phone's pace, held
    every worker, and nobody else was answered. Only so many files are sent at once (here two): past that a download is
    answered 503, to try again in a moment, and nothing is noted; a place is given back as its file is closed, or let
    go of without being read; asking only what a file is (HEAD) takes none."""

    def test_past_as_many_as_may_be_sent_a_download_is_told_to_try_again(self):
        self.outsider()
        web.sending = threading.BoundedSemaphore(2)
        path = self.path(self.handbook)
        first, second = self.client.get(path), self.client.get(path)
        with self.assertNoLogs(security.downloads, 'INFO'):
            busy = self.client.get(path)
        self.assertEqual((busy.status_code, busy['Retry-After'], busy['Cache-Control']), (503, '10', 'no-store'))
        self.assertContains(busy, 'The server is busy sending files.', status_code=503)
        self.assertContains(busy, f'href="{path}"', status_code=503)            # (Try again)
        self.assertEqual(self.client.head(path).status_code, 200)              # (only what it is: no place taken)
        self.assertTrue(self.gave(first, self.handbook))                       # (read to its end, and closed: its place given back)
        third = self.client.get(path)
        self.assertEqual(third.status_code, 200)
        del second, third
        gc.collect()                                                           # (let go of without being read)
        self.assertTrue(all(self.gave(self.client.get(path), self.handbook) for _ in range(3)))


class PhotosDrawnWhereTheyAreSentTests(LoginsBase):
    """access.may_be_sent: a person's photo is sent to a login that opens People, and to that person. An admin without
    People was drawn it all the same: on Settings → Users & permissions, under Waiting for approval, in what someone changed as they set up
    their account, on that person's page (Settings opens it) and by the boxes that find people. Each was a picture the
    server then refused, drawn broken. Where a login is not sent a photo, it is drawn the person's initials."""

    def setUp(self):
        super().setUp()
        self.garner.email = 'garner@school.example'
        with self.captureOnCommitCallbacks(execute=True):
            self.garner.save()
            self.bob.photo.save('bob.png', picture('bob.png'))
            self.garner.photo.save('garner.png', picture('garner.png', color=(200, 40, 40)))
            hosting.save({'email_approval': True})
        self.turn_on()
        self.created(self.bob, photo=picture('me.png', color=(40, 40, 200)))          # (waits: with a photo of their own, beside People's)
        self.created(self.garner)                                                      # (waits: with none, so People's is theirs)
        self.held = Account.objects.get(person=self.bob).held_photo.url

    def drawn(self, path):
        """The pictures a page draws from media/ (each <img>), and what this login is answered for each."""
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200, path)
        return {src: self.client.get(src).status_code for src in __import__('re').findall(r'<img[^>]* src="(/media/[^"]+)"', page.content.decode())}

    def test_an_admin_without_people_is_drawn_initials_where_it_is_not_sent_the_photo(self):
        self.staff_may(settings=True, people='')
        self.client.force_login(self.viewer)
        self.assertEqual(self.drawn('/settings/'), {self.held: 200})          # (what Bob chose: an admin's to decide; People's, neither's)
        users = self.client.get('/settings/').content.decode()
        self.assertIn(f'>{self.garner.initials}</span>', users)
        self.assertIn(f'title="A photo, in People">{self.bob.initials}</span>', users)          # (what Bob changed: People's photo, as initials)
        self.assertEqual(self.drawn(f'/people/{self.bob.pk}/'), {self.held: 200})
        found = self.client.get('/api/whose/', {'q': 'bob'}).json()['found']
        self.assertEqual([f['photo'] for f in found if f['name'].endswith('Bob')], [''])

    def test_ones_own_photo_is_drawn_on_ones_profile_without_people(self):
        # (The template compares a person with their login's person: one's own photo is drawn on one's own page, with
        # People or without it.)
        account = Account.objects.get(person=self.bob)
        Account.objects.filter(pk=account.pk).update(waiting=None, held={}, held_photo='', role=Role.objects.create(name='Own page', map='view', people='', downloads=''))
        self.client.force_login(account.user)
        self.assertEqual(self.drawn(f'/people/{self.bob.pk}/'), {self.bob.photo.url: 200})          # (drawn, and sent: access.may_be_sent)

    def test_with_people_the_photos_are_drawn_and_sent(self):
        self.staff_may(settings=True, people='view')
        self.client.force_login(self.viewer)
        bob, garner = self.bob.photo.url, self.garner.photo.url
        self.assertEqual(self.drawn('/settings/'), {self.held: 200, bob: 200, garner: 200})
        self.assertEqual(self.drawn(f'/people/{self.bob.pk}/'), {self.held: 200, bob: 200, garner: 200})          # (Garner too, about Bob in the panel)
        found = self.client.get('/api/whose/', {'q': 'bob'}).json()['found']
        self.assertEqual([f['photo'] for f in found if f['name'].endswith('Bob')], [bob])


class LargeBodiesTakenInTests(LoginsBase):
    """security.Limits, web.Unread: Set up your account takes a photo of up to 32 MB from someone not logged in, and with
    no deadline for a large body, 132 such, a byte every few seconds, from one address, would leave nobody else
    answered. An upload's deadline is lifted only once Limits has taken it in from a login that may send it; a photo to Set up your account keeps it, and
    comes twelve at a time from one address (room for a staff meeting behind one router), a thirteenth told so on a
    page with the way back."""

    def setUp(self):
        super().setUp()
        self.turn_on()
        noise = io.BytesIO()
        from PIL import Image
        Image.frombytes('RGB', (720, 720), os.urandom(720 * 720 * 3)).save(noise, 'PNG', compress_level=0)
        self.photo = noise.getvalue()                                       # (more than a form's megabyte)
        self.assertGreater(len(self.photo), 1024 * 1024)
        self.taken = []

    def set_up(self, person):
        """Their account set up, with the photo, as someone not logged in sends it: the second step's answer."""
        self.client.logout()
        address = self.login_of(person).username
        self.client.post('/accounts/setup/', {'step': 'email', 'email': address})
        return self.client.post('/accounts/setup/', {'step': 'profile', 'first': '', 'last': '', 'email': address, 'phone': '', 'password1': 'Garden-Lamp-71',
                                                     'password2': 'Garden-Lamp-71', 'photo': SimpleUploadedFile('me.png', self.photo, 'image/png')},
                                **{web.Unread.ARRIVED: lambda: self.taken.append('photo')})

    def test_an_upload_is_let_take_its_time_from_a_login_alone(self):
        self.client.force_login(self.it)
        self.client.post('/downloads/', {'new-file': SimpleUploadedFile('big.bin', self.photo)}, headers={'X-Requested-With': 'fetch'},
                         **{web.Unread.ARRIVED: lambda: self.taken.append('upload')})
        self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-first': 'Bob'}, **{web.Unread.ARRIVED: lambda: self.taken.append('form')})
        self.assertEqual(self.set_up(self.bob).status_code, 302)              # (set up: the photo came, in time)
        self.assertEqual(self.taken, ['upload'])                              # (a form's worth arrived already; the photo keeps to its time)

    def test_photos_to_set_up_an_account_are_twelve_at_a_time_from_one_address(self):
        security._photos['127.0.0.1'] = 12                                  # (twelve on their way from here already)
        busy = self.set_up(self.bob)
        self.assertContains(busy, 'Too many photos are being sent from your network right now. Go back and try again in a moment.', status_code=429)
        self.assertContains(busy, 'class="loginbrand"', status_code=429)    # (the login page's look, not a line of plain text)
        self.assertContains(busy, 'href="/accounts/setup/" data-goes-back>Back</a>', status_code=429)          # (back where it was typed)
        self.assertEqual(security._photos, {'127.0.0.1': 12})
        security._photos['127.0.0.1'] = 11
        self.assertEqual(self.set_up(self.bob).status_code, 302)
        self.assertEqual(security._photos, {'127.0.0.1': 11})               # (its place given back once it has come)


class LogOutGivesANewFormTokenTests(Base):
    """security._logged_out, ui.js: a page Back brings back whole after Log out would otherwise ask the server whether it
    is still this browser's before it reloads, and be seen meanwhile (some forty thousandths of a second). Logging out
    gives the browser a new form token, as logging in does, and a page brought back sees that the token it was drawn
    with is gone, and reloads at once."""

    def test_log_out_gives_the_browser_a_new_form_token(self):
        self.client.force_login(self.it)
        self.client.get('/settings/buildings/')
        before = self.client.cookies[cookie('csrftoken')].value
        answer = self.client.post('/accounts/logout/')
        self.assertEqual(answer.status_code, 302)
        self.assertNotEqual(answer.cookies[cookie('csrftoken')].value, before)
