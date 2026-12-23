"""Put back, on a backup's own page (inventory/put_back.py): one building as the backup holds it, in place of the
building it was or on the map again, with the pictures and device files its map file names; the models list, those
gone added again and those different set back, none deleted; a backup taken first. And a deleted file, from the
Deleted files list: back where it was."""
import gzip
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.db import OperationalError

from config import hosting

from inventory import backup_contents as contents, backups, downloads, put_back
from inventory.models import Building, Device, DeviceType, Download, Floor, Folder, Person, Product, Room, Tag

from .base import cookie, picture
from .test_backups_page import PageBase
from .test_public_links import upload


def rewritten(backup, inside, raw, said=True):
    """One of a backup's packed parts written anew (never over where it is: other backups may share it), and, with said,
    its SHA-256 in its backup.json too: as one written so would be (else: as one damaged since)."""
    (backup / inside).unlink(missing_ok=True)
    (backup / inside).write_bytes(raw)
    if said:
        told = json.loads((backup / 'backup.json').read_text())
        if inside.startswith('maps/'):
            told['maps'][inside[5:-8]][1] = contents.sha(raw)
        else:
            told[inside.split('.')[0]] = contents.sha(raw)
        (backup / 'backup.json').write_text(json.dumps(told))


class BuildingTests(PageBase):
    """Northgate (room 22, the access point AP-9 with its photo and a file of its own) as a backup holds it."""

    def setUp(self):
        super().setUp()
        self.room.full_clean()                      # (a room as the map makes one: with a type)
        self.room.save()
        self.device = Device.objects.get(name='AP-9')
        self.device.photo = picture('ap 9.png')
        self.device.save()
        self.manual = downloads.take(upload('AP-9 manual.pdf', b'how to mount it'), self.it, device=self.device)
        self.guide = downloads.take(upload('Northgate guide.pdf', b'where things are'), self.it, building=self.floor.building)
        self.backup = backups.take('manual')
        self.hall = self.floor.building

    def put_back(self, pk=None, backup=None, **data):
        """Put back, as the button on the backup's own page asks for it (the page it is on, to go back to)."""
        page = f'/settings/backups/{(backup or self.backup).name}/'
        return self.post(f'backup_building:{(backup or self.backup).name}/{pk or self.hall.pk}', page=page, next=page, **data)

    def test_a_building_changed_since_is_put_back_as_it_was_under_its_name_now(self):
        photo, kept = self.device.photo.name, self.manual.file.name
        self.device.delete()                        # (its file goes with it at once, its photo a day on: as the day's sweep does)
        Path(settings.MEDIA_ROOT, photo).unlink()
        self.assertFalse(Download.objects.filter(file=kept).exists())
        Room.objects.filter(pk=self.room.pk).update(number='22B')
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-10', x=2, y=2)
        self.hall.name = 'Northgate Hall'
        self.hall.save()
        page = self.page(f'/settings/backups/{self.backup.name}/')
        self.assertIn('<b>Northgate</b><small>Now Northgate Hall</small>', page)
        self.assertIn('data-ask-title="Put Northgate Hall back?"', page)
        self.assertIn('Northgate Hall is replaced by how it stood on', page)
        self.assertIn('Enter your password', self.said(self.client.post(f'/settings/backups/{self.backup.name}/', {'action': f'backup_building:{self.backup.name}/{self.hall.pk}'}, follow=True)))
        self.assertTrue(Device.objects.filter(name='AP-10').exists())           # (nothing put back without it)
        r = self.put_back()
        self.assertRegex(self.said(r), r'^Put back Northgate Hall as it was on .+: 1 room, 1 device\. How things stood before is kept as a backup\.$')
        self.assertTrue(r.redirect_chain[-1][0].endswith(f'/settings/backups/{self.backup.name}/'))
        hall = Building.objects.get(name='Northgate Hall')
        self.assertEqual(hall.pk, self.hall.pk)             # (the same building still: the backups know it as it)
        page = self.page(f'/settings/backups/{self.backup.name}/')
        self.assertIn('<b>Northgate</b><small>Now Northgate Hall</small>', page)             # (as it was then but for its name)
        self.assertNotIn('Not on the map now', page)
        self.assertEqual(list(Room.objects.filter(floor__building=hall).values_list('number', flat=True)), ['22'])
        self.assertEqual(list(Device.objects.filter(floor__building=hall).values_list('name', flat=True)), ['AP-9'])
        device = Device.objects.get(name='AP-9')
        self.assertEqual(device.photo.name, photo)
        self.assertTrue(Path(device.photo.path).is_file())
        back = Download.objects.get(device=device)
        self.assertEqual((back.filename, back.file.name, back.file.read()), ('AP-9 manual.pdf', kept, b'how to mount it'))
        self.assertEqual(list(Download.objects.filter(building=hall).values_list('filename', flat=True)), ['Northgate guide.pdf'])        # (its own files stay)
        safety = backups.listing()[0]
        self.assertEqual((safety['kind'], safety['note']), ('before-replace', 'Northgate Hall'))

    def test_a_building_put_back_is_the_same_one_as_it_was_then(self):
        Room.objects.filter(pk=self.room.pk).update(number='22B')
        self.assertRegex(self.said(self.put_back()), r'^Put back Northgate as it was on ')
        self.assertEqual(Building.objects.get().pk, self.hall.pk)
        page = self.page(f'/settings/backups/{self.backup.name}/')
        self.assertNotIn('value="backup_building:', page)                  # (as it was then: nothing to put back)
        self.assertNotIn('Not on the map now', page)
        self.assertNotIn('Added since', page)

    def test_a_building_with_its_wiring_and_racks_put_back_is_as_it_was(self):
        from inventory.models import RoomType

        from .test_mapfile_round_trips import MapFileRoundTrips
        RoomType.objects.get_or_create(key='office', defaults={'name': 'Office'})          # (as the first start makes it)
        MapFileRoundTrips.full_building(self)       # (ports, jacks, a panel, cables to jacks and devices, a cart, people)
        rack = Device.objects.create(floor=self.floor, room=self.room, type=DeviceType.objects.create(name='Rack', role='rack', default_connection='none'),
                                     name='Rack 1', x=6, y=6, connection='none')
        switch = Device.objects.get(name='SW-1')
        switch.holder, switch.slot = rack, 3
        switch.full_clean()                         # (as the map puts it in: where the rack stands)
        switch.save()
        hall = Building.objects.get(pk=self.hall.pk)
        hall.managers.add(Person.objects.get(first_name='=Zoë'))
        hall.manager_accounts.add(self.viewer)
        backup = backups.take('manual')
        Device.objects.filter(name='Cart, 22').delete()
        Device.objects.filter(name='SW-1').update(holder=None, slot=None)
        page = self.page(f'/settings/backups/{backup.name}/')
        self.assertIn(f'value="backup_building:{backup.name}/{self.hall.pk}"', page)
        self.assertRegex(self.said(self.put_back(backup=backup)), r'^Put back Northgate as it was on ')
        self.assertEqual(Device.objects.get(name='SW-1').holder.name, 'Rack 1')
        page = self.page(f'/settings/backups/{backup.name}/')
        self.assertNotIn('value="backup_building:', page)                  # (every thing where it stood, each by its place in the file)
        self.assertEqual(contents.changes(contents.described(backup, backups.told(backup)), contents.as_it_stands()),
                         {'buildings': [], 'models': 0, 'people': 0, 'files': 0, 'other': False})       # (nor its people's rooms, its devices' files, its managers)

    def test_a_building_deleted_since_is_put_on_the_map_again_unless_its_name_is_taken(self):
        west = Building.objects.create(name='Westgate')
        Room.objects.create(floor=Floor.objects.create(building=west), number='W1', points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        backup = backups.take('manual')
        pk = west.pk
        west.delete()
        taken = Building.objects.create(name='Westgate')
        before = len(backups.listing())
        self.assertEqual(self.said(self.put_back(pk, backup)), 'Another building is named "Westgate" now. Rename it first, then put this one back.')
        self.assertEqual(len(backups.listing()), before)                       # (nothing done: not even a backup taken)
        taken.delete()
        page = self.page(f'/settings/backups/{backup.name}/')
        self.assertIn('Westgate is added to the map again as it was on', page)
        self.assertRegex(self.said(self.put_back(pk, backup)), r'^Put back Westgate as it was on .+: 1 room, 0 devices\.')
        self.assertEqual(list(Room.objects.filter(floor__building__name='Westgate').values_list('number', flat=True)), ['W1'])

    def test_what_cannot_be_put_back_is_said_and_nothing_changes(self):
        Room.objects.filter(pk=self.room.pk).update(number='22B')
        self.assertIn(f'value="backup_building:{self.backup.name}/{self.hall.pk}"', self.page(f'/settings/backups/{self.backup.name}/'))
        self.client.cookies[cookie('editing')] = '0'
        self.assertNotIn('value="backup_building:', self.page(f'/settings/backups/{self.backup.name}/'))        # (Edit off: only the map file)
        self.client.cookies[cookie('editing')] = '1'
        self.assertEqual(self.said(self.put_back(pk=987)), 'That building is not in this backup.')
        self.assertEqual(self.said(self.put_back(pk='1/../2')), 'That building is not in this backup.')
        inside = f'maps/{self.hall.pk}.json.gz'
        data = json.loads(gzip.decompress((self.backup / inside).read_bytes()))
        rewritten(self.backup, inside, gzip.compress(json.dumps({**data, 'version': data['version'] - 1}).encode()))
        self.assertEqual(self.said(self.put_back()), 'This backup holds Northgate as a map file of an older version, which Put back cannot read. Restore the whole backup instead.')
        rewritten(self.backup, inside, b'not a map file')
        self.assertEqual(self.said(self.put_back()), 'The map file of Northgate in this backup cannot be read. Restore the whole backup instead.')
        rewritten(self.backup, inside, gzip.compress(json.dumps(data).encode()), said=False)          # (damaged since it was written)
        self.assertEqual(self.said(self.put_back()), 'The map file of Northgate in this backup is damaged: it does not read as it was written. '
                                                     'Repair the backup on its page (or restore all of it).')
        self.assertEqual(backups.damaged_now()[self.backup.name][str(backups.folder())], [[inside, 'damaged']])         # (and its page offers Repair)
        self.assertEqual(Room.objects.get(pk=self.room.pk).number, '22B')

    def test_after_a_restore_a_backup_s_buildings_are_found_by_their_names_not_by_ids_given_out_again(self):
        """(A restore of an older backup gives out again the ids given out since: a backup taken before the restore
        knows a building by an id that now names another.)"""
        older = self.backup
        west = Building.objects.create(name='Westgate')
        newer = backups.take('manual')
        self.assertTrue(backups.same_ids(newer))
        backups.restore(older)
        self.client.force_login(User.objects.get(username='it'))
        south = Building.objects.create(name='Southgate')
        self.assertEqual(south.pk, west.pk)                # (the id Westgate had)
        self.assertFalse(backups.same_ids(newer))
        page = self.page(f'/settings/backups/{newer.name}/')
        self.assertIn('Westgate is added to the map again as it was on', page)
        self.assertRegex(self.said(self.put_back(west.pk, newer)), r'^Put back Westgate as it was on ')
        self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['Northgate', 'Southgate', 'Westgate'])
        self.assertNotEqual(Building.objects.get(name='Westgate').pk, south.pk)

    def test_after_a_restore_the_people_of_a_building_put_back_are_found_by_their_names(self):
        older = self.backup
        sam = Person.objects.create(first_name='Sam', last_name='Ortiz')
        Device.objects.filter(pk=self.device.pk).update(person=sam)
        newer = backups.take('manual')
        backups.restore(older)
        self.client.force_login(User.objects.get(username='it'))
        kim = Person.objects.create(first_name='Kim', last_name='Lee')
        self.assertEqual(kim.pk, sam.pk)                    # (the id Sam had)
        page = f'/settings/backups/{newer.name}/'
        r = self.client.post(page, {'action': f'backup_download:{newer.name}', 'building': str(self.hall.pk)})
        self.assertIsNone(json.loads(r.content)['copy'])          # (a map file of it, too, finds people by their names)
        self.assertRegex(self.said(self.put_back(backup=newer)), r'^Put back Northgate as it was on ')
        self.assertEqual(Device.objects.get(name='AP-9').person.name, 'Sam Ortiz')
        self.assertTrue(Person.objects.filter(pk=kim.pk, first_name='Kim').exists())

    def test_a_building_gone_comes_back_under_its_own_id_where_the_backup_s_ids_are_this_data_s(self):
        pk = self.hall.pk
        self.hall.delete()
        self.assertRegex(self.said(self.put_back(pk)), r'^Put back Northgate as it was on ')
        self.assertEqual(Building.objects.get(name='Northgate').pk, pk)

    def test_files_brought_back_with_their_devices_let_in_whom_they_did(self):
        Download.objects.filter(pk=self.manual.pk).update(access='admins', inside=True)
        backup = backups.take('manual')
        self.device.delete()
        self.assertRegex(self.said(self.put_back(backup=backup)), r'^Put back Northgate as it was on ')
        back = Download.objects.get(file=self.manual.file.name)
        self.assertEqual((back.access, back.inside), ('admins', True))

    def test_someone_based_in_another_building_now_stays_there(self):
        sam = Person.objects.create(first_name='Sam', last_name='Ortiz', building=self.hall)
        backup = backups.take('manual')
        west = Building.objects.create(name='Westgate')
        Person.objects.filter(pk=sam.pk).update(building=west)
        said = self.said(self.put_back(backup=backup))
        self.assertIn('Sam Ortiz is based in Westgate here, so was not based in Northgate', said)
        self.assertEqual(Person.objects.get(pk=sam.pk).building, west)

    def test_a_model_its_devices_used_that_is_gone_is_made_again_as_it_was(self):
        self.model.notes = 'Ceiling mount'
        self.model.save()
        Device.objects.filter(pk=self.device.pk).update(product=self.model)
        backup = backups.take('manual')
        uid, picture_then = self.model.uid, self.model.picture.name
        Device.objects.filter(pk=self.device.pk).update(product=None)
        self.model.delete()
        Path(settings.MEDIA_ROOT, picture_then).unlink(missing_ok=True)
        said = self.said(self.put_back(backup=backup))
        self.assertIn('1 model its devices used was gone: added again to the models list as it was.', said)
        model = Product.objects.get(uid=uid)
        self.assertEqual((model.maker, model.name, model.notes, model.picture.name), ('Aruba', 'AP-515', 'Ceiling mount', picture_then))
        self.assertTrue(Path(model.picture.path).is_file())
        self.assertEqual(Device.objects.get(name='AP-9').product, model)

    def test_a_file_in_the_backup_not_as_it_was_recorded_is_not_brought_back(self):
        kept = self.manual.file.name
        self.device.delete()
        rewritten(self.backup, f'files/{kept}', b'not the manual', said=False)
        self.assertIn('not on this server', self.said(self.put_back()))
        self.assertFalse((Path(hosting.DATA) / 'files' / kept).exists())

    def test_nothing_is_put_back_where_how_things_stand_cannot_be_backed_up_first(self):
        Room.objects.filter(pk=self.room.pk).update(number='22B')
        with mock.patch.object(backups, 'take', side_effect=sqlite3.OperationalError('disk I/O error')):
            said = self.said(self.put_back())
        self.assertEqual(said, 'How things stand could not be backed up first (disk I/O error), so nothing was put back.')
        self.assertEqual(Room.objects.get(pk=self.room.pk).number, '22B')

    def test_a_put_back_the_database_refuses_takes_away_what_it_brought_and_says_why(self):
        photo = self.device.photo.name
        self.device.delete()
        Path(settings.MEDIA_ROOT, photo).unlink()
        with mock.patch.object(put_back.mapfile, 'load_building', side_effect=OperationalError('database is locked')):
            said = self.said(self.put_back())
        self.assertEqual(said, 'It could not be put back (OperationalError: database is locked). Nothing was changed but the backup taken first.')
        self.assertFalse(Path(settings.MEDIA_ROOT, photo).exists())

    def test_put_back_from_a_backup_not_sealed_here_says_so_first_and_dates_it_by_nothing_it_does_not_say(self):
        theirs = self.backup.with_name(self.backup.name[:25] + '-uploaded')          # (as an upload is named)
        shutil.copytree(self.backup, theirs)
        Room.objects.filter(pk=self.room.pk).update(number='22B')
        page = self.page(f'/settings/backups/{theirs.name}/')
        self.assertIn('data-ask="This backup is not sealed by this server: put back from it only if you know where it came from. '
                      'Northgate is replaced by how it stood in this uploaded backup:', page)
        self.assertIn('The current data and settings are replaced by those in this uploaded backup.', page)
        self.assertFalse(backups.same_ids(theirs))

    def test_what_was_brought_back_for_a_put_back_that_fails_is_taken_away_again(self):
        photo = self.device.photo.name
        self.device.delete()
        Path(settings.MEDIA_ROOT, photo).unlink()
        inside = f'maps/{self.hall.pk}.json.gz'
        data = json.loads(gzip.decompress((self.backup / inside).read_bytes()))
        data['floors'][0]['rooms'][0]['points'] = 'nowhere'                 # (read, and found wrong only as it is loaded)
        rewritten(self.backup, inside, gzip.compress(json.dumps(data).encode()))
        placed, real = [], backups.put_back

        def put_back(*args, **kwargs):              # (what it brought back, seen)
            done = real(*args, **kwargs)
            placed.extend(kwargs.get('placed') or [])
            return done
        with mock.patch.object(backups, 'put_back', put_back):
            said = self.said(self.put_back())
        self.assertNotIn('Put back', said)
        self.assertNotIn('damaged', said)
        self.assertIn(Path(settings.MEDIA_ROOT, photo), placed)
        self.assertFalse(Path(settings.MEDIA_ROOT, photo).exists())
        self.assertEqual(Room.objects.get(pk=self.room.pk).number, '22')

    def test_only_pictures_and_files_by_their_own_names_are_brought_back(self):
        """What a map file names is taken from the backup only by the names pictures and files are kept under, and
        never from outside it: a map file in a backup that was uploaded is anyone's."""
        outside = self.backup.parent / 'outside.png'
        outside.write_bytes(b'not of the backup')
        brought = []
        backups.put_back(self.backup, only={'media/../outside.png', 'media/photos/../../outside.png', 'files/../outside.png', 'media/photos'}, placed=brought)
        self.assertEqual(brought, [])
        away = self.backup.parent / 'away'
        away.mkdir()
        (away / 'a.png').write_bytes(b'not of the backup either')
        (self.backup / 'media' / 'underlays').symlink_to(away, target_is_directory=True)        # (a folder that is a link to another)
        backups.put_back(self.backup, only={'media/underlays/a.png'}, placed=brought)
        self.assertEqual(brought, [])
        self.assertFalse(Path(settings.MEDIA_ROOT, 'underlays', 'a.png').exists())
        data = {'floors': [{'underlay': 'underlays/a.png', 'rooms': [{'photo': 'photos/b.png'}, {'photo': ''}, 'x'],
                            'devices': [{'photo': None, 'files': [{'file': 'c-abcdefg.pdf'}, {'file': 7}]}], 'jacks': [{'photo': 'photos/d.png'}]}, None]}
        self.assertEqual(put_back.named_by(data), {'media/underlays/a.png', 'media/photos/b.png', 'files/c-abcdefg.pdf', 'media/photos/d.png'})


