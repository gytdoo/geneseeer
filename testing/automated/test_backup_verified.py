"""Backups verified (inventory/backups.py: read_back, verify, verify_all, night_due, repair): each read back as it is
written, every one read again each night, what is found kept, and a damaged part put right from a sound copy."""
import errno
import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import TransactionTestCase
from django.utils import timezone

from config import hosting
from inventory import backups, downloads
from inventory.models import Building, Product

from .base import Base, picture
from .test_public_links import upload


class VerifiedTests(TransactionTestCase):
    """A model with its picture and a file in Downloads, backed up."""

    def setUp(self):
        Base.setUp(self)
        self.model = Product(maker='Aruba', name='AP-515', picture=picture('ap 515.png'))
        self.model.save()
        self.handbook = downloads.take(upload('Handbook.pdf', b'bytes of a handbook'), self.it)
        self.picture = f'media/{self.model.picture.name}'
        self.file = f'files/{self.handbook.file.name}'

    def damage(self, backup, inside, body=b'something else altogether'):
        """Change one part of a backup (shared with the one in use and other backups, it is written anew: only this copy)."""
        (backup / inside).unlink()
        (backup / inside).write_bytes(body)

    def test_a_backup_is_read_back_as_it_is_written_and_kept_as_verified(self):
        taken = backups.take('manual')
        said = json.loads((taken / 'backup.json').read_text())
        self.assertEqual(said['db'], backups._digest(taken / 'db.sqlite3'))
        found = backups.checked()['places'][str(backups.folder())][taken.name]
        self.assertEqual(found['wrong'], [])
        self.assertLess(abs((timezone.now() - found['at']).total_seconds()), 60)
        self.assertIsNone(backups.checked()['night'])

    def test_one_that_does_not_read_back_as_written_is_thrown_away(self):
        with mock.patch.object(backups, 'verify', return_value=[['db.sqlite3', 'damaged']]), self.assertRaises(OSError) as raised:
            backups.take('manual')
        self.assertIn('did not read back as written (db.sqlite3 damaged)', str(raised.exception))
        self.assertEqual(list(backups.folder().glob('geneseeer-*')), [])

    def test_damage_to_any_part_is_found(self):
        taken = backups.take('manual')
        self.assertEqual(backups.verify(taken), [])
        self.damage(taken, self.picture)
        self.damage(taken, self.file)
        maps = next((taken / 'maps').iterdir())
        self.damage(taken, maps.relative_to(taken).as_posix())
        self.assertEqual(backups.verify(taken), [[self.file, 'damaged'], [maps.relative_to(taken).as_posix(), 'damaged'], [self.picture, 'damaged']])
        (taken / self.file).unlink()
        self.assertIn([self.file, 'missing'], backups.verify(taken))
        self.assertNotIn(self.file, str(backups.verify(taken, whole=False)))      # (as it is written: its pictures and files are read at night)

    def test_a_damaged_database_is_found_whether_or_not_sqlite_sees_it(self):
        taken = backups.take('manual')
        db = taken / 'db.sqlite3'
        data = bytearray(db.read_bytes())
        at = data.rfind(b'Handbook.pdf')
        data[at] = ord('h')                 # (a letter changed: the database is whole, but not what was written)
        db.write_bytes(bytes(data))
        self.assertEqual(backups.verify(taken), [['db.sqlite3', 'damaged']])
        db.write_bytes(b'SQLite format 3\x00' + b'\x00' * 200)
        self.assertEqual(backups.verify(taken, whole=False), [['db.sqlite3', 'damaged']])

    def test_a_file_taken_out_once_its_time_was_up_is_not_missing(self):
        taken = backups.take('manual')
        (taken / self.file).unlink()
        backups.mark(taken, removed=[self.handbook.file.name])
        self.assertEqual(backups.verify(taken), [])

    def test_one_that_records_less_is_verified_by_what_it_recorded(self):
        taken = backups.take('manual')
        said = json.loads((taken / 'backup.json').read_text())
        for key in ('db', 'maps', 'models', 'contents', 'fingerprint', 'changes'):
            said.pop(key, None)
        (taken / 'backup.json').write_text(json.dumps(said))
        for f in ('contents.json.gz', 'models.json.gz'):
            (taken / f).unlink()
        shutil.rmtree(taken / 'maps')
        self.assertEqual(backups.verify(taken), [])
        self.damage(taken, self.picture)                    # (what it recorded of no picture: read through, at least)
        self.damage(taken, self.file)                       # (its database recorded the file's SHA-256 when it came)
        self.assertEqual(backups.verify(taken), [[self.file, 'damaged']])

    def test_every_night_each_backup_is_verified_each_file_read_once(self):
        first = backups.take('manual')
        Building.objects.create(name='Westgate')
        second = backups.take('manual')
        read = mock.Mock(wraps=backups._digest)
        with mock.patch.object(backups, '_digest', read), self.assertLogs('geneseeer', 'INFO') as logged:
            found = backups.verify_all()
        self.assertEqual(found, {backups.folder(): {first.name: [], second.name: []}})
        self.assertEqual(sum(1 for c in read.call_args_list if c.args[0].name == self.handbook.file.name), 1)       # (shared by both: read once)
        self.assertIn('Verified every backup: 2 in', ' '.join(logged.output))
        self.assertIsNotNone(backups.checked()['night'])
        self.damage(second, self.file)
        with self.assertLogs('geneseeer', 'ERROR') as logged:
            backups.verify_all()
        self.assertIn(f'Backup {second.name} in {backups.folder()} is damaged: {self.file} damaged. Repair it on Settings → Backups.', ' '.join(logged.output))
        self.assertEqual(backups.checked()['places'][str(backups.folder())][second.name]['wrong'], [[self.file, 'damaged']])

    def test_what_a_backup_thinned_away_meanwhile_had_is_not_kept(self):
        taken = backups.take('manual')
        real = backups.verify

        def and_thinned(backup, *args, **kwargs):
            found = real(backup, *args, **kwargs)
            if not kwargs.get('only'):
                shutil.rmtree(backup)               # (thinned away just after it was read: what was read is found wrong)
                return [['db.sqlite3', 'missing']]
            return found
        with mock.patch.object(backups, 'verify', side_effect=and_thinned), self.assertLogs('geneseeer', 'INFO') as logged:
            found = backups.verify_all()
        self.assertEqual(found, {backups.folder(): {}})
        self.assertNotIn('damaged', ' '.join(logged.output))
        self.assertNotIn(taken.name, backups.checked()['places'][str(backups.folder())])

    def test_once_a_night_or_after_two_days_without(self):
        at = lambda day, hour: timezone.make_aware(datetime(2026, 12, day, hour, 30))
        with mock.patch.object(backups, '_up_since', at(18, 9).timestamp()):
            self.assertEqual([backups.night_due(at(19, 3)), backups.night_due(at(19, 12)), backups.night_due(at(20, 12))], [True, False, True])
        with mock.patch.object(backups.timezone, 'now', return_value=at(19, 3)):
            backups.note_checked({}, night=True)
        self.assertEqual(backups.checked()['night'], at(19, 3))
        # (the same night; the day after; before 2 the next night; after 2; two days without, at noon)
        self.assertEqual([backups.night_due(when) for when in (at(19, 4), at(19, 23), at(20, 1), at(20, 2), at(21, 12))], [False, False, False, True, True])


