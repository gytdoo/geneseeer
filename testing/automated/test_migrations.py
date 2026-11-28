"""Where a database starts, and which databases this version reads. A new copy begins with the usual room types, the
two presets and the catalog's first mark. A database that took every step of the last beta (backups.LAST_BETA), its
tables as that beta made them, is recorded as 1.0's as it is brought up to date, backed up first, and nothing else in it
changes. One whose tables are otherwise, one that took only some of the betas' steps (an older beta's) and one with a
step this version does not know (a newer version's) are refused, as the server starts and as a backup. A restore that
cannot be made leaves everything as it was."""
import json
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

from config import VERSION
from inventory import backups

# What 1.0.0-beta.59's data took, as the copies that ran it record it (written out here, not taken from backups.BETA_STEPS:
# a step left out of that, or one too many, is found by these tests).
LAST_BETA = ['0001_initial', '0002_view_cones_and_photos', '0003_view_reach', '0004_view_spread', '0005_roles_and_labels', '0006_cable_kinds',
             '0007_room_types', '0008_cable_route_note', '0009_person_phone', '0010_room_open', '0011_web_interfaces', '0012_roles_and_downloads',
             '0013_files_by_role', '0014_staff_member_files', '0015_logins', '0016_permissions', '0017_upload_limits',
             '0001_start', '0002_no_status', '0003_own_accounts', '0004_one_file_name', '0005_racks_and_stacks',
             '0001_base', '0002_stacks', '0003_files_in_places', '0004_models', '0005_folder_tags', '0006_person_building',
             '0007_hidden_buildings', '0008_file_access', '0009_folder_access', '0010_account_approval', '0011_account_was']
OLDER = [LAST_BETA[:-1],                        # (1.0.0-beta.58's: all but 0011_account_was)
         LAST_BETA[:23],                        # (0001_base, and none after it)
         LAST_BETA[:22],                        # (the twenty-two alone, from before 0001_base)
         LAST_BETA[:16],                        # (a beta from the first weeks)
         [step for step in LAST_BETA if step != '0006_person_building']]          # (one missing: not the last beta's either)
NOW = [backups.FIRST]
NEWER = [backups.FIRST, '0002_from_later']
REFUSED_DATA = 'this data is from a version before 1.0.0-beta.59. Update it with 1.0.0-beta.59 first, then to 1.0.'
REFUSED_BACKUP = 'This backup is from a version before 1.0.0-beta.59. Restore it with 1.0.0-beta.59 first, then update to 1.0.'
UNLIKE = ("this data's tables are not what 1.0.0-beta.59 made, so it was not moved, and nothing was changed. To keep using it, "
          "put the program before this one back: its file is kept beside this one as geneseeer.previous.")
UNLIKE_BACKUP = "This backup's tables are not what 1.0.0-beta.59 made, so it cannot be restored."
# Tables that differ from the last beta's in a way of each kind: an index missing, one more, a column more.
OTHERWISE = ['drop index folder_in_parent', 'create index pinned_serial on inventory_device (serial)', 'alter table inventory_room add column wing varchar(20)']
MOVED = 'The data from 1.0.0-beta.59 now records the one database step 1.0 begins with (0001_version_1) in place of its 33. Nothing else was changed.'
# What Django's admin left in a copy that had it early on, as Django's steps for it made them: its log table, its
# indexes and its steps.
ADMIN = '''create table "django_admin_log" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "object_id" text NULL, "object_repr" varchar(200) NOT NULL,
    "action_flag" smallint unsigned NOT NULL CHECK ("action_flag" >= 0), "change_message" text NOT NULL,
    "content_type_id" integer NULL REFERENCES "django_content_type" ("id") DEFERRABLE INITIALLY DEFERRED,
    "user_id" integer NOT NULL REFERENCES "auth_user" ("id") DEFERRABLE INITIALLY DEFERRED, "action_time" datetime NOT NULL);
create index "django_admin_log_content_type_id_c4bce8eb" on "django_admin_log" ("content_type_id");
create index "django_admin_log_user_id_c564eba6" on "django_admin_log" ("user_id")'''
ADMIN_STEPS = ['0001_initial', '0002_logentry_remove_auto_add', '0003_logentry_add_action_flag_choices']
ADMIN_OBJECTS = ['django_admin_log', 'django_admin_log_content_type_id_c4bce8eb', 'django_admin_log_user_id_c564eba6']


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

    def test_the_first_step_makes_the_tables_the_last_betas_steps_made(self):
        """Pinned (written out here, as the program's own LAST_BETAS_TABLES could be changed with the step): the copies
        that ran the betas are recorded as having taken migrations/0001_version_1, so it must make their tables exactly.
        A change to the models is a step of its own after it, never in it. (And an index more is seen.)"""
        pinned = 'f0b0bb92b18f9bf05d3b54ff279aec5b9eea7f657759b3ca6c2acaee3cee8b11'
        connection.ensure_connection()
        self.assertEqual(backups.LAST_BETAS_TABLES, pinned)
        self.assertEqual(backups.tables_made(connection.connection), pinned, "migrations/0001_version_1 is the last beta's tables, as its data is "
                         'recorded as having taken it: change the models with a step of its own after it, never in it')
        with connection.cursor() as cursor:
            cursor.execute('create index pinned_serial on inventory_device (serial)')
        self.assertNotEqual(backups.tables_made(connection.connection), pinned)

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

    def test_the_first_step_is_1_0s_and_no_step_has_a_name_from_before(self):
        """(Nor takes the place of others: what came before 1.0 is backups.BETA_STEPS, and a step of that name would be
        taken for the betas'.)"""
        loader = MigrationLoader(None, ignore_no_migrations=True)
        ours = {name: step for (app, name), step in loader.disk_migrations.items() if app == 'inventory'}
        self.assertEqual(loader.graph.root_nodes('inventory'), [('inventory', backups.FIRST)])
        self.assertEqual([name for name, step in ours.items() if step.replaces], [])
        self.assertEqual(set(ours) & set(backups.BETA_STEPS), set())


