"""How backups thin out as they age (inventory/backups.py: shows, until, weigh, thin), and how long
they keep a file deleted from Geneseeer (gone, prune, deleted, take_out_now, and a restore without such a file)."""
import json
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from django.test import TransactionTestCase
from django.utils import timezone

from config import hosting
from inventory import backup_contents as contents
from inventory import backups

from .base import Base


class ThinningByAgeTests(TransactionTestCase):
    """Backups made up at chosen times (a folder with a database file and a backup.json, as backups_in lists them), and
    a moment to weigh them at: Friday, December 18, 2026, noon, in the copy's time zone."""

    def setUp(self):
        Base.setUp(self)
        self.place = backups.folder()
        self.now = timezone.make_aware(datetime(2026, 12, 18, 12, 0))

    def made(self, when, sort='', fingerprint=True, kept=False):
        """A backup taken at when (a moment), of a kind ('' scheduled, 'manual', 'uploaded', ...)."""
        name = f'geneseeer-{timezone.localtime(when):%Y%m%d-%H%M%S}' + (f'-{sort}' if sort else '')
        backup = self.place / name
        backup.mkdir()
        (backup / 'db.sqlite3').write_bytes(b'')
        (backup / 'backup.json').write_text(json.dumps({'taken': timezone.localtime(when).isoformat(), 'why': sort or 'scheduled', 'holds': ['database'],
                                                        **({'fingerprint': '0' * 64} if fingerprint else {})}))
        if kept:
            backups.mark(backup, keep=True)
        return backup

    def at(self, days, hour, minute=0):
        """A moment days before now's day, at an hour of it."""
        day = timezone.localtime(self.now).date() - timedelta(days=days)
        return timezone.make_aware(datetime(day.year, day.month, day.day, hour, minute))

    def kept(self, now=None):
        return sorted(b['path'].name for b in backups.weigh(self.place, now or self.now) if not b['due'])

    def expected(self, made, history_days):
        """What is kept of backups, worked out the long way round: for each day, week and month, the newest when it began."""
        newest_at = lambda moment: max((m for m in made if m[1] <= moment), key=lambda m: m[1], default=None)
        keep = {b.name for b, when in made if when > self.now - timedelta(days=backups.ALL)} | {max(made, key=lambda m: m[1])[0].name}
        day = min(when for _, when in made).date()
        while day <= self.now.date():
            begun = timezone.make_aware(datetime(day.year, day.month, day.day))
            there = newest_at(begun)
            if there and begun <= self.now:
                if begun + timedelta(days=backups.DAILY) > self.now:
                    keep.add(there[0].name)
                if day.weekday() == 6 and begun + timedelta(days=backups.WEEKLY) > self.now:
                    keep.add(there[0].name)
                if day.day == 1 and (history_days is None or begun + timedelta(days=history_days) > self.now):
                    keep.add(there[0].name)
            day += timedelta(days=1)
        return sorted(keep)

    def test_a_year_of_nightly_backups_thins_to_every_one_of_two_days_one_a_day_a_week_a_month(self):
        made = []
        for days in range(400, -1, -1):
            when = self.at(days, 2)
            if when <= self.now:
                made.append((self.made(when), when))
        for history, long in (('1y', 366), ('3m', 92), ('forever', None)):
            hosting.save({'backup_history': history})
            self.assertEqual(self.kept(), self.expected(made, long), history)
        hosting.save({'backup_history': '1y'})
        self.assertTrue(30 <= len(self.kept()) <= 40, len(self.kept()))           # (2 + 14 a day + 8 or 9 a week + 12 or 13 a month, some the same)
        gone = backups.thin(self.place, self.now)
        self.assertEqual(sorted(f.name for f in backups.backups_in(self.place)), self.expected(made, 366))
        self.assertEqual(len(gone), len(made) - len(self.expected(made, 366)))

    def test_a_backup_that_stood_for_days_while_nothing_changed_is_kept_for_the_last_of_them(self):
        quiet = self.made(self.at(20, 2))                   # Saturday, November 28: nothing changed for nine days after it (a break)
        busy = self.made(self.at(11, 9))                    # Monday, December 7
        day = lambda month, n: datetime(2026, month, n).date()
        # It showed how things stood as each of those days began: the last of them, the Sunday, and December 1.
        self.assertEqual(backups.weigh(self.place, self.now)[0]['slots'], {'day': day(12, 7), 'week': day(12, 6), 'month': day(12, 1)})
        self.assertEqual(self.kept(), sorted([quiet.name, busy.name]))
        self.assertEqual(self.kept(self.now + timedelta(days=400)), [busy.name])          # (a year on: History, 1 year, is past)

    def test_each_kind_is_kept_as_long_as_its_rule_says(self):
        hosting.save({'backup_history': '3m'})
        cases, table = {}, ((40, 'manual', False), (20, 'manual', True), (40, 'before-restore', False), (20, 'before-import', True),
                            (40, 'uploaded', False), (20, 'uploaded', True), (5, '', False), (200, 'manual', True))
        for days, sort, kept in table:
            cases[self.made(self.at(days, 10), sort, kept=days == 200).name] = kept
        for days in {days for days, *_ in table}:
            self.made(self.at(days, 11))                    # (one taken after them, the same day: they show no day's start)
        kept = set(self.kept())
        self.assertEqual({name: name in kept for name in cases}, cases)
        why = {b['path'].name: b['why'] for b in backups.weigh(self.place, self.now)}
        self.assertEqual(why[min(cases)], 'Marked Keep')                # (the one 200 days back)
        self.assertEqual({why[name] for name in cases if cases[name] and name != min(cases)},
                         {'A manual backup is kept for a month', 'One taken before a change is kept for a month', 'An uploaded backup is kept for a month from its upload'})

    def test_one_uploaded_shows_no_days_start_and_is_never_the_newest(self):
        scheduled = self.made(self.at(10, 2))
        uploaded = self.made(self.at(9, 2), 'uploaded')
        weighed = {b['path']: b for b in backups.weigh(self.place, self.now)}
        self.assertEqual((weighed[uploaded]['slots'], weighed[uploaded]['newest'], weighed[scheduled]['newest']), ({}, False, True))
        self.assertEqual(weighed[scheduled]['slots']['day'], timezone.localtime(self.now).date())

    def test_the_newest_good_backup_stands_for_what_follows_and_is_never_taken_away(self):
        """A backup that cannot be read says nothing of how things stood: the one before it shows the days after, and
        stays the newest good one."""
        good = self.made(self.at(20, 2))
        broken = self.made(self.at(19, 2))
        (broken / 'backup.json').write_text('{cut sh')
        weighed = {b['path']: b for b in backups.weigh(self.place, self.now)}
        self.assertEqual((weighed[good]['newest'], weighed[good]['due'], weighed[broken]['due']), (True, False, False))
        self.assertEqual(weighed[good]['slots']['day'], timezone.localtime(self.now).date())
        self.assertEqual((weighed[broken]['until'], weighed[broken]['why']), (None, 'Its own account (backup.json) cannot be read: kept until you delete it'))

    def test_one_asked_for_again_as_another_kind_is_kept_as_one_from_then(self):
        """(Back up now where nothing had changed since a scheduled backup: that one is marked Manual, a month from then.)"""
        taken = self.made(self.at(25, 2))
        self.made(self.at(25, 2, 30))                       # (so that it shows no day's start of its own)
        backups.mark(taken, kind='manual', asked=self.at(20, 9))
        weighed = {b['path']: b for b in backups.weigh(self.place, self.now)}
        self.assertEqual((weighed[taken]['until'], weighed[taken]['why']), (self.at(20, 9) + timedelta(days=30), 'A manual backup is kept for a month'))

    def test_back_up_now_where_nothing_has_changed_marks_the_newest_asked_for_now(self):
        taken, _, _ = backups.taking('')
        self.assertEqual(backups.taking('manual'), (taken, False, True))
        self.assertLess(abs((timezone.now() - backups.marks(taken)['asked']).total_seconds()), 60)

    def test_one_taken_while_the_clock_was_ahead_is_not_due_before_its_time_nor_the_newest(self):
        ahead = self.made(self.now + timedelta(days=300))
        now = self.made(self.now - timedelta(hours=1))
        weighed = {b['path']: b for b in backups.weigh(self.place, self.now)}
        self.assertEqual((weighed[ahead]['due'], weighed[ahead]['newest'], weighed[now]['newest']), (False, False, True))

    def test_backups_that_record_nothing_of_what_they_hold_thin_out_as_the_rest(self):
        """(As an earlier version's do, from the update on: by their kind and when they were taken. Keep keeps one.)"""
        hosting.save({'backup_history': '3m'})
        old = [self.made(self.at(300, 10, minute), 'manual', fingerprint=False) for minute in (0, 10, 20)]
        old.append(self.made(self.at(300, 11), 'uploaded', fingerprint=False))
        self.made(self.at(299, 9))
        self.made(timezone.now() - timedelta(hours=1))      # (an hour ago: backups are not failing)
        backups.mark(old[0], keep=True)
        self.assertEqual(sorted(f.name for f in backups.thin(self.place)), sorted(f.name for f in old[1:]))
        self.assertTrue(old[0].is_dir())

    def test_a_backup_taken_away_is_never_listed_half_removed(self):
        """Found in the test campaign: thinning deleted a backup in place, file by file. Stopped midway (the power, the
        server), it left one listed as damaged and kept until deleted (its account gone first), or one never listed again
        that nothing took away (its database gone first). It leaves the list in one step first, and what a stop leaves
        goes at the next thinning. So does one deleted from the page."""
        old = self.made(self.at(400, 10))
        self.made(self.at(400, 11))                         # (after it, the same day: it shows no day's start)
        other = self.made(self.at(10, 10), 'manual')
        self.made(timezone.now() - timedelta(hours=1))
        with mock.patch('inventory.backups.shutil.rmtree'):         # (stopped right after it left the list)
            self.assertEqual(backups.thin(self.place), [old])
            backups.remove(other.name)
        for b in (old, other):
            self.assertEqual((b.exists(), b.with_name(b.name + '.gone').is_dir()), (False, True))
        self.assertEqual([b.name for b in backups.backups_in(self.place) if b.name in (old.name, other.name)], [])
        backups.thin(self.place)
        self.assertEqual(sorted(f.name for f in self.place.iterdir() if f.name.endswith('.gone')), [])

    def test_nothing_is_thinned_out_while_backups_are_failing(self):
        hosting.save({'backup_every': 'day'})
        self.made(self.at(40, 10), 'manual')
        self.made(self.at(40, 11))                          # (after it, the same day: it shows no day's start)
        self.made(timezone.now() - timedelta(days=3))       # the newest: three days old, with backups due every day
        self.assertTrue(backups.overdue())
        self.assertEqual(backups.thin(self.place), [])
        self.made(timezone.now() - timedelta(hours=1))
        self.assertEqual(len(backups.thin(self.place)), 1)

    def test_backups_weighed_as_at_another_moment_are_failing_or_not_as_at_that_moment(self):
        """Found in the test campaign (two years simulated): whether backups were failing was judged by the clock, not the
        moment they were weighed at."""
        hosting.save({'backup_every': 'day'})
        then = timezone.now() - timedelta(days=700)
        self.made(then - timedelta(days=40), 'manual')
        self.made(then - timedelta(days=40) + timedelta(hours=1))
        self.made(then - timedelta(hours=1))
        self.assertEqual(len(backups.thin(self.place, then)), 1)

    def test_a_scheduled_backup_marked_manual_is_kept_as_one(self):
        first = self.made(self.at(10, 10))
        self.made(self.at(10, 11))
        self.assertNotIn(first.name, self.kept())
        backups.mark(first, kind='manual')
        self.assertIn(first.name, self.kept())