class RepairTests(TransactionTestCase):
    """Backups in the data folder and in another location, one of them damaged."""

    def setUp(self):
        Base.setUp(self)
        self.model = Product(maker='Aruba', name='AP-515', picture=picture('ap 515.png'))
        self.model.save()
        self.handbook = downloads.take(upload('Handbook.pdf', b'bytes of a handbook'), self.it)
        self.elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, self.elsewhere.parent, ignore_errors=True)
        backups.set_up(self.elsewhere)
        hosting.save({'backup_places': [str(self.elsewhere)]})
        self.taken = backups.take('manual')
        self.there = self.elsewhere / self.taken.name
        self.picture = f'media/{self.model.picture.name}'
        self.file = f'files/{self.handbook.file.name}'

    def damage(self, backup, inside, body=b'something else altogether'):
        (backup / inside).unlink()
        (backup / inside).write_bytes(body)

    def test_a_copy_in_another_location_is_read_back_and_kept_as_verified(self):
        self.assertEqual(backups.checked()['places'][str(self.elsewhere)][self.taken.name]['wrong'], [])

    def test_a_damaged_part_is_put_right_from_another_locations_copy_or_the_one_in_use(self):
        self.damage(self.taken, 'db.sqlite3')
        self.damage(self.there, self.picture)
        self.damage(self.taken, self.file)
        self.damage(self.there, self.file)                  # (the file: sound only in the data folder, where it is in use)
        self.assertEqual(len(backups.verify(self.taken)) + len(backups.verify(self.there)), 4)
        with self.assertLogs('geneseeer', 'INFO') as logged:
            self.assertEqual(backups.repair(self.taken.name), [])
        self.assertIn(f'Backup {self.taken.name} repaired: 4 parts put right from a sound copy.', ' '.join(logged.output))
        self.assertEqual((backups.verify(self.taken), backups.verify(self.there)), ([], []))
        self.assertTrue(backups.sealed(self.taken))
        found = backups.checked()['places']
        self.assertEqual((found[str(backups.folder())][self.taken.name]['wrong'], found[str(self.elsewhere)][self.taken.name]['wrong']), ([], []))
        self.assertEqual(sorted(f.name for f in self.taken.rglob('*.part')), [])

    def test_what_has_no_sound_copy_anywhere_is_left_and_said(self):
        self.damage(self.taken, self.picture)
        self.damage(self.there, self.picture)
        (Path(settings.MEDIA_ROOT) / self.model.picture.name).unlink()
        with self.assertLogs('geneseeer', 'ERROR') as logged:
            left = backups.repair(self.taken.name)
        self.assertEqual(sorted(left), sorted([[backups.folder(), self.picture, 'no sound copy'], [self.elsewhere, self.picture, 'no sound copy']]))
        self.assertIn(f'could not be repaired: no sound copy of {self.picture}', ' '.join(logged.output))
        self.assertEqual(backups.checked()['places'][str(backups.folder())][self.taken.name]['wrong'], [[self.picture, 'damaged']])

    def test_a_part_shared_by_many_backups_is_put_right_once_and_shared_again(self):
        Building.objects.create(name='Westgate')
        second = backups.take('manual')
        mine = [b / self.file for b in (self.taken, second)]
        self.assertEqual(os.stat(mine[0]).st_ino, os.stat(mine[1]).st_ino)         # (one file, shared by both)
        for b in (self.taken, second):                      # (the other location's copies on a disk of their own)
            there = self.elsewhere / b.name / self.file
            body = there.read_bytes()
            there.unlink()
            there.write_bytes(body)
        with open(mine[0], 'r+b') as f:                     # (damaged where it is shared: in both backups at once)
            f.write(b'X')
        self.assertEqual([backups.verify(b) for b in (self.taken, second)], [[[self.file, 'damaged']]] * 2)
        made = {}
        self.assertEqual(backups.repair(self.taken.name, made) + backups.repair(second.name, made), [])
        self.assertEqual(os.stat(mine[0]).st_ino, os.stat(mine[1]).st_ino)
        self.assertEqual([backups.verify(b) for b in (self.taken, second)], [[], []])

    def test_a_map_file_models_list_or_contents_with_no_sound_copy_is_made_again_from_its_database(self):
        """Found in the test campaign: with one location (most copies), a damaged map file, models list or contents
        could not be put right, though each is made from the backup's own database, the same bytes every time."""
        Building.objects.create(name='Westgate')
        taken = backups.take('manual')
        there = self.elsewhere / taken.name
        derived = sorted(f'maps/{m.name}' for m in (taken / 'maps').iterdir()) + ['models.json.gz', 'contents.json.gz']
        self.assertGreater(len(derived), 2)
        for inside in derived:
            self.damage(taken, inside)
            self.damage(there, inside)
        self.assertEqual(backups.repair(taken.name), [])
        self.assertEqual((backups.verify(taken), backups.verify(there)), ([], []))
        Building.objects.filter(name='Westgate').update(name='Westgate Annex')
        later = backups.take('manual')
        westgate = f'maps/{Building.objects.get(name="Westgate Annex").pk}.json.gz'
        for b in (taken, there):                            # (its database now a later one: Westgate made again is not as recorded, and not used)
            self.damage(b, westgate)
            (b / 'db.sqlite3').unlink()
            shutil.copy2(later / 'db.sqlite3', b / 'db.sqlite3')
        self.assertIn([backups.folder(), westgate, 'no sound copy'], backups.repair(taken.name))
        self.assertEqual((taken / westgate).read_bytes(), b'something else altogether')

    def test_a_repair_is_asked_for_a_backup_by_its_name_alone(self):
        for name in ('..', '/etc', f'{self.taken.name}/../..'):
            with self.assertRaises(ValueError):
                backups.repair(name)

    def test_one_that_cannot_be_copied_holds_up_none_of_the_rest(self):
        Building.objects.create(name='Westgate')
        second = backups.take('manual')
        (self.taken / 'backup.json').write_text('{cut sh')           # (its own account damaged: it does not read back where it is copied)
        later = Path(tempfile.mkdtemp()) / 'later'
        self.addCleanup(shutil.rmtree, later.parent, ignore_errors=True)
        backups.set_up(later)
        with self.assertLogs('geneseeer', 'WARNING'), self.assertRaises(OSError):
            backups.bring_up_to_date(later)
        self.assertEqual(backups.backups_in(later), [later / second.name])

    def test_a_location_that_cannot_take_a_copy_is_thinned_out_still_and_said(self):
        self.addCleanup(backups.behind.clear)
        old = []
        for minute in (0, 30):                              # (the first shows no day's start: its time came long ago)
            backup = self.elsewhere / f'geneseeer-20200101-02{minute:02}00'
            backup.mkdir()
            (backup / 'db.sqlite3').write_bytes(b'')
            (backup / 'backup.json').write_text(json.dumps({'taken': f'2020-01-01T02:{minute:02}:00-06:00', 'holds': ['database'], 'fingerprint': '0' * 64}))
            old.append(backup)
        Building.objects.create(name='Westgate')
        full = OSError(errno.ENOSPC, 'No space left on device')
        with mock.patch.object(backups, 'copy_to', side_effect=full), self.assertLogs('geneseeer', 'WARNING'):
            taken = backups.take('manual')
        self.assertEqual(([b.is_dir() for b in old], (self.elsewhere / taken.name).exists()), ([False, True], False))
        self.assertIn('behind', backups.trouble())
        self.assertEqual(backups.behind, {str(self.elsewhere): 'No space left on device'})
        Building.objects.create(name='Eastgate')
        backups.take('manual')
        self.assertEqual(((self.elsewhere / taken.name).is_dir(), 'behind' in backups.trouble()), (True, False))

    def test_the_newest_is_not_taken_for_the_new_one_where_it_was_found_damaged_or_holds_less(self):
        backups.note_checked({backups.folder(): {self.taken.name: [[self.picture, 'damaged']]}})
        again, new, _ = backups.taking('manual')
        self.assertTrue(new)
        said = json.loads((again / 'backup.json').read_text())
        (again / 'backup.json').write_text(json.dumps({key: value for key, value in said.items() if key not in ('maps', 'models', 'contents', 'seal')}))
        backups.seal(again, again.name)                     # (as one taken where its map files could not be read was)
        self.assertTrue(backups.sealed(again))
        self.assertTrue(backups.taking('manual')[1])

    def test_a_backup_says_its_maps_by_the_ids_of_buildings_alone(self):
        said = json.loads((self.taken / 'backup.json').read_text())
        maps = said['maps']
        self.assertTrue(maps)
        (self.taken / 'backup.json').write_text(json.dumps({**said, 'maps': {'../' + pk: m for pk, m in maps.items()}}))
        self.assertIsNone(backups.told(self.taken)['maps'])

    def test_a_backup_deleted_is_said_to_be_left_where_a_location_could_not_be_reached(self):
        (self.elsewhere / backups.MARK).unlink()            # (as a share that is not connected)
        self.assertEqual(backups.remove(self.taken.name), [self.elsewhere])
        self.assertEqual(((backups.folder() / self.taken.name).exists(), self.there.is_dir()), (False, True))

    def test_the_night_s_check_keeps_what_was_found_of_a_backup_after_it_read_it(self):
        began = timezone.now() - timedelta(seconds=10)
        backups.note_checked({backups.folder(): {self.taken.name: []}})           # (repaired, say, after the check had read it damaged)
        backups.note_checked({backups.folder(): {self.taken.name: [[self.picture, 'damaged']]}}, night=True, since=began,
                             at={backups.folder(): {self.taken.name: began + timedelta(seconds=1)}})
        self.assertEqual(backups.checked()['places'][str(backups.folder())][self.taken.name]['wrong'], [])
        backups.note_checked({backups.folder(): {self.taken.name: [[self.picture, 'damaged']]}}, night=True, since=began,
                             at={backups.folder(): {self.taken.name: timezone.now() + timedelta(seconds=10)}})           # (read after: what it found stands)
        self.assertEqual(backups.checked()['places'][str(backups.folder())][self.taken.name]['wrong'], [[self.picture, 'damaged']])

    def test_a_location_that_does_not_answer_is_not_waited_on_for_what_was_found_damaged(self):
        backups.note_checked({self.elsewhere: {self.taken.name: [[self.picture, 'damaged']]}})
        self.assertIn(self.taken.name, backups.damaged_now())
        (self.elsewhere / backups.MARK).unlink()
        self.assertEqual(backups.damaged_now(), {})

    def test_a_new_backup_shares_no_file_with_one_uploaded(self):
        theirs = backups.folder() / 'geneseeer-29991231-000000-uploaded'           # (last by its name, holding a file of the same name but not the same)
        (theirs / 'files').mkdir(parents=True)
        (theirs / 'db.sqlite3').write_bytes(b'')
        (theirs / self.file).write_bytes(b'not the handbook')
        Building.objects.create(name='Westgate')
        taken = backups.take('manual')
        self.assertEqual((taken / self.file).read_bytes(), b'bytes of a handbook')
