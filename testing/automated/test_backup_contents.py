"""What a backup holds, said as it is taken (inventory/backup_contents.py): each building as its map file, the models
list, the pictures and files it needs, its fingerprint, and what changed since the backup before."""
import json
import os
from unittest import mock

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.test import TransactionTestCase

from inventory import backup_contents as contents
from inventory import backups, downloads, mapfile
from inventory.models import Building, Device, DeviceType, Item, Person, Product

from .base import Base, picture
from .test_public_links import upload


class BackupContentsTests(TransactionTestCase):
    """Northgate (the floor and room every test has), Southgate with nothing in it, a model with its picture, a
    file in Downloads."""

    def setUp(self):
        Base.setUp(self)
        self.model = Product(maker='Aruba', name='AP-515', picture=picture('ap 515.png'))
        self.model.save()
        self.south = Building.objects.create(name='Southgate')
        self.handbook = downloads.take(upload('Handbook.pdf', b'bytes of a handbook'), self.it)

    def said(self, taken):
        return json.loads((taken / 'backup.json').read_text())

    def test_a_backup_keeps_each_building_as_its_map_file_and_the_models_list_as_of_then(self):
        from config import hosting
        (hosting.DATA / 'geneseeer.log').write_text('2026-11-13 09:00:00  [server] Started.\n')         # (held with it, as by default)
        taken = backups.take('manual')
        self.assertTrue((taken / 'geneseeer.log').is_file())
        said = self.said(taken)
        self.assertEqual(sorted(said['maps']), sorted(str(pk) for pk in Building.objects.values_list('pk', flat=True)))
        for building in Building.objects.all():
            kept = taken / 'maps' / f'{building.pk}.json.gz'
            self.assertEqual(contents.unpacked(kept), json.loads(json.dumps(mapfile.dump_building(building), cls=DjangoJSONEncoder)))         # (the map file, as an export has it)
            self.assertEqual(said['maps'][str(building.pk)][:2], [building.name, contents.sha(kept.read_bytes())])
        listed = contents.unpacked(taken / 'models.json.gz')
        self.assertEqual([(m['maker'], m['name'], m['kept_as']) for m in listed], [('Aruba', 'AP-515', self.model.picture.name)])
        self.assertEqual(said['models'], contents.sha((taken / 'models.json.gz').read_bytes()))
        held = contents.unpacked(taken / 'contents.json.gz')
        self.assertEqual(said['contents'], contents.sha((taken / 'contents.json.gz').read_bytes()))
        picture_kept = taken / 'media' / self.model.picture.name
        self.assertEqual(held['needs'][f'media/{self.model.picture.name}'], [picture_kept.stat().st_size, contents.sha(picture_kept.read_bytes())])
        self.handbook.refresh_from_db()
        self.assertEqual(held['needs'][f'files/{self.handbook.file.name}'], [len(b'bytes of a handbook'), self.handbook.sha256])
        self.assertEqual(sorted(held['digests']), ['files', 'models', 'people', 'rest'])
        self.assertIsNone(said['changes'])                  # (the first: there is nothing before it to say what changed since)
        self.assertTrue(backups.sealed(taken))              # (and the seal holds over all it says)
        (taken / 'backup.json').write_text(json.dumps({**said, 'models': '0' * 64}))
        backups._seals.clear()
        self.assertFalse(backups.sealed(taken))
        # What a backup.json says is believed only as far as it can be (a backup location may hold anything):
        for maps in ({'1': ['Northgate', 'not a SHA-256', '0' * 64]}, {'1': 'Northgate'}, ['Northgate'], 'everything'):
            (taken / 'backup.json').write_text(json.dumps({**said, 'maps': maps, 'changes': {'buildings': 'all'}}))
            self.assertEqual((backups.told(taken)['maps'], backups.told(taken)['changes']), (None, None))

    def test_what_did_not_change_is_shared_with_the_backup_before_and_the_next_says_what_changed(self):
        first = backups.take('manual')
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-9', x=1, y=1)
        Person.objects.create(first_name='Ann', last_name='Lee')
        second = backups.take('manual')
        same = lambda name: os.stat(first / name).st_ino == os.stat(second / name).st_ino
        north = self.floor.building
        self.assertEqual((same(f'maps/{north.pk}.json.gz'), same(f'maps/{self.south.pk}.json.gz'), same('models.json.gz')), (False, True, True))
        change = self.said(second)['changes']
        self.assertEqual(change, {'buildings': ['Northgate'], 'models': 0, 'people': 1, 'files': 0, 'other': False})
        self.assertEqual(contents.said(change), 'Northgate, 1 person')
        Building.objects.filter(pk=self.south.pk).delete()
        Product.objects.create(maker='Aruba', name='AP-635')
        self.handbook.delete()
        third = backups.take('manual')
        self.assertFalse((third / 'maps' / f'{self.south.pk}.json.gz').exists())
        change = self.said(third)['changes']
        self.assertEqual(change, {'buildings': ['Southgate'], 'models': 1, 'people': 0, 'files': 1, 'other': False})
        self.assertEqual(contents.said(change), 'Southgate, 1 model, 1 file')
        self.assertEqual(contents.said({**change, 'buildings': ['Northgate', 'Southgate']}), '2 buildings, 1 model, 1 file')

    def test_what_someone_carries_is_a_change_of_them(self):
        ann = Person.objects.create(first_name='Ann', last_name='Lee')
        backups.take('manual')
        Item.fill(ann, [{'name': 'Chromebook CR1', 'quantity': 1, 'memory': '4', 'storage': '32', 'notes': ''}])
        second = backups.take('manual')
        self.assertEqual(self.said(second)['changes'], {'buildings': [], 'models': 0, 'people': 1, 'files': 0, 'other': False})

    def test_a_type_changed_is_no_change_of_every_building_but_is_a_change(self):
        first = backups.take('manual')
        DeviceType.objects.filter(pk=self.ap.pk).update(color='#123456')
        second = backups.take('manual')
        self.assertNotEqual(self.said(first)['fingerprint'], self.said(second)['fingerprint'])
        change = self.said(second)['changes']
        self.assertEqual(change, {'buildings': [], 'models': 0, 'people': 0, 'files': 0, 'other': True})
        self.assertEqual(contents.said(change), 'Other changes')

    def test_logging_in_is_no_change_of_the_data(self):
        from config import hosting
        hosting.save({'backup_left_out': ['pictures', 'gear', 'downloads', 'settings', 'log']})
        first = backups.take('manual')
        self.client.force_login(self.viewer)                # (a session, and when the login last came in)
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(backups.take('manual'), first)     # (no second copy of the same: taking)
        hosting.save({'backup_left_out': ['pictures', 'gear', 'downloads', 'settings']})              # one that holds more is taken, of the same data:
        second = backups.take('manual')
        self.assertNotEqual(second, first)
        self.assertEqual(self.said(first)['fingerprint'], self.said(second)['fingerprint'])
        self.assertEqual(self.said(second)['changes'], {'buildings': [], 'models': 0, 'people': 0, 'files': 0, 'other': False})
        self.assertEqual(contents.said(self.said(second)['changes']), '')
        self.assertTrue(all(os.stat(first / name).st_ino == os.stat(second / name).st_ino for name in ('contents.json.gz', 'models.json.gz')))

    def test_the_backup_before_an_update_is_read_as_any_versions_data_and_holds_no_map_files(self):
        with mock.patch('inventory.backup_contents.maps') as maps:
            taken = backups.take('before-update')
        maps.assert_not_called()                            # (taken before the data is brought up to this version: nothing that knows only this one reads it)
        said = self.said(taken)
        self.assertEqual((len(said['fingerprint']), 'maps' in said, 'changes' in said), (64, False, False))
        self.assertFalse((taken / 'maps').exists() or (taken / 'contents.json.gz').exists())
        Person.objects.create(first_name='Ann', last_name='Lee')
        later = backups.take('manual')
        self.assertIsNone(self.said(later)['changes'])      # (what changed since is not known: the one before says too little)
        self.assertEqual(backups.told(taken)['maps'], None)

    def test_a_backup_whose_contents_cannot_be_read_is_taken_without_them(self):
        with mock.patch('inventory.backup_contents.maps', side_effect=RuntimeError('broken')), self.assertLogs('geneseeer', 'WARNING') as logged:
            taken = backups.take('manual')
        self.assertTrue((taken / 'db.sqlite3').is_file())
        self.assertNotIn('maps', self.said(taken))
        self.assertIn('they could not be read (RuntimeError: broken)', logged.output[0])

    def test_what_is_said_of_a_backup_is_read_from_its_own_database_and_the_data_folders_is_not_held_meanwhile(self):
        """The data folder's database is held only while it is copied; all that is said of the backup is
        read from that copy, read only, and everything goes back to the data folder's after, as it does where the
        reading fails."""
        from django.db import OperationalError, connections
        real, seen, export = connections['default'], [], contents.maps

        def looking():
            seen.append((connection.settings_dict['NAME'], real.in_atomic_block, bool(real.connection and real.connection.in_transaction)))
            with self.assertRaisesMessage(OperationalError, 'readonly database'):
                Building.objects.create(name='Eastgate')
            return export()
        with mock.patch('inventory.backup_contents.maps', side_effect=looking):
            taken = backups.take('manual')
        ((name, held, locked),) = seen
        self.assertTrue(name.startswith('file:///') and name.endswith(f'/{taken.name}.part/db.sqlite3?mode=ro'), name)
        self.assertEqual((held, locked), (False, False))
        self.assertIs(connections['default'], real)
        self.assertEqual(sorted(name for (name, _, _) in self.said(taken)['maps'].values()), ['Northgate', 'Southgate'])
        Person.objects.create(first_name='Ann', last_name='Lee')
        with mock.patch('inventory.backup_contents.maps', side_effect=RuntimeError('broken')), self.assertLogs('geneseeer', 'WARNING'):
            backups.take('manual')
        self.assertIs(connections['default'], real)
        self.assertTrue(Building.objects.filter(name='Southgate').exists())

    def test_what_a_database_names_outside_the_data_folder_is_never_read_for_its_contents(self):
        """(An uploaded backup's database is anyone's: a picture or file it names by a path elsewhere is not a backup's.)"""
        from inventory.models import Download
        Product.objects.filter(pk=self.model.pk).update(picture=os.path.abspath(__file__))
        Download.objects.filter(pk=self.handbook.pk).update(file=os.path.abspath(__file__))
        listed = contents.needs()
        self.assertFalse([name for name in listed if os.path.abspath(__file__) in name or '..' in name])

    def test_a_catalog_file_from_a_backup_holds_model_pictures_from_the_backup_alone(self):
        import io
        import tempfile
        import zipfile
        from pathlib import Path

        from inventory import catalog
        pictures = Path(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, pictures, ignore_errors=True)
        (pictures / 'models').mkdir()
        (pictures / 'models' / 'ap-515.png').write_bytes(b'a picture')
        outside = Path(os.path.abspath(__file__))
        listed = [{'uid': '1', 'maker': 'Aruba', 'name': 'AP-515', 'picture': 'ap-515.png', 'kept_as': 'models/ap-515.png'},
                  {'uid': '2', 'maker': 'Aruba', 'name': 'AP-635', 'picture': outside.name, 'kept_as': str(outside)},
                  {'uid': '3', 'maker': 'Aruba', 'name': 'AP-655', 'picture': outside.name, 'kept_as': f'models/../../{outside.name}'},
                  {'uid': '4', 'maker': 'Aruba', 'name': 'AP-505', 'picture': 'link.png', 'kept_as': 'models/link.png'}]
        (pictures / 'models' / 'link.png').symlink_to(outside)
        out = io.BytesIO()
        catalog.save_list_to(listed, pictures, out)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(sorted(z.namelist()), [catalog.LIST, 'pictures/ap-515.png'])
            self.assertEqual([entry.get('picture') for entry in json.loads(z.read(catalog.LIST))], ['ap-515.png', None, None, None])

    def test_one_copied_to_another_place_shares_its_unchanged_buildings_with_the_one_before_there(self):
        import shutil
        import tempfile
        from pathlib import Path
        from config import hosting
        elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, elsewhere.parent, ignore_errors=True)
        backups.set_up(elsewhere)
        hosting.save({'backup_places': [str(elsewhere)]})
        first = backups.take('manual')
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-9', x=1, y=1)
        second = backups.take('manual')
        same = lambda name: os.stat(elsewhere / first.name / name).st_ino == os.stat(elsewhere / second.name / name).st_ino
        self.assertEqual((same(f'maps/{self.floor.building.pk}.json.gz'), same(f'maps/{self.south.pk}.json.gz'), same('models.json.gz')), (False, True, True))
        self.assertTrue(backups.sealed(elsewhere / second.name))