class ModelsTests(PageBase):
    """The models list as a backup holds it: Aruba AP-515 (with its picture and a link), and a printer that takes a
    toner."""

    def setUp(self):
        super().setUp()
        self.model.notes, self.model.links = 'AP515', [{'label': 'Guide', 'url': 'https://example.com/ap-515'}]
        self.model.save()
        self.printer = Product.objects.create(maker='HP', name='LaserJet M402n', kind='Printer')
        self.toner = Product(maker='HP', name='26A', kind='Toner', picture=picture('26a.png'))
        self.toner.save()
        self.printer.supplies.add(self.toner)
        self.backup = backups.take('manual')

    def put_back(self, **data):
        page = f'/settings/backups/{self.backup.name}/'
        return self.post(f'backup_models:{self.backup.name}', page=page, next=page, **data)

    def test_models_gone_or_different_come_back_and_none_is_deleted(self):
        picture_then, toner, toner_picture = self.model.picture.name, str(self.toner.uid), self.toner.picture.name
        self.toner.delete()
        Path(settings.MEDIA_ROOT, toner_picture).unlink()
        self.model.name, self.model.notes, self.model.links = 'AP-515X', '', []
        self.model.picture = picture('ap 515 new.png', color=(200, 30, 30))
        self.model.save()
        Path(settings.MEDIA_ROOT, picture_then).unlink()            # (as the day's sweep does, nothing showing it)
        Product.objects.create(maker='Ubiquiti', name='U6 Lite')         # (added since: it stays)
        page = self.page(f'/settings/backups/{self.backup.name}/')
        self.assertIn('value="backup_models:', page)
        self.assertIn('that are gone or different now are brought back as they were. No model is deleted.', page)
        self.assertIn('Enter your password', self.said(self.client.post(f'/settings/backups/{self.backup.name}/', {'action': f'backup_models:{self.backup.name}'}, follow=True)))
        self.assertRegex(self.said(self.put_back()), r'^Put back the models list as it was on .+: 1 model added again and 2 models set back as they were\. '
                                                     r'No model was deleted\. How things stood before is kept as a backup\.$')
        model = Product.objects.get(pk=self.model.pk)
        self.assertEqual((model.name, model.notes, model.links, model.picture.name), ('AP-515', 'AP515', [{'label': 'Guide', 'url': 'https://example.com/ap-515'}], picture_then))
        self.assertTrue(Path(settings.MEDIA_ROOT, picture_then).is_file())
        self.assertEqual([str(p.uid) for p in Product.objects.get(pk=self.printer.pk).supplies.all()], [toner])
        again = Product.objects.get(uid=toner)
        self.assertEqual((again.label, again.kind, again.picture.name), ('HP 26A', 'Toner', toner_picture))           # (as it was: its own picture, by its name)
        self.assertTrue(Path(settings.MEDIA_ROOT, toner_picture).is_file())
        self.assertTrue(Product.objects.filter(name='U6 Lite').exists())
        safety = backups.listing()[0]
        self.assertEqual((safety['kind'], safety['note']), ('before-import', 'Models list'))
        Product.objects.filter(name='U6 Lite').delete()
        page = self.page(f'/settings/backups/{self.backup.name}/')
        self.assertNotIn('value="backup_models:', page)                    # (the models list as it was then)
        self.assertEqual(contents.changes(contents.described(self.backup, backups.told(self.backup)), contents.as_it_stands()),
                         {'buildings': [], 'models': 0, 'people': 0, 'files': 0, 'other': False})

    def test_nothing_different_is_said_and_takes_no_backup(self):
        before = len(backups.listing())
        self.assertEqual(self.said(self.put_back()), 'Nothing to put back: the models list is as it was then.')
        self.assertEqual(len(backups.listing()), before)

    def test_a_model_gone_whose_name_another_has_now_is_not_added_again(self):
        self.toner.delete()
        Product.objects.create(maker='HP', name='26-A')
        said = self.said(self.put_back())
        self.assertIn('HP 26A was not added again: There is already a model named HP 26-A. Open it, or merge the two.', said)
        self.assertEqual(Product.objects.filter(name='26A').count(), 0)

    def test_a_model_whose_name_another_has_now_keeps_its_own(self):
        self.model.name = 'AP-515X'
        self.model.save()
        Product.objects.create(maker='Aruba', name='AP-515')
        said = self.said(self.put_back())
        self.assertIn(': nothing could be. No model was deleted.', said)
        self.assertIn('Aruba AP-515X was not set back: There is already a model named Aruba AP-515. Open it, or merge the two.', said)
        self.assertEqual(Product.objects.get(pk=self.model.pk).name, 'AP-515X')

    def test_the_models_list_is_offered_back_only_where_a_model_then_is_gone_or_different(self):
        Product.objects.create(maker='Aruba', name='AP-635')             # (added since: nothing of then to bring back)
        page = self.page(f'/settings/backups/{self.backup.name}/')
        self.assertNotIn(f'value="backup_models:{self.backup.name}"', page)
        Product.objects.filter(pk=self.printer.pk).update(notes='Second floor')
        self.assertIn(f'value="backup_models:{self.backup.name}"', self.page(f'/settings/backups/{self.backup.name}/'))

    def test_all_of_it_or_nothing_where_the_database_refuses_one(self):
        self.toner.delete()
        Product.objects.filter(pk=self.model.pk).update(name='AP-515X')
        real = Product.save

        def save(product, *args, **kwargs):
            if product.name == 'AP-515':
                raise OperationalError('database is locked')
            return real(product, *args, **kwargs)
        with mock.patch.object(Product, 'save', save):
            said = self.said(self.put_back())
        self.assertEqual(said, 'It could not be put back (OperationalError: database is locked). Nothing was changed but the backup taken first.')
        self.assertEqual((Product.objects.filter(name='26A').exists(), Product.objects.get(pk=self.model.pk).name), (False, 'AP-515X'))

    def test_a_backup_that_records_no_models_list_has_none_to_put_back(self):
        (self.backup / 'models.json.gz').unlink()
        told = json.loads((self.backup / 'backup.json').read_text())
        (self.backup / 'backup.json').write_text(json.dumps({key: value for key, value in told.items() if key != 'models'}))
        self.assertEqual(self.said(self.put_back()), 'This backup holds no models list: it restores only as a whole.')

    def test_a_picture_set_back_is_none_where_there_was_none_and_only_a_models_by_its_own_name(self):
        self.printer.picture = picture('printer.png')
        self.printer.save()
        outside = Path(settings.MEDIA_ROOT).parent / 'outside.png'
        outside.write_bytes(b'not a picture of the backup')
        self.addCleanup(outside.unlink)
        listed = json.loads(gzip.decompress((self.backup / 'models.json.gz').read_bytes()))
        for entry in listed:
            if entry['uid'] == str(self.model.uid):
                entry['kept_as'] = '../outside.png'
        rewritten(self.backup, 'models.json.gz', gzip.compress(json.dumps(listed).encode()))
        self.model.picture = picture('ap 515 new.png', color=(200, 30, 30))
        self.model.save()
        now = self.model.picture.name
        self.assertRegex(self.said(self.put_back()), r'^Put back the models list as it was on .+: 1 model set back as it was\. No model was deleted\. '
                                                     r'How things stood before is kept as a backup\.$')
        self.assertEqual(Product.objects.get(pk=self.printer.pk).picture.name, '')
        self.assertEqual(Product.objects.get(pk=self.model.pk).picture.name, now)

    def test_a_picture_left_out_of_the_backup_is_said(self):
        then = self.model.picture.name
        (self.backup / 'media' / then).unlink()
        self.model.picture = picture('ap 515 new.png', color=(200, 30, 30))
        self.model.save()
        Path(settings.MEDIA_ROOT, then).unlink()
        before = len(backups.listing())
        self.assertEqual(self.said(self.put_back()), 'Nothing to put back: the models list is as it was then. Aruba AP-515 was not set back: its picture then is not in this backup.')
        self.assertEqual(len(backups.listing()), before)