class DeletedFilesTests(TransactionTestCase):
    """Backups made up at chosen times, each naming the files its data had (its contents) and holding them, and a moment
    to weigh them at: Friday, December 18, 2026, noon."""

    def setUp(self):
        Base.setUp(self)
        self.place = backups.folder()
        self.now = timezone.make_aware(datetime(2026, 12, 18, 12, 0))
        hosting.save({'backup_deleted': '30'})

    def made(self, days, names, sort='', holds=True, said=True):
        """A backup taken days before now, whose data named the files names (as they are kept), holding them where holds."""
        when = self.now - timedelta(days=days)
        backup = self.place / (f'geneseeer-{timezone.localtime(when):%Y%m%d-%H%M%S}' + (f'-{sort}' if sort else ''))
        backup.mkdir()
        (backup / 'db.sqlite3').write_bytes(b'')
        (backup / 'backup.json').write_text(json.dumps({'taken': timezone.localtime(when).isoformat(), 'why': sort or 'scheduled',
                                                        'holds': ['database', 'pictures'] if holds else ['database']}))
        if said:
            (backup / 'contents.json.gz').write_bytes(contents.packed({'needs': {f'files/{n}': [5, '0' * 64] for n in names}, 'digests': {}}))
        for name in names if holds else ():
            (backup / 'files').mkdir(exist_ok=True)
            (backup / 'files' / name).write_bytes(b'bytes')
        return backup

    def test_a_deleted_file_stays_in_the_backups_its_time_then_is_taken_out_of_every_one(self):
        a, b, c = (self.made(40, ['iso-abcdefg.iso', 'zip-bcdefgh.zip']), self.made(35, ['iso-abcdefg.iso', 'zip-bcdefgh.zip']),
                   self.made(20, ['zip-bcdefgh.zip']))
        found = backups.gone(self.place)
        self.assertEqual(list(found), ['iso-abcdefg.iso'])
        self.assertEqual((found['iso-abcdefg.iso'][0], sorted(found['iso-abcdefg.iso'][1])), (self.now - timedelta(days=20), [a, b]))
        self.assertEqual(backups.prune(self.place, self.now), [])                # (found gone 20 days ago: 10 more to go)
        (one,) = backups.deleted(self.now)
        self.assertEqual((one['name'], one['filename'], one['size'], one['leaves'], one['backup']), ('iso-abcdefg.iso', 'iso-abcdefg.iso', 5, self.now + timedelta(days=10), b))
        self.assertEqual(backups.prune(self.place, self.now + timedelta(days=10)), [('iso-abcdefg.iso', 5)])
        self.assertEqual([(f / 'files' / 'iso-abcdefg.iso').exists() for f in (a, b)], [False, False])
        self.assertEqual([(f / 'files' / 'zip-bcdefgh.zip').exists() for f in (a, b, c)], [True, True, True])
        self.assertEqual([backups.marks(f).get('removed') for f in (a, b, c)], [['iso-abcdefg.iso'], ['iso-abcdefg.iso'], None])
        self.assertEqual((backups.gone(self.place), backups.deleted()), ({}, []))

    def test_one_deleted_since_the_newest_backup_or_still_in_the_data_folder_is_not_gone(self):
        self.made(60, ['iso-abcdefg.iso', 'bin-cdefghj.bin'])
        self.made(50, ['bin-cdefghj.bin'])                   # (the iso, deleted: its row gone, but its file is in the data folder still)
        there = hosting.DATA / 'files'
        there.mkdir(exist_ok=True)
        (there / 'iso-abcdefg.iso').write_bytes(b'bytes')
        self.assertEqual(backups.gone(self.place), {})      # (and the bin, deleted since the newest was taken: for the next to say)
        (there / 'iso-abcdefg.iso').unlink()
        self.assertEqual(list(backups.gone(self.place)), ['iso-abcdefg.iso'])

    def test_a_backup_of_the_database_alone_that_names_a_file_says_it_is_there_still(self):
        self.made(30, ['iso-abcdefg.iso'])
        self.made(20, ['iso-abcdefg.iso'], holds=False)         # (its data names it; it holds no files)
        self.made(10, ['iso-abcdefg.iso'], holds=False)
        self.assertEqual(backups.gone(self.place), {})

    def test_kept_as_long_as_the_backups_where_the_setting_says_so(self):
        holding = self.made(400, ['iso-abcdefg.iso'])
        self.made(370, [])
        hosting.save({'backup_deleted': '0'})
        self.assertEqual(backups.prune(self.place, self.now), [])
        ends = next(b['until'] for b in backups.weigh(self.place, self.now) if b['path'] == holding)
        self.assertEqual(backups.deleted(self.now)[0]['leaves'], ends)            # (kept as long as the backup holding it: Kept until says when that goes)
        hosting.save({'backup_deleted': '30'})
        self.assertEqual(backups.deleted(self.now)[0]['leaves'], min(ends, self.now - timedelta(days=370 - 30)))           # (whichever comes first)
        hosting.save({'backup_deleted': '365'})                 # (found gone 370 days ago)
        self.assertEqual([name for name, _ in backups.prune(self.place, self.now)], ['iso-abcdefg.iso'])

    def test_a_backup_uploaded_neither_says_a_file_is_gone_nor_loses_one(self):
        theirs = self.made(100, ['iso-abcdefg.iso'], 'uploaded')
        self.made(90, [])
        self.assertEqual(backups.gone(self.place), {})
        mine = self.made(80, ['bin-cdefghj.bin'])
        self.made(70, [], 'uploaded')                       # (after mine, naming nothing: it says nothing of mine's)
        self.assertEqual(backups.gone(self.place), {})
        self.made(60, [])
        self.assertEqual(list(backups.gone(self.place)), ['bin-cdefghj.bin'])
        backups.prune(self.place, self.now)
        self.assertEqual(((theirs / 'files' / 'iso-abcdefg.iso').exists(), (mine / 'files' / 'bin-cdefghj.bin').exists()), (True, False))

    def test_a_backup_that_does_not_say_what_its_data_named_is_passed_over(self):
        """(An earlier version's: it holds the files, but says nothing of them. A file is found gone by the first backup
        after it that says.)"""
        self.made(100, ['iso-abcdefg.iso'], said=False)
        self.made(90, ['bin-cdefghj.bin'], said=False)          # (the iso was gone by then, but this one does not say so)
        self.assertEqual(backups.gone(self.place), {})
        self.made(80, ['bin-cdefghj.bin'])                      # (this one does)
        self.assertEqual({name: when for name, (when, _) in backups.gone(self.place).items()}, {'iso-abcdefg.iso': self.now - timedelta(days=80)})

    def test_files_in_a_backup_that_does_not_say_are_taken_out_as_in_any_other(self):
        a = self.made(100, ['iso-abcdefg.iso'], said=False)
        self.made(90, ['bin-cdefghj.bin'])                      # (the iso was gone by then: 30 days on, it leaves the backups)
        self.assertEqual(backups.deleted(self.now)[0]['leaves'], self.now - timedelta(days=60))
        self.assertEqual(backups.prune(self.place, self.now), [('iso-abcdefg.iso', 5)])
        self.assertFalse((a / 'files' / 'iso-abcdefg.iso').exists())

    def test_what_each_backup_goes_without_is_said_before_it_is_taken_out_and_unsaid_where_it_is_not(self):
        a = self.made(40, ['iso-abcdefg.iso', 'zip-bcdefgh.zip'])
        self.made(35, ['zip-bcdefgh.zip'])
        (a / 'files').chmod(0o500)                          # (it cannot be taken out: the disk refuses)
        self.addCleanup((a / 'files').chmod, 0o700)
        with self.assertLogs('geneseeer', 'WARNING'):
            self.assertEqual((backups.prune(self.place, self.now), backups.take_out_now('iso-abcdefg.iso')), ([], None))
        self.assertEqual(backups.marks(a).get('removed', []), [])
        (a / 'files').chmod(0o700)
        events, marking, unlinking = [], backups.mark, Path.unlink

        def mark(backup, **changes):
            events.append(('said', changes.get('removed')))
            return marking(backup, **changes)

        def unlink(path, *args, **kwargs):
            if path.parent.name == 'files':
                events.append(('taken out', path.name))
            return unlinking(path, *args, **kwargs)
        with mock.patch.object(backups, 'mark', mark), mock.patch.object(Path, 'unlink', unlink):
            self.assertEqual(backups.prune(self.place, self.now), [('iso-abcdefg.iso', 5)])
        self.assertEqual(events, [('said', ['iso-abcdefg.iso']), ('taken out', 'iso-abcdefg.iso')])

    def test_a_backup_folder_or_its_files_reached_by_a_link_are_no_backup_s_to_take_from(self):
        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, elsewhere, ignore_errors=True)
        real = self.made(40, ['iso-abcdefg.iso'])
        shutil.move(real, elsewhere / real.name)
        real.symlink_to(elsewhere / real.name)
        self.assertEqual(backups.backups_in(self.place), [])
        a = self.made(30, ['zip-bcdefgh.zip'], holds=False)
        (a / 'files').symlink_to(elsewhere / real.name / 'files')
        self.assertEqual(backups.held(a), set())

    def test_a_file_can_be_taken_out_now_where_it_is_gone(self):
        a = self.made(10, ['iso-abcdefg.iso', 'bin-cdefghj.bin'])
        self.made(5, ['bin-cdefghj.bin'])
        self.assertEqual((backups.take_out_now('bin-cdefghj.bin'), backups.take_out_now('none-defghjk.txt')), (None, None))
        self.assertEqual(backups.take_out_now('iso-abcdefg.iso'), 5)
        self.assertEqual(((a / 'files' / 'iso-abcdefg.iso').exists(), (a / 'files' / 'bin-cdefghj.bin').exists()), (False, True))