class OnlyWhenChangedTests(TransactionTestCase):
    """A backup is taken only where something has changed since the newest one (backups.taking)."""

    def setUp(self):
        Base.setUp(self)
        from config import hosting
        self.hosting = hosting
        self.client.force_login(self.it)

    def names(self):
        return sorted(f.name for f in backups.backups_in(backups.folder()))

    def post(self, action):
        r = self.client.post('/settings/backups/', {'action': action, 'confirm-password': 'x'}, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def back(self, backup, days):
        """Say a backup was taken days before it was, sealed so (as it was made, as far as anything can tell)."""
        from datetime import datetime, timedelta
        said = json.loads((backup / 'backup.json').read_text())
        (backup / 'backup.json').write_text(json.dumps({**said, 'taken': (datetime.fromisoformat(said['taken']) - timedelta(days=days)).isoformat()}))
        backups.seal(backup, backup.name)
        backups._seals.clear()

    def test_where_nothing_has_changed_no_second_copy_is_made_and_the_newest_is_marked_as_found_then(self):
        from django.utils import timezone
        first = backups.take()
        self.assertEqual((backups.take(), self.names()), (first, [first.name]))
        self.assertLess(abs((backups.marks(first)['until'] - timezone.now()).total_seconds()), 60)
        self.assertEqual(backups.kind(first), '')                       # (a scheduled one found again is still one)
        Building.objects.create(name='Westgate')
        second = backups.take()
        self.assertNotEqual(second, first)
        self.assertEqual(json.loads((second / 'backup.json').read_text())['changes']['buildings'], ['Westgate'])

    def test_back_up_now_on_unchanged_data_marks_a_scheduled_one_manual_or_says_none_was_needed(self):
        first = backups.take()
        when = backups.said_when(first)
        self.assertEqual(self.post('backup_take'), f'Nothing has changed since the backup of {when}, so that one is now marked Manual and kept for at least a month.')
        self.assertEqual([(b['name'], b['why']) for b in backups.listing()], [(first.name, 'Manual')])
        self.assertEqual(self.post('backup_take'), f'Nothing has changed since the backup of {when}: no new one was needed.')
        Building.objects.create(name='Westgate')
        self.assertEqual(self.post('backup_take'), 'Backup created and verified.')
        self.assertEqual(len(self.names()), 2)

    def test_the_way_back_before_a_restore_is_the_newest_where_nothing_has_changed(self):
        scheduled = backups.take()
        said = self.post(f'backup_restore:{scheduled.name}')
        self.assertIn('The previous data is kept as a "Before restore" backup, so this can be undone.', said)
        self.assertEqual(([b['why'] for b in backups.listing()], self.names()), (['Before restore'], [scheduled.name]))
        Building.objects.create(name='Westgate')
        manual = backups.take('manual')
        self.client.force_login(self.it)
        said = self.post(f'backup_restore:{manual.name}')
        self.assertIn(f'The previous data is kept as the backup of {backups.said_when(manual)} (nothing had changed since it), so this can be undone.', said)
        self.assertEqual((backups.kind(manual), len(self.names())), ('manual', 2))

    def test_before_an_update_one_is_always_taken(self):
        first = backups.take()
        before = backups.take('before-update')
        self.assertNotEqual(before, first)
        self.assertTrue(before.name.endswith('-before-update'))

    def test_one_that_does_not_hold_all_this_one_would_or_is_not_as_it_was_made_is_not_the_one(self):
        self.hosting.save({'backup_left_out': ['pictures', 'gear', 'downloads', 'settings', 'log']})
        first = backups.take()
        way_back = backups.take('before-import')                       # (going back takes the pictures: the newest has none)
        self.assertNotEqual(way_back, first)
        self.assertEqual(backups.take('before-replace'), way_back)      # (it has them, here, where going back needs them)
        self.hosting.save({'backup_left_out': ['gear', 'downloads', 'settings', 'log']})
        everywhere = backups.take()                                     # (backups now hold them in every place: the way back, here alone)
        self.assertNotIn(everywhere, (first, way_back))
        said = json.loads((everywhere / 'backup.json').read_text())
        (everywhere / 'backup.json').write_text(json.dumps({**said, 'version': '0.9'}))           # (no longer as it was made: its seal fails)
        backups._seals.clear()
        self.assertNotIn(backups.take(), (first, way_back, everywhere))

    def test_a_quiet_week_is_not_overdue_and_marking_an_old_backup_makes_none_seem_new(self):
        from django.utils import timezone
        first = backups.take()
        self.back(first, 3)
        self.assertEqual((backups.due(), backups.overdue()), (True, True))
        backups.mark(first, kind='manual')                              # (its folder changes: not when it was taken)
        self.assertEqual((backups.due(), backups.overdue()), (True, True))
        self.assertEqual(backups.take(), first)                         # nothing has changed since it: it is found again
        self.assertEqual((backups.due(), backups.overdue(), backups.kind(first)), (False, False, 'manual'))
        until = f"{timezone.localtime(backups.marks(first)['until']):%b %-d, %Y, %-I:%M %p}"
        self.assertIn(f'Nothing has changed since then, as of {until}.', self.client.get('/settings/server/').content.decode())

    def test_what_is_said_of_a_backup_since_reaches_every_place_and_one_out_of_reach_later(self):
        import shutil
        import tempfile
        from datetime import timedelta
        from pathlib import Path
        from django.utils import timezone
        elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, elsewhere.parent, ignore_errors=True)
        backups.set_up(elsewhere)
        self.hosting.save({'backup_places': [str(elsewhere)]})
        first = backups.take()
        backups.take('manual')
        self.assertEqual(json.loads((elsewhere / first.name / 'marks.json').read_text())['kind'], 'manual')
        away = elsewhere.with_name('away')
        elsewhere.rename(away)                                          # (out of reach: what it was set up with is not there)
        backups.mark(first, until=timezone.now() + timedelta(minutes=5))
        away.rename(elsewhere)
        there = elsewhere / first.name / 'marks.json'
        self.assertNotEqual(there.read_bytes(), (first / 'marks.json').read_bytes())
        backups.spread(first)
        self.assertEqual(there.read_bytes(), (first / 'marks.json').read_bytes())

    def test_the_command_says_so_too(self):
        import contextlib
        import io
        from config import cli
        first = backups.take()
        said = io.StringIO()
        with mock.patch.object(cli, 'ready'), contextlib.redirect_stdout(said):
            cli.backup(None)
            cli.backup(None)
        self.assertEqual(said.getvalue().splitlines(), [f'Nothing has changed since the backup {first.name}, so that one is now marked Manual.',
                                                         f'Nothing has changed since the backup {first.name}: no new one was needed.'])
