"""When backups are taken and what they hold (inventory/backups.py: slots, due, overdue, file_parts, make, copy_to;
config/hosting.py: the schedule's settings, and 1.2's carried over)."""
import json
import re
import shutil
import tempfile
import zoneinfo
from datetime import datetime, timedelta
from pathlib import Path

from django.test import TransactionTestCase
from django.utils import timezone

from config import hosting
from inventory import backups, downloads
from inventory.models import Building, Product

from .base import Base, cookie, picture
from .test_public_links import upload


class ScheduleTests(TransactionTestCase):
    """In Central time, about Friday, December 18, 2026 (a backup made up at a chosen time, where one is needed)."""

    def setUp(self):
        Base.setUp(self)
        zone = timezone.override(zoneinfo.ZoneInfo('America/Chicago'))
        zone.__enter__()
        self.addCleanup(zone.__exit__, None, None, None)

    def at(self, month, day, hour, minute=0):
        return timezone.make_aware(datetime(2026, month, day, hour, minute))

    def made(self, when):
        backup = backups.folder() / f'geneseeer-{timezone.localtime(when):%Y%m%d-%H%M%S}'
        backup.mkdir(parents=True)
        (backup / 'db.sqlite3').write_bytes(b'')
        (backup / 'backup.json').write_text(json.dumps({'taken': timezone.localtime(when).isoformat(), 'why': 'scheduled', 'holds': ['database']}))
        return backup

    def test_the_schedule_asks_at_its_time_on_its_day(self):
        cases = [({'backup_every': 'hour'}, self.at(12, 18, 10, 37), [self.at(12, 18, 10), self.at(12, 18, 9)]),
                 ({'backup_every': 'day', 'backup_at': '2'}, self.at(12, 18, 1), [self.at(12, 17, 2), self.at(12, 16, 2)]),
                 ({'backup_every': 'day', 'backup_at': '2'}, self.at(12, 18, 3), [self.at(12, 18, 2), self.at(12, 17, 2)]),
                 ({'backup_every': 'week', 'backup_weekday': '0', 'backup_at': '2'}, self.at(12, 18, 12), [self.at(12, 13, 2), self.at(12, 6, 2)]),
                 ({'backup_every': 'week', 'backup_weekday': '5', 'backup_at': '23'}, self.at(12, 18, 23, 30), [self.at(12, 18, 23), self.at(12, 11, 23)]),
                 ({'backup_every': 'month', 'backup_monthday': '1', 'backup_at': '2'}, self.at(12, 18, 12), [self.at(12, 1, 2), self.at(11, 1, 2)]),
                 ({'backup_every': 'month', 'backup_monthday': 'last', 'backup_at': '22'}, self.at(12, 18, 12), [self.at(11, 30, 22), self.at(10, 31, 22)])]
        for setting, now, expected in cases:
            hosting.save({'backup_every': 'day', 'backup_weekday': '0', 'backup_monthday': '1', 'backup_at': '2', **setting})
            self.assertEqual(backups.slots(2, now), expected, (setting, now))

    def test_a_time_the_clocks_skip_is_the_hour_after(self):
        hosting.save({'backup_every': 'day', 'backup_at': '2'})        # (on March 8, 2026, 2:00 AM is 3:00 AM daylight time)
        (latest,) = backups.slots(1, self.at(3, 8, 12))
        self.assertEqual(latest.timestamp(), datetime(2026, 3, 8, 8, 0, tzinfo=zoneinfo.ZoneInfo('UTC')).timestamp())

    def test_due_once_the_schedule_has_asked_since_the_data_was_last_backed_up(self):
        hosting.save({'backup_every': 'day', 'backup_at': '2'})
        last = self.made(self.at(12, 17, 2, 5))
        self.assertEqual([backups.due(self.at(12, 18, 1)), backups.due(self.at(12, 18, 2, 1))], [False, True])
        backups.mark(last, until=self.at(12, 18, 2, 5))             # (nothing had changed: that one still holds the data as it stands)
        self.assertEqual([backups.due(self.at(12, 18, 2, 30)), backups.due(self.at(12, 19, 2, 1))], [False, True])
        self.made(self.at(12, 20, 9))                               # (one dated ahead: the clock was wrong)
        self.assertTrue(backups.due(self.at(12, 19, 12)))

    def test_one_dated_ahead_is_passed_over_once_one_is_taken_dated_right(self):
        """(The clock was ahead when one was taken, and has been put right since: the schedule takes one now, and none
        again until it asks, nor one each time it asks where nothing has changed.)"""
        hosting.save({'backup_every': 'hour'})
        ahead = self.made(timezone.now() + timedelta(days=300))
        self.assertTrue(backups.due())
        first, new, _ = backups.taking('')
        self.assertEqual((new, backups.newest(backups.folder()), backups.due()), (True, first, False))
        self.assertEqual(backups.taking('')[:2], (first, False))
        self.assertTrue(ahead.is_dir())

    def test_an_uploaded_backup_is_not_the_data_backed_up(self):
        hosting.save({'backup_every': 'day', 'backup_at': '2'})
        self.made(self.at(12, 14, 2, 5))
        now = self.at(12, 18, 12)
        self.assertEqual((backups.due(now), backups.overdue(now)), (True, True))
        theirs = self.made(self.at(12, 18, 11))
        theirs.rename(theirs.with_name(theirs.name + '-uploaded'))
        self.assertEqual((backups.due(now), backups.overdue(now)), (True, True))

    def test_every_hour_across_the_hours_the_clocks_skip_and_repeat(self):
        hosting.save({'backup_every': 'hour'})
        utc = zoneinfo.ZoneInfo('UTC')
        hours = lambda found: [moment.astimezone(utc).strftime('%H:%M') for moment in found]
        spring = self.at(3, 8, 3, 1)            # (on March 8, 2026, 2:00 AM did not happen: 1:00 AM standard time was the hour before 3:00 AM daylight time)
        self.assertEqual(hours(backups.slots(3, spring)), ['08:00', '07:00', '06:00'])
        self.made(self.at(3, 8, 1))
        self.assertFalse(backups.overdue(spring))
        fall = datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=zoneinfo.ZoneInfo('America/Chicago'))       # (the second 1:30 AM of November 1: standard time again)
        self.assertEqual(hours(backups.slots(3, fall)), ['07:00', '06:00', '05:00'])

    def test_overdue_once_it_has_asked_twice(self):
        hosting.save({'backup_every': 'day', 'backup_at': '2'})
        self.made(self.at(12, 16, 2, 5))
        self.assertEqual([backups.overdue(self.at(12, 17, 12)), backups.overdue(self.at(12, 18, 3))], [False, True])
        hosting.save({'backup_every': 'week', 'backup_weekday': '0'})
        self.assertFalse(backups.overdue(self.at(12, 18, 3)))       # (asked on Sunday the 13th, once since)


