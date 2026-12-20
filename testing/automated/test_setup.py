"""A new copy: nobody can log in, and its first admin account is made with the setup link, or a backup restored there."""
import contextlib
import fcntl
import io
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, SimpleTestCase, TransactionTestCase, override_settings

from config import cli, hosting, web
from inventory.models import Building, Download
from .base import Base

User = get_user_model()


class NewCopyTests(Base):
    def setUp(self):
        super().setUp()
        User.objects.all().delete()                 # as it is before anyone has been let in
        Building.objects.all().delete()
        with mock.patch.object(cli, 'bring_up_to_date'):
            self.word = cli.first_run()
        self.link = f'/welcome/{self.word}/'

    def test_a_new_copy_waits_with_a_link_that_only_its_own_files_hold(self):
        self.assertGreaterEqual(len(self.word), 30)
        self.assertEqual((hosting.awaiting_setup(), hosting.setup_file().stat().st_mode & 0o777), (self.word, 0o600))
        with mock.patch.object(cli, 'bring_up_to_date'):
            self.assertEqual(cli.first_run(), self.word)                # started again before it was used: the same link
        # The login page says what to do, without saying the link; guessing at it gets nowhere.
        page = self.client.get('/accounts/login/')
        self.assertContains(page, 'has not been set up yet')
        self.assertNotContains(page, self.word)
        for guess in ('/welcome/x/', f'/welcome/{self.word[:-1]}/', f'/welcome/{self.word}x/'):
            self.assertContains(self.client.get(guess), 'This setup link is not valid', status_code=404)
            self.assertContains(self.client.post(guess, {'username': 'me', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'}), 'This setup link is not valid', status_code=404)
        self.assertFalse(User.objects.exists())

    def test_the_link_makes_the_first_admin_and_lets_them_in(self):
        page = self.client.get(self.link)
        self.assertContains(page, 'Create the admin account')
        self.assertContains(page, 'name="username" value="admin"')
        for wrong, why in (({'password1': 'short', 'password2': 'short'}, 'too short'), ({'password1': 'a-long-enough-one', 'password2': 'another-long-one'}, 'did not match'),
                           ({'username': 'guest', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'}, 'already taken'),
                           ({'username': 'two words', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'}, 'valid username'),
                           ({'password1': '12345', 'password2': '12345'}, 'at least 6 characters')):          # (six or more, and nothing else is asked of one)
            refused = self.client.post(self.link, {'username': 'avery', **wrong})
            self.assertContains(refused, why)
            self.assertFalse(User.objects.exists())
        with self.assertLogs('geneseeer', 'INFO') as said:
            made = self.client.post(self.link, {'username': 'avery', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'})
        self.assertRedirects(made, '/')
        me = User.objects.get()
        self.assertEqual((me.username, me.is_staff, me.is_superuser, me.check_password('a-long-enough-one')), ('avery', True, True, True))
        self.assertIn('The first admin account, "avery", was created with the setup link', '\n'.join(said.output))
        # In, on a copy with nothing in it: the map says where to begin.
        self.assertEqual(self.client.get('/').context['config']['floors'], [])
        self.assertEqual(self.client.get('/settings/buildings/').status_code, 200)
        # The link has done its work: it leads nowhere now, for anyone.
        self.assertEqual((hosting.awaiting_setup(), hosting.setup_file().exists()), ('', False))
        self.client.logout()
        self.assertContains(self.client.get(self.link), 'already set up', status_code=404)
        again = self.client.post(self.link, {'username': 'intruder', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'})
        self.assertEqual((again.status_code, User.objects.count()), (404, 1))
        self.assertNotContains(self.client.get('/accounts/login/'), 'has not been set up yet')

    def test_an_admin_made_with_the_command_ends_it_too(self):
        with mock.patch.object(cli.getpass, 'getpass', lambda prompt: 'a-long-enough-one'), mock.patch.object(cli, 'record'), mock.patch('builtins.print'):
            cli.set_login('viewer', False)
            self.assertEqual(hosting.awaiting_setup(), self.word)       # (a staff login is nobody who can set it up)
            cli.set_login('boss', True)
        self.assertEqual(hosting.awaiting_setup(), '')
        self.assertContains(self.client.get(self.link), 'already set up', status_code=404)
        # A link left over from before (a copy restored from a backup, say) is cleared away when the server starts.
        hosting.begin_setup()
        with mock.patch.object(cli, 'bring_up_to_date'):
            self.assertEqual(cli.first_run(), '')
        self.assertFalse(hosting.setup_file().exists())

    def test_leaving_the_password_prompt_changes_nothing(self):
        def gone(prompt):
            raise EOFError
        with mock.patch.object(cli.getpass, 'getpass', gone), mock.patch('builtins.print'), self.assertRaises(SystemExit):
            cli.set_login('boss', True)
        self.assertFalse(User.objects.exists())

    def test_the_tray_icon_leads_to_setup_until_it_is_done(self):
        from config import tray
        icon = tray.Tray.__new__(tray.Tray)             # (no desktop to talk to here: only what it would say)
        icon.name, icon.problem = 'Geneseeer', ''
        with mock.patch.object(tray.Tray, 'info', lambda self: {'pid': 1, 'port': 8000}):
            self.assertEqual(icon.to_open(), f'http://localhost:8000/welcome/{self.word}/')
            self.assertIn('Set up Geneseeer…', [entry[1] for entry in icon.entries()])
            hosting.end_setup()
            self.assertEqual(icon.to_open(), 'http://localhost:8000/')
            self.assertIn('Open map', [entry[1] for entry in icon.entries()])

    def test_a_copy_that_loses_its_admins_while_running_is_given_a_link(self):
        """A backup from before the copy was set up, put back: nobody can log in, and the link it had is spent."""
        self.client.post(self.link, {'username': 'avery', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'})
        self.client.logout()
        User.objects.all().delete()
        self.assertEqual(hosting.awaiting_setup(), '')
        with self.assertLogs(hosting.SETUP_LOG, 'INFO') as said:
            self.assertContains(self.client.get('/accounts/login/'), 'has not been set up yet')
        word = hosting.awaiting_setup()
        self.assertTrue(word and word != self.word and f'/welcome/{word}/' in said.output[0])
        self.assertNotContains(self.client.get('/accounts/login/'), word)           # (asked again: the same link, and still not on the page)
        self.assertEqual(hosting.awaiting_setup(), word)
        self.assertContains(self.client.get(f'/welcome/{word}/'), 'Create the admin account')

    def test_a_name_is_kept_as_the_login_page_will_read_it(self):
        """Letters that look alike are one letter to the login page (it reads names in one normal form): an
        account made under another form of its name could never be logged in to again."""
        made = self.client.post(self.link, {'username': 'o\ufb03ce', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'})       # "office", with the ffi as one letter
        self.assertRedirects(made, '/')
        self.assertEqual(User.objects.get().username, 'office')
        self.client.logout()
        self.assertRedirects(self.client.post('/accounts/login/', {'username': 'o\ufb03ce', 'password': 'a-long-enough-one'}), '/')
        added = self.client.post('/settings/', {'newlogin-username': 'bo\uff53s', 'newlogin-password1': 'another-long-one',
                                                       'newlogin-password2': 'another-long-one', 'confirm-password': 'a-long-enough-one'}, headers={'X-Requested-With': 'fetch'})
        self.assertEqual((added.json()['ok'], User.objects.filter(username='boss').exists()), (True, True))

    def test_a_service_does_not_say_the_link_to_the_journal(self):
        import io
        import logging
        record = logging.LogRecord(hosting.SETUP_LOG, logging.INFO, '', 0, 'To set it up, open this link in a browser: %s', ('http://localhost/welcome/the-word/',), None)
        journal = cli.Console(io.StringIO())
        self.assertEqual((journal.format(record).count('the-word'), 'geneseeer.log' in journal.format(record)), (0, True))
        terminal = io.StringIO()
        terminal.isatty = lambda: True
        self.assertIn('the-word', cli.Console(terminal).format(record))
        self.assertIn('the-word', record.getMessage())                  # (and the file's own handler is given it whole)


    def test_the_data_folder_says_what_is_in_it(self):
        note = hosting.DATA / 'README.txt'
        self.assertFalse(note.exists())
        hosting.note_folder()
        said = note.read_text()
        for named in ('db.sqlite3', 'media/', 'backups/', 'backup.json', 'backups/.lock', 'hosting.json', 'map file', 'restore a backup on its setup page'):
            self.assertIn(named, said)
        note.write_text('Something else')            # whatever was there, the next start says it as this version does
        hosting.note_folder()
        self.assertEqual(note.read_text(), said)


THEIR_LOG = '2026-11-20 08:00:00 [login] Logged in: it (Admin) from 10.0.0.2\n2026-11-20 08:05:00 [change] it changed the room 22\n'
THEIR_DOWNLOADS = '2026-11-20 08:02:00 [download] it downloaded "driver.exe" (General)\n'
OUR_LOG = '2026-11-21 09:00:00 [server] Geneseeer is running. http://localhost:8000/\n'


class RestoreOnSetupTests(TransactionTestCase):
    """A new copy restored from a backup on its setup page, in place of making its first admin: an installation moved
    here from another server, by browser. Taken in as Settings → Backups' Upload takes one, and restored at once (the same
    checks, the data here backed up first, never its server settings, the same size), and guarded as the page's own
    form is: by its link alone, while there is no admin. (A restore cannot be made inside a test's transaction.)"""

    def setUp(self):
        Base.setUp(self)
        from inventory import backups, downloads
        self.backups = backups
        # Another copy's backup, as its Settings → Backups downloads it: its building, its admin "it" (password x), a file
        # in Downloads (more than a form's worth: a backup always is), its name and policy, and its logs.
        self.driver_bytes = os.urandom(1_200_000)
        self.driver = downloads.take(SimpleUploadedFile('driver.exe', self.driver_bytes), self.it)
        hosting.save({'site_name': 'Moved School', 'throttle_tries': 9, 'backup_left_out': []})
        (hosting.DATA / 'geneseeer.log').write_text(THEIR_LOG)
        (hosting.DATA / 'downloads.log').write_text(THEIR_DOWNLOADS)
        taken = backups.take('manual')
        with backups.as_one_file(taken) as out:
            self.zipped = out.read()
        shutil.rmtree(taken)
        self.assertGreater(len(self.zipped), 1024 * 1024)
        # This copy: new, with nothing and nobody in it, its own settings and log, waiting for its setup link.
        get_user_model().objects.all().delete()
        Building.objects.all().delete()
        Download.objects.all().delete()
        for left in ('files', 'backups'):
            shutil.rmtree(hosting.DATA / left)
        for left in ('hosting.json', 'downloads.log'):
            (hosting.DATA / left).unlink()
        (hosting.DATA / 'geneseeer.log').write_text(OUR_LOG)
        with mock.patch.object(cli, 'bring_up_to_date'):
            self.word = cli.first_run()
        self.link = f'/welcome/{self.word}/'

    def restore(self, backup=None, link=None, **more):
        """A backup sent with the setup page's restore, as its form sends it: this other copy's, or the one given."""
        return self.client.post(link or self.link, {'step': 'restore', 'backup': SimpleUploadedFile('theirs.zip', self.zipped if backup is None else backup)}, **more)

    def changed(self, *sql, settings=None, without=()):
        """The other copy's backup, changed: its database by the SQL given, its settings by those given, files left out."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(self.zipped)) as z:
            z.extractall(folder)
        db = sqlite3.connect(folder / 'db.sqlite3')
        with db:
            for statement in sql:
                db.execute(statement)
        db.close()
        if settings:
            (folder / 'hosting.json').write_text(json.dumps({**json.loads((folder / 'hosting.json').read_text()), **settings}))
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as z:
            for f in sorted(folder.rglob('*')):
                if f.is_file() and f.name not in without:
                    z.write(f, f.relative_to(folder).as_posix())
        return out.getvalue()

    @staticmethod
    def sent(path, size):
        """What the request limits make of a body of this size sent there by someone not logged in, before any of it is
        read (security.Limits): 200 if it is let through."""
        from inventory.security import Limits
        request = RequestFactory().post(path, CONTENT_LENGTH=str(size))
        request.user = AnonymousUser()
        with mock.patch('inventory.security.shutil.disk_usage', return_value=mock.Mock(free=10 * 1024 ** 3)):
            return Limits(lambda request: mock.Mock(status_code=200))(request).status_code

    def test_a_backup_restored_there_is_this_copy_now_and_its_admin_logs_in(self):
        page = self.client.get(self.link)
        self.assertContains(page, 'Moving from another server?')
        self.assertContains(page, 'Its buildings, people, files and accounts come back, with its name, look and Users &amp; permissions settings, and you log in with an account from it.')
        self.assertContains(page, 'name="backup"')
        arrived = []
        with self.assertLogs('geneseeer', 'INFO') as logged:
            r = self.restore(follow=True, **{web.Unread.ARRIVED: lambda: arrived.append('backup')})
        self.assertEqual(r.redirect_chain, [('/accounts/login/', 302)])
        for said in ('id="loginform"', 'Restored from the uploaded file.', 'Log in with an account from the backup.', 'Moved School'):        # (its name: the place's settings came with it)
            self.assertContains(r, said)
        self.assertEqual(arrived, [])                               # (sent by nobody, it kept to the time the web server gives it)
        self.assertIn('A backup was restored with the setup link, from 127.0.0.1', '\n'.join(logged.output))
        # Its data, its file in Downloads and its accounts are this copy's.
        self.assertEqual(list(Building.objects.values_list('name', flat=True)), ['Northgate'])
        self.assertEqual((hosting.DATA / 'files' / self.driver.file.name).read_bytes(), self.driver_bytes)
        self.assertEqual((hosting.load()['site_name'], hosting.load()['throttle_tries']), ('Moved School', 9))
        self.assertTrue(self.client.login(username='it', password='x'))
        # The link is spent: it leads nowhere, for anyone, and takes nothing more.
        self.assertEqual((hosting.awaiting_setup(), hosting.setup_file().exists()), ('', False))
        self.client.logout()
        self.assertContains(self.client.get(self.link), 'already set up', status_code=404)
        self.assertContains(self.restore(), 'This setup link is no longer valid. Reload the page.', status_code=413)
        # Backed up first, as every restore is; kept among the backups as an uploaded one.
        self.assertEqual(sorted(b['why'] for b in self.backups.listing()), ['Before restore', 'Uploaded'])

    def test_the_pages_script_is_told_where_to_go_next(self):
        self.assertEqual(self.restore(headers={'X-Requested-With': 'fetch'}).json(), {'ok': True, 'go': '/accounts/login/'})
        self.assertContains(self.client.get('/accounts/login/'), 'Log in with an account from the backup.')

    def test_only_its_link_while_there_is_no_admin_takes_a_backup(self):
        wrong = (f'/welcome/{self.word[:-1]}/', f'/welcome/{self.word}x/', f'/welcome/{"y" if self.word[0] == "x" else "x"}{self.word[1:]}/')         # (its first letter another: never the link itself)
        # A backup (more than a form's worth, as a backup always is) is turned away before any of it is read, but by the
        # link; and what is let through to the page is answered as the link is.
        for link in wrong:
            self.assertContains(self.restore(link=link), 'This setup link is no longer valid. Reload the page.', status_code=413)
            self.assertContains(self.restore(b'small', link=link), 'This setup link is not valid', status_code=404)
        self.assertContains(self.restore(link='/welcome/'), 'Too much was sent.', status_code=413)
        self.assertEqual((get_user_model().objects.count(), Building.objects.count()), (0, 0))
        mb = 1024 * 1024
        self.assertEqual([self.sent(path, 2 * mb) for path in (self.link, *wrong, '/welcome//', '/accounts/login/')], [200, 413, 413, 413, 413, 413])
        self.assertEqual((self.sent(self.link, 250 * mb), self.sent(self.link, 261 * mb)), (200, 413))           # (as large as Settings → Backups' Upload takes)
        # The form's token, as the page's own form has it.
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.link, {'step': 'restore', 'backup': SimpleUploadedFile('theirs.zip', self.zipped)}).status_code, 403)
        # Once there is an admin (made with the command, say), the link takes nothing.
        get_user_model().objects.create_user('boss', password='x', is_staff=True)
        self.assertEqual(self.sent(self.link, 2 * mb), 413)
        self.assertContains(self.restore(), 'This setup link is no longer valid. Reload the page.', status_code=413)
        self.assertContains(self.restore(b'small'), 'already set up', status_code=404)
        self.assertEqual(Building.objects.count(), 0)

    def test_an_admin_made_while_it_was_on_its_way_is_not_restored_over(self):
        from inventory import backups
        made = []

        @contextlib.contextmanager
        def meanwhile():             # (made on the page in another tab, as the backup arrived: restores and that take turns)
            made.append(get_user_model().objects.create_user('avery', password='x', is_staff=True))
            yield
        with mock.patch.object(backups, 'alone', meanwhile):
            self.assertContains(self.restore(), 'The admin account has just been created. Log in with it.')
        self.assertEqual((list(get_user_model().objects.values_list('username', flat=True)), Building.objects.count()), (['avery'], 0))

    def test_a_page_left_open_is_answered_as_its_script_asks(self):
        """The link spent meanwhile (the admin account made in another tab, say): a backup sent from a page left open is
        answered as the page's script reads an answer, whether it was turned away before it was read or by the page."""
        get_user_model().objects.create_user('boss', password='x', is_staff=True)
        spent = {'ok': False, 'message': 'This setup link is no longer valid. Reload the page.'}
        answers = [self.restore(sent, headers={'X-Requested-With': 'fetch'}) for sent in (self.zipped, b'not a backup, and small')]
        self.assertEqual([(r.status_code, r.json()) for r in answers], [(413, spent), (404, spent)])

    def test_one_a_moment_behind_is_told_what_finished_the_setup(self):
        """Two at the link at once (two tabs, two people): the one a moment behind, sent while the link was still good, is
        told what finished the setup, a backup restored or the admin account made, and changes nothing."""
        from inventory import security
        fetch, made = {'X-Requested-With': 'fetch'}, {'username': 'avery', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'}
        self.restore(headers=fetch)
        with mock.patch.object(security, 'link_good', return_value=True):          # (as it was when these were sent)
            self.assertEqual(self.restore(headers=fetch).json(), {'ok': False, 'message': 'A backup has just been restored here. Log in with an account from it.'})
            self.assertContains(self.client.post(self.link, made), 'A backup has just been restored here. Log in with an account from it.')
        self.assertEqual(list(get_user_model().objects.filter(is_staff=True).values_list('username', flat=True)), ['it'])
        # And the other way about, on a copy set up again: a backup a moment behind the admin account made here.
        get_user_model().objects.all().delete()
        word = hosting.begin_setup()
        self.assertRedirects(self.client.post(f'/welcome/{word}/', made), '/', fetch_redirect_response=False)
        self.client.logout()
        with mock.patch.object(security, 'link_good', return_value=True):
            self.assertEqual(self.restore(link=f'/welcome/{word}/', headers=fetch).json(), {'ok': False, 'message': 'The admin account has just been created. Log in with it.'})
        self.assertEqual(list(get_user_model().objects.values_list('username', flat=True)), ['avery'])

    def test_a_zip_that_cannot_be_unpacked_is_refused_saying_so(self):
        """Packed in a way Python's zip reader does not know, marked encrypted, or damaged inside: refused, saying so,
        never an error page."""
        import struct
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, 'w') as z:
            z.writestr('db.sqlite3', zipfile.ZipFile(io.BytesIO(self.zipped)).read('db.sqlite3'), compress_type=zipfile.ZIP_DEFLATED)
        raw = packed.getvalue()
        local, central = raw.find(b'PK\x03\x04'), raw.find(b'PK\x01\x02')

        def made(*changes):                 # (where, the two bytes put there, as or-ed in or as they are)
            out = bytearray(raw)
            for at, value, ored in changes:
                struct.pack_into('<H', out, at, (struct.unpack_from('<H', out, at)[0] | value) if ored else value)
            return bytes(out)
        for sent in (made((local + 8, 99, False), (central + 10, 99, False)), made((local + 6, 1, True), (central + 8, 1, True)),
                     made((local + 30 + len('db.sqlite3'), 0x0707, False))):          # (compression 99; encrypted; a deflate block of a kind there is not)
            self.assertContains(self.restore(sent), 'This file could not be unpacked: it is damaged, encrypted, or compressed in a way that is not supported.')
        self.assertEqual((get_user_model().objects.count(), self.backups.listing(), hosting.awaiting_setup()), (0, [], self.word))

    def test_a_backup_from_a_newer_version_or_none_at_all_is_refused_and_nothing_changes(self):
        newer = self.changed("insert into django_migrations (app, name, applied) values ('inventory', '0002_from_later', '2027-01-01')")
        for sent, said in ((newer, 'This backup is from a version of Geneseeer this one cannot read: a newer one (update first, then restore it), or a test version from before 1.0.'),
                           (b'PK not really', 'This file is not a Geneseeer backup.')):
            r = self.restore(sent)
            self.assertContains(r, said)
            self.assertContains(r, 'name="password1"')                  # (the page as it was, and its link still good)
            self.assertEqual(self.restore(sent, headers={'X-Requested-With': 'fetch'}).json()['ok'], False)
        self.assertEqual((get_user_model().objects.count(), Building.objects.count(), hosting.awaiting_setup(), hosting.load()['site_name']), (0, 0, self.word, 'Geneseeer'))
        self.assertEqual(self.backups.listing(), [])                    # (nothing kept, and nothing taken before: it was refused before that)

    def test_a_backup_with_no_admin_is_restored_and_the_page_stays_saying_so(self):
        r = self.restore(self.changed('update auth_user set is_staff = 0'), follow=True)
        self.assertEqual(r.redirect_chain, [(self.link, 302)])
        self.assertContains(r, 'The backup has no admin account: create one here.')
        self.assertContains(r, 'Nobody can log in here yet. Create the admin account to get started.')
        self.assertNotContains(r, 'new installation')
        self.assertContains(r, 'name="password1"')
        self.assertEqual((hosting.awaiting_setup(), list(Building.objects.values_list('name', flat=True)), hosting.load()['site_name']), (self.word, ['Northgate'], 'Moved School'))
        made = self.client.post(self.link, {'username': 'avery', 'password1': 'a-long-enough-one', 'password2': 'a-long-enough-one'})
        self.assertEqual((made.status_code, made['Location'], hosting.awaiting_setup()), (302, '/', ''))

    def test_a_backup_too_large_for_the_browser_is_restored_with_the_command(self):
        page = self.client.get(self.link)
        self.assertContains(page, 'Up to 250 MB. A larger backup is restored with <code>./geneseeer restore FILE</code> on the server.')
        self.assertContains(page, f'data-most="{250 * 1024 * 1024}"')
        with mock.patch.object(self.backups, 'MOST_SENT', 1000):
            self.assertContains(self.restore(), 'This file is too large to send through the browser (250 MB maximum). Copy it to the server and run: ./geneseeer restore FILE')
        self.assertEqual((get_user_model().objects.count(), self.backups.listing()), (0, []))

    def test_what_it_brings_is_shared_with_it_and_not_written_twice(self):
        """Its files are put in place as links to the uploaded backup's (backups share theirs so): unpacked once, not twice."""
        self.restore()
        (uploaded,) = [found for found in self.backups.backups_in(self.backups.folder()) if found.name.endswith('-uploaded')]
        here, there = hosting.DATA / 'files' / self.driver.file.name, uploaded / 'files' / self.driver.file.name
        self.assertEqual((here.read_bytes() == self.driver_bytes, here.stat().st_ino), (True, there.stat().st_ino))

    def test_where_the_disk_cannot_share_them_it_takes_room_for_them_twice(self):
        from inventory.security import Limits
        unpacked = sum(found.file_size for found in zipfile.ZipFile(io.BytesIO(self.zipped)).infolist() if not found.is_dir())
        no_links = mock.patch('os.link', side_effect=OSError(1, 'Operation not permitted'))
        with no_links, mock.patch('shutil.disk_usage', return_value=mock.Mock(free=Limits.SPARE + unpacked * 3 // 2)):
            self.assertContains(self.restore(), 'There is not enough disk space on the server to unpack this backup. Nothing was kept.')
        self.assertEqual((get_user_model().objects.count(), self.backups.listing()), (0, []))
        with no_links:                      # (with the room: each copied)
            self.restore()
        here = hosting.DATA / 'files' / self.driver.file.name
        self.assertEqual((here.read_bytes() == self.driver_bytes, here.stat().st_nlink), (True, 1))

    def test_a_restore_undone_as_its_settings_cannot_be_saved_leaves_this_copys_log(self):
        with mock.patch.object(hosting, 'save', side_effect=OSError(28, 'No space left on device')), self.assertLogs('geneseeer', 'ERROR'):
            r = self.restore()
        self.assertContains(r, 'The backup could not be restored: its settings could not be saved ([Errno 28] No space left on device). Nothing was changed.')
        self.assertEqual(sorted(path.name for path in hosting.DATA.glob('*.log*')), ['geneseeer.log'])
        self.assertEqual(((hosting.DATA / 'geneseeer.log').read_text(), get_user_model().objects.count(), hosting.awaiting_setup()), (OUR_LOG, 0, self.word))

    def test_its_server_settings_are_never_this_servers(self):
        """(An uploaded backup is from elsewhere, whatever its seal says: this one's is this very server's own.)"""
        theirs = {'port': 8100, 'listen': 'local', 'hosts': ['maps.other.example'], 'link_address': 'https://maps.other.example', 'proxy': '10.9.9.9', 'hsts': True,
                  'update_source': 'https://other.example/geneseeer'}
        self.restore(self.changed(settings=theirs))
        now = hosting.load()
        self.assertEqual({key: now[key] for key in theirs}, {key: hosting.FIELDS[key][0] for key in theirs})           # (as a new copy has them)
        self.assertEqual((now['site_name'], now['throttle_tries']), ('Moved School', 9))                                 # (the place's come with its data)

    def test_its_activity_log_comes_before_this_copys_own(self):
        """The installation moved here keeps its history: the backup's lines first, then this copy's own and the
        restore's, written as the running server writes them (cli.serve), where the server goes on writing."""
        from inventory import security
        written = logging.FileHandler(hosting.DATA / 'geneseeer.log')
        written.setFormatter(security.OneLine(security.LINE, datefmt=security.WHEN))
        written.addFilter(security.with_kind)
        security.log.addHandler(written)
        self.addCleanup(security.log.setLevel, security.log.level)
        security.log.setLevel(logging.INFO)
        try:
            self.restore()
        finally:
            security.log.removeHandler(written)
            written.close()
        self.assertEqual([(hosting.DATA / name).read_text() for name in ('geneseeer.log.1', 'downloads.log.1')], [THEIR_LOG, THEIR_DOWNLOADS])
        self.assertEqual((hosting.DATA / 'geneseeer.log').read_text().splitlines()[:1], OUR_LOG.splitlines())          # (its own, and after them the restore's)
        self.assertEqual((hosting.DATA / 'geneseeer.log.1').stat().st_mode & 0o777, 0o600)
        self.client.login(username='it', password='x')
        lines = self.client.get('/settings/activity/?sort=when').context['lines']
        self.assertEqual([line['text'] for line in lines], ['Logged in: it (Admin) from 10.0.0.2', 'it downloaded "driver.exe" (General)', 'it changed the room 22',
                                                             'Geneseeer is running. http://localhost:8000/', 'A backup was restored with the setup link, from 127.0.0.1'])

    def test_a_copy_with_an_admin_keeps_its_own_log(self):
        """Restored where an admin can log in (from Settings → Backups, or with the command), a backup's log never takes
        the place of this copy's: restoring an old backup does not erase the record of what was done since."""
        import argparse
        get_user_model().objects.create_user('boss', password='x', is_staff=True)
        self.client.login(username='boss', password='x')
        from .test_server import uploaded_and_restored
        self.assertIn('Restored the uploaded backup of', uploaded_and_restored(self.client, 'theirs.zip', self.zipped)[1])
        self.assertEqual((sorted(path.name for path in hosting.DATA.glob('*.log*')), (hosting.DATA / 'geneseeer.log').read_text()), (['geneseeer.log'], OUR_LOG))
        zipped = Path(tempfile.mkdtemp()) / 'theirs.zip'            # (and now with "it", the backup's admin, here: from the command)
        self.addCleanup(shutil.rmtree, zipped.parent, ignore_errors=True)
        zipped.write_bytes(self.zipped)
        with mock.patch.object(cli.hosting, 'running', lambda: None), mock.patch.object(cli, 'django', lambda: None), mock.patch('builtins.print'):
            cli.restore(argparse.Namespace(file=str(zipped), with_settings=False))
        self.assertEqual(sorted(path.name for path in hosting.DATA.glob('*.log*')), ['geneseeer.log'])
        self.assertTrue((hosting.DATA / 'geneseeer.log').read_text().startswith(OUR_LOG))

    def test_a_backup_without_the_log_leaves_this_copys_as_it_was(self):
        self.restore(self.changed(without=('geneseeer.log', 'downloads.log')))
        self.assertEqual(sorted(path.name for path in hosting.DATA.glob('*.log*')), ['geneseeer.log'])
        self.assertEqual((hosting.DATA / 'geneseeer.log').read_text(), OUR_LOG)

    def test_restored_with_the_command_a_new_copy_takes_the_log_too(self):
        import argparse
        zipped = Path(tempfile.mkdtemp()) / 'theirs.zip'
        self.addCleanup(shutil.rmtree, zipped.parent, ignore_errors=True)
        zipped.write_bytes(self.zipped)
        with mock.patch.object(cli.hosting, 'running', lambda: None), mock.patch.object(cli, 'django', lambda: None), mock.patch('builtins.print'):
            cli.restore(argparse.Namespace(file=str(zipped), with_settings=False))
        self.assertEqual((hosting.DATA / 'geneseeer.log.1').read_text(), THEIR_LOG)
        self.assertTrue((hosting.DATA / 'geneseeer.log').read_text().startswith(OUR_LOG))          # (and the command's own line after it)

    def test_a_backup_of_this_same_copy_brings_only_the_lines_it_no_longer_has(self):
        """Its log, rolled over since, still has some of what the backup's has: those are kept once."""
        line = lambda n: f'2026-11-2{n} 08:00:00 [change] line {n}\n'
        backup = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, backup, ignore_errors=True)
        (backup / 'geneseeer.log.1').write_text(line(1) + line(2))
        (backup / 'geneseeer.log').write_text(line(3) + line(4))
        (hosting.DATA / 'geneseeer.log.2').write_text(line(3))
        (hosting.DATA / 'geneseeer.log.1').write_text(line(4) + line(5))
        (hosting.DATA / 'geneseeer.log').write_text(line(6))
        self.backups.take_logs(backup)
        self.assertEqual([(hosting.DATA / name).read_text() for name in ('geneseeer.log.1', 'geneseeer.log')], [''.join(map(line, (1, 2, 3, 4, 5))), line(6)])
        self.assertFalse((hosting.DATA / 'geneseeer.log.2').exists())
        self.assertFalse((hosting.DATA / 'downloads.log.1').exists())        # (it has no downloads log: none is made)


class PasswordsTests(SimpleTestCase):
    def test_a_password_is_kept_with_pbkdf2_and_no_other_way(self):
        """As every copy's are (the tests themselves keep theirs the quick way: base.Base)."""
        from django.contrib.auth.hashers import check_password, make_password
        from config import settings as ours
        self.assertEqual(ours.PASSWORD_HASHERS, ['django.contrib.auth.hashers.PBKDF2PasswordHasher'])
        with override_settings(PASSWORD_HASHERS=ours.PASSWORD_HASHERS):
            kept = make_password('tape-measure-22')
            self.assertEqual((kept.split('$')[0], check_password('tape-measure-22', kept), check_password('tape-measure-23', kept)), ('pbkdf2_sha256', True, False))


class MadeOnceTests(SimpleTestCase):
    """The data folder's own files, made the first time they are asked for: the secret key, and the copy's name."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, hosting, 'DATA', hosting.DATA)
        hosting.DATA = self.folder = Path(folder.name)

    def test_two_programs_starting_at_once_on_a_new_folder_keep_the_first_ones(self):
        """(The tray and a command, say: both once made a key, and one failed on the other's.) While one holds the folder,
        making its own, the other waits for it, then reads it rather than making another."""
        for ask, name in ((hosting.secret_key, 'secret_key'), (hosting.installation, 'installation')):
            held = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(held, fcntl.LOCK_EX)                # (the first, making its own)
            got = []
            other = threading.Thread(target=lambda: got.append(ask()))
            other.start()
            other.join(0.5)
            self.assertTrue(other.is_alive(), f'{name}: the second did not wait for the first')
            (self.folder / name).write_text("the first one's\n")
            os.close(held)
            other.join(10)
            self.assertEqual(got, ["the first one's"], name)

    def test_each_is_made_once_and_again_only_where_emptied(self):
        key, name = hosting.secret_key(), hosting.installation()
        self.assertEqual((len(key) >= 50, len(name), hosting.secret_key(), hosting.installation()), (True, 16, key, name))
        for made in ('secret_key', 'installation'):
            self.assertEqual((self.folder / made).stat().st_mode & 0o777, 0o600, made)
        (self.folder / 'secret_key').write_text('')         # (emptied: everyone is logged out)
        self.assertNotEqual(hosting.secret_key(), key)
        self.assertEqual(sorted(found.name for found in self.folder.iterdir()), ['installation', 'secret_key'])         # (nothing else left in it)