class RestoreWithoutDeletedFilesTests(TransactionTestCase):
    """Real backups: a file added, backed up, deleted, backed up again; its time in the backups up; the first restored."""

    def test_a_restore_goes_without_a_file_taken_out_of_its_backup_and_says_so(self):
        Base.setUp(self)
        from inventory import downloads
        from inventory.models import Download

        from .test_public_links import upload
        hosting.save({'backup_deleted': '7'})
        kept = downloads.take(upload('Big image.iso', b'an image of a disk'), self.it)
        also = downloads.take(upload('Readme.txt', b'read me'), self.it)
        first = backups.take('manual')
        kept.delete()
        second = backups.take('manual')
        self.assertNotEqual(first, second)
        (one,) = backups.deleted()
        self.assertEqual((one['name'], one['filename'], one['backup']), (kept.file.name, 'Big image.iso', first))
        self.assertEqual(backups.prune(backups.folder(), timezone.now() + timedelta(days=6)), [])
        self.assertEqual(backups.prune(backups.folder(), timezone.now() + timedelta(days=8)), [(kept.file.name, len(b'an image of a disk'))])
        self.assertFalse((first / 'files' / kept.file.name).exists())
        with self.assertLogs('geneseeer', 'INFO') as logged:
            said = backups.restore(first)[1]
        self.assertIn('1 file deleted after this backup was taken was no longer kept in it (Settings → Backups → Deleted files), so it was restored without it: Big image.iso.', said)
        self.assertIn('so it was restored without it', ' '.join(logged.output))
        self.assertEqual(list(Download.objects.values_list('filename', flat=True)), ['Readme.txt'])
        self.assertTrue((hosting.DATA / 'files' / also.file.name).is_file())
