"""Where a database starts, and which databases this version reads. A new copy begins with the usual room types, the
two presets and the catalog's first mark, and its first step makes the tables every copy since 1.0 has. Data with a step
this version does not know (a newer version's, or a test version's from before 1.0) is refused, as the server starts and
as a backup, and nothing is changed; data with a step to take is backed up first. A restore that cannot be made leaves
everything as it was."""
import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.core.management import call_command
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase, TransactionTestCase, override_settings

from inventory import backups

FIRST = '0001_version_1'
NOW = [FIRST]
NEWER = [FIRST, '0002_from_later']
BETA = ['0001_base', '0002_stacks', '0003_files_in_places']             # (as a test version before 1.0 recorded its steps)
REFUSED_DATA = 'this data was last used by a version of Geneseeer this one cannot read (a newer one, or a test version from before 1.0).'
REFUSED_BACKUP = ('This backup is from a version of Geneseeer this one cannot read: a newer one (update first, then restore it), '
                  'or a test version from before 1.0.')


def steps_in(database):
    """The inventory steps a database file says it took, in order of name."""
    db = sqlite3.connect(database)
    try:
        return sorted(name for (name,) in db.execute("select name from django_migrations where app = 'inventory'"))
    finally:
        db.close()


def took_in(database, steps):
    """A database file made to say it took these inventory steps, and no others."""
    with sqlite3.connect(database) as db:
        db.execute("delete from django_migrations where app = 'inventory'")
        db.executemany("insert into django_migrations (app, name, applied) values ('inventory', ?, '2026-11-26 22:45')", [(name,) for name in steps])
    db.close()


def database_like_this_one(folder, steps=None):
    """A copy of the test database in a folder of its own, as a backup holds it: db.sqlite3, with the inventory steps
    it says it took replaced by these, if given."""
    connection.ensure_connection()
    folder.mkdir(parents=True, exist_ok=True)
    out = sqlite3.connect(folder / 'db.sqlite3')
    connection.connection.backup(out)
    out.close()
    if steps is not None:
        took_in(folder / 'db.sqlite3', steps)
    return folder


def _parts(body):
    """A table's column definitions and constraints, as its CREATE TABLE lists them (split at the commas between them),
    in an order of their own."""
    found, depth, now, quote = [], 0, '', None
    for c in body:
        if quote:
            quote = None if c == quote else quote
        elif c in '"\'`[':
            quote = ']' if c == '[' else c
        elif c in '()':
            depth += 1 if c == '(' else -1
        elif c == ',' and not depth:
            found.append(now)
            now = ''
            continue
        now += c
    return sorted(' '.join(part.split()) for part in found + [now] if part.strip())


def tables_made(db):
    """The inventory's tables and indexes as SQLite keeps them, summed up as one SHA-256: each table's columns and
    constraints in an order of their own (a copy's columns stand in the order its steps added them), and each index as it
    was made. (Django's own tables are left out: their steps are Django's.)"""
    tables, indexes = {}, []
    for kind, name, sql in db.execute("select type, name, sql from sqlite_master where tbl_name like 'inventory%' and name not like 'sqlite_%'").fetchall():
        made = re.match(r'(?is)\s*create\s+table\s+\S+\s*\((.*)\)\s*$', sql or '') if kind == 'table' else None
        if made:
            tables[name] = _parts(made.group(1))
        else:
            indexes.append(' '.join((sql or f'{kind} {name}').split()))
    return hashlib.sha256(json.dumps({'tables': tables, 'indexes': sorted(indexes)}, sort_keys=True).encode()).hexdigest()