class WhichVersionTests(TestCase):
    def said(self, steps):
        applied = {('inventory', name) for name in steps}
        return backups.unknown_steps(applied, MigrationLoader(None, ignore_no_migrations=True)), backups.older_beta(applied)

    def test_this_versions_steps_the_last_betas_an_older_betas_and_a_newer_versions(self):
        self.assertEqual(self.said(NOW), ([], False))
        self.assertEqual(self.said(LAST_BETA), ([], False))                 # (recorded as 1.0's as it is brought up to date)
        for steps in OLDER:
            self.assertEqual(self.said(steps), ([], True), steps[-1])
        self.assertEqual(self.said(NEWER), (['0002_from_later'], False))
        self.assertEqual(self.said(LAST_BETA + ['0012_from_later']), (['0012_from_later'], False))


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

    def test_the_last_betas_data_is_backed_up_then_recorded_as_1_0s_and_nothing_else_changes(self):
        self.took(LAST_BETA)
        before = self.everything()
        with self.assertLogs('geneseeer', 'INFO') as logged:
            taken, refused = self.started()
        self.assertIsNone(refused)
        self.assertEqual(taken, [('before-update', sorted(LAST_BETA))])        # (the backup holds the data as the last beta left it)
        self.assertEqual(self.steps(), NOW)
        self.assertEqual(self.everything(), before)
        self.assertEqual([record.getMessage() for record in logged.records], [
            f'Updating the data to version {VERSION}. The previous data is kept in the backup geneseeer-20261130-070000-before-update.', MOVED])

    def test_this_versions_own_data_starts_as_it_is(self):
        self.took(NOW)
        before = self.everything()
        self.assertEqual(self.started(), ([], None))
        self.assertEqual((self.steps(), self.everything()), (NOW, before))

    def test_an_older_betas_data_is_refused_and_nothing_is_changed(self):
        for steps in OLDER:
            self.took(steps)
            before = self.everything()
            self.assertEqual(self.started(), ([], REFUSED_DATA))
            self.assertEqual((self.steps(), self.everything()), (sorted(steps), before))

    def test_a_newer_versions_data_is_refused_and_nothing_is_changed(self):
        for steps in (NEWER, LAST_BETA + ['0012_from_later']):
            self.took(steps)
            before = self.everything()
            taken, refused = self.started()
            self.assertEqual(taken, [])
            self.assertIn('this data was last used by a newer version of Geneseeer', refused)
            self.assertEqual((self.steps(), self.everything()), (sorted(steps), before))

    def test_the_refusal_of_newer_data_names_the_command_that_rolls_it_back(self):
        """An older version put back after an update does not start on the data the newer one changed, so the Backups page
        cannot be reached: what it says names the command, and the backup the update took."""
        for name in ('geneseeer-20261120-030000-before-update', 'geneseeer-20261124-091500-before-update', 'geneseeer-20261125-030000'):
            (backups.folder() / name).mkdir()
            (backups.folder() / name / 'db.sqlite3').write_bytes(b'')
        self.addCleanup(lambda: [shutil.rmtree(found, ignore_errors=True) for found in backups.folder().glob('geneseeer-2026112*')])
        self.took(NEWER)
        _, refused = self.started()
        self.assertTrue(refused.endswith(' restore geneseeer-20261124-091500-before-update'), refused)         # the newest taken before an update

    def test_the_last_betas_data_with_tables_of_its_own_is_refused_and_nothing_is_changed(self):
        """Recorded as 1.0's, its tables would be taken for what 1.0's step makes, and nothing would ever make what they
        lack: it is not moved, nor backed up first, and the server says so."""
        self.took(LAST_BETA)
        with connection.cursor() as cursor:
            made = cursor.execute("select sql from sqlite_master where name = 'folder_in_parent'").fetchone()[0]
        for otherwise in OTHERWISE:
            with connection.cursor() as cursor:
                cursor.execute(otherwise)
            before, schema = self.everything(), backups.tables_made(connection.connection)
            self.assertEqual(self.started(), ([], UNLIKE), otherwise)
            self.assertEqual((self.steps(), self.everything(), backups.tables_made(connection.connection)), (sorted(LAST_BETA), before, schema))
            with self.assertRaisesMessage(ValueError, UNLIKE):              # (and the move itself checks)
                backups.moved()
            self.assertEqual(self.steps(), sorted(LAST_BETA))
            with connection.cursor() as cursor:                             # (put back for the next)
                cursor.execute(made if otherwise.startswith('drop') else 'drop index pinned_serial' if 'pinned' in otherwise else 'alter table inventory_room drop column wing')

    def admins_left(self, table=True, rows=0):
        """What Django's admin left in the data: its steps, and its log table (holding this many rows) unless not."""
        with connection.cursor() as cursor:
            for statement in ADMIN.split(';') if table else ():
                cursor.execute(statement)
            if rows:
                from django.contrib.auth import get_user_model
                cursor.execute("insert into django_admin_log (object_id, object_repr, action_flag, change_message, user_id, action_time) "
                               "values ('1', 'Northgate', 2, '', %s, '2026-09-01 10:00')", [get_user_model().objects.create_user('early').pk])
        self.recorder.migration_qs.bulk_create([self.recorder.Migration(app='admin', name=name) for name in ADMIN_STEPS])

    def admins(self):
        """What there is of Django's admin: its table and indexes, and its steps."""
        with connection.cursor() as cursor:
            there = sorted(name for (name,) in cursor.execute("select name from sqlite_master where tbl_name = 'django_admin_log'").fetchall())
        return there, sorted(name for app, name in self.recorder.applied_migrations() if app == 'admin')

    def test_the_move_takes_away_what_djangos_admin_left_where_it_holds_nothing(self):
        """(A copy had the admin in the betas' first weeks: an empty table, its two indexes and its three steps were left.)"""
        for table, said in ((True, 'an empty table and 3 steps'), (False, '3 steps')):
            self.took(LAST_BETA)
            before = self.everything()
            self.admins_left(table)
            with self.assertLogs('geneseeer', 'INFO') as logged:
                taken, refused = self.started()
            self.assertEqual((taken, refused, self.steps(), self.admins()), ([('before-update', sorted(LAST_BETA))], None, NOW, ([], [])))
            self.assertEqual(self.everything(), before)
            self.assertEqual(logged.records[-1].getMessage(), MOVED.replace(' Nothing else', f" What Django's admin left in it, unused ({said}), is gone. Nothing else"))

    def test_the_move_leaves_what_djangos_admin_left_where_its_table_holds_anything(self):
        self.took(LAST_BETA)
        self.admins_left(rows=1)
        before = self.everything()
        with self.assertLogs('geneseeer', 'INFO') as logged:
            self.assertEqual(self.started()[1], None)
        self.assertEqual((self.steps(), self.admins()), (NOW, (ADMIN_OBJECTS, ADMIN_STEPS)))
        self.assertEqual(self.everything(), before)
        self.assertEqual(logged.records[-1].getMessage(), MOVED)

    def test_djangos_migrate_from_source_does_what_the_start_does_first(self):
        """`geneseeer manage migrate` (from source) refuses what the start refuses, and backs up and moves the last
        beta's data, before Django's migrate runs: on that data, Django's alone would stop at a table that is there."""
        from config import cli
        ran = []
        taken = []

        def take(why):
            taken.append((why, self.steps()))
            return SimpleNamespace(name=f'geneseeer-20261130-070000-{why}')
        for steps, refused in ((LAST_BETA, None), (OLDER[0], REFUSED_DATA), (NEWER, 'this data was last used by a newer version of Geneseeer')):
            self.took(steps)
            ran.clear()
            taken.clear()
            with mock.patch('inventory.backups.take', side_effect=take), mock.patch('config.cli.fail', side_effect=SystemExit) as fail, \
                    mock.patch('django.core.management.execute_from_command_line', side_effect=lambda argv: ran.append((argv, self.steps()))):
                try:
                    cli.manage(['migrate'])
                except SystemExit:
                    pass
            if refused:
                self.assertTrue(fail.call_args[0][0].startswith(refused), fail.call_args[0][0])
                self.assertEqual((taken, ran, self.steps()), ([], [], sorted(steps)))
            else:
                self.assertEqual((taken, ran), ([('before-update', sorted(LAST_BETA))], [(['geneseeer', 'migrate'], NOW)]))

    def test_the_last_betas_steps_are_recorded_as_one_whole_or_not_at_all(self):
        self.took(LAST_BETA)
        with mock.patch.object(MigrationRecorder, 'record_applied', side_effect=sqlite3.OperationalError('disk I/O error')):
            with self.assertRaises(sqlite3.OperationalError):
                backups.moved()
        self.assertEqual(self.steps(), sorted(LAST_BETA))


