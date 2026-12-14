"""Each person is based in one building (Person.building, or none), in one or more of its rooms: every path that gives
someone rooms keeping all of them in their building (People's rows, a person's page, Add person, a room's occupants on
the map, a merge, an import, a map file); who is shown whom; and People's panel as a tree: All buildings, a building
(or No building), a person among the people of their building."""
import argparse
import io
import logging
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import transaction

from inventory import access, contacts, mapfile, people, security, stack
from inventory.models import Building, Drop, Floor, Person, Role, Room
from .base import Base, PeopleBase, cookie
from .test_contacts import ContactsBase, vcard

FETCH = {'HTTP_X_REQUESTED_WITH': 'fetch'}


def square(x):
    return [[x, 0], [x + 10, 0], [x + 10, 10], [x, 10]]


def astray():
    """Those with a room outside the building they are based in: nobody, as the rule has it."""
    return [p.name for p in Person.objects.prefetch_related('rooms__floor') if any(r.floor.building_id != p.building_id for r in p.rooms.all())]


class TheUpdateSaysWhatItDidTests(Base):
    """What the update says it did (whom it based where, letting go of their rooms elsewhere) is in the activity log on
    every path that brings the data up to date: the server's start logs it already; so do a command run with no server
    running (cli.ready), a restore, and Django's migrate."""

    def test_each_command_that_brings_the_data_up_to_date_logs_what_it_did(self):
        from config import cli, hosting
        from inventory import backups
        said = lambda *args, **kwargs: logging.getLogger('geneseeer.change').info('The update based Mo Most in North')
        root = logging.getLogger()
        before = list(root.handlers)
        with mock.patch.object(hosting, 'running', return_value=None), mock.patch.object(cli, 'bring_up_to_date', side_effect=said):
            cli.ready()
        with mock.patch('django.core.management.execute_from_command_line', side_effect=said):
            cli.manage(['migrate'])
        with mock.patch.object(hosting, 'running', return_value=None), mock.patch.object(backups, 'find', return_value=Path('geneseeer-20260101-000000')), \
                mock.patch.object(backups, 'restore', side_effect=lambda *a, **k: said() or (None, '', False)), redirect_stdout(io.StringIO()):
            cli.restore(argparse.Namespace(file='geneseeer-20260101-000000', with_settings=False))
        lines = (hosting.DATA / 'geneseeer.log').read_text().splitlines()
        self.assertEqual([line[20:] for line in lines if 'Mo Most' in line], ['[change] The update based Mo Most in North'] * 3)
        self.assertEqual(root.handlers, before)             # (a command's own, while it runs: nothing is left behind)