class StartTests(TestCase):
    def test_a_new_copy_begins_with_the_usual_room_types_the_presets_and_the_catalogs_mark(self):
        from inventory.models import CatalogVersion, Role, RoomType
        self.assertEqual(list(RoomType.objects.values_list('key', flat=True)),
                         ['classroom', 'office', 'common', 'hallway', 'restroom', 'utility', 'closet', 'exit', 'outdoor', 'other'])
        for key, values in Role.DEFAULTS.items():          # (the step's own copy of them is what Reset to default puts back)
            role = Role.objects.get(key=key)
            self.assertEqual({field: getattr(role, field) for field in values}, values)
        self.assertEqual(Role.objects.count(), 2)
        self.assertEqual(len(CatalogVersion.objects.get(pk=1).mark), 16)

    def test_the_first_step_makes_the_tables_every_copy_since_1_0_has(self):
        """Pinned: every copy since 1.0 recorded migrations/0001_version_1 as taken, so it must go on making exactly
        those tables. A change to the models is a step of its own after it, never in it. (And an index more is seen.)"""
        pinned = 'f0b0bb92b18f9bf05d3b54ff279aec5b9eea7f657759b3ca6c2acaee3cee8b11'
        connection.ensure_connection()
        self.assertEqual(tables_made(connection.connection), pinned, 'migrations/0001_version_1 is what every copy since 1.0 took: '
                         'change the models with a step of its own after it, never in it')
        with connection.cursor() as cursor:
            cursor.execute('create index pinned_serial on inventory_device (serial)')
        self.assertNotEqual(tables_made(connection.connection), pinned)

    def test_the_steps_make_the_database_the_models_describe(self):
        try:
            call_command('makemigrations', 'inventory', check=True, dry_run=True, verbosity=0)
        except SystemExit as e:
            self.fail(f'the models have changes no step makes ({e})')

    def test_the_schema_is_untrusted_wherever_this_sqlite_makes_the_tables_so(self):
        """trusted_schema off for every connection, but where SQLite takes the check Django writes for a JSON field for a
        function that may change something, and would make none of the tables (Debian 12's, from the source): this
        database was made with the setting as it stands."""
        from config import settings
        with connection.cursor() as cursor:
            cursor.execute('PRAGMA trusted_schema')
            self.assertEqual(cursor.fetchone()[0], 0 if settings.untrusted_schema() else 1)

        class AsDebian12s:
            def execute(self, sql):
                if 'JSON_VALID' in sql:
                    raise sqlite3.OperationalError('unsafe use of JSON_VALID()')

            def close(self):
                pass
        with mock.patch('sqlite3.connect', return_value=AsDebian12s()):
            self.assertFalse(settings.untrusted_schema())

    def test_the_first_step_is_1_0s_and_replaces_none(self):
        loader = MigrationLoader(None, ignore_no_migrations=True)
        ours = {name: step for (app, name), step in loader.disk_migrations.items() if app == 'inventory'}
        self.assertEqual(loader.graph.root_nodes('inventory'), [('inventory', FIRST)])
        self.assertEqual([name for name, step in ours.items() if step.replaces], [])


class WhichVersionTests(TestCase):
    def test_this_versions_steps_are_known_and_a_newer_versions_and_a_betas_are_not(self):
        said = lambda steps: backups.unknown_steps({('inventory', name) for name in steps}, MigrationLoader(None, ignore_no_migrations=True))
        self.assertEqual(said(NOW), [])
        self.assertEqual(said(NEWER), ['0002_from_later'])
        self.assertEqual(sorted(said(BETA)), sorted(BETA))