class BackupCheckTests(TransactionTestCase):
    """What a restore makes of the steps a backup's database took (backups.check). (Its databases are copies of the
    test one, which can be copied only outside a transaction: SQLite waits for one to end.)"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_this_versions_and_the_last_betas_are_taken_and_the_others_refused(self):
        backups.check(database_like_this_one(self.folder / 'now') / 'db.sqlite3')
        backups.check(database_like_this_one(self.folder / 'last-beta', LAST_BETA) / 'db.sqlite3')
        for n, steps in enumerate(OLDER):
            with self.assertRaisesMessage(ValueError, REFUSED_BACKUP):
                backups.check(database_like_this_one(self.folder / f'older-{n}', steps) / 'db.sqlite3')
        for name, steps in (('later', NEWER), ('beta-and-later', LAST_BETA + ['0012_from_later'])):
            with self.assertRaisesMessage(ValueError, 'This backup is from a newer version of Geneseeer than this one. Update first, then restore it.'):
                backups.check(database_like_this_one(self.folder / name, steps) / 'db.sqlite3')
        with self.assertRaisesRegex(ValueError, 'not from Geneseeer'):
            backups.check(database_like_this_one(self.folder / 'none', []) / 'db.sqlite3')
        for n, otherwise in enumerate(OTHERWISE):            # (the last beta's by its steps, with tables of its own)
            folder = database_like_this_one(self.folder / f'otherwise-{n}', LAST_BETA)
            with sqlite3.connect(folder / 'db.sqlite3') as db:
                db.execute(otherwise)
            db.close()
            with self.assertRaisesMessage(ValueError, UNLIKE_BACKUP):
                backups.check(folder / 'db.sqlite3')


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

    def test_a_backup_of_the_last_betas_data_is_restored_and_recorded_as_1_0s(self):
        """Once its database is in place, as the server's start records it (StartingTests); the backup itself stays as it
        was, which the last beta can restore."""
        backup = self.backup_of('Then')
        took_in(backup / 'db.sqlite3', LAST_BETA)
        with self.assertLogs('geneseeer', 'INFO') as logged:
            backups.restore(backup)
        self.assertEqual(self.buildings(), ['Then'])
        self.assertEqual(sorted(name for app, name in MigrationRecorder(connection).applied_migrations() if app == 'inventory'), NOW)
        self.assertEqual(steps_in(backup / 'db.sqlite3'), sorted(LAST_BETA))
        self.assertIn(MOVED, [record.getMessage() for record in logged.records])

    def test_a_backup_from_before_the_last_beta_is_refused_and_nothing_changes(self):
        backup = self.backup_of('Old')
        took_in(backup / 'db.sqlite3', OLDER[0])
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
        """A restore with its settings leaves how backups are kept as it is: put back, a smaller "Scheduled backups
        kept" would delete the scheduled backups taken since, then and there."""
        self.hosting.save({'backup_keep': 2})
        old = backups.take('manual')                    # its settings: keep 2
        self.hosting.save({'backup_keep': 30})
        for _ in range(6):
            backups.take('')                            # six scheduled ones since
        scheduled = lambda: [b for b in backups.backups_in(backups.folder()) if not backups.NAME.match(b.name).group(1)]
        self.assertEqual(len(scheduled()), 6)
        backups.restore(old, server=True)
        self.assertEqual(len(scheduled()), 6)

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
        self.hosting.save({'backup_keep': 7})
        taken = backups.take('manual')
        self.assertEqual(json.loads((taken / 'hosting.json').read_text())['backup_keep'], 7)