class EveryPathTests(PeopleBase):
    """Whatever gives someone rooms keeps every room of theirs in the building they are based in: People's rows, a person's
    page, Add person, a room's occupants on the map, a merge, and the rooms themselves (a guard on Person.rooms)."""

    def setUp(self):
        super().setUp()
        self.annex = Building.objects.create(name='Annex')
        floor = Floor.objects.create(building=self.annex)
        self.store = Room.objects.create(floor=floor, number='1', name='Store', points=square(0))
        self.desk = Room.objects.create(floor=floor, number='2', name='Desk', points=square(20))
        self.northgate = self.floor.building

    def where(self, person):
        person = Person.objects.get(pk=person.pk)
        return person.building.name if person.building else None, sorted(r.label for r in person.rooms.all())

    def test_the_rooms_given_someone_are_in_their_building(self):
        self.assertEqual((self.where(self.bob), self.where(self.garner)), (('Northgate', ['22 – Lab']), ('Northgate', ['22 – Lab'])))
        with self.assertRaisesMessage(ValidationError, 'Big Bob is based in another building than the room given them: move them there first.'), transaction.atomic():
            self.bob.rooms.add(self.store)          # (named by no building: the last word on a change, whoever made it)
        with self.assertRaisesMessage(ValidationError, 'Big Bob is based in another building than the room: move them there first.'), transaction.atomic():
            self.store.people.add(self.bob)
        with self.assertRaisesMessage(ValidationError, 'Newcomer can be given rooms of one building only: these are in several.'), transaction.atomic():
            Person.objects.create(last_name='Newcomer').rooms.add(self.store, self.room)
        nowhere = Person.objects.create(last_name='Newcomer')
        nowhere.rooms.add(self.desk)                    # (based in no building: based in the room's)
        self.assertEqual(self.where(nowhere), ('Annex', ['2 – Desk']))
        gone = people.move(self.bob, self.annex)
        self.assertEqual((gone, self.where(self.bob)), ([self.room], ('Annex', [])))
        self.assertEqual(astray(), [])

    def test_taken_out_of_their_room_someone_is_kept_who_has_folders_or_a_login(self):
        from inventory.models import Account, Folder
        from django.contrib.auth.models import User
        Folder.objects.create(person=self.garner, name='Lessons')          # (a folder of theirs: theirs and the admins' to delete, not a slip's)
        self.typed('rooms', self.room.id, {'occupants': ['Big Bob - 5th grade']})
        self.assertTrue(Person.objects.filter(pk=self.garner.pk).exists())
        self.assertEqual(Folder.objects.filter(person=self.garner).count(), 1)
        held = Person.objects.create(last_name='Holder', building=self.northgate)
        held.rooms.add(self.room)
        Account.objects.create(user=User.objects.create_user('holder@school.example'), person=held)          # (a login of theirs)
        slip = Person.objects.create(last_name='Slip', building=self.northgate)
        slip.rooms.add(self.room)
        self.typed('rooms', self.room.id, {'occupants': ['Big Bob - 5th grade']})
        self.assertEqual((Person.objects.filter(pk=held.pk).exists(), Person.objects.filter(pk=slip.pk).exists()), (True, False))     # (nothing else of theirs: a slip)

    def test_a_row_of_the_list_moves_someone_and_says_so(self):
        said = self.save(**{f'p{self.bob.pk}-building': str(self.annex.pk), f'p{self.bob.pk}-room': ['1 – Store']})
        self.assertEqual(said, 'Saved. Big Bob moved to Annex.')            # (said as a move, not again as a change)
        self.assertEqual(self.where(self.bob), ('Annex', ['1 – Store']))
        said = self.save(**{f'p{self.garner.pk}-building': '', f'p{self.garner.pk}-role': 'Aide'})
        self.assertEqual(said, 'Saved. Changed Garner. Garner moved out of Northgate.')
        self.assertEqual(self.where(self.garner), (None, []))
        self.assertEqual(astray(), [])

    def test_a_room_of_another_building_is_refused_and_said(self):
        for sent, why in (({f'p{self.bob.pk}-room': ['1 – Store']}, '"1 – Store" is a room of Annex, not of Northgate. Choose one of its rooms, or change the building first.'),
                          ({f'p{self.bob.pk}-building': str(self.annex.pk), f'p{self.bob.pk}-room': ['22 – Lab']},
                           '"22 – Lab" is a room of Northgate, not of Annex. Choose one of its rooms, or change the building first.'),
                          ({'new-last': 'Lee', 'new-room': '1 – Store'}, '"1 – Store": choose a building for Lee first. Their rooms are rooms of that building.')):
            answer = self.client.post('/people/', sent, **FETCH).json()
            self.assertEqual((answer['ok'], answer['message']), (False, why))
        self.assertEqual((self.where(self.bob), Person.objects.filter(last_name='Lee').exists()), (('Northgate', ['22 – Lab']), False))          # (a refused save changes nothing)

    def test_a_room_is_taken_as_it_is_typed_by_hand(self):
        """Found in the last pass over 1.2: a room box offers "104 – Reception", with a dash no keyboard has, and took
        nothing else: its number alone, or its name, was "not a room of" the building. Either is taken where one room
        there is called that; where several are, the box says how many."""
        floor = self.annex.floors.first()
        make = lambda number, name: Room.objects.create(floor=floor, number=number, name=name, points=[[0, 0], [1, 0], [1, 1], [0, 1]])
        make('104', 'Reception')
        make('105', 'Office')
        make('106', 'Office')
        make('', 'Boiler Room')
        based = lambda line: self.client.post('/people/', {f'p{self.bob.pk}-building': str(self.annex.pk), f'p{self.bob.pk}-room': [line]}, **FETCH).json()
        for line, room in (('104', '104 – Reception'), ('106 - office', '106 – Office'), ('105  —  Office', '105 – Office'), ('reception', '104 – Reception'), ('Boiler room', 'Boiler Room'), ('1', '1 – Store')):
            self.assertTrue(based(line)['ok'], line)
            self.assertEqual(self.where(self.bob), ('Annex', [room]), line)
        self.assertEqual(based('office')['message'], '2 rooms of Annex are called "office". Choose one of the rooms offered.')
        self.assertEqual(based('107')['message'], '"107" is not a room of Annex. Choose one of the rooms offered, or assign the room on the map.')
        self.assertEqual(based('22 - Lab')['message'], '"22 - Lab" is a room of Northgate, not of Annex. Choose one of its rooms, or change the building first.')
        self.assertEqual(self.where(self.bob), ('Annex', ['1 – Store']))          # (a refused save changes nothing)
        self.client.post('/people/', {'new-last': 'Lee', 'new-building': str(self.annex.pk), 'new-room': '104'})          # (someone added, the same)
        self.assertEqual(self.where(Person.objects.get(last_name='Lee')), ('Annex', ['104 – Reception']))

    def test_a_persons_page_sets_the_building_then_the_rooms(self):
        p = f'p{self.garner.pk}-'
        form = {p + 'last': 'Garner', p + 'building': str(self.annex.pk), p + 'room': ['2 – Desk', '1 – store', '']}
        said = ' '.join(str(m) for m in self.client.post(f'/people/{self.garner.pk}/', form, follow=True).context['messages'])
        self.assertEqual(said, 'Saved. Garner moved to Annex.')            # (moved, and given rooms there: said as a move)
        self.assertEqual(self.where(self.garner), ('Annex', ['1 – Store', '2 – Desk']))
        self.assertEqual(astray(), [])

    def test_add_person_takes_a_building_then_a_room(self):
        said = self.save(**{'new-first': 'Sam', 'new-last': 'Lee', 'new-building': str(self.annex.pk), 'new-room': '1 – Store'})
        self.assertIn('Added Sam Lee.', said)
        self.assertEqual(self.where(Person.objects.get(last_name='Lee')), ('Annex', ['1 – Store']))
        self.save(**{'new-last': 'Nowhere'})
        self.assertEqual(self.where(Person.objects.get(last_name='Nowhere')), (None, []))

    def test_a_room_named_with_stray_spaces_is_cleaned_and_one_saved_so_before_is_still_given(self):
        from .forms import tracked
        # The map sends a room's number and name as they were typed: their spaces are made one, as a device's name's are.
        made = self.send('post', '/api/rooms/', {'floor': self.store.floor_id, 'number': ' 3 ', 'name': 'Reading  Room ', 'points': square(40)}).json()
        self.assertEqual((made['number'], made['name']), ('3', 'Reading Room'))
        self.typed('rooms', self.desk.pk, {'name': ' Front Desk '})
        self.assertEqual(Room.objects.get(pk=self.desk.pk).name, 'Front Desk')
        # One saved with a space after its name before that is offered as it reads, taken as its box sends it back, and
        # no obstacle to saving whoever is in it on their own page (which sends every room box as it stands).
        Room.objects.filter(pk=self.store.pk).update(number='1 ', name='Store ')
        self.assertIn('1 – Store', self.client.get('/api/roomnames/').json()['rooms'][str(self.annex.pk)])
        said = self.save(**{f'p{self.bob.pk}-building': str(self.annex.pk), f'p{self.bob.pk}-room': ['1 – Store']})
        self.assertEqual((said, list(self.bob.rooms.values_list('pk', flat=True))), ('Saved. Big Bob moved to Annex.', [self.store.pk]))
        form = tracked(self.client.get(f'/people/{self.bob.pk}/').content.decode())
        self.assertEqual([box.value for box in form.named(f'p{self.bob.pk}-room')][:1], ['1 – Store'])
        form.named(f'p{self.bob.pk}-phone')[0].value = '555-0100'
        answer = self.client.post(f'/people/{self.bob.pk}/', form.to_send(), **FETCH).json()
        self.assertEqual((answer, Person.objects.get(pk=self.bob.pk).phone, list(self.bob.rooms.values_list('pk', flat=True))), ({'ok': True}, '555-0100', [self.store.pk]))

    def test_the_map_moves_someone_put_in_a_room_of_another_building_and_says_so(self):
        with self.assertLogs(security.changes, 'INFO') as logged:
            answer = self.send('post', f'/api/floors/{self.store.floor_id}/changes/', {'typed': {'kind': 'rooms', 'id': self.store.pk, 'data': {'occupants': [{'id': self.bob.pk}, 'Pat New']}}})
        self.assertEqual(answer.json()['said'], ['Big Bob moved to Annex.'])            # (the newcomer is simply based there: nothing to say)
        self.assertIn('it moved Big Bob from Northgate to Annex, letting go of their rooms there', '\n'.join(logged.output))
        self.assertEqual((self.where(self.bob), self.where(Person.objects.get(last_name='New'))), (('Annex', ['1 – Store']), ('Annex', ['1 – Store'])))
        self.assertEqual([p.pk for p in self.room.people.all()], [self.garner.pk])          # (his room in Northgate let go)
        again = self.typed('rooms', self.desk.pk, {'occupants': [{'id': self.bob.pk}]}).json()          # (in his building now: no move to say)
        self.assertNotIn('said', again)
        self.assertEqual(astray(), [])

    def test_a_merge_keeps_the_building_kept_and_lets_go_of_the_others_rooms(self):
        twin = Person.objects.create(first_name='Bob', last_name='Twin')
        twin.rooms.add(self.store)
        said = self.save(**{f'p{self.bob.pk}-merge': str(twin.pk)})
        self.assertEqual(said, 'Saved. Merged Bob Twin into Big Bob. Big Bob is based in Northgate, so Bob Twin\'s room 1 – Store (Annex) was let go.')
        self.assertEqual(self.where(self.bob), ('Northgate', ['22 – Lab']))
        drifter, other = Person.objects.create(last_name='Drifter'), Person.objects.create(last_name='Other')
        other.rooms.add(self.desk)
        self.save(**{f'p{drifter.pk}-merge': str(other.pk)})            # (the one kept has no building: it takes the other's)
        self.assertEqual(self.where(drifter), ('Annex', ['2 – Desk']))
        self.assertEqual(astray(), [])