class StartingTests(TestCase):
    """What the server makes of the steps its data took as it starts (cli.bring_up_to_date), with the test database's
    own record of them set to each (and put back as it was by each test's end)."""

    def setUp(self):
        from inventory.models import Building, DeviceType, Product
        # (A copy in use: nothing is added to it as it is brought up to date.)
        DeviceType.objects.create(name='Access Point')
        Product.objects.create(maker='Aruba', name='AP-635')
        Building.objects.create(name='Northgate')
        self.recorder = MigrationRecorder(connection)

    def took(self, steps):
        self.recorder.migration_qs.filter(app='inventory').delete()
        self.recorder.migration_qs.bulk_create([self.recorder.Migration(app='inventory', name=name) for name in steps])

    def steps(self):
        return sorted(name for app, name in self.recorder.applied_migrations() if app == 'inventory')

    def everything(self):
        """Every row of every table, as it stands, but for the record of the inventory's steps."""
        with connection.cursor() as c:
            tables = sorted(connection.introspection.table_names(c))
            rows = {t: sorted(map(repr, c.execute(f'select * from "{t}"').fetchall())) for t in tables if t != 'django_migrations'}
            rows['django_migrations'] = sorted(map(repr, c.execute("select id, app, name, applied from django_migrations where app != 'inventory'").fetchall()))
        return rows

    def started(self):
        """The data brought up to date as the server starts it: [(why, the steps the data had taken)] for each backup
        taken, and what the server said as it refused to start, if it did."""
        from config import cli
        taken = []

        def take(why):
            taken.append((why, self.steps()))
            return SimpleNamespace(name=f'geneseeer-20261130-070000-{why}')
        with mock.patch('inventory.backups.take', side_effect=take), mock.patch('config.cli.os.chmod'), \
                mock.patch('config.cli.fail', side_effect=SystemExit) as fail:
            try:
                cli.bring_up_to_date()
            except SystemExit:
                self.assertEqual(fail.call_args[0][1], cli.CANNOT_START)
                return taken, fail.call_args[0][0]
        return taken, None

    def test_this_versions_own_data_starts_as_it_is(self):
        self.took(NOW)
        before = self.everything()
        self.assertEqual(self.started(), ([], None))
        self.assertEqual((self.steps(), self.everything()), (NOW, before))

    def test_a_newer_versions_data_and_a_betas_are_refused_and_nothing_is_changed(self):
        for steps in (NEWER, BETA, BETA + NOW):
            self.took(steps)
            before = self.everything()
            taken, refused = self.started()
            self.assertEqual(taken, [])
            self.assertTrue(refused.startswith(REFUSED_DATA), refused)
            self.assertEqual((self.steps(), self.everything()), (sorted(steps), before))

    def test_the_refusal_names_the_command_that_rolls_it_back(self):
        """An older version put back after an update does not start on the data the newer one changed, so the Backups page
        cannot be reached: what it says names the command, and the backup the update took."""
        for name in ('geneseeer-20261120-030000-before-update', 'geneseeer-20261124-091500-before-update', 'geneseeer-20261125-030000'):
            (backups.folder() / name).mkdir()
            (backups.folder() / name / 'db.sqlite3').write_bytes(b'')
        self.addCleanup(lambda: [shutil.rmtree(found, ignore_errors=True) for found in backups.folder().glob('geneseeer-2026112*')])
        self.took(NEWER)
        _, refused = self.started()
        self.assertTrue(refused.endswith(' restore geneseeer-20261124-091500-before-update'), refused)         # the newest taken before an update

    def test_djangos_migrate_from_source_does_what_the_start_does_first(self):
        """`geneseeer manage migrate` (from source) refuses what the start refuses, and backs up data with a step to take,
        before Django's migrate runs."""
        from config import cli
        ran = []
        taken = []

        def take(why):
            taken.append((why, self.steps()))
            return SimpleNamespace(name=f'geneseeer-20261130-070000-{why}')
        for steps, refused in ((NOW, None), ([], None), (NEWER, REFUSED_DATA), (BETA, REFUSED_DATA)):
            self.took(steps)
            ran.clear()
            taken.clear()
            with mock.patch('inventory.backups.take', side_effect=take), mock.patch('config.cli.fail', side_effect=SystemExit) as fail, \
                    mock.patch('django.core.management.execute_from_command_line', side_effect=lambda argv: ran.append((argv, self.steps()))), \
                    self.assertNoLogs('geneseeer', 'WARNING'):
                try:
                    cli.manage(['migrate'])
                except SystemExit:
                    pass
            if refused:
                self.assertTrue(fail.call_args[0][0].startswith(refused), fail.call_args[0][0])
                self.assertEqual((taken, ran, self.steps()), ([], [], sorted(steps)))
            elif steps:                 # (nothing to take: nothing backed up)
                self.assertEqual((taken, ran), ([], [(['geneseeer', 'migrate'], NOW)]))
            else:                       # (a step to take: the data is backed up first, as it stands)
                self.assertEqual((taken, ran), ([('before-update', [])], [(['geneseeer', 'migrate'], [])]))