class EarlierSettingsTests(TransactionTestCase):
    """A settings file an earlier version saved (1.2: the hours between backups, how many were kept, what they held):
    what this version does not read is passed over, and the next save leaves it out. Backups then go as on a new copy:
    every day at 2:00 AM, nothing left out."""

    def setUp(self):
        Base.setUp(self)

    def test_settings_this_version_does_not_read_are_passed_over_and_left_out_at_the_next_save(self):
        hosting.save({'site_name': 'Westgate'})
        saved = {key: value for key, value in json.loads(hosting.file().read_text()).items() if not key.startswith('backup_')}
        hosting.file().write_text(json.dumps({**saved, 'backup_hours': 6, 'backup_keep': 30, 'backup_holds': ['settings']}))
        hosting._read['stamp'] = None
        now = hosting.load()
        self.assertEqual((now['backup_every'], now['backup_at'], now['backup_left_out'], now['site_name'], hosting.broken()), ('day', '2', [], 'Westgate', ''))
        self.assertEqual(backups.told(backups.take('manual'))['holds'], ['database', 'pictures', 'gear', 'downloads', 'settings', 'log'])
        hosting.save({'site_name': 'Eastgate'})
        written = json.loads(hosting.file().read_text())
        self.assertEqual([key for key in ('backup_hours', 'backup_keep', 'backup_holds') if key in written], [])
        self.assertEqual(written['backup_left_out'], [])

    def test_a_part_no_backup_has_is_not_taken_from_the_file(self):
        hosting.save({'site_name': 'Westgate'})
        hosting.file().write_text(json.dumps({**json.loads(hosting.file().read_text()), 'backup_left_out': ['pictures', 'everything']}))
        hosting._read['stamp'] = None
        self.assertEqual(hosting.load()['backup_left_out'], [])
        self.assertIn('Backup contents', hosting.broken())