class LoadedFromAMapFileTests(PeopleBase):
    """A map file holds the people based in its building, in its rooms or in none: someone based in another building
    here moves to the one loaded, as its notes say; replaced, a building keeps the people based in it."""

    def test_someone_the_file_places_who_is_based_elsewhere_moves_and_it_is_said(self):
        saved = mapfile.dump_building(self.floor.building)           # (Bob and Garner, in the lab)
        annex = Building.objects.create(name='Annex')
        store = Room.objects.create(floor=Floor.objects.create(building=annex), number='1', name='Store', points=square(0))
        people.move(self.bob, annex)
        self.bob.rooms.add(store)
        aide = Person.objects.create(last_name='Aide', building=self.floor.building)          # (based in it since the file was made, in no room: kept by Replace)
        loaded = mapfile.load_building(saved, replace=True)
        self.assertIn('Big Bob moved here from Annex, as the file places them in its rooms: their rooms in Annex were let go.', loaded.left_out)
        bob, garner, aide = (Person.objects.get(pk=p.pk) for p in (self.bob, self.garner, aide))
        self.assertEqual([(p.building_id, sorted(r.label for r in p.rooms.all())) for p in (bob, garner, aide)],
                         [(loaded.pk, ['22 – Lab']), (loaded.pk, ['22 – Lab']), (loaded.pk, [])])
        self.assertEqual(astray(), [])

    def test_someone_based_in_the_building_in_no_room_goes_with_its_map_file(self):
        northgate = self.floor.building
        aide = Person.objects.create(first_name='Al', last_name='Aide', role='Clerk', building=northgate)          # (based in it, in no room of it)
        saved = mapfile.dump_building(northgate)
        self.assertEqual(sorted((p['name'], p.get('based')) for p in saved['people']), [('Al Aide', True), ('Big Bob', True), ('Garner', True)])
        self.assertEqual(mapfile.describe(saved)['people'], ['Al Aide', 'Big Bob', 'Garner'])
        annex = Building.objects.create(name='Annex')          # (based in another building here when it is loaded: moved there, and said)
        store = Room.objects.create(floor=Floor.objects.create(building=annex), number='1', name='Store', points=square(0))
        people.move(aide, annex)
        aide.rooms.add(store)
        loaded = mapfile.load_building(saved, replace=True)
        self.assertIn('Al Aide moved here from Annex, as the file bases them in it: their rooms in Annex were let go.', loaded.left_out)
        aide = Person.objects.get(pk=aide.pk)
        self.assertEqual((aide.building_id, list(aide.rooms.all())), (loaded.pk, []))
        loaded.delete()
        aide.delete()           # (and loaded where they are not: brought in, based in it, as those in its rooms are)
        again = mapfile.load_building(saved)
        self.assertEqual([(p.name, p.building_id, p.rooms.count()) for p in Person.objects.filter(last_name__in=['Aide', 'Bob', 'Garner']).order_by('last_name')],
                         [('Al Aide', again.pk, 0), ('Big Bob', again.pk, 1), ('Garner', again.pk, 1)])
        self.assertFalse(any('Al Aide' in said for said in again.left_out))
        self.assertEqual(astray(), [])


    def test_a_building_new_here_moves_nobody_based_in_another(self):
        aide = Person.objects.create(first_name='Al', last_name='Aide', building=self.floor.building)          # (based in Northgate, in no room)
        Drop.objects.create(floor=self.floor, room=self.room, label='A', x=5, y=5)          # (a wall jack in a room: it is put in its room after those left where they are have been said)
        data = mapfile.dump_building(self.floor.building)
        data['building']['name'] = 'Elsewhere'          # (this copy's own file, under a name no building has: the people of its ids are these people)
        for floor in data['floors']:
            floor['devices'] = []           # (its rooms and their occupants: the devices' addresses are taken here)
        loose = Person.objects.create(first_name='Lou', last_name='Loose')
        data['people'].append({'name': 'Lou Loose', 'first': 'Lou', 'last': 'Loose', 'based': True})          # (based in no building here)
        loaded = mapfile.load_building(data)
        self.assertEqual(loaded.left_out, ['Big Bob is based in Northgate here, so was not placed in room 22 – Lab: move them on the map if this is them.',
                                           'Garner is based in Northgate here, so was not placed in room 22 – Lab: move them on the map if this is them.',
                                           'Al Aide is based in Northgate here, so was not based in Elsewhere: change their building in People if this is them.'])
        self.assertEqual([(p.name, p.building.name, [r.pk for r in p.rooms.all()]) for p in Person.objects.filter(pk__in=[self.bob.pk, self.garner.pk, aide.pk, loose.pk]).order_by('pk')],
                         [('Big Bob', 'Northgate', [self.room.pk]), ('Garner', 'Northgate', [self.room.pk]), ('Al Aide', 'Northgate', []), ('Lou Loose', 'Elsewhere', [])])
        self.assertEqual(Room.objects.filter(floor__building=loaded, people__isnull=False).count(), 0)
        self.assertEqual(Drop.objects.get(floor__building=loaded).room.label, '22 – Lab')
        self.assertEqual(astray(), [])

    def test_a_namesake_based_in_another_building_is_not_whom_a_file_from_another_copy_means(self):
        aide = Person.objects.create(first_name='Al', last_name='Aide', building=self.floor.building)
        solo = Person.objects.create(first_name='Sam', last_name='Solo', building=self.floor.building)
        Drop.objects.create(floor=self.floor, room=self.room, label='A', x=5, y=5)
        data = mapfile.dump_building(self.floor.building)
        data['copy'], data['building']['name'] = 'another-copy', 'Elsewhere'          # (from another installation, whose people have these names too)
        data['people'] = [p for p in data['people'] if p['name'] != 'Sam Solo']
        for floor in data['floors']:
            floor['devices'] = []           # (its rooms and their occupants: the devices' addresses are taken here)
            floor['rooms'][0]['occupants'].append('Sam Solo')          # (and one the file names and no more: it cannot tell them from the one here)
        before = Person.objects.count()
        loaded = mapfile.load_building(data)
        self.assertEqual(loaded.left_out, ['Al Aide was added as another person: someone of that name is based in Northgate here.',
                                           'Big Bob was added as another person: someone of that name is based in Northgate here.',
                                           'Garner was added as another person: someone of that name is based in Northgate here.',
                                           'Sam Solo is based in Northgate here, so was not placed in room 22 – Lab: move them on the map if this is them.'])
        self.assertEqual(Person.objects.count(), before + 3)
        # Those here are as they were; the file's people are their own, based in its building, in its rooms.
        self.assertEqual([(p.building.name, [r.pk for r in p.rooms.all()]) for p in Person.objects.filter(pk__in=[self.bob.pk, self.garner.pk, aide.pk, solo.pk]).order_by('pk')],
                         [('Northgate', [self.room.pk]), ('Northgate', [self.room.pk]), ('Northgate', []), ('Northgate', [])])
        room = Room.objects.get(floor__building=loaded)
        self.assertEqual(sorted((p.name, p.role, p.building.name) for p in room.people.all()), [('Big Bob', '5th grade', 'Elsewhere'), ('Garner', '', 'Elsewhere')])
        self.assertEqual([(p.building.name, p.rooms.count()) for p in Person.objects.filter(last_name='Aide').exclude(pk=aide.pk)], [('Elsewhere', 0)])
        self.assertEqual(Drop.objects.get(floor__building=loaded).room, room)
        self.assertEqual(astray(), [])


