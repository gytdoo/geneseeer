"""Saving a building to a file and loading it back."""
from django.core.files.uploadedfile import SimpleUploadedFile

from inventory.models import Building, Device, Drop, Person, Room, SwitchPort
from .base import Base, cookie, picture


class MapFileTests(Base):
    def test_building_survives_export_and_import(self):
        self.client.force_login(self.it)
        mercer = Person.objects.create(first_name='Ann', last_name='Mercer', role='IC', email='amercer@elsewhere.example', phone='ext. 204')
        mercer.rooms.add(self.room)
        Room.objects.filter(pk=self.room.pk).update(open=True)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Her iPad', x=3, y=3, person=mercer)
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5, ip='10.0.0.2')
        port = SwitchPort.objects.create(switch=switch, name='12', enabled=True)
        jack = Drop.objects.create(floor=self.floor, room=self.room, label='22-A1', switch_port=port)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-22', x=10, y=10, drop=jack)
        # A cable with no jack is filed under its device's name, however long that is: the file it is written to loads again.
        long_name = 'Ceiling access point over the north door of the lab, second from the window wall'
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name=long_name, x=12, y=12,
                              drop=Drop.objects.create(floor=self.floor, label=long_name, switch_port=port))
        saved = self.client.get(f'/mapfiles/{self.floor.building_id}/export/')
        self.assertEqual(saved.status_code, 200)
        from django.core.files.uploadedfile import SimpleUploadedFile
        upload = lambda: SimpleUploadedFile('n.json', saved.content)

        refused = self.client.post('/mapfiles/', {'file': upload()}, follow=True)
        self.assertContains(refused, 'already exists')
        self.assertEqual(Room.objects.count(), 1)

        self.assertContains(self.client.post('/mapfiles/', {'file': upload(), 'replace': 'on'}, follow=True), 'Imported Northgate')
        self.backups_taken.assert_called_once_with('before-replace')            # the building as it stood can be had back
        self.assertEqual((Building.objects.count(), Room.objects.count(), Device.objects.count()), (1, 1, 4))
        self.assertEqual(str(Device.objects.get(name=long_name).uplink()), 'SW-1 port 12')
        ap = Device.objects.get(name='AP-22')
        who = ap.room.people.get()
        self.assertEqual((who.name, who.role, who.email, who.phone, Person.objects.count()), ('Ann Mercer', 'IC', 'amercer@elsewhere.example', 'ext. 204', 1))
        self.assertIs(ap.room.open, True)                           # an open area is one still
        self.assertEqual(Device.objects.get(name='Her iPad').person, who)
        self.assertEqual(str(ap.uplink()), 'SW-1 port 12')

        self.assertContains(self.client.post('/mapfiles/', {'file': SimpleUploadedFile('x.json', b'nope')}, follow=True), '<strong>Not imported.</strong> This file could not be read as a map file.')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/mapfiles/').status_code, 403)
        self.assertEqual(self.client.get(f'/mapfiles/{Building.objects.get().pk}/export/').status_code, 403)

    def test_the_file_loaded_is_the_one_whose_preview_the_button_was_under(self):
        import re
        self.client.force_login(self.it)
        south = Building.objects.create(name='Southside')
        from inventory.models import Floor
        Floor.objects.create(building=south)
        files = {b.name: self.client.get(f'/mapfiles/{b.pk}/export/').content for b in Building.objects.all()}
        token = {}
        for name, raw in files.items():                 # one login, two previews open (two tabs, or two people sharing it)
            page = self.client.post('/mapfiles/', {'look': '1', 'file': SimpleUploadedFile('n.json', raw)}, follow=True).content.decode()
            token[name] = re.search(r'name="load_looked" value="([0-9a-f]{32})"', page).group(1)
        Room.objects.create(floor=south.floors.get(), name='Added since', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        said = self.client.post('/mapfiles/', {'load_looked': token['Northgate'], 'replace': '1'}, follow=True).content.decode()
        self.assertIn('Imported Northgate', said)                                           # the first preview's button loads the first file
        self.assertTrue(Room.objects.filter(name='Added since').exists())                   # and Southside is as it was
        self.assertIn('expired', self.client.post('/mapfiles/', {'load_looked': token['Northgate'], 'replace': '1'}, follow=True).content.decode())
        self.assertIn('expired', self.client.post('/mapfiles/', {'load_looked': '../../hosting', 'replace': '1'}, follow=True).content.decode())

    def test_with_edit_off_a_new_building_is_imported_and_none_is_replaced(self):
        import re

        from .forms import Page
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '0'                                    # adding needs no Edit; replacing does
        south = Building.objects.create(name='Southside')
        from inventory.models import Floor
        Floor.objects.create(building=south)
        files = {b.name: self.client.get(f'/mapfiles/{b.pk}/export/').content for b in Building.objects.all()}
        south.delete()
        page = self.client.get('/settings/buildings/').content.decode()
        self.assertIn('<form method="post" action="/mapfiles/" enctype="multipart/form-data" id="mapin" hidden>', page)          # (a form of its own: the page is one form already)
        self.assertRegex(page, r'<span class="ico">.*?</span> Import a map file<input type="file" name="file" form="mapin" accept="\.json,application/json" data-sends aria-label="Import a building from a map file">')          # (in Add building: sent as soon as it is chosen, to be looked inside)
        self.assertNotIn('id="mapload"', page)                                  # (what a preview's button sends: there with a preview alone)
        self.assertEqual(self.client.get('/mapfiles/').status_code, 405)        # (no page of its own: what the imports are sent to)
        sends = lambda page: [node.attrs.get('type') for node in Page(page).root.all() if node.tag == 'button']
        for name, waits in (('Northgate', True), ('Southside', False)):
            looked = self.client.post('/mapfiles/', {'look': '1', 'file': SimpleUploadedFile('n.json', files[name])}, follow=True)
            self.assertRegex(looked.redirect_chain[-1][0], r'^/settings/buildings/\?looked=[0-9a-f]{32}$')          # (the file looked inside has an address of its own, on Settings → Buildings)
            looked = looked.content.decode()
            card = looked[looked.index('<section class="card" id="inside">'):]
            card = card[:card.index('</section>')]
            # What its button sends is a form of its own, beside the page's (the page is one form already).
            sender = re.search(r'<form method="post" action="/mapfiles/" id="mapload" hidden>.*?</form>', looked, re.S).group(0)
            # Its Replace waits for Edit: off, the words that turn Edit on stand where the button would (never a button
            # grayed, which a phone cannot ask why), and nothing there sends. Its Import does not wait.
            self.assertEqual((sends(card), 'name="replace"' in sender, 'data-edit-on>Turn on Edit</button> to replace it' in card), (['button'] if waits else ['submit'], False, waits), name)
            self.assertEqual('<button type="submit" form="mapload" class="primary">' in card, not waits, name)
            self.assertIn('<a class="btn" href="/settings/buildings/">Cancel</a>' if not waits else '<a href="/settings/buildings/">close the preview</a>', card, name)          # (the way out of a preview: the page's plain address)
            token = re.search(r'name="load_looked" value="([0-9a-f]{32})"', sender).group(1)
            if waits:           # (and with Edit turned on the page is drawn again at that address: the file is still there, by its name, with its Replace)
                self.client.cookies[cookie('editing')] = '1'
                again = self.client.get(f'/settings/buildings/?looked={token}').content.decode()
                for there in ('<span class="tag">n.json</span>', f'name="load_looked" value="{token}"', 'name="replace" value="1"', 'Replace Northgate</button>', '<button type="submit" form="mapload" class="danger"'):
                    self.assertIn(there, again)
                self.client.cookies[cookie('editing')] = '0'
        for gone in ('0' * 32, '../../hosting'):                # (one no longer kept, and no name of a kept file at all)
            self.assertIn('<p class="notice bad" role="alert">The preview has expired. Choose the file again.</p>', self.client.get('/settings/buildings/', {'looked': gone}).content.decode())
        self.assertEqual(self.client.session['looked'], [token, 'n.json'])          # (what the file was called is kept for the one who chose it, until it is loaded)
        self.assertIn('Imported Southside', self.client.post('/mapfiles/', {'load_looked': token}, follow=True).content.decode())
        self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['Northgate', 'Southside'])
        self.assertNotIn('looked', self.client.session)
        self.assertIn('The preview has expired. Choose the file again.', self.client.get('/settings/buildings/', {'looked': token}).content.decode())          # (loaded: no longer kept)

    def test_a_cable_between_buildings_survives_either_building_being_put_back_from_its_file(self):
        import json
        from inventory.models import Floor
        self.client.force_login(self.it)
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='Core', x=5, y=5)
        port = SwitchPort.objects.create(switch=switch, name='24')
        south = Building.objects.create(name='Southside')
        Device.objects.create(floor=Floor.objects.create(building=south), type=self.ap, name='South AP', x=3, y=3, switch_port=port)
        export = lambda b: json.loads(self.client.get(f'/mapfiles/{b.pk}/export/').content)
        load = lambda data: self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), 'replace': 'on'}, follow=True).content.decode()
        uplink = lambda: str(Device.objects.get(name='South AP').uplink())
        southside, northgate = export(south), export(Building.objects.get(name='Northgate'))
        self.assertIn('Imported Southside', load(southside))                                # its own file loads, though the port is not in it
        self.assertEqual(uplink(), 'Core port 24')
        self.assertIn('Imported Northgate', load(northgate))                                # the switch's building replaced: the cable is put back
        self.assertEqual(uplink(), 'Core port 24')
        northgate['floors'][0]['ports'] = []                                                # a file without that port says what it left untraced
        said = load(northgate)
        self.assertIn('was plugged into Core port 24', said)
        self.assertEqual(uplink(), 'None')
        Building.objects.get(name='Northgate').delete()                                     # and on a copy without the other building at all
        said = load(southside)
        self.assertIn('ran to Core port 24 in Northgate, which is not on this server', said)

    def test_a_file_says_who_its_people_are_whoever_mentions_them_first(self):
        """Someone based upstairs whose laptop sits downstairs, and someone who only has a device here: put back
        on a copy that does not know them, each arrives whole (a device names its person and no more, and may be
        met before the room they are based in, or without one)."""
        import json
        from inventory.models import Floor
        self.client.force_login(self.it)
        upstairs = Floor.objects.create(building=self.floor.building, name='2nd floor', level=2)
        office = Room.objects.create(floor=upstairs, number='201', name='Office', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        mary = Person.objects.create(first_name='Mary Ann', last_name='Mercer', role='Principal', email='principal@elsewhere.example', phone='ext. 9', notes='Mornings')
        mary.rooms.add(office)
        owner = Person.objects.create(first_name='Away', last_name='Van Owner', role='Coach', phone='555-0100')
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Her laptop', x=3, y=3, person=mary)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Loaner', x=5, y=5, person=owner)
        saved = json.loads(self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content)
        self.assertEqual(sorted(p['name'] for p in saved['people']), ['Away Van Owner', 'Mary Ann Mercer'])
        Person.objects.all().delete()                                                       # as on another copy, where nobody knows them
        self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(saved).encode()), 'replace': 'on'}, follow=True)
        mary, owner = Device.objects.get(name='Her laptop').person, Device.objects.get(name='Loaner').person
        self.assertEqual((mary.first_name, mary.last_name, mary.role, mary.email, mary.phone, mary.notes), ('Mary Ann', 'Mercer', 'Principal', 'principal@elsewhere.example', 'ext. 9', 'Mornings'))
        self.assertEqual((owner.first_name, owner.last_name, owner.role, owner.phone), ('Away', 'Van Owner', 'Coach', '555-0100'))
        self.assertEqual((Person.objects.count(), list(Room.objects.get(number='201').people.all())), (2, [mary]))
        del saved['people']                                                                 # a file from before it had such a list: the rooms' occupants are read first all the same
        Person.objects.all().delete()
        self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(saved).encode()), 'replace': 'on'}, follow=True)
        mary = Device.objects.get(name='Her laptop').person
        self.assertEqual((mary.first_name, mary.last_name, mary.role, mary.phone), ('Mary Ann', 'Mercer', 'Principal', 'ext. 9'))

    def test_a_file_does_not_rewrite_people_who_are_here_and_makes_those_who_are_not(self):
        import json
        self.client.force_login(self.it)
        mary = Person.objects.create(first_name='Mary Ann', last_name='Stone', role='Principal', email='principal@elsewhere.example')
        mary.rooms.add(self.room)
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Loaner', x=3, y=3, person=Person.objects.create(first_name='Away', last_name='Owner'))
        saved = json.loads(self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content)
        saved['floors'][0]['rooms'][0]['occupants'][0]['note'] = '5th grade'                # what the file thinks she does
        Person.objects.get(last_name='Owner').delete()                                      # as on another copy, where the owner is unknown
        self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(saved).encode()), 'replace': 'on'}, follow=True)
        mary.refresh_from_db()
        self.assertEqual((mary.role, Person.objects.filter(last_name='Stone').count(), Room.objects.get().people.get()), ('Principal', 1, mary))
        self.assertEqual(Device.objects.get(name='Loaner').person.name, 'Away Owner')

    def test_a_file_too_big_to_be_a_building_is_refused_and_overlapping_rooms_are_named(self):
        import json
        self.client.force_login(self.it)
        saved = json.loads(self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content)
        saved['building']['name'] = 'Elsewhere'
        room = saved['floors'][0]['rooms'][0]
        many = dict(saved, floors=[dict(saved['floors'][0], rooms=[dict(room, id=n) for n in range(2001)])])
        self.assertContains(self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(many).encode())}, follow=True), 'more than 2,000 rooms')
        twice = dict(saved, floors=[dict(saved['floors'][0], rooms=[room, dict(room, id=99, number='23')])])
        self.assertContains(self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(twice).encode())}, follow=True), 'overlaps')
        self.assertFalse(Building.objects.filter(name='Elsewhere').exists())

    def test_what_a_file_changed_by_hand_gets_wrong_is_put_right_or_refused(self):
        import json
        self.client.force_login(self.it)
        switch = Device.objects.create(floor=self.floor, type=self.sw, name='SW-1', x=5, y=5)
        SwitchPort.objects.create(switch=switch, name='1', vlan='20')
        raw = self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content
        load = lambda data, **more: self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', data if isinstance(data, bytes) else json.dumps(data).encode()), **more}, follow=True)

        def changed(**building):
            data = json.loads(raw)
            data['building'].update({'name': 'Elsewhere', **building})
            data['floors'][0]['devices'] = []           # (its addresses are taken here)
            data['floors'][0]['ports'] = []
            return data
        # Saved by an editor that begins a file with a UTF-8 mark: read as it is.
        self.assertContains(load(b'\xef\xbb\xbf' + raw, replace='on'), 'Imported Northgate')
        # A building is hidden or it is not: anything else is refused, never read as shown.
        for said in ('yes', 'true', 1, None):
            self.assertContains(load(changed(hidden=said)), '&quot;hidden&quot; must be true or false')
        self.assertFalse(Building.objects.filter(name='Elsewhere').exists())
        self.assertContains(load(changed(hidden=True)), 'Imported Elsewhere')
        self.assertTrue(Building.objects.get(name='Elsewhere').hidden)
        Building.objects.get(name='Elsewhere').delete()
        # Names as they are kept when typed: no spaces round a building's, nor round a person's, one between their words.
        spaced = changed(name='  Else   where ')
        spaced['people'] = [{'name': 'Lou  Loose', 'first': ' Lou ', 'last': 'Loose  ', 'note': ' Aide ', 'based': True}]
        self.assertContains(load(spaced), 'Imported Else where')
        self.assertEqual(list(Person.objects.filter(building__name='Else where').values_list('first_name', 'last_name', 'role')), [('Lou', 'Loose', 'Aide')])
        # A port's name and VLAN are held to what they may be, as on the map.
        for field, most in (('name', 30), ('vlan', 50)):
            long = json.loads(raw)
            long['floors'][0]['ports'][0][field] = 'P' * (most + 1)
            self.assertContains(load(long, replace='on'), f'at most {most} characters')
        self.assertEqual(list(SwitchPort.objects.values_list('name', 'vlan')), [('1', '20')])

    def test_a_building_put_back_from_its_file_finds_its_pictures_and_drops_the_ones_it_no_longer_shows(self):
        import json
        from pathlib import Path

        from django.conf import settings
        self.client.force_login(self.it)
        cam = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Hall camera', x=3, y=3, aim=90, spread=70, reach=40)
        jack = Drop.objects.create(floor=self.floor, room=self.room, label='A', x=6, y=6)
        self.floor.underlay = picture('plan.png')
        self.floor.save()
        for what, thing in (('devices', cam), ('rooms', self.room), ('jacks', jack)):
            self.client.post(f'/api/photos/{what}/{thing.pk}/', {'photo': picture('as-found.png')})
        kept = lambda: sorted(f.relative_to(settings.MEDIA_ROOT).as_posix() for f in Path(settings.MEDIA_ROOT).rglob('*') if f.is_file())
        before = kept()
        self.assertEqual(len(before), 4)
        saved = json.loads(self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content)
        upload = lambda data: SimpleUploadedFile('n.json', json.dumps(data).encode())
        self.assertContains(self.client.post('/mapfiles/', {'file': upload(saved), 'replace': 'on'}, follow=True), 'Imported Northgate')
        cam, room, jack, floor = Device.objects.get(name='Hall camera'), Room.objects.get(), Drop.objects.get(), Building.objects.get().floors.get()
        self.assertEqual(sorted([cam.photo.name, room.photo.name, jack.photo.name, floor.underlay.name]), before)       # each found its own again
        self.assertEqual((cam.aim, cam.spread, cam.reach), (90, 70, 40))                        # and the camera still looks where it did
        self.assertEqual(kept(), before)
        # A file that names a picture which is not its to name gets none; one that no longer names a picture lets it go.
        saved['floors'][0]['rooms'][0]['photo'] = '../secret_key'
        saved['floors'][0]['devices'][0]['photo'] = ''
        self.assertContains(self.client.post('/mapfiles/', {'file': upload(saved), 'replace': 'on'}, follow=True), 'Imported Northgate')
        self.assertEqual((Room.objects.get().photo.name, Device.objects.get(name='Hall camera').photo.name), ('', ''))
        self.assertEqual(kept(), sorted([Drop.objects.get().photo.name, Building.objects.get().floors.get().underlay.name]))