class FileTests(PageBase):
    """Handbook.pdf, deleted from General's Installers folder (Admins only), its link behind a password, tagged Urgent:
    a backup holds it, and one taken after it was deleted does not."""

    def setUp(self):
        super().setUp()
        from django.contrib.auth.hashers import make_password
        hosting.save({'backup_deleted': '30'})
        self.folder = Folder.objects.create(name='Installers', access='admins', added_by='it')
        self.tag = Tag.objects.create(name='Urgent', color='red')
        self.handbook.folder, self.handbook.notes, self.handbook.access, self.handbook.password = self.folder, 'Second edition', 'password', make_password('door')
        self.handbook.save()
        self.handbook.tags.add(self.tag)
        Download.objects.filter(pk=self.handbook.pk).update(added=datetime(2026, 3, 2, 15, 4, tzinfo=timezone.utc))
        backups.take('manual')
        self.kept, self.was = self.handbook.file.name, Download.objects.get(pk=self.handbook.pk)

    def deleted(self, folder=False):
        """Handbook.pdf deleted (its folder too, with folder), and a backup taken since."""
        (self.folder if folder else self.handbook).delete()
        Tag.objects.filter(files=None, folders=None).delete()            # (as a tag no file carries goes)
        Building.objects.create(name='Westgate')
        backups.take('manual')
        self.assertEqual([g['name'] for g in backups.deleted()], [self.kept])

    def test_a_deleted_file_is_put_back_as_it_was_where_it_was_without_a_password(self):
        self.deleted(folder=True)
        self.assertFalse(Tag.objects.exists())
        self.client.cookies[cookie('editing')] = '0'
        listed = self.page().split('id="gonelist"')[1].split('</table>')[0]
        self.assertIn(f'value="file_back:{self.kept}"', listed)
        self.assertNotIn('file_remove:', listed)
        r = self.client.post('/settings/backups/', {'action': f'file_back:{self.kept}', 'next': '/settings/backups/'}, follow=True)
        self.assertEqual(self.said(r), 'Put back Handbook.pdf in Installers. Its folder, deleted since, was made again.')
        back = Download.objects.get(file=self.kept)
        self.assertEqual((back.filename, back.notes, back.access, back.password, back.sha256, back.size, back.added, back.added_by, back.uploader),
                         ('Handbook.pdf', 'Second edition', 'password', self.was.password, self.was.sha256, self.was.size, self.was.added, self.was.added_by, self.it))
        self.assertEqual(back.file.read(), b'bytes of a handbook')
        self.assertEqual((back.folder.name, back.folder.access, back.folder.parent, back.folder.building), ('Installers', 'admins', None, None))
        self.assertEqual([(t.name, t.color) for t in back.tags.all()], [('Urgent', 'red')])
        self.assertEqual(backups.deleted(), [])
        self.assertNotIn('id="gonelist"', self.page())
        self.assertEqual(self.said(self.post(f'file_back:{self.kept}')), 'That file is no longer kept in the backups.')

    def test_a_file_put_back_reads_as_it_was_before_it_was_deleted(self):
        first = backups.listing()[0]['path']                # (the backup holding it, its tag with it)
        self.deleted()                              # (and its tag went with it)
        Building.objects.filter(name='Westgate').delete()
        self.assertEqual(self.said(self.post(f'file_back:{self.kept}')), 'Put back Handbook.pdf in Installers.')
        self.assertNotEqual(Tag.objects.get().pk, self.tag.pk)
        page = self.page(f'/settings/backups/{first.name}/')
        self.assertEqual(contents.changes(contents.described(first, backups.told(first)), contents.as_it_stands()),
                         {'buildings': [], 'models': 0, 'people': 0, 'files': 0, 'other': False})       # (its tag made again: the same, by its name)
        self.assertNotIn('Other changes', page)

    def test_a_folder_made_again_has_its_tags_again(self):
        blue = Tag.objects.create(name='Shared', color='blue')
        self.folder.tags.add(blue)
        backups.take('manual')
        self.deleted(folder=True)
        self.assertFalse(Tag.objects.filter(name='Shared').exists())
        self.assertEqual(self.said(self.post(f'file_back:{self.kept}')), 'Put back Handbook.pdf in Installers. Its folder, deleted since, was made again.')
        self.assertEqual([(t.name, t.color) for t in Download.objects.get(file=self.kept).folder.tags.all()], [('Shared', 'blue')])

    def test_a_file_of_a_login_renamed_since_goes_back_to_it(self):
        mine = downloads.take(upload('Notes.txt', b'my notes'), self.it, account=self.it)
        backups.take('manual')
        mine.delete()
        User.objects.filter(pk=self.it.pk).update(username='admin')
        Building.objects.create(name='Westgate')
        backups.take('manual')
        self.client.force_login(User.objects.get(pk=self.it.pk))
        self.assertIn('Put back Notes.txt', self.said(self.post(f'file_back:{mine.file.name}')))
        self.assertEqual(Download.objects.get(file=mine.file.name).account_id, self.it.pk)

    def test_its_folder_still_there_is_where_it_goes_and_a_name_taken_is_numbered(self):
        self.deleted()
        self.folder.name = 'Software'
        self.folder.save()
        new = downloads.take(upload('Handbook.pdf', b'another handbook'), self.it, folder=self.folder)
        self.assertEqual(self.said(self.post(f'file_back:{self.kept}')), 'Put back Handbook.pdf in Software, as Handbook (2).pdf: another there has its name now.')
        self.assertEqual(Download.objects.get(file=self.kept).folder, self.folder)
        # (The one there now is as it was: its name, and so its address, and its bytes. A file deleted and another added
        # in its place, then the first put back, as a release's files are replaced, leaves the new one where it is.)
        now = Download.objects.get(pk=new.pk)
        self.assertEqual((now.filename, now.folder, Path(now.file.path).read_bytes(), now.sha256), ('Handbook.pdf', self.folder, b'another handbook', new.sha256))

    def test_a_file_whose_place_is_gone_is_not_put_back(self):
        manual = downloads.take(upload('AP-9 manual.pdf', b'how to mount it'), self.it, device=Device.objects.get(name='AP-9'))
        guide = downloads.take(upload('Guide.pdf', b'where things are'), self.it, building=self.floor.building)
        backups.take('manual')
        kept = {manual.file.name, guide.file.name}
        self.floor.building.delete()
        backups.take('manual')
        self.assertEqual({g['name'] for g in backups.deleted()}, kept)
        self.assertEqual(self.said(self.post(f'file_back:{manual.file.name}')), 'It was a file of the device AP-9 in Northgate, which is no longer on the map. Put its building back first.')
        self.assertEqual(self.said(self.post(f'file_back:{guide.file.name}')), 'It was a file of Northgate, which is no longer on the map. Put the building back first.')
        self.assertFalse((Path(hosting.DATA) / 'files' / manual.file.name).exists())
        Building.objects.create(name='Northgate')           # (by its name: a building replaced since is a new one)
        self.assertEqual(self.said(self.post(f'file_back:{guide.file.name}')), 'Put back Guide.pdf in the files of Northgate.')

    def test_a_file_not_as_it_was_recorded_is_not_put_back(self):
        self.deleted()
        newest = backups.deleted()[0]['backup']
        held = newest / 'files' / self.kept
        held.unlink()                               # (never written over where it is: other backups share it)
        held.write_bytes(b'bytes of another handbook')
        self.assertEqual(self.said(self.post(f'file_back:{self.kept}')), 'It could not be read from the backup that holds it: Verify the backups, and repair them.')
        self.assertFalse(Download.objects.filter(file=self.kept).exists())
        self.assertFalse((Path(hosting.DATA) / 'files' / self.kept).exists())

    def test_a_folder_moved_to_another_place_is_not_where_it_goes(self):
        self.deleted()
        Folder.objects.filter(pk=self.folder.pk).update(building=self.floor.building)
        self.assertEqual(self.said(self.post(f'file_back:{self.kept}')), 'Put back Handbook.pdf in Installers. Its folder, deleted since, was made again.')
        back = Download.objects.get(file=self.kept)
        self.assertNotEqual(back.folder.pk, self.folder.pk)
        self.assertEqual(back.folder.building, None)

    def test_a_folder_that_cannot_be_made_again_is_said_and_nothing_is_left(self):
        self.deleted(folder=True)
        downloads.take(upload('Installers', b'a file by the name'), self.it)
        said = self.said(self.post(f'file_back:{self.kept}'))
        self.assertIn('Installers', said)
        self.assertNotIn('Put back', said)
        self.assertFalse(Download.objects.filter(file=self.kept).exists())
        self.assertFalse((Path(hosting.DATA) / 'files' / self.kept).exists())
        self.assertFalse(Folder.objects.exists())

    def test_a_device_file_goes_to_the_device_of_its_name_in_its_building_made_again_since(self):
        device = Device.objects.get(name='AP-9')
        manual = downloads.take(upload('AP-9 manual.pdf', b'how to mount it'), self.it, device=device)
        backups.take('manual')
        device.delete()                             # (as Replace does: its devices are made again, by the same names)
        again = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-9', x=1, y=1)
        backups.take('manual')
        self.assertEqual(self.said(self.post(f'file_back:{manual.file.name}')), 'Put back AP-9 manual.pdf for AP-9.')
        self.assertEqual(Download.objects.get(file=manual.file.name).device, again)