class ImportedTests(ContactsBase):
    """A contact list places each person in one building: the one its Building column names exactly, else the one its
    department names exactly (where the vCard, Google and Outlook exports write it), else their first room's. Rooms in
    another are left out, and said in the preview and when it is imported. Our own exports, imported, put everyone
    back in their buildings."""

    def homes(self):
        """{everyone's name: (the building they are based in, or None; their rooms)}."""
        return {p.name: (p.building.name if p.building else None, sorted(r.label for r in p.rooms.all()))
                for p in Person.objects.select_related('building').prefetch_related('rooms')}

    def test_each_export_imported_puts_everyone_back_in_their_building(self):
        annex = self.vault.floor.building
        Person.objects.create(first_name='Al', last_name='Aide', role='Clerk', building=annex)          # (based in the Annex, in no room of it)
        Person.objects.create(first_name='Robin', last_name='Floater', role='Substitute')              # (in no building)
        before = self.homes()
        self.assertEqual(before, {'Big Bob': ('Northgate', ['22 – Lab']), 'Garner': ('Northgate', ['22 – Lab']), 'Vera Stone': ('Annex', ['9 – Vault']),
                                  'Al Aide': ('Annex', []), 'Robin Floater': (None, [])})
        for kind, called in (('vcf', 'people.vcf'), ('google', 'people-google.csv'), ('outlook', 'people-outlook.csv'), ('csv', 'people.csv')):
            with self.subTest(kind):
                text = self.exported(kind)
                for p in Person.objects.all():              # (their buildings cleared, as a move to No building does: their rooms let go with them)
                    people.move(p, None)
                self.assertEqual(list(self.homes().values()), [(None, [])] * 5)
                said = self.confirm(self.preview(text, called))
                self.assertEqual(said, f'Saved. Imported {called}. Al Aide and Vera Stone moved to Annex. Big Bob and Garner moved to Northgate. A backup was taken before the import.')         # (a move said once)
                self.assertEqual(self.homes(), before)
                Person.objects.all().delete()               # (and into a copy where they are not, as people to add)
                said = self.confirm(self.preview(text, called))
                self.assertTrue(said.startswith('Saved. Imported '), said)
                self.assertEqual(self.homes(), before)
                self.assertEqual(astray(), [])

    def test_a_department_names_the_building_after_a_building_column_and_before_a_room(self):
        text = ('First Name,Last Name,Building,Department,Room\r\n'
                'Ann,Lee,Annex,Northgate,\r\n'                  # (the Building column first)
                'Bo,Ray,,annex,22 – Lab (Northgate)\r\n'        # (then a department that names a building exactly, however capitalized)
                'Cy,Fox,,Finance,22 – Lab (Northgate)\r\n'      # (a department that names none: the first room's)
                'Di,Ott,,Finance,\r\n')                         # (nor a room: no building)
        page = self.preview(text, 'people.csv')
        ann, bo, cy, di = self.in_file(page)
        self.assertEqual([(w.kind, w.based) for w in (ann, bo, cy, di)], [('add', 'Annex'), ('add', 'Annex'), ('add', 'Northgate'), ('add', '')])
        self.assertEqual(bo.notes, ['Left out: "22 – Lab (Northgate)", in another building than Annex. Someone is based in one building.'])
        self.confirm(page)
        self.assertEqual({p.last_name: p.building.name if p.building else None for p in Person.objects.filter(last_name__in=['Lee', 'Ray', 'Fox', 'Ott'])},
                         {'Lee': 'Annex', 'Ray': 'Annex', 'Fox': 'Northgate', 'Ott': None})
        self.assertEqual(astray(), [])

    def test_a_department_is_read_where_each_kind_of_file_writes_it(self):
        read = lambda text: [c.departments for c in contacts.read(io.BytesIO(text.encode()), io.BytesIO()).contacts]
        self.assertEqual(read(vcard(['N:Lee;Ann;;;', 'ORG:Port Halden;Annex'], ['N:Ray;Bo;;;', 'ORG:Acme Supply'], ['N:Fox;Cy;;;', 'ORG:;Main\\; North;Science'])),
                         [['Annex'], [], ['Main; North', 'Science']])          # (a card's ORG: the company, then its departments)
        self.assertEqual(read('First Name,Last Name,Organization Department\r\nAnn,Lee,Annex\r\n'), [['Annex']])         # (Google's)
        self.assertEqual(read('Given Name,Family Name,Organization 1 - Department\r\nAnn,Lee,Annex\r\n'), [['Annex']])   # (Google's older one)
        self.assertEqual(read('First Name,Last Name,Department\r\nAnn,Lee,Annex\r\n'), [['Annex']])                     # (Outlook's)

    def test_a_contact_naming_rooms_in_two_buildings_is_placed_in_the_first_ones(self):
        Building.objects.filter(pk=self.vault.floor.building_id).update(hidden=False)         # (the Annex shown)
        page = self.preview(vcard(['N:Lee;Ann;;;', 'X-GENESEEER-ROOM:9 – Vault (Annex)', 'X-GENESEEER-ROOM:22 – Lab (Northgate)'],
                                  ['N:Bob;Big;;;', 'X-GENESEEER-ROOM:9 – Vault (Annex)']))
        ann, bob = self.in_file(page)
        self.assertEqual((ann.kind, ann.based, ann.where, ann.notes),
                         ('add', 'Annex', ['9 – Vault (Annex)'], ['Left out: "22 – Lab (Northgate)", in another building than Annex. Someone is based in one building.']))
        self.assertEqual((bob.kind, bob.changes), ('update', [('Building', 'Northgate', 'Annex'), ('Rooms', '22 – Lab (Northgate)', '9 – Vault (Annex)')]))
        said = self.confirm(page)
        self.assertEqual(said, 'Saved. Imported contacts.vcf. Added Ann Lee. Big Bob moved to Annex. '
                               'Their rooms in another building than the one they are based in were left out: Ann Lee. A backup was taken before the import.')
        lee, bob = Person.objects.get(last_name='Lee'), Person.objects.get(pk=self.bob.pk)
        self.assertEqual([(p.building.name, [r.label for r in p.rooms.all()]) for p in (lee, bob)], [('Annex', ['9 – Vault']), ('Annex', ['9 – Vault'])])
        self.assertEqual(astray(), [])

    def test_a_room_named_by_its_label_is_the_one_of_the_building_the_row_names(self):
        west = Building.objects.create(name='Westside')
        lab = Room.objects.create(floor=Floor.objects.create(building=west), number='22', name='Lab', points=square(0))      # (its label is that of their room in Northgate)
        page = self.preview('First Name,Last Name,Role,Building,Room\r\nBig,Bob,,Westside,22 – Lab\r\n,Garner,Art,Westside,22 – Lab\r\n', 'people.csv')
        bob, _ = self.in_file(page)
        self.assertEqual((bob.changes, bob.notes), ([('Building', 'Northgate', 'Westside'), ('Rooms', '22 – Lab (Northgate)', '22 – Lab (Westside)')], []))
        said = self.confirm(page)
        self.assertEqual(said, 'Saved. Imported people.csv. Changed Garner. Big Bob and Garner moved to Westside. A backup was taken before the import.')          # (one only moved is not "changed" besides)
        self.assertEqual([(p.building.name, [r.pk for r in p.rooms.all()]) for p in Person.objects.filter(pk__in=[self.bob.pk, self.garner.pk]).order_by('last_name')],
                         [('Westside', [lab.pk]), ('Westside', [lab.pk])])
        page = self.preview('First Name,Last Name,Room\r\nBig,Bob,22 – Lab\r\n', 'people.csv')          # (no building named: the label in theirs, as it is)
        self.assertEqual([(w.kind, w.why) for w in self.in_file(page)], [('skip', 'Nothing new.')])

    def test_rooms_named_only_in_another_building_leave_theirs_as_they_are(self):
        west = Building.objects.create(name='Westside')
        Room.objects.create(floor=Floor.objects.create(building=west), number='1', name='Store', points=square(0))
        page = self.preview('First Name,Last Name,Building,Room\r\nBig,Bob,Northgate,1 – Store (Westside)\r\n', 'people.csv')
        (bob,) = self.in_file(page)
        self.assertEqual((bob.kind, bob.why, bob.notes), ('skip', 'Nothing new.', ['Left out: "1 – Store (Westside)", in another building than Northgate. Someone is based in one building.']))
        self.assertEqual([r.label for r in Person.objects.get(pk=self.bob.pk).rooms.all()], ['22 – Lab'])          # (an import never empties)

    def test_someone_moved_meanwhile_is_left_as_they_are_and_no_building_is_named(self):
        nia = Person.objects.create(first_name='Nia', last_name='New', building=self.floor.building)
        _, clerk = self.role('Clerk', people='edit', hidden_buildings=False)          # (not shown the Annex)
        self.client.force_login(clerk)
        page = self.preview(vcard(['N:New;Nia;;;', 'X-GENESEEER-ROOM:22 – Lab (Northgate)']))
        real = contacts.bring_in

        def meanwhile(*args, **kwargs):           # (someone else moves her to the Annex, after the plan made as it was confirmed)
            people.move(Person.objects.get(pk=nia.pk), self.vault.floor.building)
            return real(*args, **kwargs)
        with mock.patch.object(contacts, 'bring_in', meanwhile):
            said = self.confirm(page)
        self.assertEqual(said, "Saved. Imported contacts.vcf. Changed by someone else meanwhile, and left as it is: Nia New's building. A backup was taken before the import.")
        nia = Person.objects.get(pk=nia.pk)
        self.assertEqual((nia.building_id, list(nia.rooms.all())), (self.vault.floor.building_id, []))

    def test_a_building_column_naming_a_building_exactly_sets_it(self):
        Building.objects.filter(pk=self.vault.floor.building_id).update(hidden=False)
        text = 'First Name,Last Name,Building,Room\r\nAnn,Lee,annex,\r\nBo,Ray,Annex,22 – Lab (Northgate)\r\nCy,Fox,Nowhere Hall,\r\n'
        page = self.preview(text, 'people.csv')
        ann, bo, cy = self.in_file(page)
        self.assertEqual([(w.kind, w.based, w.rooms) for w in (ann, bo, cy)], [('add', 'Annex', None), ('add', 'Annex', None), ('add', '', None)])
        self.assertEqual(bo.notes, ['Left out: "22 – Lab (Northgate)", in another building than Annex. Someone is based in one building.'])
        self.confirm(page)
        self.assertEqual([(p.last_name, p.building.name if p.building else None) for p in Person.objects.filter(last_name__in=['Lee', 'Ray', 'Fox']).order_by('last_name')],
                         [('Fox', None), ('Lee', 'Annex'), ('Ray', 'Annex')])
        self.assertEqual(astray(), [])