class BackupCheckTests(TransactionTestCase):
    """What a restore makes of the steps a backup's database took (backups.check). (Its databases are copies of the
    test one, which can be copied only outside a transaction: SQLite waits for one to end.)"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_this_versions_is_taken_and_a_newer_versions_and_a_betas_refused(self):
        backups.check(database_like_this_one(self.folder / 'now') / 'db.sqlite3')
        for name, steps in (('later', NEWER), ('beta', BETA)):
            with self.assertRaisesMessage(ValueError, REFUSED_BACKUP):
                backups.check(database_like_this_one(self.folder / name, steps) / 'db.sqlite3')
        with self.assertRaisesRegex(ValueError, 'not from Geneseeer'):
            backups.check(database_like_this_one(self.folder / 'none', []) / 'db.sqlite3')


class Scratch(TransactionTestCase):
    """Its own data folder and pictures folder, as base.Base gives, without Base's rows."""

    def setUp(self):
        from config import hosting
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, hosting, 'DATA', hosting.DATA)
        hosting.DATA = Path(folder.name)
        media = override_settings(MEDIA_ROOT=Path(folder.name) / 'media')
        media.enable()
        self.addCleanup(media.disable)
        self.hosting = hosting

    def current(self):
        """The copy as it now stands: one building, "Current", and its admin."""
        from django.contrib.auth import get_user_model
        from inventory.models import Building
        Building.objects.all().delete()
        get_user_model().objects.all().delete()
        Building.objects.create(name='Current')
        get_user_model().objects.create_user('it', password='x', is_staff=True)

    def buildings(self):
        from inventory.models import Building
        return list(Building.objects.values_list('name', flat=True))