class PartsTests(TransactionTestCase):
    """A model's picture and its manual, and a file in General."""

    def setUp(self):
        Base.setUp(self)
        self.model = Product(maker='Aruba', name='AP-515', picture=picture('ap 515.png'))
        self.model.save()
        self.manual = downloads.take(upload('Manual.pdf', b'how it works'), self.it, product=self.model)
        self.handbook = downloads.take(upload('Handbook.pdf', b'bytes of a handbook'), self.it)
        self.picture = f'media/{self.model.picture.name}'

    def held(self, backup):
        """The pictures and files a backup holds."""
        return sorted(inside for inside in (f.relative_to(backup).as_posix() for f in backup.rglob('*') if f.is_file()) if inside.startswith(('files/', 'media/')))

    def test_each_part_is_held_as_the_settings_say(self):
        hosting.save({'backup_left_out': ['downloads', 'settings', 'log']})
        taken = backups.take('manual')
        self.assertEqual(self.held(taken), sorted([f'files/{self.manual.file.name}', self.picture]))
        self.assertEqual(backups.told(taken)['holds'], ['database', 'pictures', 'gear'])
        self.assertEqual(backups.file_parts(taken / 'db.sqlite3'), {self.manual.file.name: 'gear', self.handbook.file.name: 'downloads'})
        hosting.save({'backup_left_out': ['pictures', 'gear', 'settings', 'log']})
        Building.objects.create(name='Westgate')
        taken = backups.take('manual')
        self.assertEqual(self.held(taken), [f'files/{self.handbook.file.name}'])
        self.assertEqual(backups.verify(taken), [])                 # (what it does not hold is not missing)

    def test_the_way_back_holds_every_picture_and_file_and_another_location_what_the_settings_say(self):
        elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, elsewhere.parent, ignore_errors=True)
        backups.set_up(elsewhere)
        hosting.save({'backup_left_out': ['pictures', 'downloads', 'settings', 'log'], 'backup_places': [str(elsewhere)]})
        taken = backups.take('before-restore')
        self.assertEqual(self.held(taken), sorted([f'files/{self.manual.file.name}', f'files/{self.handbook.file.name}', self.picture]))
        self.assertEqual(backups.told(taken)['here'], ['pictures', 'downloads', 'settings'])
        there = elsewhere / taken.name
        self.assertEqual(self.held(there), [f'files/{self.manual.file.name}'])
        self.assertEqual((backups.told(there)['holds'], backups.told(there)['here'], backups.sealed(there)), (['database', 'gear'], [], True))
        self.assertEqual(backups.verify(there), [])


class SchedulePageTests(TransactionTestCase):
    """Settings → Backups, its settings: read, and with Edit on."""

    def setUp(self):
        Base.setUp(self)
        self.client.force_login(self.it)

    def test_a_page_left_open_does_not_put_back_what_was_changed_since(self):
        self.client.cookies[cookie('editing')] = '1'
        seen = re.search(r'name="seen" value="([^"]*)"', self.client.get('/settings/backups/').content.decode()).group(1)
        hosting.save({'backup_history': '5y'})                      # (changed from somewhere else meanwhile)
        r = self.client.post('/settings/backups/', {'action': 'settings_save', 'seen': seen, 'places-shown': '1', 'holds-shown': '1', 'holds': list(hosting.PARTS),
                                                    'backup_every': 'day', 'backup_at': '2', 'backup_history': '1y', 'backup_deleted': '30'}, follow=True)
        self.assertIn('Someone else changed this while you had the page open.', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(hosting.load()['backup_history'], '5y')

    def test_the_schedule_reads_as_a_sentence_and_changes_with_its_boxes(self):
        hosting.save({'backup_every': 'week', 'backup_weekday': '3', 'backup_at': '22', 'backup_history': '2y', 'backup_deleted': '90', 'backup_left_out': ['gear', 'downloads', 'log']})
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/settings/backups/').content.decode()
        for said in ('Every <b>week</b> on <b>Wednesday</b> at <b>10:00 PM</b>', 'Kept for <b>2 years</b>', 'One a week for 2 months, then one a month after that.',
                     '<b>Not kept</b>', 'so no deleted file is kept', 'The database, buildings and models list are in every backup.', 'Not included'):         # (Deleted files: backups that hold no files keep none)
            self.assertIn(said, page)
        self.assertIn('backups.js', page)                          # (for Download's question, which is asked with Edit off too)
        self.client.cookies[cookie('editing')] = '1'
        editing = self.client.get('/settings/backups/').content.decode()
        self.assertIn('backups.js', editing)
        self.assertIn('<select name="backup_every"', editing)
        r = self.client.post('/settings/backups/', {'action': 'settings_save', 'places-shown': '1', 'holds-shown': '1', 'holds': ['gear', 'log'], 'backup_every': 'month',
                                                    'backup_monthday': 'last', 'backup_at': '3', 'backup_history': 'forever', 'backup_deleted': '0'}, follow=True)
        self.assertIn('Saved', ' '.join(str(m) for m in r.context['messages']))
        now = hosting.load()
        self.assertEqual((now['backup_every'], now['backup_monthday'], now['backup_at'], now['backup_history'], now['backup_deleted'], now['backup_left_out']),
                         ('month', 'last', '3', 'forever', '0', ['pictures', 'downloads', 'settings']))
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get('/settings/backups/').content.decode()
        self.assertIn('Every <b>month</b> on the <b>last day</b> at <b>3:00 AM</b>', page)
        self.assertIn('Kept <b>forever</b>', page)