class ShownByTheirBuildingTests(PeopleBase):
    """Who is shown whom goes by the building they are based in: to the guest, those based in a building it is shown;
    to any other login, everyone, someone based in a hidden building it is not shown being, to it, based in none."""

    def setUp(self):
        super().setUp()
        self.annex = Building.objects.create(name='Annex', hidden=True)
        self.vault = Room.objects.create(floor=Floor.objects.create(building=self.annex), number='9', name='Vault', points=square(0))
        self.hidden = Person.objects.create(first_name='Hidden', last_name='Person')
        self.hidden.rooms.add(self.vault)
        self.loose = Person.objects.create(first_name='Loose', last_name='End')

    def test_the_guest_is_shown_those_based_in_a_building_it_is_shown(self):
        Role.objects.filter(key='guest').update(people='view', all_types=True)
        guest = access.set_guest(True)
        self.assertEqual(sorted(p.name for p in people.shown_to(guest)), ['Big Bob', 'Garner'])          # (nobody based nowhere, nor in the Annex)
        self.client.force_login(guest)
        self.assertNotIn('No building', self.client.get('/people/').content.decode())
        self.assertEqual(self.client.get(f'/people/{self.loose.pk}/').status_code, 404)

    def test_a_login_shown_everyone_is_not_told_of_a_building_it_is_not_shown(self):
        self.client.force_login(self.viewer)              # (not shown hidden buildings: not the Annex)
        self.client.cookies[cookie('editing')] = '0'
        front = self.client.get('/people/').context['stack']
        self.assertEqual([(c['key'], c['n']) for c in TreeTests.level(front)][-1:], [('building:none', 2)])          # (the hidden one too: to it, based nowhere)
        nobody = self.client.get('/people/?building=none')
        self.assertEqual(sorted(r['person'].name for r in nobody.context['rows']), ['Hidden Person', 'Loose End'])
        page = self.client.get(f'/people/{self.hidden.pk}/').content.decode()
        for word in ('Annex', 'Vault'):
            self.assertNotIn(word, page)
        self.assertEqual([l['name'] for l in self.client.get(f'/people/{self.hidden.pk}/').context['tree']['up']], ['All buildings', 'No building'])

    def test_a_merge_with_someone_based_in_a_building_it_is_not_shown_is_refused_without_naming_it(self):
        _, editor = self.role('Office', people='edit')          # (not shown hidden buildings: not the Annex)
        self.client.force_login(editor)
        for kept, merged, said in ((self.hidden, self.garner, 'Hidden Person is based in a building your account is not shown, so it cannot merge Garner into them. Ask an admin.'),
                                   (self.garner, self.hidden, 'Hidden Person is based in a building your account is not shown, so it cannot merge them into Garner. Ask an admin.')):
            page = self.client.post('/people/', {f'p{kept.pk}-merge': str(merged.pk)}, follow=True)
            told = ' '.join(str(m) for m in page.context['messages'])
            self.assertIn(said, told)
            self.assertNotIn('Annex', told)
        self.assertEqual([(p.name, p.building.name, [r.label for r in p.rooms.all()]) for p in Person.objects.filter(pk__in=[self.hidden.pk, self.garner.pk]).order_by('last_name')],
                         [('Garner', 'Northgate', ['22 – Lab']), ('Hidden Person', 'Annex', ['9 – Vault'])])

    def test_the_map_offers_for_a_room_only_those_it_may_base_there(self):
        _, mapper = self.role('Mapper', map='edit', people='view', hidden_buildings=False)
        self.client.force_login(mapper)
        offered = {p['name']: p.get('elsewhere', False) for p in self.client.get(f'/api/floors/{self.floor.pk}/').json()['people']}
        self.assertEqual(offered, {'Big Bob': False, 'Garner': False, 'Hidden Person': True, 'Loose End': False})     # (the one it may not move: marked, and not offered for a room)
        answer = self.send('post', f'/api/floors/{self.floor.pk}/changes/', {'typed': {'kind': 'rooms', 'id': self.room.pk, 'data': {
            'occupants': [{'id': self.bob.pk}, {'id': self.garner.pk}, {'id': self.hidden.pk}, {'id': self.loose.pk}]}}})
        self.assertEqual(answer.status_code, 200, answer.content)          # (sent all the same, they are not there to it: the rest is saved)
        self.assertNotIn('Annex', answer.content.decode())
        self.assertEqual(sorted(self.room.people.values_list('last_name', flat=True)), ['Bob', 'End', 'Garner'])
        self.assertEqual([(p.building.name, [r.label for r in p.rooms.all()]) for p in Person.objects.filter(pk__in=[self.hidden.pk, self.loose.pk]).order_by('last_name')],
                         [('Northgate', ['22 – Lab']), ('Annex', ['9 – Vault'])])
        _, editor = self.role('People mapper', map='edit', people='edit', hidden_buildings=False)          # typed, by one that may add people: refused, not made twice
        self.client.force_login(editor)
        answer = self.send('post', f'/api/floors/{self.floor.pk}/changes/', {'typed': {'kind': 'rooms', 'id': self.room.pk, 'data': {'occupants': [{'id': self.bob.pk}, 'Hidden Person']}}})
        self.assertEqual(answer.status_code, 400, answer.content)
        self.assertIn('cannot put "Hidden Person" in a room', answer.json()['error'])
        self.assertNotIn('Annex', answer.content.decode())
        self.assertEqual(Person.objects.filter(first_name='Hidden', last_name='Person').count(), 1)
        Person.objects.create(first_name='Hidden', last_name='Other', building=self.vault.floor.building).rooms.add(self.vault)        # (a word two of them share: refused the same way, neither named)
        answer = self.send('post', f'/api/floors/{self.floor.pk}/changes/', {'typed': {'kind': 'rooms', 'id': self.room.pk, 'data': {'occupants': [{'id': self.bob.pk}, 'Hidden']}}})
        self.assertEqual((answer.status_code, answer.json()['error']), (400, 'Your account cannot put "Hidden" in a room. Ask an admin.'))