class RestoreTests(Scratch):
    def backup_of(self, name):
        """A backup of a copy whose one building is called name, taken as the app takes one; the copy is then "Current"."""
        from inventory.models import Building
        Building.objects.all().delete()
        Building.objects.create(name=name)
        taken = backups.take('manual')
        self.current()
        return taken

    def test_a_backup_is_restored_and_can_be_undone(self):
        backup = self.backup_of('Then')
        safety = backups.restore(backup)[0]
        self.assertEqual(self.buildings(), ['Then'])
        backups.restore(safety)
        self.assertEqual(self.buildings(), ['Current'])

    def test_a_backup_from_a_beta_or_a_newer_version_is_refused_and_nothing_changes(self):
        backup = self.backup_of('Old')
        took_in(backup / 'db.sqlite3', BETA)
        with self.assertRaisesMessage(ValueError, REFUSED_BACKUP):
            backups.restore(backup)
        with self.assertRaisesMessage(ValueError, REFUSED_BACKUP):              # (nor taken in, sent from elsewhere)
            backups.take_in(iter([(backup / 'db.sqlite3').read_bytes()]))
        self.assertEqual(self.buildings(), ['Current'])
        self.assertEqual([found.name for found in backups.backups_in(backups.folder())], [backup.name])          # (nothing kept of it, nor taken before)

    def test_a_backup_folder_given_under_another_name_is_restored(self):
        """As `geneseeer restore FOLDER` takes one: a backup's folder copied somewhere under a name of its own. It is then
        a backup from elsewhere, not this server's own, whatever its seal says (a seal is made for its backup's name)."""
        import argparse
        import io
        from contextlib import redirect_stdout
        from config import cli
        backup = self.backup_of('Then')
        renamed = Path(tempfile.mkdtemp(prefix='mig-renamed-')) / 'carried'
        self.addCleanup(shutil.rmtree, renamed.parent, ignore_errors=True)
        shutil.copytree(backup, renamed)
        self.assertFalse(backups.ours(renamed))
        with redirect_stdout(io.StringIO()) as said:
            cli.restore(argparse.Namespace(file=str(renamed), with_settings=False))
        self.assertEqual(self.buildings(), ['Then'])
        self.assertTrue(said.getvalue().startswith('Restored carried. The previous data was saved as geneseeer-'), said.getvalue())

    def test_a_restore_whose_update_fails_midway_changes_nothing(self):
        backup = self.backup_of('Then')
        with mock.patch('inventory.backups.call_command', side_effect=RuntimeError('the disk filled up')):
            with self.assertRaisesRegex(ValueError, 'Nothing was changed'):
                backups.restore(backup)
        self.assertEqual(self.buildings(), ['Current'])
        from django.contrib.auth import get_user_model
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['it'])

    def test_a_restore_that_could_not_back_up_first_and_then_fails_says_so(self):
        """Where the data as it stood could not be backed up first because it cannot be read (it fails its own check),
        nor set aside (under the tests it is kept in memory, and is no file to move), and the restore then fails while
        bringing the backup up to date, the backup is left in place of the data: the page says so, and not "Nothing was
        changed". (Data that can be read is never restored over without a backup: test_server.BackupTests.)"""
        backup = self.backup_of('Then')
        with mock.patch('inventory.backups.take', side_effect=sqlite3.DatabaseError('database disk image is malformed')), \
                mock.patch('inventory.backups.damaged', return_value='database disk image is malformed'), \
                mock.patch('inventory.backups.call_command', side_effect=RuntimeError('the disk filled up')), self.assertLogs('geneseeer', 'ERROR'):
            with self.assertRaises(ValueError) as said:
                backups.restore(backup)
        intact = self.buildings() == ['Current']
        self.assertFalse(not intact and 'Nothing was changed' in str(said.exception), 'the data was replaced, and the page says nothing was changed')
        self.assertIn('Restore another backup', str(said.exception))

    def test_restoring_with_settings_does_not_throw_away_the_backups_taken_since(self):
        """A restore with its settings leaves how backups are kept as it is: put back, a shorter History would delete
        the backups taken since, then and there."""
        self.hosting.save({'backup_history': '3m'})
        old = backups.take('manual')                    # its settings: a history of 3 months
        self.hosting.save({'backup_history': '5y'})
        from inventory.models import Building
        for n in range(6):
            Building.objects.create(name=f'Wing {n}')    # (a backup is taken only where something has changed)
            backups.take('')                            # six scheduled ones since
        scheduled = lambda: [b for b in backups.backups_in(backups.folder()) if not backups.NAME.match(b.name).group(1)]
        self.assertEqual(len(scheduled()), 6)
        backups.restore(old, server=True)
        self.assertEqual((len(scheduled()), self.hosting.load()['backup_history']), (6, '5y'))

    def test_restoring_with_settings_keeps_the_backup_places_added_since(self):
        """And where backups go: a location added since (another disk, a share) is not dropped without a word."""
        old = backups.take('manual')                    # no other location then
        place = Path(tempfile.mkdtemp(prefix='mig-place-'))
        self.addCleanup(shutil.rmtree, place, ignore_errors=True)
        backups.set_up(place)
        self.hosting.save({'backup_places': [str(place)]})
        backups.restore(old, server=True)
        self.assertEqual(self.hosting.load()['backup_places'], [str(place)])

    def test_the_settings_a_backup_keeps_are_the_settings_file_as_it_stands(self):
        self.hosting.save({'backup_history': '2y'})
        taken = backups.take('manual')
        self.assertEqual(json.loads((taken / 'hosting.json').read_text())['backup_history'], '2y')