class TreeTests(PeopleBase):
    """People's panel as a tree: All buildings at its front, the buildings listed under it (No building last, for a
    login shown someone based in none); a building, or No building, the heading among them, the others standing about it
    (folded away only past a few buildings); a person, the heading among the people of their building, under the lines
    of All buildings and of their building."""

    def stack_of(self, address):
        self.client.cookies[cookie('editing')] = '0'
        return self.client.get(address).context

    @staticmethod
    def level(s):
        """A level's choices, in their order, however they stand: about the heading, or folded away or listed under it."""
        return s['before'] + [s['head']] + s['after'] if not (s['folds'] or s['listed']) else [s['head']] + s['others']

    def test_each_level(self):
        annex = Building.objects.create(name='Annex')
        Person.objects.create(last_name='Loose')
        front = self.stack_of('/people/')['stack']
        self.assertEqual((front['head']['key'], front['head']['sub']), ('building:all', '3 people'))
        self.assertEqual([(c['name'], c['n']) for c in self.level(front)], [('All buildings', 3), ('Annex', 0), ('Northgate', 2), ('No building', 1)])
        level = self.stack_of(f'/people/?building={self.floor.building_id}')
        self.assertEqual(([l['key'] for l in level['stack']['up']], level['stack']['head']['key'], level['stack']['head']['sub'], level['stack']['folds']),
                         (['building:all'], f'building:{self.floor.building_id}', '2 people', False))
        self.assertEqual([c['name'] for c in level['stack']['before'] + level['stack']['after']], ['Annex', 'No building'])          # (about it, one press away)
        self.assertEqual(sorted(r['person'].name for r in level['rows']), ['Big Bob', 'Garner'])
        nowhere = self.stack_of('/people/?building=none')
        self.assertEqual((nowhere['stack']['head']['name'], [r['person'].name for r in nowhere['rows']]), ('No building', ['Loose']))
        bob = self.stack_of(f'/people/{self.bob.pk}/')
        tree = bob['tree']
        self.assertEqual([l['name'] for l in tree['up']], ['All buildings', 'Northgate'])
        self.assertEqual([c['key'] for c in self.level(tree)], [f'person:{self.bob.pk}', f'person:{self.garner.pk}'])          # (by last name, as the list is)
        self.assertEqual((tree['head']['tall'], tree['head']['sub'], tree['folds']), (True, '5th grade', False))
        self.assertNotIn('where', bob)
        self.assertNotIn(f'/people/{self.bob.pk}/?building=', self.client.get(f'/people/?building={self.floor.building_id}').content.decode())          # (a name in the list opens the person, wherever they were come to from)
        self.assertEqual(annex.people.count(), 0)

    def test_the_buildings_fold_only_past_a_few(self):
        """Six buildings stand about the one open, in People and in Inventory, All buildings and No building beside
        them not counted; a seventh folds them away behind it, with a box to find one."""
        Person.objects.create(last_name='Loose')
        for n in range(5):
            Building.objects.create(name=f'School {n}')
        b = self.floor.building_id
        people_level = self.stack_of(f'/people/?building={b}')['stack']
        inventory_front = self.stack_of(f'/inventory/?building={b}')['stack']
        self.assertEqual((people_level['folds'], len(people_level['before'] + people_level['after'])), (False, 6))          # (five others and No building)
        self.assertEqual((inventory_front['folds'], len(inventory_front['before'] + inventory_front['after'])), (False, 6))     # (All buildings and five others)
        Building.objects.create(name='School 5')
        self.assertEqual((self.stack_of(f'/people/?building={b}')['stack']['folds'], self.stack_of(f'/people/?building={b}')['stack']['find']), (True, 'Find a building'))
        self.assertTrue(self.stack_of(f'/inventory/?building={b}')['stack']['folds'])

    def test_a_building_of_more_than_a_hundred_folds_them_and_finds_the_rest(self):
        Person.objects.bulk_create([Person(first_name=f'Pat{n:03}', last_name='Many', building=self.floor.building) for n in range(stack.MOST + 5)])
        tree = self.stack_of(f'/people/{self.bob.pk}/')['tree']
        self.assertEqual((tree['folds'], tree['find'], tree['finds'], len(tree['others']), tree['left']), (True, 'Find a person', 'find-level', stack.MOST, 6))
        found = self.stack_of(f'/people/{self.bob.pk}/?find-level=pat104')['tree']
        self.assertEqual(([c['name'] for c in found['others']], found['found']), (['Pat104 Many'], 'pat104'))
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        self.assertIn('<input type="search" class="pickfind" id="find-level" name="find-level" form="live"', page)
        self.assertIn('<form method="get" data-live hidden id="live"></form>', page)


class EditedInPlaceTests(PeopleBase):
    """A person's building is edited where it is read: a Building box above Rooms on their page, in the list's rows (its
    buildings put in as it is reached), and in Add person, which begins with the building open."""

    def test_the_boxes_where_the_building_stands(self):
        b = self.floor.building_id
        page = self.client.get(f'/people/{self.bob.pk}/').content.decode()
        self.assertIn(f'<label class="line"><span>Building</span>\n<select name="p{self.bob.pk}-building" data-rooms="p{self.bob.pk}-room" aria-label="Building of Big Bob" title="Northgate">'
                      f'<option value="">No building</option><option value="{b}" selected>Northgate</option></select>', page)
        self.assertIn(f'name="p{self.bob.pk}-room" value="22 – Lab" size="13" list="roomnames"', page)
        rows = self.client.get('/people/').content.decode()
        self.assertIn(f'<select name="p{self.bob.pk}-building" data-rooms="p{self.bob.pk}-room" data-fill="buildingnames" aria-label="Building of Big Bob" title="Northgate"><option value="{b}" selected>Northgate</option></select>', rows)
        self.assertIn(f'<template id="buildingnames"><option value="">No building</option><option value="{b}">Northgate</option></template>', rows)
        self.assertIn(f'<option value="{b}" selected>Northgate</option></select></label>\n  <label>Room <input type="text" name="new-room"',
                      self.client.get(f'/people/?building={b}').content.decode())          # (Add person, in a building's list: that building)
        self.assertIn('<option value="" selected>No building</option>', self.client.get('/people/').content.decode().split('name="new-building"')[1][:200])
        self.assertEqual(self.client.get('/api/roomnames/').json()['rooms'], {str(b): ['22 – Lab']})
