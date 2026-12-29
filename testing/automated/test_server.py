"""The Server, Backups and Activity pages, restoring, and the geneseeer command."""
import atexit
import functools
import platform
import re
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase

from inventory.models import Building
from .base import Base, PeopleBase, cookie, picture


def uploaded_and_restored(client, name, data):
    """A backup file uploaded on Settings → Backups and restored from there, as an admin does it since 1.3: Upload adds it
    to the list (named by its file in its note), and its Restore puts it in place. Returns the restore's response, and
    what it said."""
    from inventory import backups
    added = client.post('/settings/backups/', {'action': 'backup_upload', 'file': SimpleUploadedFile(name, data)}, follow=True)
    said = ' '.join(str(m) for m in added.context['messages'])
    assert f'Backup added from {name}' in said, said
    up = next(b for b in backups.listing() if b['kind'] == 'uploaded' and b['note'] == name)
    restored = client.post('/settings/backups/', {'action': f'backup_restore:{up["name"]}', 'confirm-password': 'x'}, follow=True)
    assert restored.status_code == 200, restored.status_code
    return restored, ' '.join(str(m) for m in restored.context['messages'])


class HostingTests(TransactionTestCase):
    """Hosting settings and backups, kept in a throwaway data folder. (Backups cannot be taken mid-transaction.)"""
    def setUp(self):
        Base.setUp(self)                    # the same start as every other test, without its transaction
        from config import hosting
        self.hosting = hosting
        self.client.force_login(self.it)

    def post(self, action, **data):          # (with the admin's own password, which anything to do with a backup asks for)
        page = '/settings/backups/' if action.startswith(('backup', 'file_remove')) else '/settings/server/'
        return self.client.post(page, {'action': action, 'confirm-password': 'x', **data}, follow=True)

    def said(self, response):
        return ' '.join(str(m) for m in response.context['messages'])

    @property
    def NETWORK(self):                  # (the time zone as it is: whichever machine the tests run on)
        return {'port': '8080', 'listen': 'all', 'hosts': 'maps.school.example  10.20.0.9', 'timezone': self.hosting.RUNNING['timezone']}

    def test_a_setting_read_at_start_is_saved_and_waits_for_a_restart(self):
        h = self.hosting
        self.assertEqual(h.load()['port'], 8000)
        self.assertIn('Applies the next time the server starts: Port', self.said(self.post('settings_save', **self.NETWORK)))
        self.assertEqual((h.load()['port'], h.load()['hosts'], h.RUNNING['port']), (8080, ['maps.school.example', '10.20.0.9'], 8000))
        self.assertEqual([w[0] for w in h.waiting()], ['Port'])
        page = self.client.get('/settings/server/')
        self.assertContains(page, '1 saved setting takes effect after a restart')
        self.assertContains(page, 'Currently: 8000')
        # Where it can be restarted from here (started by the geneseeer command), the notice has Restart now with Edit
        # on; off, the words in its place, which turn Edit on.
        from unittest import mock
        with mock.patch.object(h, 'MODE', 'server'):
            self.assertContains(self.client.get('/settings/server/'), 'value="restart" class="primary">')
            self.client.cookies[cookie('editing')] = '0'
            page = self.client.get('/settings/server/')
            self.assertNotContains(page, 'value="restart"')
            self.assertContains(page, '<span class="hint"><button type="button" class="link" data-edit-on>Turn on Edit</button> to restart.</span>')

    def test_what_waits_for_a_restart_is_said_as_the_page_names_it(self):
        """Found in a second rehearsal of the move: the line of what waits for a restart said what is kept, "Listen on: now
        all, will be local", where the page itself says All addresses and This server only (and an empty Proxy address
        is the proxy on this server, not none)."""
        import contextlib
        import io
        import time
        from unittest import mock

        from config import cli
        self.hosting.save({'listen': 'local', 'proxy': '10.20.0.5'})
        page = self.client.get('/settings/server/').content.decode()
        self.assertIn('<li><b>Listen on</b>: now <code>All addresses</code>, will be <code>This server only</code></li>', page)
        self.assertIn('<li><b>Proxy address</b>: now <code>This server</code>, will be <code>10.20.0.5</code></li>', page)
        said = io.StringIO()
        with mock.patch.object(self.hosting, 'running', return_value={'pid': os.getpid(), 'port': 8000, 'started': time.time(), 'using': self.hosting.RUNNING}), \
                contextlib.redirect_stdout(said):
            cli.status(None)
        self.assertIn('Applies after restart: Listen on All addresses -> This server only', said.getvalue())

    def test_a_setting_read_each_time_applies_at_once(self):
        self.post('settings_save', **self.NETWORK)
        self.assertIn('Saved and applied', self.said(self.client.post('/settings/backups/', {'action': 'settings_save', 'backup_every': 'week'}, follow=True)))
        self.assertEqual(self.hosting.load()['backup_every'], 'week')
        # (Each page saves its own: the schedule sent to the Server page is not taken there.)
        self.assertIn('No changes to save', self.said(self.post('settings_save', **{**self.NETWORK, 'backup_every': 'month'})))
        self.assertEqual(self.hosting.load()['backup_every'], 'week')

    def test_the_limit_on_wrong_passwords_is_set_on_the_access_tab_and_applies_at_once(self):
        said = self.said(self.client.post('/settings/', {'throttle_tries': '3', 'throttle_minutes': '2', 'confirm-password': 'x'}, follow=True))
        self.assertIn('Failed logins allowed', said)
        self.assertIn('3 to 100', self.said(self.client.post('/settings/', {'throttle_tries': '1'}, follow=True)))
        self.client.logout()
        for _ in range(3):
            self.client.post('/accounts/login/', {'username': 'it', 'password': 'wrong'})
        self.assertContains(self.client.post('/accounts/login/', {'username': 'it', 'password': 'x'}), 'Wait 2 minutes')       # even the right one now waits

    def test_nonsense_is_refused_with_the_reason_and_nothing_changes(self):
        self.post('settings_save', **self.NETWORK)
        for bad, why in (({'port': '99999'}, '1 to 65535'), ({'hosts': 'http://x'}, 'Extra names'), ({'timezone': 'Mars/Base'}, 'time zone')):
            said = self.post('settings_save', **{**self.NETWORK, **bad}).content.decode()
            self.assertIn('Failed.', said)
            self.assertIn(why, said, bad)
        now = self.hosting.load()
        self.assertEqual((now['port'], now['hosts'], now['timezone']), (8080, ['maps.school.example', '10.20.0.9'], self.hosting.RUNNING['timezone']))

    def test_the_command_is_written_as_it_is_typed_where_the_tabs_name_it(self):
        """The Server and Backups tabs write the program's command as the documentation and the login page do: ./geneseeer,
        from the folder it is in (they wrote a bare "geneseeer" in two places)."""
        from unittest import mock
        with mock.patch.object(self.hosting, 'MODE', 'dev'):
            self.assertContains(self.client.get('/settings/server/'), 'apply when it is started with plain <code>./geneseeer</code>.')
            self.assertContains(self.client.get('/settings/backups/'), 'Scheduled backups run under <code>./geneseeer</code>, not in developer mode.')

    def test_stop_says_stopped_once_the_server_has_ended_and_let_go_of_its_folder(self):
        """cli.tell: "geneseeer stop" said "Stopped." once the server's run file was gone, which is as it begins to stop,
        while it still held the data folder (waiting for what was under way, up to GIVE_UP): a "serve" straight after
        was told it was already running. A stand-in server here holds the folder, and asked to stop, finishes what it is
        doing for a second and a half first."""
        import contextlib
        import io
        import subprocess
        import threading
        import time
        from unittest import mock
        from config import cli
        holder = ('import fcntl, signal, sys, time\nlock = open(sys.argv[1], "w")\nfcntl.flock(lock, fcntl.LOCK_EX)\n'
                  'signal.signal(signal.SIGTERM, lambda *a: None)\nprint("held", flush=True)\ntime.sleep(1.5)\n')
        server = subprocess.Popen([sys.executable, '-c', holder, str(self.hosting.DATA / 'running.lock')], stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.wait, 10)
        self.assertEqual(server.stdout.readline().strip(), 'held')
        reaped = threading.Thread(target=server.wait, daemon=True)          # (as its parent would, once it ends)
        reaped.start()
        told = iter([{'pid': server.pid, 'port': 8000, 'started': 1.0, 'using': {}}])
        said, began = io.StringIO(), time.monotonic()
        with mock.patch.object(self.hosting, 'running', lambda: next(told, None)), contextlib.redirect_stdout(said):
            cli.tell('stop')
        self.assertEqual((said.getvalue().strip(), server.poll() is not None, bool(self.hosting.held())), ('Stopped.', True, False))
        self.assertGreater(time.monotonic() - began, 1.3)

    def test_a_restart_at_the_servers_own_address_comes_back_as_it_will_answer(self):
        """With a certificate saved on this server, a restart asked for over plain http comes back over https, which is
        all the port speaks after it (the page waited at an http address that no longer answered); with the
        certificate taken away again, back over http. Asked through a proxy, the address stays as it is."""
        from django.test import override_settings
        from unittest import mock
        made = a_certificate()
        if not made:
            self.skipTest('needs the openssl command, to make a certificate to test with')
        own = f'127.0.0.1:{self.hosting.RUNNING["port"]}'
        back = lambda **asked: re.search(r'data-back="([^"]+)"', self.client.post('/settings/server/', {'action': 'restart'}, **asked).content.decode()).group(1)
        with mock.patch.object(self.hosting, 'MODE', 'server'), mock.patch.object(self.hosting, 'ask', lambda what: None), \
                override_settings(ALLOWED_HOSTS=['127.0.0.1', 'maps.school.example']):
            self.hosting.save({'certificate': made[0], 'certificate_key': made[1]})
            self.assertEqual(back(HTTP_HOST=own), f'https://{own}/settings/server/')
            self.hosting.save({'certificate': '', 'certificate_key': ''})
            self.assertEqual(back(HTTP_HOST=own, secure=True), f'http://{own}/settings/server/')
            self.assertEqual(back(HTTP_HOST='maps.school.example', secure=True), 'https://maps.school.example/settings/server/')
            # Serving https on 443, where the address carries no port (found on a district's server, going back to plain
            # http on 8000: the page waited at the https address, which no longer answered, and could not be reached);
            # and the other way, onto 443, where the address needs none.
            with mock.patch.dict(self.hosting.RUNNING, {'port': 443}):
                self.hosting.save({'port': 8000})
                self.assertEqual(back(HTTP_HOST='maps.school.example', secure=True), 'http://maps.school.example:8000/settings/server/')
            self.hosting.save({'port': 443, 'certificate': made[0], 'certificate_key': made[1]})
            self.assertEqual(back(HTTP_HOST='maps.school.example:8000'), 'https://maps.school.example/settings/server/')

    def test_shut_down_says_to_start_the_service_with_systemctl_however_this_run_of_it_started(self):
        """Found in review: the Shut down page said to start it again with ./geneseeer where the copy is the system service
        but this run of it was started by hand; plain ./geneseeer starts nothing there (cli.main)."""
        from unittest import mock
        for service, started_by_systemd, said in ((False, False, './geneseeer'), (True, False, 'sudo systemctl start geneseeer'),
                                                  (False, True, 'sudo systemctl start geneseeer')):
            with mock.patch.object(self.hosting, 'MODE', 'server'), mock.patch.object(self.hosting, 'ask', lambda what: None), \
                    mock.patch.object(self.hosting, 'the_service', lambda: service), mock.patch.object(self.hosting, 'under_systemd', lambda: started_by_systemd):
                page = self.client.post('/settings/server/', {'action': 'stop'}).content.decode()
            self.assertIn(f'<p><code>{said}</code></p>', page)

    def test_restart_and_stop_are_for_the_real_server_only(self):
        self.assertIn('cannot restart', self.said(self.post('restart')))

    def test_restart_says_restarting_and_comes_back_and_shut_down_says_so(self):
        from unittest import mock
        asked = []
        with mock.patch.object(self.hosting, 'MODE', 'server'), mock.patch.object(self.hosting, 'ask', asked.append):
            again = self.client.post('/settings/server/', {'action': 'restart'}).content.decode()
            down = self.client.post('/settings/server/', {'action': 'stop'}).content.decode()
        self.assertEqual(asked, ['restart', 'stop'])
        self.assertIn('Restarting', again)
        self.assertIn('http-equiv="refresh"', again)                # it returns to the Server page by itself
        # and, where it does not answer in a minute (systemd may have given up starting it, or the browser refuses a new
        # certificate), says where to look: the address itself, and the status on the server
        self.assertRegex(again, r'<p class="notice warn" role="status" data-late hidden>The server has not answered yet. <a href="[^"]+">Open it here</a> to see what the browser says \(a certificate it does not accept, as a rule\), or on the server <code>[^<]*geneseeer status</code> says why it is not running.</p>')
        self.assertNotIn('has shut down', again)
        self.assertIn('has shut down', down)
        self.assertNotIn('http-equiv="refresh"', down)

    def test_every_network_port_s_address_is_its_own(self):
        """Found at a district whose server is on two networks: only the address facing the network the server reaches
        out on was its own, so the Server page left the other out of its addresses, and a browser on the other network was
        refused (400) at an address that does reach the server. Each address Linux lists for the machine is one (port_addresses):
        not the loopback ones, nor an IPv6 one that reaches only its own cable."""
        from unittest import mock
        h = self.hosting
        folder = Path(tempfile.mkdtemp(prefix='geneseeer-tests-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / 'fib_trie').write_text('Main:\n  +-- 0.0.0.0/0 3 0 5\n     |-- 0.0.0.0\n        /0 universe UNICAST\n'
                                          '     +-- 192.168.20.0/24 2 0 2\n        |-- 192.168.20.73\n           /32 host LOCAL\n'
                                          '        |-- 192.168.20.255\n           /32 link BROADCAST\n'
                                          '     +-- 172.16.40.0/24 2 0 2\n        |-- 172.16.40.9\n           /32 host LOCAL\n'
                                          '     +-- 127.0.0.0/8 2 0 2\n        |-- 127.0.0.0\n           /8 host LOCAL\n'
                                          '        |-- 127.0.0.1\n           /32 host LOCAL\n')
        (folder / 'if_inet6').write_text('00000000000000000000000000000001 01 80 10 80       lo\n'
                                         'fe800000000000009142e6a5fe9ad6a3 02 40 20 80     eth0\n'
                                         '20010db8000000000000000000000005 02 40 00 00     eth0\n')
        with mock.patch.object(h, 'ADDRESSES', (folder / 'fib_trie', folder / 'if_inet6')), mock.patch.object(h, 'discover', self.really_discover), \
                mock.patch.object(h.socket, 'gethostname', side_effect=OSError):         # (the machine's name not asked: its ports' addresses alone)
            self.assertEqual(h.port_addresses(), {'192.168.20.73', '172.16.40.9', '[2001:db8::5]'})
            h._found['at'] = 0.0
            self.addCleanup(h._found.update, at=0.0)
            self.assertTrue({'192.168.20.73', '172.16.40.9', '[2001:db8::5]'} <= set(h.own_names()))
            on = self.settings(ALLOWED_HOSTS=h.AllowedHosts())
            on.enable()
            self.addCleanup(on.disable)
            self.assertEqual(self.client.get('/accounts/login/', HTTP_HOST='172.16.40.9:8001').status_code, 200)
            self.client.force_login(self.it)
            self.assertContains(self.client.get('/settings/server/', HTTP_HOST='172.16.40.9:8001'), '172.16.40.9')
        with mock.patch.object(h, 'ADDRESSES', (folder / 'nowhere', folder / 'nowhere')):        # (no such files: none, and nothing fails)
            self.assertEqual(h.port_addresses(), set())

    def test_the_addresses_listed_are_ones_that_open_and_each_once(self):
        """Found on a server whose name has a dot in it: the Server page listed that whole name with .local after it, which
        nothing answers to, and refused (400) the .local name it does have; the address of its link to its own management
        port; and an address twice, saved as an extra name too."""
        from unittest import mock
        h = self.hosting
        found = [(None, None, None, '', (address, 0)) for address in ('192.168.20.73', '169.254.1.2', '2001:db8::5', 'fe80::1')]
        self.addCleanup(h._found.update, at=0.0)
        with mock.patch.object(h, 'ADDRESSES', (Path('/nowhere'), Path('/nowhere'))), mock.patch.object(h, 'discover', self.really_discover), \
                mock.patch.object(h.socket, 'gethostname', return_value='maps.example.org'), mock.patch.object(h.socket, 'getfqdn', return_value='maps.example.org'), \
                mock.patch.object(h.socket, 'getaddrinfo', return_value=found), mock.patch.object(h, 'lookup', side_effect=lambda name: ['2001:db8::5'] if name == 'maps6' else [name]):
            for facing, linked in ('192.168.20.73', []), ('169.254.1.2', ['https://169.254.1.2:8001/']):
                h._found['at'] = 0.0
                h.save({'hosts': '192.168.20.73 maps6'})
                with mock.patch.object(h, 'facing', return_value=facing):
                    self.assertEqual(h.own_names(), ['127.0.0.1', '169.254.1.2', '192.168.20.73', '[2001:db8::5]', '[::1]', 'localhost', 'maps.example.org', 'maps.local'])
                    self.assertEqual(h.reach(8001, 'all', True), ['https://localhost:8001/'] + linked + [f'https://{name}:8001/' for name in ('192.168.20.73', 'maps.example.org', 'maps.local', 'maps6')])
            self.assertEqual(h.reach(8001, 'local', True), ['https://localhost:8001/'])

    def test_the_server_follows_its_address_and_knows_who_is_about(self):
        from inventory import security
        h = self.hosting
        found = ['localhost', '192.168.5.20']
        real, h.discover = h.discover, lambda: list(found)
        self.addCleanup(lambda: (setattr(h, 'discover', real), h._found.update(at=0.0)))
        h._found['at'] = 0.0
        on = self.settings(ALLOWED_HOSTS=h.AllowedHosts())       # the test runner swaps in a fixed list; put the live one back
        on.enable()
        self.addCleanup(on.disable)
        answers = lambda host: self.client.get('/accounts/login/', HTTP_HOST=host).status_code
        self.assertEqual((answers('192.168.5.20:8000'), answers('10.20.2.7:8000')), (200, 400))
        # The laptop moves to another network: its new address is accepted and shown, with no restart.
        found[:] = ['localhost', '10.20.2.7']
        h._found['at'] = 0.0
        self.assertEqual((answers('10.20.2.7:8000'), answers('192.168.5.20:8000')), (200, 400))
        page = self.client.get('/settings/server/', HTTP_HOST='10.20.2.7:8000')
        self.assertContains(page, 'http://10.20.2.7:8000/')
        self.assertNotContains(page, '192.168.5.20')
        # An extra name saved on the page is accepted right away.
        self.assertEqual(answers('maps.school.example'), 400)
        h.save({'hosts': 'maps.school.example'})
        self.assertEqual(answers('maps.school.example'), 200)
        # "Using it": people who have really made a request lately, not every login that has not run out.
        security.SEEN.clear()
        self.client.get('/settings/server/', HTTP_HOST='10.20.2.7:8000')
        self.assertEqual([(a['name'], a['role'], a['guest']) for a in security.active()], [('it', 'Admin', False)])
        other = self.client_class()
        other.force_login(self.viewer)                       # logged in, but has not asked for anything
        self.assertEqual(len(security.active()), 1)
        other.get('/', HTTP_HOST='10.20.2.7:8000')
        self.assertEqual(sorted(a['name'] for a in security.active()), ['it', 'staff'])
        other.post('/accounts/logout/', HTTP_HOST='10.20.2.7:8000')
        self.assertEqual([a['name'] for a in security.active()], ['it'])

    def test_view_only_logins_are_kept_out(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/settings/server/').status_code, 403)
        self.assertEqual(self.client.post('/settings/server/', {'action': 'backup_take'}).status_code, 403)
        self.assertEqual(self.client.post('/settings/server/', {'action': 'backup_download:geneseeer-20260101-000000', 'confirm-password': 'x'}).status_code, 403)
        for page in ('/settings/backups/', '/settings/backups/geneseeer-20260101-000000/'):
            self.assertEqual(self.client.get(page).status_code, 403)
            self.assertEqual(self.client.post(page, {'action': 'backup_take'}).status_code, 403)

    def test_a_backup_taken_away_waits_for_its_browser_as_a_download_does(self):
        """web.patient: a backup sent as one file kept the web server's ten seconds for a browser that stops taking it,
        where a file of Downloads had five minutes: a 1.6 GB backup through nginx was cut by a stall of 20 s."""
        import types
        from config import web
        from inventory import backups
        self.post('backup_take')
        (one,) = backups.listing()
        written = web._asking.written = types.SimpleNamespace(wait=None)
        try:
            got = self.client.post('/settings/backups/', {'action': f'backup_download:{one["name"]}', 'confirm-password': 'x'})
            self.assertEqual(b''.join(got.streaming_content)[:2], b'PK')
        finally:
            web._asking.written = None
        self.assertEqual(written.wait, web.FILE_WAIT)

    def test_backups_list_download_and_refuse_strays(self):
        from inventory import backups
        self.assertIn('Backup created', self.said(self.post('backup_take')))
        (one,) = backups.listing()
        self.assertEqual(one['why'], 'Manual')
        got = self.client.post('/settings/backups/', {'action': f'backup_download:{one["name"]}', 'confirm-password': 'x'})
        self.assertEqual(b''.join(got.streaming_content)[:2], b'PK')            # one zip file, laid out as the backup is
        self.assertIn('no longer exists', self.said(self.post('backup_download:../db.sqlite3')))
        # A backup holds the accounts, and a restored one brings its own: taking one away, putting one back or
        # deleting one takes the admin's own password, as changing an account does; and so does removing a deleted
        # file from them all. (Adding one from a file changes nothing until it is restored: it takes none.)
        for action in (f'backup_download:{one["name"]}', f'backup_restore:{one["name"]}', f'backup_delete:{one["name"]}', 'file_remove:x'):
            self.assertIn('Enter your password', self.said(self.client.post('/settings/backups/', {'action': action}, follow=True)), action)
            self.assertIn('Incorrect password', self.said(self.client.post('/settings/backups/', {'action': action, 'confirm-password': 'a guess'}, follow=True)), action)
        self.assertEqual(len(backups.listing()), 1)
        backups.check(backups.find(one['name']) / 'db.sqlite3')
        stray = backups.folder() / 'geneseeer-20260101-000000'
        stray.mkdir()
        (stray / 'db.sqlite3').write_bytes(b'not a database')
        self.assertIn('This file is not a Geneseeer backup.', self.said(self.post(f'backup_restore:{stray.name}')))
        self.assertIn('Backup deleted', self.said(self.post(f'backup_delete:{stray.name}')))
        self.assertIn('integrity check passed', self.said(self.post('db_check')))

    def test_a_backup_is_downloaded_only_from_inside_the_network(self):
        # (It holds every file, those kept in the network among them. Taking one, and its locations, are as ever.)
        from inventory import backups
        outside = {'REMOTE_ADDR': '203.0.113.5'}
        self.assertIn('Backup created', self.said(self.client.post('/settings/backups/', {'action': 'backup_take'}, follow=True, **outside)))
        (one,) = backups.listing()
        away = 'A backup can be downloaded only from inside the network: it holds every file, the ones in the network only among them.'
        button = lambda page: re.search(r'<button type="button" class="[^"]*" data-download="%s"[^>]*>' % one['name'], page).group()
        for page in (f'/settings/backups/{one["name"]}/', '/settings/backups/'):          # (a backup's own page, and the list)
            self.assertIn(f'disabled title="{away}"', button(self.client.get(page, **outside).content.decode()), page)
        self.assertIn('<dt>Download</dt><dd>A backup as one .zip, from inside the network', self.client.get('/settings/backups/', **outside).content.decode())
        got = self.client.post('/settings/backups/', {'action': f'backup_download:{one["name"]}', 'confirm-password': 'x'}, follow=True, **outside)
        self.assertEqual((got.streaming, self.said(got)), (False, away))
        shown = button(self.client.get('/settings/backups/').content.decode())          # (from this machine: inside)
        self.assertNotIn('disabled', shown)
        self.assertIn('title="Download this backup as a .zip file: all of it, or without some of its parts"', shown)
        got = self.client.post('/settings/backups/', {'action': f'backup_download:{one["name"]}', 'confirm-password': 'x'})
        self.assertEqual(b''.join(got.streaming_content)[:2], b'PK')

    def test_what_only_edit_can_use_on_backups_is_drawn_with_edit_on(self):
        """Found in the 1.2 look: Restore, Delete and Upload and restore stood grayed while Edit was off, with only a
        title to say why, which a phone never shows. Read, a backup is downloaded, and the page says in words what Edit
        is for; with Edit on a row has its three buttons on one line, Download the same one, its word given up only where
        the list is short of room (core.css, .short). The list is whole, like every list: it is in no box that scrolls by
        itself."""
        from inventory import backups
        self.assertIn('Backup created', self.said(self.post('backup_take')))
        (one,) = backups.listing()
        name = one['name']
        read = lambda: ' '.join(self.client.get('/settings/backups/').content.decode().split())
        row = lambda page: page.split('<div class="actions short">')[1].split('</td>')[0]
        self.client.cookies[cookie('editing')] = '0'
        page = read()
        self.assertRegex(row(page), r'data-download="%s".*?</svg>(</span>)? <span>Download</span></button>' % name)
        for only_edit in (f'backup_restore:{name}', f'backup_delete:{name}', 'name="with_settings"', 'title="Turn on Edit'):
            self.assertNotIn(only_edit, page)
        # (Taking one, and adding one from a file, change nothing that is there: they need no Edit, as adding anywhere.)
        for always in ('value="backup_take"', 'type="file" name="file" form="uploadin"'):
            self.assertIn(always, page)
        self.client.cookies[cookie('editing')] = '1'
        page = read()
        buttons = re.findall(r'data-download="[^"]+"|name="action" value="\w+', row(page))
        self.assertEqual(buttons, [f'data-download="{name}"', 'name="action" value="backup_restore', 'name="action" value="backup_delete'])
        self.assertRegex(row(page), r'aria-label="Download this backup".*?<span>Download</span></button>')
        # (Whether a restore brings the backup's server settings is asked in the question before it, and only of one this server sealed.)
        self.assertIn('data-ask-also="with_settings" data-ask-also-said="Also restore its server settings (port, names, HTTPS, update address)" data-ask-title="Restore this backup?"', row(page))
        self.assertNotIn('name="with_settings"', page)
        with mock.patch.object(backups, 'listing', lambda: [{**one, 'own': False}]):
            self.assertNotIn('data-ask-also', read())
        for mode in ('0', '1'):
            self.client.cookies[cookie('editing')] = mode
            self.assertNotIn('scrolls', read().split('id="backuplist"')[0].rsplit('<div', 1)[1])
            self.assertNotIn('Applies immediately', read())         # (what is saved applies, as everywhere: only what waits for a restart says so)


class BackupTests(TransactionTestCase):
    """A backup is a snapshot of the setup, laid out as the data folder is, and goes to every place set up for backups."""

    def setUp(self):
        Base.setUp(self)
        from django.conf import settings
        from config import hosting
        from inventory import backups
        from inventory.models import Product
        self.backups, self.hosting, self.media = backups, hosting, Path(settings.MEDIA_ROOT)
        self.client.force_login(self.it)
        self.model = Product(maker='Aruba', name='AP-515', picture=picture('ap 515.png'))
        self.model.save()
        self.kept = self.model.picture.name                         # models/ap_515-<letters>.webp
        self.elsewhere = Path(tempfile.mkdtemp()) / 'share' / 'geneseeer'
        self.addCleanup(shutil.rmtree, self.elsewhere.parent.parent, ignore_errors=True)

    def said(self):
        """The files a backup keeps of what it holds, beside its database (backup_contents): each building's map file, the
        models list, its contents: in every backup since 1.3, whatever else it holds."""
        return ['contents.json.gz', *(f'maps/{pk}.json.gz' for pk in Building.objects.values_list('pk', flat=True)), 'models.json.gz']

    def save(self, **fields):
        # (with the admin's password, which a new place to back up to takes: each backup holds every account)
        r = self.client.post('/settings/backups/', {'action': 'settings_save', 'places-shown': '1', 'holds-shown': '1', 'holds': [key for key in self.hosting.PARTS if key not in self.hosting.load()['backup_left_out']], 'confirm-password': 'x', **fields}, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def test_a_new_place_to_back_up_to_takes_the_password(self):
        r = self.client.post('/settings/backups/', {'action': 'settings_save', 'places-shown': '1', 'holds': [key for key in self.hosting.PARTS if key not in self.hosting.load()['backup_left_out']], 'place-new': str(self.elsewhere)}, follow=True)
        self.assertIn('Enter your password to add a backup location', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(self.hosting.load()['backup_places'], [])

    def test_a_backup_is_the_setup_as_it_stands_laid_out_as_the_data_folder_is(self):
        (self.hosting.DATA / 'geneseeer.log').write_text('2026-11-13 09:00:00  [server] Started.\n')
        self.assertEqual(self.client.get(self.model.picture_url).status_code, 200)              # (the copy it is shown by, in cache/, is in no backup)
        self.assertTrue(any((self.hosting.DATA / 'cache').rglob('*.webp')))
        taken = self.backups.take('manual')
        self.assertEqual(sorted(f.relative_to(taken).as_posix() for f in taken.rglob('*') if f.is_file()),
                         sorted(['backup.json', 'db.sqlite3', 'geneseeer.log', 'hosting.json', f'media/{self.kept}', *self.said()]))
        (one,) = self.backups.listing()
        self.assertEqual((one['why'], one['holds']), ('Manual', ['pictures', 'gear', 'downloads', 'settings', 'log']))       # (all of it, as a copy starts)
        self.assertGreater(one['size'], (taken / 'db.sqlite3').stat().st_size)                  # the size is of all of it
        page = self.client.get('/settings/backups/').content.decode()
        for seen in ('Backup settings', 'The database, buildings and models list are in every backup.', *self.backups.HOLDS.values(), 'This server'):
            self.assertIn(seen, page)

    def test_a_backup_is_shown_at_the_moment_it_was_taken_whatever_time_zone_the_copy_is_in_now(self):
        """A backup says when it was taken with its offset from UTC (backup.json), and is shown by that: a copy whose
        time zone has changed since (the Server page's, at a restart) shows the same moment in its new zone. Its
        folder's name is the time where it was taken, and is gone by only where the backup does not say."""
        import json
        from datetime import datetime
        from django.utils import timezone
        taken = self.backups.take('manual')
        said = json.loads((taken / 'backup.json').read_text())
        self.assertIsNotNone(datetime.fromisoformat(said['taken']).utcoffset())
        # Taken at 8:15 in the morning in Chicago, in November (six hours behind UTC), and named there:
        moved = taken.parent / 'geneseeer-20261120-081500-manual'
        taken.rename(moved)
        (moved / 'backup.json').write_text(json.dumps({**said, 'taken': '2026-11-20T08:15:00-06:00'}))
        with timezone.override('America/New_York'):                        # ...and the copy in New York now: 9:15 there
            (one,) = self.backups.listing()
            self.assertEqual(f"{timezone.localtime(one['when']):%-I:%M %p}", '9:15 AM')
            self.assertIn('Nov 20, 2026, 9:15 AM', self.client.get('/settings/backups/').content.decode())
        # One that does not say (with no offset, or nothing that reads as a time) is as its name says, in the copy's zone.
        for unsaid in ('2026-11-20T08:15:00', 'yesterday', None):
            (moved / 'backup.json').write_text(json.dumps({**said, 'taken': unsaid}))
            with timezone.override('America/New_York'):
                self.assertIn('Nov 20, 2026, 8:15 AM', self.client.get('/settings/backups/').content.decode())

    def test_the_scheduled_backups_kept_are_the_newest_by_when_they_were_taken(self):
        """Found in review: thinning kept the scheduled backups with the latest names. After the copy's zone changes from
        UTC to Central (as a restore brings it), the two taken in UTC bear later names than the two taken since: keeping
        two, it deleted the newest. They are weighed by when they were taken, as they are listed: of the four, all on one
        day long past, the one that shows how things stood as the next day began is the last taken, named in Central."""
        import json
        import time
        now = time.time()
        for name, taken, ago in (('geneseeer-20261128-100000', '2026-11-28T10:00:00+00:00', 7200), ('geneseeer-20261128-110000', '2026-11-28T11:00:00+00:00', 3600),
                                 ('geneseeer-20261128-060000', '2026-11-28T06:00:00-06:00', 1800), ('geneseeer-20261128-070000', '2026-11-28T07:00:00-06:00', 0)):
            made = self.backups.folder() / name
            made.mkdir()
            (made / 'db.sqlite3').write_bytes(b'')
            (made / 'backup.json').write_text(json.dumps({'taken': taken, 'why': 'scheduled'}))
            os.utime(made, (now - ago, now - ago))
        # (What thinning would take away: none is, while the newest is this old, as backups are then failing.)
        self.assertEqual([b['path'].name for b in self.backups.weigh(self.backups.folder()) if not b['due']], ['geneseeer-20261128-070000'])

    def test_backups_are_listed_by_when_they_were_taken_whatever_their_names_say(self):
        """A backup's folder is named for the time in the zone the copy had then. Found in a move to a district's server:
        its first backups were named in the server's UTC, and once the restore brought the place's Central, six hours
        earlier: a backup taken later was listed below them, and "newest" in the list's header, under Health and in
        status named an older one. They are listed by when each says it was taken (or, where it does not say, its name)."""
        import contextlib
        import io
        import json
        import time
        from unittest import mock
        from django.utils import timezone
        from config import cli

        # (All taken first, then named and dated: taking one clears what is past its days, as these are by now.)
        aside = lambda backup, n: backup.rename(backup.parent.parent / f'aside-{n}')         # (two of one second have one name)
        taken_now = iter([aside(self.backups.take('manual'), n) for n in range(3)])

        def made(name, taken):
            backup = next(taken_now)
            said = json.loads((backup / 'backup.json').read_text())
            (backup.rename(self.backups.folder() / name) / 'backup.json').write_text(json.dumps({**said, 'taken': taken}))
        made('geneseeer-20261128-110048-uploaded', '2026-11-28T11:00:48+00:00')         # named in UTC, before the zone changed
        made('geneseeer-20261128-054505', '2026-11-28T05:45:05-06:00')                  # 45 minutes later, named in Central
        made('geneseeer-20261127-230000-manual', None)                                  # one that does not say: as its name says
        with timezone.override('America/Chicago'):
            self.assertEqual([b['name'] for b in self.backups.listing()],
                             ['geneseeer-20261128-054505', 'geneseeer-20261128-110048-uploaded', 'geneseeer-20261127-230000-manual'])
            self.assertIn('Last backup</span> <b>Nov 28, 2026, 5:45 AM</b>', self.client.get('/settings/backups/').content.decode())
            self.assertRegex(self.client.get('/settings/server/').content.decode(), r'Newest backup</span> <b>Nov 28, 2026, 5:45 AM</b>')
            said = io.StringIO()
            with mock.patch.object(self.hosting, 'running', return_value={'pid': os.getpid(), 'port': 8000, 'started': time.time(), 'using': self.hosting.RUNNING}), \
                    contextlib.redirect_stdout(said):
                cli.status(None)
            self.assertIn('Newest backup: Nov 28, 2026, 5:45 AM (scheduled)', said.getvalue())

    def test_what_a_backup_holds_is_chosen_and_the_database_always_is(self):
        self.assertIn('Saved and applied', self.save(holds=['log']))
        (self.hosting.DATA / 'geneseeer.log').write_text('2026-11-13 09:00:00  [server] Started.\n')
        taken = self.backups.take('manual')
        self.assertEqual(sorted(f.name for f in taken.iterdir()), ['backup.json', 'contents.json.gz', 'db.sqlite3', 'geneseeer.log', 'maps', 'models.json.gz'])
        self.assertIn('Failed.', self.client.post('/settings/backups/', {'action': 'settings_save', 'places-shown': '1', 'holds-shown': '1', 'holds': ['everything']}, follow=True).content.decode())

    def test_as_a_copy_starts_one_backup_is_the_whole_setup_and_a_restore_leaves_the_log_here_going_on(self):
        """A backup holds the database, the pictures and files, the settings and both logs, until the Backups page says
        otherwise; and its download, one file, holds all of it. A restore puts back what was recorded, the pictures and
        files and the place's settings. The log here goes on, with what was done since the backup and the restore
        itself: the backup's stays in the backup (it is the whole setup copied into an empty data folder)."""
        import io
        import zipfile
        self.assertEqual((self.hosting.FIELDS['backup_left_out'][0], self.hosting.load()['backup_left_out']), ([],) * 2)
        log, downloads = self.hosting.DATA / 'geneseeer.log', self.hosting.DATA / 'downloads.log'
        log.write_text('2026-11-13 09:00:00  [server] Started.\n')
        downloads.write_text('2026-11-13 09:05:00  [it] driver.exe downloaded\n')
        taken = self.backups.take('manual')
        self.assertEqual(self.backups.told(taken)['holds'], ['database', 'pictures', 'gear', 'downloads', 'settings', 'log'])
        self.assertEqual(((taken / 'geneseeer.log').read_text(), (taken / 'downloads.log').read_text()), (log.read_text(), downloads.read_text()))
        got = self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}', 'confirm-password': 'x'})
        held = zipfile.ZipFile(io.BytesIO(b''.join(got.streaming_content))).namelist()
        self.assertEqual(sorted(held), sorted(['backup.json', 'db.sqlite3', 'downloads.log', 'geneseeer.log', 'hosting.json', f'media/{self.kept}', *self.said()]))
        log.write_text(log.read_text() + '2026-11-13 10:00:00  [it] Changed: something, since the backup.\n')
        self.backups.restore(taken)
        self.assertIn('since the backup', log.read_text())
        self.assertEqual((taken / 'geneseeer.log').read_text(), '2026-11-13 09:00:00  [server] Started.\n')

    def test_downloading_a_backup_that_holds_the_log_says_what_the_log_tells(self):
        """The log tells who logged in, from where, and the names typed at failed logins: a backup's Download dialog says
        so while the log is checked to go into the file (backups.js: a backup that holds none has no box for it), and the
        Help says a backup holds it by default."""
        import html
        import json
        with_log = self.backups.take('manual')
        self.save(holds=['pictures', 'settings'])
        Building.objects.create(name='Westgate')                          # (a backup is taken only where something has changed)
        without = self.backups.take('manual')
        page = self.client.get('/settings/backups/').content.decode()
        held = {name: json.loads(html.unescape(sizes)) for name, sizes in re.findall(r'data-download="([^"]+)"[^>]*data-sizes="([^"]*)"', page)}
        self.assertEqual((sorted(held[with_log.name]), sorted(held[without.name])),
                         (['buildings', 'database', 'downloads', 'gear', 'log', 'models', 'pictures', 'settings'], ['buildings', 'database', 'models', 'pictures', 'settings']))
        self.assertIn('<span data-if-log> and the activity log (who logged in, from where, and the names typed at failed logins)</span>', page)
        self.assertIn('and by default the activity log: who logged in, from where, and the names typed at failed logins', page)

    def test_a_backup_holds_the_log_without_the_setup_links_word(self):
        """While nobody can log in, the server's own line in the log says the setup link (cli.serve), whose word is the way
        in: the data folder's log keeps it, and a backup's log (each part of it, and so the backup's download) has it cut
        out, as the other lines have it."""
        import io
        import zipfile
        word = self.hosting.begin_setup()
        line = f'2026-11-28 02:48:39 [server] This is a new installation, and nobody can log in yet. To set it up, open this link in a browser: http://localhost:8000/welcome/{word}/  (from another computer, use one of this server\'s addresses in place of localhost)\n'
        for name in ('geneseeer.log', 'geneseeer.log.1'):
            (self.hosting.DATA / name).write_text('2026-11-28 02:48:38 [server] Geneseeer 1.0.0 is running.\n' + line)
        taken = self.backups.take()                                         # (the first scheduled one, taken as a new copy starts)
        for name in ('geneseeer.log', 'geneseeer.log.1'):
            kept = (taken / name).read_text()
            self.assertNotIn(word, kept)
            self.assertEqual(kept, '2026-11-28 02:48:38 [server] Geneseeer 1.0.0 is running.\n' + line.replace(word, '…'))
            self.assertIn(word, (self.hosting.DATA / name).read_text())     # (where it may be read: the data folder)
        got = self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}', 'confirm-password': 'x'})
        held = zipfile.ZipFile(io.BytesIO(b''.join(got.streaming_content)))
        self.assertFalse([name for name in held.namelist() if word.encode() in held.read(name)])

    def test_with_edit_off_add_location_is_all_the_tab_takes_and_all_its_save_changes(self):
        from .forms import tracked
        self.save(holds=['log'])                                                # (what a backup holds, as chosen here)
        self.client.cookies[cookie('editing')] = '0'
        form = tracked(self.client.get('/settings/backups/').content.decode())
        self.assertEqual([box.name for box in form.boxes if not box.disabled and box.type != 'hidden'], ['place-new'])
        form.named('place-new')[0].value = str(self.elsewhere)
        sent = form.to_send()
        answer = lambda: self.client.post('/settings/backups/', sent, HTTP_X_REQUESTED_WITH='fetch').json()
        self.assertEqual(answer(), {'ok': False, 'password': True, 'message': 'Enter your password to add a backup location: each backup holds every account.'})
        sent['confirm-password'] = ['x']
        self.assertEqual(answer(), {'ok': True})
        self.assertEqual((self.hosting.load()['backup_places'], self.hosting.load()['backup_left_out']), ([str(self.elsewhere)], ['pictures', 'gear', 'downloads', 'settings']))

    def test_a_backup_goes_to_every_place_and_unchanged_pictures_are_shared_not_copied(self):
        first = self.backups.take('manual')
        self.assertIn('1 existing backup copied to it', self.save(**{'place-new': str(self.elsewhere)}))
        Building.objects.create(name='Westgate')                          # (a backup is taken only where something has changed)
        second = self.backups.take('manual')
        for place in (self.backups.folder(), self.elsewhere):
            self.assertEqual(sorted(f.name for f in place.iterdir() if f.is_dir()), sorted([first.name, second.name]))
            a, b = place / first.name / 'media' / self.kept, place / second.name / 'media' / self.kept
            self.assertTrue(a.samefile(b))                                  # one copy of the picture, in both backups
        self.assertEqual({len(b['places']) for b in self.backups.listing()}, {2})
        self.assertIn(str(self.elsewhere), self.client.get('/settings/backups/').content.decode())

    def test_a_place_that_cannot_share_pictures_holds_them_whole_and_says_so_once(self):
        from unittest import mock
        self.backups._cannot_share.clear()
        first = self.backups.take('manual')
        with mock.patch('os.link', side_effect=OSError('no links here')), self.assertLogs('geneseeer', 'WARNING') as said:
            Building.objects.create(name='Westgate')                      # (a backup is taken only where something has changed)
            second = self.backups.take('manual')
            Building.objects.create(name='Eastgate')
            third = self.backups.take('manual')
        a, b = (self.backups.folder() / taken.name / 'media' / self.kept for taken in (first, second))
        self.assertTrue(b.is_file() and not a.samefile(b) and (self.backups.folder() / third.name / 'media' / self.kept).is_file())
        self.assertEqual([line.count('full copy of every picture') for line in said.output], [1])        # once, however many backups follow

    def test_a_place_that_cannot_be_written_to_is_refused_and_a_path_must_be_whole(self):
        blocked = Path(tempfile.mkdtemp()) / 'a file'
        self.addCleanup(shutil.rmtree, blocked.parent, ignore_errors=True)
        blocked.write_text('in the way')
        for bad in (blocked / 'under', 'backups'):
            page = self.client.post('/settings/backups/', {'action': 'settings_save', 'places-shown': '1', 'place-new': str(bad), 'confirm-password': 'x'}, follow=True).content.decode()
            self.assertIn('Failed.', page, bad)
            self.assertNotIn('Enter your password', page)                  # (refused for the place itself, not for want of a password)
        self.assertEqual(self.hosting.load()['backup_places'], [])

    def test_a_place_out_of_reach_is_passed_over_and_given_what_it_missed(self):
        self.save(**{'place-new': str(self.elsewhere)})
        note = self.elsewhere / self.backups.MARK
        note.unlink()                                                   # as when a share is not connected: the folder is there, bare
        with self.assertLogs('geneseeer', 'WARNING') as logged:
            missed = self.backups.take('manual')
        self.assertIn('could not be copied', logged.output[0])
        self.assertFalse((self.elsewhere / missed.name).exists())
        self.assertIn('Unreachable', self.client.get('/settings/backups/').content.decode())
        note.write_text(self.backups.NOTE + self.hosting.installation() + '\n')
        again = self.backups.take('manual')
        self.assertTrue((self.elsewhere / missed.name).is_dir() and (self.elsewhere / again.name).is_dir())

    def test_a_restore_brings_back_what_was_recorded_its_pictures_and_its_settings_and_the_servers_only_when_asked(self):
        from inventory.models import Product
        self.save(**{'place-new': str(self.elsewhere)})
        before = self.backups.take('manual')
        self.model.delete()
        (self.media / self.kept).unlink()
        tries = self.hosting.load()['throttle_tries']
        self.hosting.save({'backup_history': '2y', 'throttle_tries': tries + 1, 'link_address': 'https://maps.school.example'})
        self.backups.restore(before)
        self.assertEqual(Product.objects.get().picture.name, self.kept)
        self.assertTrue((self.media / self.kept).is_file())
        settings = lambda: (self.hosting.load()['backup_history'], self.hosting.load()['throttle_tries'], self.hosting.load()['link_address'])
        self.assertEqual(settings(), ('2y', tries, 'https://maps.school.example'))          # the place's come back with its data; this server's stay as they are
        self.hosting.save({'throttle_tries': tries + 1})
        self.assertEqual(self.backups.restore(before, server=True)[2], True)
        self.assertEqual(settings(), ('2y', tries, ''))     # and asked for, the server's too, but not how backups are kept: that would thin away those taken since
        # Lost here altogether, it still comes back from the other place.
        Product.objects.all().delete()
        (self.media / self.kept).unlink()
        import shutil
        shutil.rmtree(self.backups.folder() / before.name)
        self.backups.restore(self.backups.find(before.name))
        self.assertTrue((self.media / self.kept).is_file())
        for b in self.backups.listing():                                # removing one removes it from every place
            self.backups.remove(b['name'])
        self.assertEqual((self.backups.listing(), [f for f in self.elsewhere.iterdir() if f.is_dir()]), ([], []))

    def test_a_backup_elsewhere_is_this_servers_only_with_its_seal_and_otherwise_never_brings_its_server_settings(self):
        import json
        self.save(**{'place-new': str(self.elsewhere)})
        taken = self.backups.take('manual')
        copy = self.elsewhere / taken.name
        self.assertTrue(self.backups.sealed(copy) and self.backups.ours(copy))
        # Planted there by someone who can write to the share: a backup with no seal, or one that was changed.
        planted = self.elsewhere / 'geneseeer-20261120-010000-manual'
        shutil.copytree(copy, planted)
        self.assertFalse(self.backups.ours(planted), 'a copy under another name carries a seal made for its own')
        said, settings = json.loads((copy / 'backup.json').read_text()), (copy / 'hosting.json').read_text()
        rewrite = lambda name, text: ((copy / name).unlink(), (copy / name).write_text(text))      # (a file of its own: on one disk, a copy shares the original's)
        rewrite('hosting.json', json.dumps({**json.loads(settings), 'proxy': '203.0.113.9'}))
        self.assertFalse(self.backups.sealed(copy))
        rewrite('hosting.json', settings)
        self.assertTrue(self.backups.sealed(copy))                                  # (as it was: it holds again)
        rewrite('backup.json', json.dumps({**said, 'seal': '0' * 64}))
        self.assertFalse(self.backups.sealed(copy))
        rewrite('hosting.json', json.dumps({**json.loads(settings), 'proxy': '203.0.113.9'}))
        shutil.rmtree(planted)
        shutil.rmtree(taken)                                                    # (only the copy elsewhere is left: it is the one restored)
        self.hosting.save({'throttle_tries': 9})
        page = self.client.get('/settings/backups/').content.decode()
        self.assertIn('Not sealed', page)
        self.assertIn('This backup is not sealed by this server', page)
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'with_settings': 'on', 'confirm-password': 'x'}, follow=True)
        self.assertIn('Its server settings were not restored: it is not sealed by this server.', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(self.hosting.load()['proxy'], '')                  # (never the planted proxy, which would let any address be claimed)
        self.assertEqual(self.hosting.load()['throttle_tries'], json.loads(settings)['throttle_tries'])          # (the place's settings come with its data, as from anywhere)

    def test_the_settings_put_back_are_the_very_ones_whose_seal_was_checked(self):
        """A share someone else can write to. The settings file swapped after the list was looked at (its time set
        back, so a cache by time alone took it as the one checked), or between the check and the restore: what is
        applied is never the swapped file."""
        import json
        self.save(**{'place-new': str(self.elsewhere)})
        taken = self.backups.take('manual')
        copy = self.elsewhere / taken.name
        shutil.rmtree(taken)                                                    # (only the copy elsewhere is left: it is the one restored)
        held = copy / 'hosting.json'
        sealed_with, was = held.read_text(), held.stat()
        planted = json.dumps({**json.loads(sealed_with), 'proxy': '203.0.113.9'})
        self.assertTrue(self.backups.sealed(copy))                              # (looked at in the list: the answer is kept)
        held.unlink()
        held.write_text(planted)
        os.utime(held, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.assertFalse(self.backups.sealed(copy))
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'with_settings': 'on', 'confirm-password': 'x'}, follow=True)
        self.assertIn('Its server settings were not restored: it is not sealed by this server.', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(self.hosting.load()['proxy'], '')
        # Swapped between the check and its use: the file is read once, and what is applied is what was checked.
        held.unlink()
        held.write_text(sealed_with)
        read, reading = [], Path.read_bytes

        def swapped(path):
            if path == held:
                read.append(path)
                path.unlink()
                path.write_text(planted)                                        # (the moment after it is read)
                return sealed_with.encode()
            return reading(path)
        from unittest import mock
        with mock.patch.object(Path, 'read_bytes', swapped):
            came = self.backups.restore(copy, server=True)[2]
        self.assertEqual((len(read), came, self.hosting.load()['proxy']), (1, True, ''))

    def test_a_backup_json_that_cannot_be_read_leaves_the_page_open(self):
        """What a backup says of itself (backup.json) may be anything, in a backup location others can write to above all:
        one nested past what the reader takes says nothing, and the Backups page opens all the same, the one elsewhere
        not taken for this server's."""
        self.save(**{'place-new': str(self.elsewhere)})
        here = self.backups.take('manual')
        there = self.backups.take('manual')
        for backup in (here, self.elsewhere / there.name):
            (backup / 'backup.json').unlink()                   # (a file of its own: on one disk, a copy shares the original's)
            (backup / 'backup.json').write_bytes(b'[' * 200000 + b']' * 200000)
        shutil.rmtree(there)                                    # (only the one elsewhere is left of it)
        page = self.client.get('/settings/backups/')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.backups.told(here), {})
        self.assertFalse(self.backups.sealed(self.elsewhere / there.name))
        self.assertIn('Not sealed', page.content.decode())

    def test_a_file_changed_in_a_backup_is_not_put_back(self):
        from inventory import downloads
        from inventory.models import Download
        made = downloads.take(SimpleUploadedFile('setup.exe', b'the real installer'), self.it)
        taken = self.backups.take('manual')
        kept = taken / 'files' / made.file.name
        kept.unlink()                                       # (shared with the data folder's own: changed, it would change that one too)
        kept.write_bytes(b'something else altogether')
        (self.hosting.DATA / 'files' / made.file.name).unlink()
        with self.assertLogs('geneseeer', 'ERROR') as logged:
            missed = self.backups.restore(taken)[1]
        self.assertFalse((self.hosting.DATA / 'files' / made.file.name).exists())
        self.assertIn('not what the backup\'s database recorded', ' '.join(logged.output))
        self.assertEqual(missed, '1 file was not put back: changed after the backup was made. Activity names it.')       # (said where it was asked, too)
        self.assertEqual(Download.objects.get().sha256, made.sha256)

    def test_a_backup_that_is_the_way_back_holds_pictures_files_and_settings_whatever_backups_hold(self):
        self.hosting.save({'backup_left_out': ['pictures', 'gear', 'downloads', 'settings', 'log']})
        self.assertEqual(sorted(f.name for f in self.backups.take('manual').iterdir()), ['backup.json', 'contents.json.gz', 'db.sqlite3', 'maps', 'models.json.gz'])
        for why, holds in (('before-restore', ['pictures', 'gear', 'downloads', 'settings']), ('before-replace', ['pictures', 'gear', 'downloads']),
                           ('before-import', ['pictures', 'gear', 'downloads'])):
            Building.objects.create(name=why)                             # (a backup is taken only where something has changed)
            taken = self.backups.take(why)
            self.assertEqual((taken / 'media' / self.kept).stat().st_ino, (self.media / self.kept).stat().st_ino, why)         # shared with the one in use, not copied
            self.assertEqual((taken / 'hosting.json').is_file(), 'settings' in holds, why)
            self.assertEqual(next(b for b in self.backups.listing() if b['name'] == taken.name)['holds'], holds, why)
        self.assertEqual({b['why'] for b in self.backups.listing()}, {'Manual', 'Before restore', 'Before replacing a building', 'Before an import'})

    def test_what_a_way_back_holds_beyond_what_backups_hold_stays_in_the_data_folder(self):
        self.save(**{'place-new': str(self.elsewhere)})
        self.hosting.save({'backup_left_out': ['pictures', 'gear', 'downloads', 'settings', 'log']})
        taken = self.backups.take('before-restore')
        there = self.elsewhere / taken.name
        self.assertTrue((taken / 'media' / self.kept).is_file() and (taken / 'hosting.json').is_file())
        self.assertEqual(sorted(f.relative_to(there).as_posix() for f in there.rglob('*') if f.is_file()), sorted(['backup.json', 'db.sqlite3', *self.said()]))
        self.assertEqual((self.backups.sealed(there), self.backups.told(there)['holds']), (True, ['database']))         # its own account of itself there, sealed as this server's
        self.hosting.save({'backup_left_out': ['gear', 'downloads', 'log']})
        whole = self.backups.take('before-restore')                     # (where backups hold them anyway, the place has them as ever)
        self.assertTrue((self.elsewhere / whole.name / 'media' / self.kept).is_file())

    def test_a_restore_is_undone_with_its_pictures_where_backups_hold_none_and_the_sweep_has_been(self):
        import time
        from inventory.models import Product
        self.hosting.save({'backup_left_out': ['pictures', 'gear', 'downloads', 'log']})
        then = self.backups.take('manual')
        since = Product(maker='Aruba', name='AP-635', picture=picture('ap 635.png'))
        since.save()
        added = self.media / since.picture.name
        safety = self.backups.restore(then)[0]
        self.assertFalse(Product.objects.filter(name='AP-635').exists())
        now = time.time()
        self.backups.sweep(now=now)
        self.backups.sweep(now=now + 25 * 3600)
        self.assertFalse(added.exists())                # nobody's since the restore: swept away, a day on
        self.backups.restore(safety)
        self.assertTrue(Product.objects.filter(name='AP-635').exists() and added.is_file())           # undone, its picture with it

    def test_a_restore_that_cannot_back_up_the_data_first_is_refused_with_nothing_changed(self):
        import sqlite3
        from unittest import mock
        taken = self.backups.take('manual')
        Building.objects.create(name='Since')
        for failed in (sqlite3.OperationalError('database or disk is full'), OSError(28, 'No space left on device')):
            with mock.patch.object(self.backups, 'take', side_effect=failed), self.assertLogs('geneseeer', 'ERROR'):
                with self.assertRaisesRegex(ValueError, r'could not be backed up first .*Nothing was changed\.'):
                    self.backups.restore(taken)
            self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['Northgate', 'Since'])
        with mock.patch.object(self.backups, 'take', side_effect=sqlite3.OperationalError('database or disk is full')), self.assertLogs('geneseeer', 'ERROR'):
            r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'confirm-password': 'x'}, follow=True)
        said = ' '.join(str(m) for m in r.context['messages'])
        self.assertIn('Nothing was changed.', said)
        self.assertNotIn('is kept as', said)            # no backup was taken: none is said to have been
        self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['Northgate', 'Since'])

    def test_data_that_cannot_be_read_is_set_aside_and_the_restore_goes_ahead_saying_so(self):
        import sqlite3
        from unittest import mock
        self.assertEqual(self.backups.damaged(), '')
        taken = self.backups.take('manual')
        Building.objects.create(name='Since')
        aside = Path('db.sqlite3.damaged-20261126-120000')
        with mock.patch.object(self.backups, 'take', side_effect=sqlite3.DatabaseError('database disk image is malformed')), \
                mock.patch.object(self.backups, 'damaged', return_value='database disk image is malformed'), \
                mock.patch.object(self.backups, 'set_aside', return_value=aside) as set_aside, self.assertLogs('geneseeer', 'ERROR'):
            r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'confirm-password': 'x'}, follow=True)
        said = ' '.join(str(m) for m in r.context['messages'])
        set_aside.assert_called_once()
        self.assertIn(f'it was set aside as {aside.name} in the data folder.', said)
        self.assertNotIn('is kept as', said)
        self.assertEqual(list(Building.objects.values_list('name', flat=True)), ['Northgate'])

    def test_a_database_set_aside_is_moved_whole_with_its_journal(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / 'db.sqlite3').write_bytes(b'not a database')
        (folder / 'db.sqlite3-journal').write_bytes(b'half a change')
        aside = self.backups.set_aside(folder / 'db.sqlite3')
        self.assertRegex(aside.name, r'^db\.sqlite3\.damaged-\d{8}-\d{6}$')
        self.assertEqual(sorted(p.name for p in folder.iterdir()), [aside.name, aside.name + '-journal'])
        self.assertEqual(aside.read_bytes(), b'not a database')
        self.assertIsNone(self.backups.set_aside(folder / 'db.sqlite3'))            # (nothing there to move)

    def test_what_a_backup_brought_in_or_a_restore_left_half_done_is_cleared_away(self):
        import time
        folder = self.backups.folder()
        old, arriving = folder / 'geneseeer-20260101-000000-uploaded.upload', folder / 'geneseeer-20260101-000001-uploaded.upload'
        for left in (old, arriving):
            left.write_bytes(b'half a backup')
        os.utime(old, (time.time() - 7200,) * 2)
        self.backups.thin(folder)
        self.assertEqual((old.exists(), arriving.exists()), (False, True))          # an hour on; one still arriving is left alone
        half = self.media / 'models' / '.ap_515-abcdefg.webp.0a1b2c3d'                # as put_back names one until it is whole
        half.write_bytes(b'half a picture')
        self.backups.sweep(now=time.time())
        self.assertTrue(half.exists())
        self.backups.sweep(now=time.time() + 25 * 3600)
        self.assertEqual((half.exists(), (self.media / self.kept).is_file()), (False, True))           # a day on it goes; what is in use stays

    def test_a_restore_is_marked_while_it_is_under_way_and_one_cut_short_is_said(self):
        import logging
        from unittest import mock
        from config import cli
        taken = self.backups.take('manual')
        seen, usual = [], self.backups.put_back
        with mock.patch.object(self.backups, 'put_back', side_effect=lambda backup: (seen.append(self.backups.unfinished()), usual(backup))[1]):
            self.backups.restore(taken)
        self.assertEqual((seen, self.backups.unfinished()), ([taken.name], ''))        # there while it was put in place, gone once it was whole
        (self.hosting.DATA / 'restoring').write_text(taken.name + '\n')                 # as a restore leaves it when the server stops under it
        with self.assertLogs('geneseeer', 'ERROR') as logged:
            cli.said_if_unfinished(logging.getLogger('geneseeer'))
        self.assertIn(f'The restore of {taken.name} did not finish', logged.output[0])
        self.client.force_login(self.it)
        self.assertIn(f'The restore of {taken.name} did not finish.', self.client.get('/settings/backups/').content.decode())
        self.backups.restore(taken)
        self.client.force_login(self.it)
        self.assertNotIn('did not finish', self.client.get('/settings/backups/').content.decode())            # restored again, and whole

    def test_a_location_out_of_reach_is_said_under_health_and_by_status(self):
        import contextlib
        import io
        import time
        from unittest import mock
        from config import cli
        self.save(**{'place-new': str(self.elsewhere)})
        self.backups.take('manual')
        self.assertNotIn('backup location unreachable', self.client.get('/settings/server/').content.decode())
        (self.elsewhere / self.backups.MARK).unlink()           # (as a share that is not connected: a folder is there, its note is not)
        self.assertIn('1 backup location unreachable: nothing is copied there.', self.client.get('/settings/server/').content.decode())
        said = io.StringIO()
        with mock.patch.object(self.hosting, 'running', return_value={'pid': os.getpid(), 'port': 8000, 'started': time.time(), 'using': self.hosting.RUNNING}), contextlib.redirect_stdout(said):
            cli.status(None)
        self.assertIn(f'Backup location {self.elsewhere}: unreachable, so nothing is copied there', said.getvalue())

    def test_a_backup_with_no_admin_restored_says_so_and_the_login_page_makes_its_setup_link(self):
        import sqlite3
        taken = self.backups.take('manual')
        with sqlite3.connect(taken / 'db.sqlite3') as before_setup:         # as one taken before the copy was set up: nobody in it
            before_setup.execute('delete from inventory_account')
            before_setup.execute('delete from auth_user')
        self.addCleanup(self.hosting.end_setup)
        with self.assertLogs('geneseeer.setup', 'INFO') as logged:          # (the restore sends its admin on to the login page, which makes the link: security.needs_setup)
            r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'confirm-password': 'x'}, follow=True)
        self.assertIn('The backup has no admin account: create one with the setup link, which the login page says where to find.', ' '.join(str(m) for m in r.context['messages']))
        self.assertIn('has not been set up yet', r.content.decode())
        self.assertIn(f'/welcome/{self.hosting.awaiting_setup()}/', logged.output[0])       # the link the page speaks of is made, and in the log

    def test_a_settings_file_that_cannot_be_written_is_said_and_nothing_is_left_beside_it(self):
        from unittest import mock
        self.hosting.save({'site_name': 'Then'})
        with mock.patch('pathlib.Path.replace', side_effect=OSError(28, 'No space left on device')):
            with self.assertRaises(OSError):
                self.hosting.save({'site_name': 'Since'})
            self.assertFalse((self.hosting.DATA / 'hosting.tmp').exists())
            self.assertIn('The settings could not be saved (No space left on device). Nothing was changed.', self.save(backup_every='hour', backup_history='2y'))
            with self.assertLogs('geneseeer', 'ERROR'):
                r = self.client.post('/settings/appearance/', {'site_name': 'Since'}, follow=True)
            self.assertIn('The settings file could not be written (No space left on device), so these stay as they were: Name.', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual((self.hosting.load()['site_name'], self.hosting.load()['backup_every']), ('Then', 'day'))

    def test_a_backup_downloaded_as_one_file_can_be_taken_in_elsewhere(self):
        import io
        import zipfile
        from inventory.models import Product
        taken = self.backups.take('manual')
        got = b''.join(self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}', 'confirm-password': 'x'}).streaming_content)
        self.assertEqual(sorted(zipfile.ZipFile(io.BytesIO(got)).namelist()), sorted(['backup.json', 'db.sqlite3', 'hosting.json', f'media/{self.kept}', *self.said()]))
        # As on a new machine: nothing recorded, no pictures, no backups.
        Product.objects.all().delete()
        (self.media / self.kept).unlink()
        self.backups.remove(taken.name)
        r = self.client.post('/settings/backups/', {'action': 'backup_upload', 'file': SimpleUploadedFile('carried.zip', got)}, follow=True)
        self.assertIn('Backup added from carried.zip', ' '.join(str(m) for m in r.context['messages']))
        self.assertFalse(Product.objects.exists())                      # (added to the list, and nothing changed: its page restores it)
        (up,) = [b for b in self.backups.listing() if b['kind'] == 'uploaded']
        self.assertEqual(up['note'], 'carried.zip')
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{up["name"]}', 'confirm-password': 'x'}, follow=True)
        self.assertIn('Restored the uploaded backup of', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(Product.objects.get().picture.name, self.kept)
        self.assertTrue((self.media / self.kept).is_file())
        junk = self.client.post('/settings/backups/', {'action': 'backup_upload', 'file': SimpleUploadedFile('x.zip', b'PK not really')}, follow=True)
        self.assertIn('Failed.', junk.content.decode())
        self.assertEqual([b['why'] for b in self.backups.listing() if b['why'] == 'Uploaded'], ['Uploaded'])        # the junk did not stay

    def test_a_backup_this_version_cannot_read_is_listed_and_its_restore_refused(self):
        """One whose database took steps this version does not know (a test version's from before 1.0, or a newer one's):
        it can be downloaded and deleted like any other; a restore of it is refused, saying why, and nothing changes."""
        import sqlite3
        from .test_migrations import BETA, REFUSED_BACKUP
        older = self.backups.take('manual')
        Building.objects.create(name='Westgate')                          # (a backup is taken only where something has changed)
        self.backups.take('manual')
        with sqlite3.connect(older / 'db.sqlite3') as db:
            db.execute("delete from django_migrations where app = 'inventory'")
            db.executemany("insert into django_migrations (app, name, applied) values ('inventory', ?, '2026-11-20 03:00')", [(name,) for name in BETA])
        db.close()
        page = self.client.get('/settings/backups/').content.decode()
        row = lambda name: next(part for part in page.split('<tr>') if name in part)
        for offered in (f'data-download="{older.name}"', f'value="backup_delete:{older.name}"'):
            self.assertIn(offered, row(older.name))
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{older.name}', 'confirm-password': 'x'}, follow=True)
        self.assertIn(REFUSED_BACKUP, ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['Northgate', 'Westgate'])

    def test_a_backup_holds_no_sessions_and_a_restore_logs_out_everyone_but_whoever_asked(self):
        import sqlite3
        from django.contrib.sessions.models import Session
        other = self.client_class()
        other.force_login(self.viewer)
        self.assertEqual(Session.objects.count(), 2)
        taken = self.backups.take('manual')
        held = sqlite3.connect(taken / 'db.sqlite3')
        self.assertEqual(held.execute('select count(*) from django_session').fetchone()[0], 0)
        self.assertEqual(held.execute('select count(*) from auth_user').fetchone()[0], 2)        # the logins themselves are in it
        held.close()
        self.assertNotIn(self.client.session.session_key.encode(), (taken / 'db.sqlite3').read_bytes())
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'confirm-password': 'x'}, follow=True)
        self.assertIn('Everyone else has been logged out', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(self.client.get('/settings/backups/').status_code, 200)                 # still in
        self.assertEqual(other.get('/').status_code, 302)                                        # out
        self.assertEqual(Session.objects.count(), 1)


class PictureTests(Base):
    """Every picture brought in is kept in one form, under a name of its own."""

    def test_a_picture_is_kept_as_webp_no_larger_than_its_kind_needs(self):
        from PIL import Image
        from inventory.models import Product
        names = set()
        for n in range(2):
            p = Product(maker='HP', name=f'M{n}', picture=picture('front view.PNG', size=(2400, 1200)))
            p.full_clean()
            p.save()
            names.add(p.picture.name)
            with Image.open(p.picture.path) as kept:
                self.assertEqual((kept.format, kept.size), ('WEBP', (640, 320)))
        self.assertEqual(len(names), 2)                                 # the same file twice: two names
        for name in names:
            self.assertRegex(name, r'^models/front_view-[a-z0-9]{7}\.webp$')
        self.floor.underlay = picture('scan.png', size=(5000, 2500))
        self.floor.save()
        with Image.open(self.floor.underlay.path) as kept:
            self.assertEqual(kept.size, (4000, 2000))

    def test_a_file_that_is_not_a_picture_is_refused_whatever_it_is_called(self):
        from django.core.exceptions import ValidationError
        from inventory.models import Product
        fake = Product(maker='HP', name='M1', picture=SimpleUploadedFile('real.png', b'not a picture at all'))
        with self.assertRaisesMessage(ValidationError, 'not a supported image'):
            fake.full_clean()


@functools.cache
def a_certificate():
    """A certificate and its key to test https with: (the two files), or None where they cannot be made. They
    are made as the tests run, with the system's own `openssl` command, for maps.school.example and good for a
    century; they protect nothing and are gone when the tests end. No key of any kind is kept in the source."""
    if not shutil.which('openssl'):
        return None
    folder = Path(tempfile.mkdtemp(prefix='geneseeer-tests-'))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    for unlocked in ('-nodes', '-noenc'):               # (the same thing, as older and newer versions of openssl call it)
        made = subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', unlocked, '-days', '36500',
                               '-subj', '/CN=maps.school.example', '-addext', 'subjectAltName=DNS:maps.school.example,DNS:localhost,IP:127.0.0.1',
                               '-keyout', str(folder / 'key.pem'), '-out', str(folder / 'certificate.pem')], capture_output=True)
        if made.returncode == 0:
            return str(folder / 'certificate.pem'), str(folder / 'key.pem')
    return None


def free_ports(count):
    """Ports nothing on this machine listens on now, as many as asked for (each held until all are found, so that no
    two are the same)."""
    import socket
    held = [socket.socket() for _ in range(count)]
    try:
        for probe in held:
            probe.bind(('127.0.0.1', 0))
        return [probe.getsockname()[1] for probe in held]
    finally:
        for probe in held:
            probe.close()


class HttpsTests(Base):
    """https with a certificate of our own: one that cannot be used is refused when saved and never locks anyone out."""

    def certificate(self):
        made = a_certificate()
        if not made:
            self.skipTest('needs the openssl command, to make a certificate to test with')
        return made

    def test_a_certificate_says_what_it_is_for_and_one_that_cannot_be_used_says_why(self):
        from config import web
        certificate, its_key = self.certificate()
        self.assertEqual(web.certificate_problem(certificate, its_key), '')
        facts = web.certificate_facts(certificate)
        self.assertIn('maps.school.example', facts['names'])
        self.assertGreater(facts['until'].year, 2100)
        # A file that is not there, or may not be read, is named, and so is the account that tried (found on a district's
        # server, where it said only "a file is missing, or cannot be read by the account Geneseeer runs as").
        import os
        import pwd
        account = pwd.getpwuid(os.geteuid()).pw_name
        self.assertEqual(web.certificate_problem('/nowhere/certificate.pem', its_key),
                         f'the certificate file /nowhere/certificate.pem cannot be read by {account}, the account Geneseeer runs as')
        locked = Path(tempfile.mkdtemp(prefix='geneseeer-tests-')) / 'x.key'
        self.addCleanup(shutil.rmtree, locked.parent, ignore_errors=True)
        shutil.copyfile(its_key, locked)
        locked.chmod(0)
        if not os.access(locked, os.R_OK):                              # (an account that may read anything reads it all the same)
            self.assertEqual(web.certificate_problem(certificate, str(locked)), f'the private key {locked} cannot be read by {account}, the account Geneseeer runs as')
        self.assertIn('PEM', web.certificate_problem(__file__, its_key))
        self.assertIn('are required', web.certificate_problem(certificate, ''))
        self.assertEqual(web.certificate_facts(__file__), {})

    def test_the_page_takes_a_certificate_that_works_and_refuses_one_that_does_not(self):
        from config import hosting
        certificate, its_key = self.certificate()
        self.client.force_login(self.it)
        save = lambda **files: self.client.post('/settings/server/', {'action': 'settings_save', **files}, follow=True).content.decode()
        self.assertIn('cannot be used', save(certificate='/nowhere/certificate.pem', certificate_key=its_key))
        self.assertEqual(hosting.load()['certificate'], '')
        self.assertIn('next time the server starts', save(certificate=certificate, certificate_key=its_key))
        self.assertEqual(hosting.load()['certificate'], certificate)
        page = self.client.get('/settings/server/').content.decode()
        self.assertIn('maps.school.example', page)                     # the page says what the certificate is for

    def test_the_server_speaks_https_with_a_certificate_and_keeps_to_this_machine_when_it_cannot_be_used(self):
        from unittest import mock

        from config import hosting, web
        certificate, its_key = self.certificate()
        app = lambda environ, start: []
        using = {'listen': 'local', 'certificate': certificate, 'certificate_key': its_key}
        with mock.patch.dict(hosting.RUNNING, using):
            server, https = web.build(app, 0)                           # (port 0: any free one)
            server.stop()
            self.assertTrue(https and server.ssl_adapter)
        # Set to answer the whole network, with a certificate that has gone missing: not in the clear, it does not.
        with mock.patch.dict(hosting.RUNNING, {**using, 'listen': 'all', 'certificate': '/nowhere/certificate.pem'}), self.assertLogs('geneseeer', 'ERROR') as logged:
            server, https = web.build(app, 0)
            listening_on = server.bind_addr[0]
            server.stop()
        self.assertFalse(https or server.ssl_adapter)
        self.assertEqual(listening_on, '127.0.0.1')
        self.assertIn('answers only on this machine', logged.output[0])

    def test_with_a_certificate_that_cannot_be_used_the_way_in_is_said_as_it_is(self):
        """Found on a district's server: Help named http://localhost:8000/ as the way in while the server answered at
        http://localhost:443/ (the port set for https), on a server with no browser; and `status` called its keeping to
        this machine "Applies after restart: Listen on local -> all", as though a restart alone would change it."""
        import contextlib
        import io
        import time
        from unittest import mock

        from config import cli, hosting
        self.client.force_login(self.it)
        unusable = {'certificate': '/nowhere/certificate.pem', 'certificate_key': '/nowhere/key.pem'}
        hosting.save({'port': 443, **unusable})
        page = self.client.get('/settings/server/').content.decode()
        self.assertIn('<code>http://localhost:443/</code> still opens this page', page)
        self.assertIn('<code>ssh -L 8443:localhost:443 SERVER</code> and open <code>http://localhost:8443/</code>', page)
        # The server as it runs with that certificate: kept to this machine, whatever Listen on says.
        using = {**hosting.RUNNING, 'port': 443, 'listen': 'local', **unusable}
        said = io.StringIO()
        with mock.patch.object(hosting, 'running', return_value={'pid': os.getpid(), 'port': 443, 'started': time.time(), 'using': using, 'https': False}), \
                contextlib.redirect_stdout(said):
            cli.status(None)
        self.assertNotIn('Applies after restart: Listen on', said.getvalue())
        self.assertIn('Listen on: this server only, because the certificate cannot be used (the certificate file /nowhere/certificate.pem cannot be read by ', said.getvalue())
        with mock.patch.dict(hosting.RUNNING, using), mock.patch.object(hosting, 'HTTPS', False):
            page = self.client.get('/settings/server/').content.decode()
        self.assertNotIn('take effect after a restart', page)
        self.assertNotIn('takes effect after a restart', page)
        self.assertIn('Currently: this server only, as the certificate could not be used (see HTTPS)', page)

    def test_the_help_says_how_to_install_the_pair_for_the_account_geneseeer_runs_as(self):
        """From a second rehearsal of the move: the Help asked for "PEM files Geneseeer can read", and a key it could not read
        was refused with no word on how. The Help shows the three lines of Option 1 in docs/server.md, for the account it
        runs as, and the refusal points there."""
        import pwd
        from config import hosting
        account = pwd.getpwuid(os.geteuid()).pw_name
        self.client.force_login(self.it)
        page = self.client.get('/settings/server/').content.decode()
        self.assertIn(f'<pre>sudo install -d -o {account} -m 700 /etc/geneseeer\nsudo install -o {account} -m 644 certificate.pem /etc/geneseeer/certificate.pem\n'
                      f'sudo install -o {account} -m 600 key.pem /etc/geneseeer/key.pem</pre>', page)
        refused = self.client.post('/settings/server/', {'action': 'settings_save', 'port': '8000', 'listen': 'all', 'timezone': hosting.RUNNING['timezone'],
                                                         'certificate': '/nowhere/certificate.pem', 'certificate_key': '/nowhere/key.pem'}, follow=True).content.decode()
        self.assertIn('Nothing was changed. Help, under HTTPS setup, shows how to install the pair for it.', refused)

    def test_a_server_page_left_open_does_not_put_back_what_was_changed_since(self):
        import re
        from config import hosting
        self.client.force_login(self.it)
        seen = re.search(r'name="seen" value="([^"]*)"', self.client.get('/settings/server/').content.decode()).group(1)
        hosting.save({'hosts': ['maps.example.org']})                  # (changed from somewhere else meanwhile)
        r = self.client.post('/settings/server/', {'action': 'settings_save', 'seen': seen, 'port': str(hosting.load()['port']), 'listen': hosting.load()['listen'],
                                                   'timezone': hosting.RUNNING['timezone'], 'hosts': ''}, follow=True).content.decode()
        self.assertIn('Someone else changed this while you had the page open.', r)
        self.assertEqual(hosting.load()['hosts'], ['maps.example.org'])

    def test_the_help_sends_a_proxy_to_the_port_geneseeer_will_have_behind_it(self):
        """Found in review: Option 2 in the Help named the port the server ran on, which is 443 while it serves https of its
        own: proxy_pass http://127.0.0.1:443. Behind a proxy, which takes 80 and 443, Geneseeer is on 8000, and the Help
        says to move it there first; on any other port, it stays where it is."""
        from config import hosting
        self.client.force_login(self.it)
        for port, behind, moved in ((443, 8000, True), (80, 8000, True), (8000, 8000, False), (8123, 8123, False)):
            hosting.save({'port': port})
            page = self.client.get('/settings/server/').content.decode()
            self.assertIn(f'proxy_pass http://127.0.0.1:{behind};', page, port)
            self.assertIn(f'reverse_proxy 127.0.0.1:{behind}', page, port)
            self.assertIn(f'<code>http://127.0.0.1:{behind}</code> from a proxy on this server', page, port)
            self.assertEqual('first move Geneseeer off them' in page, moved, port)

    def asked(self, certificate, https_port, http_port):
        """What a copy serving its own https on https_port, with its redirect on http_port, answers for the login page:
        [the https port's status, where the redirect sends], None for a port where nothing answers."""
        import http.client
        import ssl
        said = []
        for asking in (http.client.HTTPSConnection('127.0.0.1', https_port, timeout=3, context=ssl.create_default_context(cafile=certificate)),
                       http.client.HTTPConnection('127.0.0.1', http_port, timeout=3)):
            try:
                asking.request('GET', '/accounts/login/', headers={'Host': 'localhost'})
                answer = asking.getresponse()
                said.append(answer.getheader('Location') or answer.status)
            except OSError:
                said.append(None)
            finally:
                asking.close()
        return said

    def test_the_redirect_beside_the_server_stops_with_it_even_as_it_starts(self):
        """With https on its usual port, plain http's usual port sends people over (web.build): a server of its own,
        whose workers were never stopped, and kept the process from ending (see the next test). It stops with the server,
        and it does when the server is asked to stop as it starts too (a signal, which arrives as KeyboardInterrupt).
        (Two free ports stand for 443 and 80 here.)"""
        import threading
        import types
        from unittest import mock

        from config import hosting, web
        certificate, its_key = self.certificate()
        app = lambda environ, start: []
        https_port, http_port = free_ports(2)
        left = lambda: [t for t in threading.enumerate() if t not in before and t.is_alive() and not t.daemon]
        with mock.patch.dict(hosting.RUNNING, {'listen': 'local', 'certificate': certificate, 'certificate_key': its_key}), \
                mock.patch.object(web, 'HTTPS_PORT', https_port), mock.patch.object(web, 'HTTP_PORT', http_port):
            before = set(threading.enumerate())
            server, https = web.build(app, https_port)
            self.assertEqual(self.asked(certificate, https_port, http_port)[1], 'https://localhost/accounts/login/')
            server.stop()
            self.assertEqual((self.asked(certificate, https_port, http_port), left()), ([None, None], []))
            stopped_as_it_starts = types.SimpleNamespace(**{**vars(threading), 'Thread': mock.Mock(side_effect=KeyboardInterrupt)})
            with mock.patch.object(web, 'threading', stopped_as_it_starts), self.assertRaises(KeyboardInterrupt):
                web.build(app, https_port)
            self.assertEqual((self.asked(certificate, https_port, http_port), left()), ([None, None], []))

    def test_silent_connections_to_the_redirect_hold_up_neither_it_nor_a_stop(self):
        """Found in review: the server on port 80 handed each new connection straight to one of its two workers, so a few
        that said nothing held both (up to the time a request is given): the redirect answered nobody meanwhile, and a stop
        or restart waited for them, up to its fifteen seconds. Silent connections wait aside there too, as they do on the
        server itself (web.wait_to_be_spoken_to)."""
        import socket
        import time
        from unittest import mock

        from config import hosting, web
        certificate, its_key = self.certificate()
        https_port, http_port = free_ports(2)
        with mock.patch.dict(hosting.RUNNING, {'listen': 'local', 'certificate': certificate, 'certificate_key': its_key}), \
                mock.patch.object(web, 'HTTPS_PORT', https_port), mock.patch.object(web, 'HTTP_PORT', http_port):
            server, _ = web.build(lambda environ, start: start('200 OK', []) or [], https_port)
            try:
                silent = [socket.create_connection(('127.0.0.1', http_port)) for _ in range(3)]
                time.sleep(0.5)
                self.assertEqual(self.asked(certificate, https_port, http_port)[1], 'https://localhost/accounts/login/')        # (asked() waits 3 seconds at most)
            finally:
                began = time.monotonic()
                server.stop()
            self.assertLess(time.monotonic() - began, 5)
            for connection in silent:
                connection.close()

    def test_plain_http_on_the_https_port_is_sent_to_https_at_once(self):
        """Found at a district (its own https on 8001): an address typed without https:// waited ten seconds and got
        nothing, the request taken for a broken https exchange and answered through it, and the log said only "The write
        operation timed out". It is answered at once (web.plain_http): the same address over https, or for a name the
        server does not answer to, a sentence; never a line of the visitor's in the answer; https goes on as before."""
        import http.client
        import socket
        import ssl
        import threading
        import time
        from unittest import mock

        from config import hosting, web
        certificate, its_key = self.certificate()
        port, = free_ports(1)

        def plain(request):
            began = time.monotonic()
            with socket.create_connection(('127.0.0.1', port), timeout=5) as sock:
                sock.sendall(request)
                answer = b''
                while chunk := sock.recv(4096):
                    answer += chunk
            return answer.decode('latin-1'), time.monotonic() - began
        with mock.patch.dict(hosting.RUNNING, {'listen': 'local', 'certificate': certificate, 'certificate_key': its_key}), \
                mock.patch.object(hosting, 'own_names', lambda: ['LocalHost', '127.0.0.1']), mock.patch.object(web, '_plain_said', [0.0]):
            server, https = web.build(lambda environ, start: (start('200 OK', [('Content-Length', '2')]), [b'ok'])[1], port)
            threading.Thread(target=server.serve, daemon=True).start()
            self.addCleanup(server.stop)
            self.assertTrue(https)
            with self.assertLogs('geneseeer', 'INFO') as logged:
                answer, took = plain(b'GET /map/?floor=2 HTTP/1.1\r\nHost: localhost:%d\r\n\r\n' % port)
            self.assertLess(took, 2)
            self.assertEqual(answer.split('\r\n')[:2], ['HTTP/1.1 302 Found', f'Location: https://localhost:{port}/map/?floor=2'])     # (302: kept by no browser for good)
            self.assertIn('Plain http sent to the HTTPS port, from 127.0.0.1: sent on to the same address over https.', logged.output[0])
            answer, _ = plain(b'POST /accounts/login/ HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Length: 40000\r\n\r\n' % port + b'x' * 40000)
            self.assertIn(f'Location: https://127.0.0.1:{port}/accounts/login/\r\n', answer)         # (what it sent along does not cut the answer off)
            for sneaked in (b'/a\nSet-Cookie: sessionid=theirs', b'/a\nSet-Cookie:sessionid=theirs', b'/a\rSet-Cookie:x', b'/a\x7f'):
                answer, _ = plain(b'GET ' + sneaked + b' HTTP/1.1\r\nHost: localhost\r\n\r\n')
                self.assertEqual(answer.split('\r\n')[1], 'Location: https://localhost/', sneaked)       # (an address with a line break in it: the front page)
                self.assertNotIn('Set-Cookie', answer)
            answer, _ = plain(b'GET / HTTP/1.1\r\nHost: LocalHost:%d\r\n\r\n' % port)
            self.assertEqual(answer.split('\r\n')[1], f'Location: https://LocalHost:{port}/')      # (a name in capitals is the same name)
            for host in (b'elsewhere.example', b'localhost:80@elsewhere.example', b''):
                answer, _ = plain(b'GET / HTTP/1.1\r\nHost: ' + host + b'\r\n\r\n')
                self.assertEqual(answer.split('\r\n')[0], 'HTTP/1.1 400 Bad Request', host)
                self.assertIn('This port speaks HTTPS only: type https:// at the start of the address.', answer)
            asking = http.client.HTTPSConnection('127.0.0.1', port, timeout=3, context=ssl.create_default_context(cafile=certificate))
            asking.request('GET', '/', headers={'Host': 'localhost'})
            self.assertEqual(asking.getresponse().read(), b'ok')
            asking.close()

    def a_copy(self):
        """A copy run from the source, serving its own https with its redirect beside it, on two free ports that stand for
        443 and 80, restarting as the binary does under systemd (it leaves with 75, for systemd to start it again).
        Returns (start, asked): start(signal_at=0) runs it (signal_at: it is sent SIGTERM as soon as the workers of
        its server with that many have started, inside that server's making), and asked() is what it answers (asked)."""
        import json
        import sys

        from config import hosting
        certificate, its_key = self.certificate()
        folder = Path(tempfile.mkdtemp(prefix='geneseeer-tests-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        https_port, http_port = free_ports(2)
        (folder / 'data').mkdir()
        (folder / 'data' / 'hosting.json').write_text(json.dumps({'listen': 'local', 'port': https_port, 'certificate': certificate, 'certificate_key': its_key}))
        (folder / 'run.py').write_text(f'import os, signal, sys\nsys.path.insert(0, {str(hosting.BASE_DIR)!r})\nfrom config import cli, web\n'
                                       'web.HTTPS_PORT, web.HTTP_PORT = int(sys.argv[1]), int(sys.argv[2])\n'
                                       'cli.start_again = lambda leave=sys.exit: leave(cli.RESTART_CODE)\n'          # (as the binary under systemd: cli.start_again)
                                       'if int(sys.argv[3]):\n'
                                       '    from cheroot.workers import threadpool\n'
                                       '    started = threadpool.ThreadPool.start\n'
                                       '    def start(pool):\n'
                                       '        started(pool)\n'
                                       '        if pool.min == int(sys.argv[3]):\n'
                                       '            os.kill(os.getpid(), signal.SIGTERM)\n'
                                       '    threadpool.ThreadPool.start = start\n'
                                       "cli.main(['serve'])\n")

        def start(signal_at=0):
            server = subprocess.Popen([sys.executable, str(folder / 'run.py'), str(https_port), str(http_port), str(signal_at)], cwd=hosting.BASE_DIR,
                                      env={**os.environ, 'GENESEEER_DATA': str(folder / 'data')},
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(lambda: server.poll() is None and (server.kill(), server.wait()))
            return server
        return start, lambda: self.asked(certificate, https_port, http_port)

    def ends(self, server, leaves, what):
        """The copy is gone within seconds, as it was to (leaves: its exit code), and nothing answers where it was."""
        try:
            self.assertEqual(server.wait(timeout=10), leaves)
        except subprocess.TimeoutExpired:
            self.fail(f'still running 10 seconds after it was {what}')

    def test_a_copy_serving_its_own_https_ends_when_restarted_or_stopped(self):
        """Found in the move to a district's server: with https on port 443 and its redirect on 80, every restart and
        stop (from the Server page, the command, systemctl, a reboot) left the process running, with only the redirect
        answering, until systemd gave up waiting a minute and a half later and killed it. A real copy here (a_copy):
        restarted, started again (as systemd would), and stopped. Each time it is gone within seconds, both ports with it."""
        import signal
        import time

        from config import cli, hosting
        start, asked = self.a_copy()
        for told, leaves in ((hosting.RESTART, cli.RESTART_CODE), (signal.SIGTERM, 0)):
            server, until = start(), time.monotonic() + 60
            while asked() != [200, 'https://localhost/accounts/login/']:
                self.assertLess(time.monotonic(), until, 'the copy did not start answering on both ports')
                self.assertIsNone(server.poll(), 'the copy did not start')
                time.sleep(0.2)
            os.kill(server.pid, told)
            self.ends(server, leaves, f'asked to {"restart" if leaves else "stop"} (answering: {asked()})')
            self.assertEqual(asked(), [None, None])

    def test_a_copy_asked_to_stop_as_it_starts_ends_too(self):
        """Found in review: asked to stop while the workers of either web server were starting (systemctl stop just
        after a start, say), the process was left running for good, with nothing to stop those workers. A stop that
        comes while the servers are being made is held until they are, and then stops them both."""
        from config import web
        start, asked = self.a_copy()
        for workers in (2, web.WORKERS):                # (the redirect's, then the server's own)
            self.ends(start(signal_at=workers), 0, f'asked to stop as the workers of its server with {workers} started')
            self.assertEqual(asked(), [None, None])

    def test_the_workers_share_two_pools_of_memory(self):
        """Left to itself the C library makes one for each worker that asks for memory, and each stays as large as it was
        ever asked to be: half a gigabyte, of which a quarter was needed."""
        from config import hosting
        if platform.libc_ver()[0] != 'glibc':
            self.skipTest('Only glibc keeps such pools.')
        count = """
import ctypes, os, sys, threading
from config import web
if 'held' in sys.argv:
    web.few_pools()
there = threading.Barrier(24)
def worker():
    asked = [bytearray(3000) for _ in range(50)]
    there.wait()
workers = [threading.Thread(target=worker) for _ in range(24)]
for w in workers: w.start()
for w in workers: w.join()
c = ctypes.CDLL(None); c.fdopen.restype = ctypes.c_void_p
out = ctypes.c_void_p(c.fdopen(os.dup(1), b'w')); c.malloc_info(0, out); c.fclose(out)
"""
        pools = lambda *said, **env: subprocess.run([sys.executable, '-c', count, *said], cwd=hosting.BASE_DIR, env={**os.environ, **env}, capture_output=True, text=True, check=True).stdout.count('<heap nr=')
        self.assertEqual(pools('held'), 2)
        self.assertGreater(pools(), 8)                                          # (what it would be)
        self.assertEqual(pools('held', MALLOC_ARENA_MAX='5'), 5)                # (its own setting says otherwise: that counts)

    def test_addresses_are_given_as_they_would_be_typed(self):
        from config import hosting, web
        self.assertIn('https://localhost/', hosting.reach(443, 'local', https=True))
        self.assertIn('https://localhost:8443/', hosting.reach(8443, 'local', https=True))
        self.assertIn('http://localhost:8000/', hosting.reach(8000, 'local'))
        answer = {}
        web.to_https({'HTTP_HOST': 'localhost', 'PATH_INFO': '/people/', 'QUERY_STRING': 'q=bob'}, lambda status, headers: answer.update(status=status, **dict(headers)))
        self.assertEqual((answer['status'][:3], answer['Location']), ('301', 'https://localhost/people/?q=bob'))
        web.to_https({'HTTP_HOST': 'somewhere.else', 'PATH_INFO': '/'}, lambda status, headers: answer.update(status=status))
        self.assertEqual(answer['status'][:3], '400')                   # not a name of ours: nobody is sent anywhere


class ProxyTests(Base):
    """https left to a proxy in front. What the proxy says about a visitor is believed; the same from anyone else is not."""

    def passed_on(self, peer, proxy='127.0.0.1'):
        """What the app is handed when this machine passes on a visit, claiming it is 9.9.9.9 over https."""
        from config import web
        seen = {}
        web.ProxyInFront(lambda environ, start: seen.update(environ) or [], proxy)(
            {'REMOTE_ADDR': peer, 'wsgi.url_scheme': 'http', 'HTTP_HOST': '127.0.0.1:8000', 'HTTP_X_FORWARDED_HOST': 'maps.example.org',
             'HTTP_X_FORWARDED_FOR': '1.2.3.4, 9.9.9.9', 'HTTP_X_FORWARDED_PROTO': 'https'}, lambda *a: None)
        return seen['REMOTE_ADDR'], seen['wsgi.url_scheme'], 'HTTP_X_FORWARDED_FOR' in seen

    def test_a_proxy_on_this_machine_is_believed_and_nobody_else(self):
        self.assertEqual(self.passed_on('127.0.0.1'), ('9.9.9.9', 'https', False))         # (the last address is the proxy's word; any before it, the visitor's)
        self.assertEqual(self.passed_on('10.20.2.99'), ('10.20.2.99', 'http', False))        # a visitor claiming to be someone else: thrown away

    def test_a_proxy_on_another_machine_is_believed_once_its_address_is_given(self):
        self.assertEqual(self.passed_on('10.20.0.5', proxy='10.20.0.5')[:2], ('9.9.9.9', 'https'))
        self.assertEqual(self.passed_on('127.0.0.1', proxy='10.20.0.5'), ('127.0.0.1', 'http', False))

    def test_a_form_refused_behind_a_proxy_says_what_the_proxy_must_pass_on(self):
        """Every form fails the check that it came from the app's own pages behind a proxy that drops the port (nginx's
        Host $host, on any port but 443), or one on another server that is not entered as Proxy address. The page says
        what was sent and what arrived, and both ways to put it right."""
        from django.conf import settings
        from django.test import Client, override_settings
        browser = Client(enforce_csrf_checks=True)
        with override_settings(ALLOWED_HOSTS=['maps.example.org']):
            browser.get('/accounts/login/', HTTP_HOST='maps.example.org', secure=True)
            refused = browser.post('/accounts/login/', {'username': 'it', 'password': 'x', 'csrfmiddlewaretoken': browser.cookies[settings.CSRF_COOKIE_NAME].value},
                                   HTTP_HOST='maps.example.org', HTTP_ORIGIN='https://maps.example.org:8443', secure=True)
        self.assertContains(refused, 'sent from <code>https://maps.example.org:8443</code> but arrived as a request for <code>https://maps.example.org</code>', status_code=403)
        self.assertContains(refused, 'the browser sent it, with its port', status_code=403)
        self.assertContains(refused, '<code>proxy_set_header Host $http_host;</code>', status_code=403)
        self.assertContains(refused, 'entered as <b>Proxy address</b>', status_code=403)

    def test_the_proxys_address_is_an_address_or_nothing(self):
        from config import hosting
        self.client.force_login(self.it)
        save = lambda proxy, **more: self.client.post('/settings/server/', {'action': 'settings_save', 'proxy': proxy, **more}, follow=True).content.decode()
        self.assertIn('Proxy address', save('the caddy box'))
        self.assertEqual(hosting.load()['proxy'], '')
        # (Who is believed about each visitor's address, and so about who is paused after wrong passwords: as the
        # update address, it takes the admin's password.)
        self.assertIn('Enter your password to change the proxy address', save(' 10.20.0.5 '))
        self.assertEqual(hosting.load()['proxy'], '')
        self.assertIn('next time the server starts', save(' 10.20.0.5 ', **{'confirm-password': 'x'}))
        self.assertEqual(hosting.load()['proxy'], '10.20.0.5')

    def test_what_is_handed_out_over_https_is_for_https_only(self):
        plain, secure = self.client.get('/accounts/login/'), self.client.get('/accounts/login/', secure=True)
        self.assertFalse(plain.cookies[cookie('csrftoken')]['secure'])
        self.assertTrue(secure.cookies[cookie('csrftoken')]['secure'])
        token = secure.cookies[cookie('csrftoken')].value
        entered = self.client.post('/accounts/login/', {'username': 'it', 'password': 'x', 'csrfmiddlewaretoken': token}, secure=True)
        self.assertEqual((entered.status_code, bool(entered.cookies[cookie('sessionid')]['secure'])), (302, True))

    def test_a_proxy_that_leaves_out_what_it_must_pass_on_is_told_so(self):
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        token = strict.get('/accounts/login/').cookies[cookie('csrftoken')].value
        form = {'username': 'it', 'password': 'x', 'csrfmiddlewaretoken': token}
        refused = strict.post('/accounts/login/', form, HTTP_ORIGIN='https://testserver')            # the browser was on https; nobody said so
        self.assertEqual(refused.status_code, 403)
        self.assertContains(refused, 'X-Forwarded-Proto', status_code=403)
        self.assertEqual(strict.post('/accounts/login/', form, HTTP_ORIGIN='https://testserver', secure=True).status_code, 302)       # said so: in
        stale = strict.post('/accounts/login/', {**form, 'csrfmiddlewaretoken': 'x'})
        self.assertContains(stale, 'reload the page', status_code=403)
        self.assertNotContains(stale, 'X-Forwarded-Proto', status_code=403)
        self.assertEqual(strict.post('/api/rooms/', '{}', content_type='application/json').json(), {'error': 'This page has expired. Reload it and try again.'})

    def test_the_page_says_whether_https_is_in_use_and_never_offers_addresses_that_cannot_work(self):
        self.client.force_login(self.it)
        page = self.client.get('/settings/server/').content.decode()
        self.assertIn('>Not in use<', page)
        self.assertNotIn('href="https://', page)
        self.assertIn('This page was loaded over HTTPS', self.client.get('/settings/server/', secure=True).content.decode())

    def test_an_extra_name_is_only_offered_once_it_leads_here(self):
        from unittest import mock

        from config import hosting
        hosting.save({'hosts': ['maps.school.example', 'lost.school.org', 'proxy.school.org']})
        leads = {'maps.school.example': ['127.0.0.1'], 'lost.school.org': [], 'proxy.school.org': ['10.99.0.5']}
        self.client.force_login(self.it)
        with mock.patch.object(hosting, 'lookup', lambda name: leads[name]):
            self.assertEqual([n['state'] for n in hosting.extra_names()], ['here', 'nowhere', 'elsewhere'])
            offered = hosting.reach(8000, 'all')
            page = self.client.get('/settings/server/').content.decode()
        self.assertIn('http://maps.school.example:8000/', offered)
        self.assertFalse([a for a in offered if 'lost' in a or 'proxy' in a])
        for said in ('Not in DNS', 'Resolves to this server', 'Resolves to 10.99.0.5'):
            self.assertIn(said, page)


class PlaceAndServerTests(TransactionTestCase):
    """A restore brings the place's settings with its data (its name and look, the Users & permissions settings, its time zone), from
    the page or the command, from this copy or another; this machine's (port, names, HTTPS, update address) only when
    asked, and never how backups are kept. Nothing of the machine's moves without it, and the place's always does."""
    OTHER = {'site_name': 'Other Place', 'color_main': '#7c3aed', 'color_highlight': '#0ea5e9', 'cable_colors': {'phone': '#aa0000'},
             'email_domain': 'other.example', 'email_approval': True, 'throttle_tries': 9, 'throttle_minutes': 12, 'session_days': 7,
             'access_general': 'signed', 'inside_gear': True, 'admin_file_each': 50, 'timezone': 'Europe/Berlin'}
    THEIR_SERVER = {'port': 8100, 'listen': 'all', 'hosts': ['maps.other.example'], 'link_address': 'https://maps.other.example',
                    'proxy': '10.9.9.9', 'hsts': True, 'update_source': 'https://other.example/geneseeer'}
    HOW_BACKUPS_ARE_KEPT = {'backup_every': 'week', 'backup_history': '3m', 'backup_left_out': ['pictures', 'gear', 'downloads', 'log'], 'backup_places': ['/srv/theirs']}

    def setUp(self):
        Base.setUp(self)
        from django.conf import settings
        from config import hosting
        from inventory import backups
        self.hosting, self.backups, self.media = hosting, backups, Path(settings.MEDIA_ROOT)
        self.client.force_login(self.it)

    def theirs(self, **server):
        """A backup of another copy, as downloaded there (a .zip): another place's data (its building, a file in
        Downloads; its admin "it" with a password of its own), its settings and logo, its server's settings and how it
        keeps backups. (Made here, then made another's: this copy is left as it was, holding neither the file nor the logo.)"""
        import json
        import sqlite3
        from django.contrib.auth.hashers import make_password
        from inventory import appearance, downloads
        made = downloads.take(SimpleUploadedFile('their-driver.exe', b'their driver'), self.it)
        logo = appearance.keep_logo(picture('their logo.png', size=(64, 64), color=(124, 58, 237)))
        taken = self.backups.take('manual')
        db = sqlite3.connect(taken / 'db.sqlite3')
        with db:
            db.execute("update auth_user set password = ? where username = 'it'", (make_password('theirs'),))
            db.execute("update inventory_building set name = 'Other School'")
        db.close()
        said = {**self.hosting.load(), **self.OTHER, 'logo': logo, **self.THEIR_SERVER, **server, **self.HOW_BACKUPS_ARE_KEPT}
        (taken / 'hosting.json').write_text(json.dumps(said))
        zipped = Path(tempfile.mkdtemp()) / 'theirs.zip'
        self.addCleanup(shutil.rmtree, zipped.parent, ignore_errors=True)
        with self.backups.as_one_file(taken) as out, open(zipped, 'wb') as kept:
            shutil.copyfileobj(out, kept)
        shutil.rmtree(taken)
        (self.hosting.DATA / 'files' / made.file.name).unlink()
        (self.media / logo).unlink()
        return zipped, made

    def command(self, file, with_settings):
        """geneseeer restore FILE (--with-settings), as typed on the server with the server stopped: what it printed."""
        import argparse
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from config import cli
        printed = io.StringIO()
        with mock.patch.object(cli.hosting, 'running', lambda: None), mock.patch.object(cli, 'django', lambda: None), redirect_stdout(printed):
            cli.restore(argparse.Namespace(file=str(file), with_settings=with_settings))
        return printed.getvalue()

    def kinds(self, settings):
        """Settings by whose they are: (the place's, the machine's, how backups are kept)."""
        return ({k: settings[k] for k in self.hosting.PLACE if k not in self.hosting.BACKUP_SETTINGS}, {k: settings[k] for k in self.hosting.MACHINE if k not in self.hosting.BACKUP_SETTINGS},
                {k: settings[k] for k in self.hosting.BACKUP_SETTINGS})

    def test_every_setting_is_the_places_or_this_machines(self):
        self.assertEqual(sorted(self.hosting.PLACE + self.hosting.MACHINE), sorted(self.hosting.FIELDS))
        self.assertFalse(set(self.hosting.PLACE) & set(self.hosting.MACHINE))

    def test_another_copys_backup_uploaded_brings_its_place_whole_and_keeps_this_server(self):
        from inventory import appearance
        zipped, made = self.theirs()
        place, machine, kept = self.kinds(self.hosting.load())
        r, _ = uploaded_and_restored(self.client, 'theirs.zip', zipped.read_bytes())
        now = self.hosting.load()
        self.assertEqual({k: now[k] for k in self.OTHER}, self.OTHER)                  # the place's, every one
        self.assertEqual(self.kinds(now)[1:], (machine, kept))                          # this machine's, and how it backs up: none
        self.assertNotEqual(self.kinds(now)[0], place)
        # Its logo, there and named; the file in Downloads its data names, there; its building.
        self.assertTrue(now['logo'] and appearance.logo_file() == self.media / now['logo'])
        self.assertEqual((self.hosting.DATA / 'files' / made.file.name).read_bytes(), b'their driver')
        self.assertEqual(list(Building.objects.values_list('name', flat=True)), ['Other School'])
        # The admin who asked is not in the backup with this password: logged out too, and told so where it is shown.
        page = r.content.decode()
        self.assertEqual((r.redirect_chain[-1][0].split('?')[0], 'id="loginform"' in page, 'Other Place' in page), ('/accounts/login/', True, True))
        self.assertRegex(page, r'Restored the uploaded backup of [^.]+\. Applies the next time the server starts: Time zone, Session length\. The previous data is kept as a '
                               r'&quot;Before restore&quot; backup, so this can be undone\. Everyone has been logged out, you too: log in with an account from the backup\.')
        self.assertFalse(self.client.login(username='it', password='x'))
        self.assertTrue(self.client.login(username='it', password='theirs'))

    def test_another_copys_backup_from_the_command_brings_its_server_settings_only_with_with_settings(self):
        zipped, made = self.theirs(certificate='/nowhere/other/certificate.pem', certificate_key='/nowhere/other/key.pem')
        place, machine, kept = self.kinds(self.hosting.load())
        said = self.command(zipped, with_settings=False)
        now = self.hosting.load()
        self.assertEqual(({k: now[k] for k in self.OTHER}, self.kinds(now)[1:]), (self.OTHER, (machine, kept)))
        self.assertIn('Applies the next time the server starts: Time zone, Session length.', said)
        self.assertEqual((self.hosting.DATA / 'files' / made.file.name).read_bytes(), b'their driver')
        said = self.command(zipped, with_settings=True)
        now, own = self.hosting.load(), self.backups.THIS_SERVERS_OWN
        self.assertEqual({k: now[k] for k in self.THEIR_SERVER if k not in own}, {k: v for k, v in self.THEIR_SERVER.items() if k not in own})
        self.assertEqual({k: now[k] for k in own}, {k: machine[k] for k in own})                                    # (never a restore's: said below)
        self.assertEqual((now['certificate'], now['certificate_key'], self.kinds(now)[2]), ('', '', kept))         # (a certificate this machine cannot load: kept as it is)
        self.assertIn("Its certificate cannot be used here", said)
        self.assertIn("so this server's HTTPS settings were kept.", said)
        log = (self.hosting.DATA / 'geneseeer.log').read_text()
        self.assertEqual([line.endswith(', with its server settings.') for line in log.splitlines() if 'restored the backup' in line], [False, True])

    def test_a_restore_never_takes_a_port_this_machine_cannot_listen_on(self):
        from unittest import mock
        zipped, _ = self.theirs()
        port = self.hosting.load()['port']
        with mock.patch.object(self.hosting, 'port_problem', lambda asked, listen: 'is already in use by another program on this server' if asked == 8100 else ''):
            said = self.command(zipped, with_settings=True)
        self.assertEqual((self.hosting.load()['port'], self.hosting.load()['link_address']), (port, 'https://maps.other.example'))
        self.assertIn("Its port, 8100, is already in use by another program on this server, so this server's port was kept.", said)

    def test_an_older_backup_of_this_copy_brings_back_its_look_and_policy_and_this_server_only_when_asked(self):
        self.hosting.save({'site_name': 'Then', 'throttle_tries': 9, 'link_address': 'https://then.school.example'})
        taken = self.backups.take('manual')
        self.hosting.save({'site_name': 'Since', 'throttle_tries': 20, 'color_main': '#123456', 'link_address': 'https://since.school.example'})
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'confirm-password': 'x'}, follow=True)
        now = self.hosting.load()
        self.assertEqual((now['site_name'], now['throttle_tries'], now['color_main'], now['link_address']), ('Then', 9, self.hosting.FIELDS['color_main'][0], 'https://since.school.example'))
        said = ' '.join(str(m) for m in r.context['messages'])
        self.assertTrue(said.endswith('The previous data is kept as a "Before restore" backup, so this can be undone. Everyone else has been logged out.'), said)
        self.assertEqual(self.client.get('/settings/backups/').status_code, 200)        # (still in: the same account, with the same password)
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{taken.name}', 'with_settings': 'on', 'confirm-password': 'x'}, follow=True)
        self.assertIn('including server settings', ' '.join(str(m) for m in r.context['messages']))
        self.assertEqual(self.hosting.load()['link_address'], 'https://then.school.example')

    def test_from_the_command_an_older_backup_of_this_copy_brings_back_its_look_and_policy_and_this_server_only_when_asked(self):
        self.hosting.save({'site_name': 'Then', 'session_days': 3, 'update_source': 'https://then.example/geneseeer'})
        taken = self.backups.take('manual')
        self.hosting.save({'site_name': 'Since', 'session_days': 9, 'update_source': 'https://since.example/geneseeer'})
        self.command(taken.name, with_settings=False)
        now = self.hosting.load()
        self.assertEqual((now['site_name'], now['session_days'], now['update_source']), ('Then', 3, 'https://since.example/geneseeer'))
        self.command(taken.name, with_settings=True)
        self.assertEqual(self.hosting.load()['update_source'], 'https://then.example/geneseeer')

    def from_the_page(self, name):
        """A backup restored from the Backups page with "also restore server settings": what the page said."""
        r = self.client.post('/settings/backups/', {'action': f'backup_restore:{name}', 'with_settings': 'on', 'confirm-password': 'x'}, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def test_listen_on_and_the_proxy_address_are_this_servers_own_and_never_restored(self):
        """Listen on and Proxy address decide who can reach this server and whose word it takes about each visitor: never
        a restore's, from the page or the command, narrower or wider, with server settings or without. Said, with the
        backup's, where they differ."""
        said_of = lambda listen, proxy: (f"Listen on and Proxy address are this server's own and were kept (the backup's: {listen}, {proxy}). "
                                         "Set them on Settings → Server if you want the backup's.")
        stands = lambda: (self.hosting.load()['listen'], self.hosting.load()['proxy'])
        self.hosting.save({'listen': 'local', 'proxy': '10.20.0.5'})
        older = self.backups.take('manual')
        self.hosting.save({'listen': 'all', 'proxy': '10.20.0.6'})
        same = self.backups.take('manual')
        self.assertIn(said_of('this server only', '10.20.0.5'), self.from_the_page(older.name))
        self.assertEqual(stands(), ('all', '10.20.0.6'))
        self.assertNotIn("this server's own", self.from_the_page(same.name))                # (the backup's are these: nothing to say)
        self.hosting.save({'listen': 'local', 'proxy': ''})                                 # (wider, and a proxy where this server has its own: not taken either)
        self.assertIn(said_of('all addresses', '10.20.0.6'), self.from_the_page(same.name))
        self.assertEqual(stands(), ('local', ''))
        zipped, _ = self.theirs(port=self.hosting.load()['port'])                          # (its: all addresses, 10.9.9.9)
        self.assertIn(said_of('all addresses', '10.9.9.9'), ' '.join(self.command(zipped, with_settings=True).split()))
        self.assertEqual(stands(), ('local', ''))
        self.assertNotIn("this server's own", self.command(zipped, with_settings=False))   # (without server settings none of the server's comes, nor is named)

    def test_a_copy_behind_a_proxy_on_its_own_machine_goes_on_believing_it(self):
        """An empty Proxy address is a proxy on this machine (web.serve believes 127.0.0.1), not none. A copy behind one,
        listening on this machine alone, restored with the server settings of a backup that has another proxy and all
        addresses, keeps both, says so, and goes on taking its own proxy's word (https, the visitor's address)."""
        from config import web
        self.hosting.save({'proxy': '', 'listen': 'local'})
        zipped, _ = self.theirs(proxy='10.20.0.5', listen='all', port=self.hosting.load()['port'])
        said = ' '.join(self.command(zipped, with_settings=True).split())
        now = self.hosting.load()
        self.assertEqual((now['proxy'], now['listen']), ('', 'local'))
        self.assertIn("Listen on and Proxy address are this server's own and were kept (the backup's: all addresses, 10.20.0.5).", said)
        seen = {}
        app = lambda environ, start: seen.update(scheme=environ['wsgi.url_scheme'], address=environ.get('REMOTE_ADDR'), unnamed=environ.get('geneseeer.unnamed', False)) or []
        web.ProxyInFront(app, now['proxy'] or '127.0.0.1')({'REMOTE_ADDR': '127.0.0.1', 'wsgi.url_scheme': 'http', 'HTTP_HOST': 'maps.school.example', 'HTTP_X_FORWARDED_FOR': '10.4.4.6',
                                                            'HTTP_X_FORWARDED_PROTO': 'https'}, None)
        self.assertEqual(seen, {'scheme': 'https', 'address': '10.4.4.6', 'unnamed': False})

    def test_a_fresh_copy_goes_on_listening_on_all_addresses_whatever_the_backup_says(self):
        """A copy as it starts (all addresses, no proxy address: its own machine's) restored with the server settings of a
        backup that listened on its machine alone: it is not put out of the network's reach, and the restore says why."""
        self.assertEqual((self.hosting.load()['listen'], self.hosting.load()['proxy']), ('all', ''))
        zipped, _ = self.theirs(listen='local', proxy='', port=self.hosting.load()['port'])
        said = ' '.join(self.command(zipped, with_settings=True).split())
        self.assertEqual((self.hosting.load()['listen'], self.hosting.load()['proxy']), ('all', ''))
        self.assertIn("Listen on and Proxy address are this server's own and were kept (the backup's: this server only, a proxy on this server).", said)

    def test_a_restore_keeps_the_extra_names_this_server_answers_to_beside_the_backups(self):
        """Extra names apply at once: a backup's in place of this server's would turn away, from the next request on,
        whoever reaches it by a name it answers to now. The backup's are added to them, from the page or the command."""
        from django.test import Client, override_settings

        def answers(name):
            with override_settings(ALLOWED_HOSTS=self.hosting.AllowedHosts()):          # (as a server has it: the test runner fixes a list of its own)
                return Client().get('/accounts/login/', HTTP_HOST=name).status_code
        self.hosting.save({'hosts': ['maps.old.example']})
        taken = self.backups.take('manual')
        self.hosting.save({'hosts': ['maps.new.example']})
        said = self.from_the_page(taken.name)
        self.assertEqual(self.hosting.load()['hosts'], ['maps.new.example', 'maps.old.example'])
        self.assertIn("This server's Extra names were kept beside the backup's: maps.new.example.", said)
        self.assertEqual(answers('maps.new.example'), 200)
        self.hosting.save({'hosts': ['maps.newer.example']})
        zipped, _ = self.theirs(hosts=['maps.other.example'], port=self.hosting.load()['port'])
        printed = ' '.join(self.command(zipped, with_settings=True).split())
        self.assertEqual(self.hosting.load()['hosts'], ['maps.newer.example', 'maps.other.example'])
        self.assertIn("This server's Extra names were kept beside the backup's: maps.newer.example.", printed)
        self.assertEqual((answers('maps.newer.example'), answers('maps.elsewhere.example')), (200, 400))

    def test_settings_nested_past_what_can_be_read_are_unreadable_and_said_so(self):
        """A backup's hosting.json may be anything: one nested past what the reader takes is unreadable, from the page and
        the command alike, and the restore says so, and restores the rest."""
        taken = self.backups.take('manual')
        (taken / 'hosting.json').write_bytes(b'[' * 200000 + b']' * 200000)
        zipped = Path(tempfile.mkdtemp()) / 'nested.zip'
        self.addCleanup(shutil.rmtree, zipped.parent, ignore_errors=True)
        with self.backups.as_one_file(taken) as out, open(zipped, 'wb') as kept:
            shutil.copyfileobj(out, kept)
        Building.objects.create(name='Since')
        self.hosting.save({'site_name': 'Ours'})
        _, said = uploaded_and_restored(self.client, 'nested.zip', zipped.read_bytes())
        self.assertRegex(said, r"^Restored the uploaded backup of [^.]+\. Its settings could not be read, so this server's were kept\.")
        self.assertEqual((list(Building.objects.values_list('name', flat=True)), self.hosting.load()['site_name']), (['Northgate'], 'Ours'))
        self.assertIn("Its settings could not be read, so this server's were kept.", self.command(zipped, with_settings=True))

    def test_undoing_a_restore_brings_back_this_copys_settings_even_where_backups_hold_none(self):
        self.hosting.save({'backup_left_out': ['gear', 'downloads', 'settings', 'log'], 'site_name': 'Ours'})
        zipped, _ = self.theirs()
        safety = self.backups.restore(self.backups.take_in([zipped.read_bytes()]))[0]
        self.assertEqual((self.hosting.load()['site_name'], (safety / 'hosting.json').is_file()), ('Other Place', True))
        self.backups.restore(safety)
        self.assertEqual((self.hosting.load()['site_name'], list(Building.objects.values_list('name', flat=True))), ('Ours', ['Northgate']))

    def test_a_backup_with_no_settings_keeps_this_servers_and_says_so(self):
        taken = self.backups.take('manual')
        _, said = uploaded_and_restored(self.client, 'db.sqlite3', (taken / 'db.sqlite3').read_bytes())
        self.assertRegex(said, r"^Restored the uploaded backup of [^.]+\. It holds no settings, so this server's were kept\.")

    def test_settings_this_version_cannot_take_stay_as_they_are_and_are_named(self):
        import json
        taken = self.backups.take('manual')
        said = json.loads((taken / 'hosting.json').read_text())
        (taken / 'hosting.json').write_text(json.dumps({**said, 'site_name': 'A name far longer than any copy may be called', 'color_main': 'green', 'throttle_tries': 11}))
        self.hosting.save({'site_name': 'Ours'})
        missed = self.backups.restore(taken)[1]
        now = self.hosting.load()
        self.assertEqual((now['site_name'], now['color_main'], now['throttle_tries']), ('Ours', self.hosting.FIELDS['color_main'][0], 11))
        self.assertEqual(missed, "Some of its settings could not be used here, so this server's were kept: Name, Main color.")

    def test_a_time_zone_this_server_does_not_know_is_said_with_where_to_choose_one(self):
        """A backup's time zone this server knows nothing of stays as it was here, and the restore says which it was and
        where to choose it (found in a move to Ubuntu 24.04, whose system lacks US/Central: the times were six hours off,
        and nothing said where to put them right)."""
        import json
        taken = self.backups.take('manual')
        said = json.loads((taken / 'hosting.json').read_text())
        (taken / 'hosting.json').write_text(json.dumps({**said, 'timezone': 'Mars/Olympus_Mons', 'color_main': 'green'}))
        before = self.hosting.load()['timezone']
        missed = self.backups.restore(taken)[1]
        self.assertEqual(self.hosting.load()['timezone'], before)
        self.assertEqual(missed, "Some of its settings could not be used here, so this server's were kept: Main color, "
                                 "Time zone: Mars/Olympus_Mons is not known on this server: choose one on Settings → Server.")

    def test_a_restore_that_brings_a_setting_read_at_start_says_where_to_restart(self):
        """Found in a second rehearsal of the move: restored on the setup page, a backup's time zone waited for a restart, and
        the login page it ended on said only "Restart the server to apply: Time zone." It says where: Settings → Server."""
        import json
        from unittest import mock
        taken = self.backups.take('manual')
        said = json.loads((taken / 'hosting.json').read_text())
        (taken / 'hosting.json').write_text(json.dumps({**said, 'timezone': 'Europe/Berlin' if self.hosting.RUNNING['timezone'] != 'Europe/Berlin' else 'Asia/Tokyo'}))
        with mock.patch.object(self.hosting, 'MODE', 'server'):
            self.assertIn('Restart the server to apply: Time zone (Settings → Server → Restart).', self.backups.restore(taken)[1])

    def test_a_restore_whose_settings_cannot_be_saved_changes_nothing(self):
        from unittest import mock
        self.hosting.save({'site_name': 'Then'})
        taken = self.backups.take('manual')
        Building.objects.create(name='Since')
        self.hosting.save({'site_name': 'Since'})
        with mock.patch.object(self.hosting, 'save', side_effect=OSError(28, 'No space left on device')), self.assertLogs('geneseeer', 'ERROR'):
            with self.assertRaisesRegex(ValueError, r'its settings could not be saved .*Nothing was changed\.'):
                self.backups.restore(taken)
        self.assertEqual((sorted(Building.objects.values_list('name', flat=True)), self.hosting.load()['site_name']), (['Northgate', 'Since'], 'Since'))


class ZoneTests(TransactionTestCase):
    """Time zones by name, the older names too, on a machine whose own zone files lack some (Ubuntu 24.04 keeps
    US/Central and the other older names in a package of their own, tzdata-legacy, which a server need not have):
    the program carries Python's own copy of the zones (tzdata), which zoneinfo reads after the system's. Found in a
    move to a district's server, where a restored US/Central was dropped for UTC and every time shown was six hours
    off. Django is given the name the machine's own files have for the zone, as it will not start with one they lack."""

    def setUp(self):
        Base.setUp(self)
        import zoneinfo
        from config import hosting
        from inventory import backups
        self.hosting, self.backups = hosting, backups
        self.addCleanup(zoneinfo.ZoneInfo.clear_cache)
        self.addCleanup(zoneinfo.reset_tzpath)

    def a_machine_with(self, *names):
        """This machine as one whose own zone files are only these (none: no zone files at all), as Python, Django and
        the system's clock find them."""
        import zoneinfo
        from unittest import mock
        folder = Path(tempfile.mkdtemp(prefix='geneseeer-zones-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for name in names:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.hosting.own_zones() / name, folder / name)
        if not names:
            folder.rmdir()
        patched = mock.patch.object(self.hosting, 'SYSTEM_ZONES', folder)
        patched.start()
        self.addCleanup(patched.stop)
        zoneinfo.reset_tzpath(to=[str(folder)])
        zoneinfo.ZoneInfo.clear_cache()

    def test_an_older_name_stands_for_the_zone_the_machine_has(self):
        """What Django is given, by the zone database's own list of what each older name stands for."""
        from unittest import mock
        folder = Path(tempfile.mkdtemp(prefix='geneseeer-zones-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / 'America').mkdir()
        (folder / 'America' / 'Chicago').write_bytes(b'TZif')
        with mock.patch.object(self.hosting, 'SYSTEM_ZONES', folder), mock.patch.object(self.hosting, 'old_names', lambda: {'US/Central': 'America/Chicago', 'US/Pacific': 'America/Los_Angeles'}):
            self.assertEqual([self.hosting.zone_here(name) for name in ('America/Chicago', 'US/Central', 'US/Pacific', 'Mars/Olympus_Mons')],
                             ['America/Chicago', 'America/Chicago', '', ''])
        with mock.patch.object(self.hosting, 'SYSTEM_ZONES', folder / 'none'):         # a machine with no zone files at all: no name of its own is needed
            self.assertEqual(self.hosting.zone_here('US/Central'), 'US/Central')

    def test_a_zone_the_system_lacks_still_works(self):
        import json
        import sys
        from datetime import datetime
        from zoneinfo import ZoneInfo
        if not self.hosting.own_zones():
            self.skipTest('needs the tzdata library, which ./geneseeer setup installs')
        november = datetime(2026, 11, 30, 18, 0)
        self.a_machine_with('America/Chicago', 'Etc/UTC')                     # (as Ubuntu 24.04's are, without the older names)
        self.assertEqual(ZoneInfo('US/Central').utcoffset(november).total_seconds(), -6 * 3600)
        self.assertEqual(self.hosting.clean({**self.hosting.load(), 'timezone': 'US/Central'})['timezone'], 'US/Central')
        self.assertEqual(self.hosting.zone_here('US/Central'), 'America/Chicago')
        # A backup that says US/Central brings it, as the Server page will show it.
        taken = self.backups.take('manual')
        said = json.loads((taken / 'hosting.json').read_text())
        (taken / 'hosting.json').write_text(json.dumps({**said, 'timezone': 'US/Central'}))
        missed = self.backups.restore(taken)[1]
        self.assertEqual(self.hosting.load()['timezone'], 'US/Central')
        self.assertNotIn('could not be used', missed)
        # On a machine with no zone files at all, every name still works, and the system's clock (the log's times) reads
        # the program's own, where it is told they are (TZDIR: config/settings.py); where they are not, it has UTC.
        self.a_machine_with()
        self.assertEqual(ZoneInfo('US/Central').utcoffset(november).total_seconds(), -6 * 3600)
        self.assertEqual(self.hosting.zone_here('US/Central'), 'US/Central')
        clock = lambda zones: subprocess.run([sys.executable, '-c', 'import time, datetime; time.tzset(); print(time.localtime(datetime.datetime(2026, 11, 30, 18).timestamp()).tm_gmtoff)'],
                                             env={**os.environ, 'TZ': 'US/Central', 'TZDIR': str(zones)}, capture_output=True, text=True).stdout.strip()
        self.assertEqual((clock(self.hosting.own_zones()), clock(self.hosting.SYSTEM_ZONES)), (str(-6 * 3600), '0'))

    def test_a_copy_run_from_the_source_has_every_library_it_needs(self):
        """The launcher (./geneseeer) installs what requirements.txt names where one is missing, and it knows which by
        importing each: found in review, tzdata was named there and not imported, so a copy run from the source before
        it was named never got it."""
        import re
        root = self.hosting.BASE_DIR
        named = [re.split(r'[<>=~! ]', line)[0] for line in (root / 'requirements.txt').read_text().splitlines() if line.split('#')[0].strip()]
        checked = re.search(r'^\s*import (.*?)\s*#', (root / 'geneseeer').read_text(), re.M).group(1).replace(' ', '').split(',')
        self.assertEqual(sorted({'Pillow': 'PIL'}.get(name, name.lower()) for name in named), sorted(checked))

    def test_the_binary_carries_the_zones_and_their_terms(self):
        from config import notices
        root = self.hosting.BASE_DIR
        self.assertRegex((root / 'requirements.txt').read_text(), r'(?m)^tzdata>=')
        self.assertRegex((root / 'deploy' / 'requirements.lock').read_text(), r'(?m)^tzdata==[0-9.]+ --hash=sha256:[0-9a-f]{64}$')
        spec = (root / 'deploy' / 'geneseeer.spec').read_text()
        self.assertIn("'tzdata']", spec)
        self.assertIn("collect_data_files('tzdata')", spec)
        self.assertIn('tzdata/zoneinfo/US/Central', (root / 'deploy' / 'build.sh').read_text())
        if self.hosting.own_zones():
            said = notices.gather()
            self.assertIn('tzdata', said)
            self.assertIn('Apache License', said)


class RestoreTests(TransactionTestCase):
    def test_a_restore_brings_back_what_was_there_and_can_be_undone(self):
        from config import hosting
        from inventory import backups
        old, tmp = hosting.DATA, tempfile.TemporaryDirectory()
        hosting.DATA = Path(tmp.name)
        self.addCleanup(lambda: (setattr(hosting, 'DATA', old), tmp.cleanup()))
        Building.objects.create(name='Before')
        saved = backups.take('manual')
        Building.objects.create(name='After')
        safety = backups.restore(saved)[0]
        self.assertEqual(list(Building.objects.values_list('name', flat=True)), ['Before'])
        backups.restore(safety)
        self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['After', 'Before'])


class OneServerTests(Base):
    def test_a_data_folder_is_held_by_one_server_at_a_time(self):
        import json
        import os
        import subprocess
        import sys
        from config import hosting
        self.assertIsNone(hosting.running())                    # nothing has run here
        said = json.dumps({'pid': os.getpid(), 'port': 8000, 'started': 1.0, 'using': {}})
        hosting.run_file().write_text(said)
        # Another process takes the folder, as a server does, and says so; while it lives, a server is running here.
        other = subprocess.Popen([sys.executable, '-c', 'import sys, time\nfrom pathlib import Path\nfrom config import hosting\n'
                                  'hosting.DATA = Path(sys.argv[1])\nprint(hosting.hold(), flush=True)\ntime.sleep(30)', str(hosting.DATA)],
                                 stdout=subprocess.PIPE, text=True, cwd=os.getcwd())
        self.addCleanup(other.kill)
        self.assertEqual(other.stdout.readline().strip(), 'True')
        self.assertEqual((hosting.held(), hosting.running()['port']), (True, 8000))
        self.addCleanup(hosting._held.clear)
        self.assertFalse(hosting.hold(patience=0))              # and a second one may not start
        # It is killed, with no chance to tidy up: what it left behind is not taken for a server.
        other.kill()
        other.wait()
        self.assertEqual((hosting.held(), hosting.running()), (False, None))
        self.assertTrue(hosting.hold())
        # A server that stops in the ordinary way leaves nothing in the folder that says "running", and the folder
        # can be taken again.
        hosting.run_file().unlink()
        hosting.let_go()
        self.assertEqual(([p.name for p in hosting.DATA.iterdir() if p.name.startswith('running')], hosting.held(), hosting.running()), ([], None, None))
        self.assertTrue(hosting.hold())
        hosting.let_go()


class ActivityTests(PeopleBase):
    """The activity log: what is written to it, and the page that reads it."""

    def test_a_change_is_logged_by_name_and_a_move_alone_is_not(self):
        from inventory import security
        with self.assertLogs(security.log, 'INFO') as logged:
            self.patch(self.pad, notes='checked')
            self.patch(self.pad, x=5)
        self.assertEqual([line.split(':', 2)[2] for line in logged.output if 'Bob iPad' in line], ['it changed the device "Bob iPad" (notes)'])

    def test_adding_and_removing_are_logged(self):
        from inventory import security
        with self.assertLogs(security.log, 'INFO') as logged:
            made = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': self.ap.id, 'name': 'AP-9', 'x': 1, 'y': 1}).json()
            self.send('delete', f'/api/devices/{made["id"]}/')
        self.assertEqual([line.split(':', 2)[2] for line in logged.output], ['it added the device "AP-9"', 'it deleted the device "AP-9"'])

    def test_what_the_server_writes_is_what_the_page_reads(self):
        """The log written the way the running server writes it (its own line format, its own tidying of a line),
        and read back by the page: each line under its kind, at its time. (Written by hand in the test below,
        the two had come apart once: every line of a real log was shown as a problem, with no time.)"""
        import logging
        from config import hosting
        from inventory import security
        written = logging.FileHandler(hosting.DATA / 'geneseeer.log')
        written.setFormatter(security.OneLine(security.LINE, datefmt=security.WHEN))
        written.addFilter(security.with_kind)
        line = lambda logger, level, text: written.handle(logging.LogRecord(logger.name, level, __file__, 1, text, None, None))
        line(security.log, logging.INFO, 'Geneseeer 1.0 is running. http://localhost:8000/  http://10.20.2.1:8000/')
        line(security.logins, logging.INFO, 'Logged in: it (admin) from 10.20.2.7')
        line(security.changes, logging.INFO, 'it changed the device "Bob iPad" (notes)')
        line(security.log, logging.WARNING, 'The certificate cannot be used')
        written.close()
        page = self.client.get('/settings/activity/').content.decode()
        rows = re.findall(r'<tr><td class="quiet mono keep">([^<]*)</td><td data-label="Type"><div class="chips"><span class="tag[^"]*">(\w+)</span></div></td><td data-label="Event">([^<]*)</td>', page)
        self.assertEqual([(label, text) for _, label, text in rows], [
            ('Problem', 'The certificate cannot be used'), ('Change', 'it changed the device &quot;Bob iPad&quot; (notes)'),
            ('Login', 'Logged in: it (admin) from 10.20.2.7'), ('Server', 'Geneseeer 1.0 is running. http://localhost:8000/')])
        self.assertTrue(all(when.strip() for when, _, _ in rows), rows)                    # each has its time
        # Newest first, as it comes; its Time heading and its Sort menu turn it round, and back.
        self.assertIn('data-set="sort=when"', page)
        turned = self.client.get('/settings/activity/?sort=when').content.decode()
        self.assertLess(turned.index('is running'), turned.index('The certificate cannot be used'))
        self.assertLess(page.index('The certificate cannot be used'), page.index('is running'))
        self.assertIn('data-set="sort=-when"', turned)
        only = self.client.get('/settings/activity/?kind=login').content.decode()
        self.assertIn('Logged in: it', only)
        self.assertNotIn('Bob iPad', only)

    def test_the_page_reads_the_log_newest_first_sorted_into_kinds_and_searchable(self):
        from config import hosting
        (hosting.DATA / 'geneseeer.log').write_text(
            '2026-11-12 08:00:00  [server] Geneseeer 0.9.0 is running. http://localhost:8000/\n'
            '2026-11-12 08:05:00  [login] Logged in: it (admin) from 10.20.2.7\n'
            '2026-11-12 08:06:00  [problem] Wrong password for "it" from 10.20.2.99\n'
            '2026-11-12 08:07:00  [change] it changed the device "Bob iPad" (notes)\n')
        import io
        import zipfile
        with self.assertLogs('geneseeer', 'INFO') as noted:
            taken = self.client.get('/settings/activity/?download')
        self.assertIn('downloaded the logs', noted.output[0])
        self.assertIn('geneseeer.log', zipfile.ZipFile(io.BytesIO(b''.join(taken.streaming_content))).namelist())      # every log file there is, as one zip
        page = self.client.get('/settings/activity/').content.decode()
        self.assertLess(page.index('Bob iPad'), page.index('Wrong password'))
        for label in ('Login', 'Change', 'Server', 'Problem'):                # each line tagged as what it is, one of its kind
            self.assertIn(f'>{label}</span>', page)
        only = self.client.get('/settings/activity/?kind=problem&q=10.20.2.99').content.decode()
        self.assertIn('Wrong password', only)
        self.assertNotIn('Logged in: it', only)
        self.assertNotIn('class="more"', page)
        (hosting.DATA / 'geneseeer.log').write_text(''.join(f'2026-11-12 08:05:{n % 60:02d} [change] it changed thing {n}\n' for n in range(401)))          # (more than are drawn: said at the foot of the list, as every list says it)
        self.assertIn('Showing the newest 400 of 401. Search the log to see older ones.', self.client.get('/settings/activity/').content.decode())
        self.assertEqual(self.client.get('/settings/activity/?download').status_code, 200)

    def test_a_line_is_found_by_its_time_as_the_log_writes_it_and_as_the_page_says_it(self):
        """Each day's words and each minute's are made once for full logs (a hundred thousand lines), and a line is still
        found by its time written either way, and by its own words."""
        from config import hosting
        (hosting.DATA / 'geneseeer.log').write_text(''.join(
            f'2026-11-{day:02d} {hour:02d}:05:00 [change] it changed thing {n}\n' for n, (day, hour) in enumerate(((12, 8), (12, 20), (13, 8), (14, 13)), 1)))
        found = lambda q: sorted(int(n) for n in re.findall(r'changed thing (\d)', self.client.get(f'/settings/activity/?q={q}').content.decode()))
        for q, lines in (('2026-11-12', [1, 2]), ('nov+12', [1, 2]), ('Thu,+Nov+12', [1, 2]), ('08:05', [1, 3]), ('8:05+am', [1, 3]), ('8:05+pm', [2]),
                         ('1:05+pm', [4]), ('2026-11-14+13:05', [4]), ('fri', [3]), ('sat', [4]), ('Fri,+Nov+13', [3]), ('dec', [])):
            self.assertEqual(found(q), lines, q)

    def test_what_was_written_last_is_listed_first_whatever_the_clock_on_the_wall_did(self):
        from config import hosting
        in_order = lambda: [int(n) for n in re.findall(r'changed thing (\d)', self.client.get('/settings/activity/').content.decode())]
        # The hour that comes twice as daylight saving ends (1:10 and 1:50, then 1:05 and 1:20 an hour later):
        (hosting.DATA / 'geneseeer.log').write_text(''.join(f'2026-11-01 {at} [change] it changed thing {n}\n' for n, at in enumerate(('01:10:00', '01:50:00', '01:05:00', '01:20:00'), 1)))
        self.assertEqual(in_order(), [4, 3, 2, 1])
        # A time zone changed on the Server page (two lines in UTC, then two in Chicago, six hours behind on the wall), and
        # a file downloaded between them, which is in a log of its own and takes its place among them by its time:
        (hosting.DATA / 'geneseeer.log').write_text(''.join(f'2026-11-27 {at} [change] it changed thing {n}\n' for n, at in enumerate(('15:00:00', '15:30:00', '09:35:00', '10:00:00'), 1)))
        (hosting.DATA / 'downloads.log').write_text('2026-11-27 09:50:00 [download] it downloaded changed thing 5\n')
        self.assertEqual(in_order(), [4, 5, 3, 2, 1])
        self.assertEqual([int(n) for n in re.findall(r'changed thing (\d)', self.client.get('/settings/activity/?sort=when').content.decode())], [1, 2, 3, 5, 4])

    def test_a_command_stamps_its_line_by_the_copys_clock_not_the_machines(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from config import cli, hosting
        hosting.save({'timezone': 'Pacific/Kiritimati'})            # fourteen hours ahead of UTC: no machine these tests run on keeps it
        cli.record('version 9.9.9 installed in place of this one')
        (line,) = (hosting.DATA / 'geneseeer.log').read_text().splitlines()
        written = datetime.strptime(line[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('Pacific/Kiritimati'))
        self.assertLess(abs((datetime.now(ZoneInfo('Pacific/Kiritimati')) - written).total_seconds()), 120)


class CommandTests(Base):
    """The geneseeer command: what a restart does, and what running it with no instructions means."""

    def test_a_restore_from_the_command_asks_for_the_backups_server_settings_only_with_with_settings(self):
        import argparse
        from unittest import mock

        from config import cli
        from inventory import backups
        taken = Path('/nowhere/geneseeer-20260101-000000')
        for asked, came in ((False, False), (True, True), (True, False)):        # (a backup without settings has none to bring)
            said = []
            with mock.patch.object(cli.hosting, 'running', lambda: False), mock.patch.object(cli, 'django', lambda: None), \
                    mock.patch.object(cli, 'record', said.append), mock.patch.object(backups, 'find', return_value=taken), \
                    mock.patch.object(backups, 'restore', return_value=(None, '', came)) as restored, mock.patch('builtins.print'):
                cli.restore(argparse.Namespace(file=taken.name, with_settings=asked))
            self.assertEqual((restored.call_args.kwargs, 'server settings' in said[0]), ({'server': asked, 'whoever': True}, came))

    def test_on_the_system_service_stop_and_restore_say_how_to_start_it_and_plain_geneseeer_starts_nothing(self):
        """Found on a district's server: after `./geneseeer stop` and `./geneseeer restore FILE` it said only "Restored
        ...", and the next command anyone would type, `./geneseeer`, started a server in the terminal, which then kept
        the service from starting (78: already running here). Where this copy is the one installed as the system
        service, stop and restore end with how to start it again, and plain `./geneseeer` says so and starts nothing.
        Another copy (another program, or another data folder) is not the service."""
        import contextlib
        import io
        from unittest import mock

        from config import cli, hosting
        from inventory import backups
        unit = Path(tempfile.mkdtemp(prefix='geneseeer-tests-')) / 'geneseeer.service'
        self.addCleanup(shutil.rmtree, unit.parent, ignore_errors=True)
        runs, elsewhere = hosting.runs_this()             # (the tests' data folder is not beside the program: its unit says where it is)

        def as_typed(*argv):
            """What a command printed (stdout and stderr), and whether a server was started."""
            said = io.StringIO()
            with mock.patch.object(hosting, 'UNIT', unit), mock.patch.object(hosting, 'under_systemd', lambda: False), \
                    mock.patch.object(hosting, 'command', lambda *words: ' '.join(('./geneseeer',) + words)), mock.patch.object(hosting, 'service_state', lambda: state), \
                    mock.patch.object(cli, 'serve') as served, contextlib.redirect_stdout(said), contextlib.redirect_stderr(said), \
                    mock.patch.object(cli.sys.stdout, 'isatty', lambda: True), mock.patch.object(cli, 'django', lambda: None), \
                    mock.patch.object(cli, 'record', lambda text: None), mock.patch.object(cli, 'alive', lambda pid: False), \
                    mock.patch.object(backups, 'find', return_value=Path('/nowhere/geneseeer-20261128-054505')), \
                    mock.patch.object(backups, 'restore', return_value=(None, '', False)), mock.patch.object(cli.os, 'kill', lambda pid, sig: None):
                told = iter([{'pid': 4321, 'port': 8000, 'started': 1.0, 'using': {}}] if argv == ('stop',) else [])
                with mock.patch.object(hosting, 'running', lambda: next(told, None)), mock.patch.object(hosting, 'held', lambda: False):
                    try:
                        cli.main(list(argv))
                    except SystemExit:
                        pass
            return said.getvalue(), served.called

        unit.write_text(f'[Service]\nType=exec\n{runs}\nEnvironment=GENESEEER_SERVICE=1\n{elsewhere}\n')
        start, state = 'Start it again with: sudo systemctl start geneseeer', ('inactive', 'success')
        self.assertIn('Stopped.\n' + start, as_typed('stop')[0])
        self.assertIn(start, as_typed('restore', 'geneseeer-20261128-054505')[0])
        self.assertEqual(as_typed(), ('geneseeer: this copy runs as the system service. Start it with: sudo systemctl start geneseeer '
                                      '(or, to run it in this terminal: ./geneseeer serve)\n', False))
        self.assertIn('Not running. Start it with: sudo systemctl start geneseeer', as_typed('status')[0])
        state = ('failed', 'exit-code')                     # (it failed: where to see why, too)
        self.assertEqual(as_typed(), ('geneseeer: this copy runs as the system service; it failed (journalctl -u geneseeer says why). '
                                      'Start it with: sudo systemctl start geneseeer (or, to run it in this terminal: ./geneseeer serve)\n', False))
        self.assertIn('Not running: it failed (journalctl -u geneseeer says why). Start it with: sudo systemctl start geneseeer', as_typed('status')[0])
        # Found in a second rehearsal: started too often in a short time, systemd gives up on it, and a plain start is refused
        # until it is let go of that; status went on saying the plain start.
        state = ('failed', 'start-limit-hit')
        lifted = 'sudo systemctl reset-failed geneseeer && sudo systemctl start geneseeer'
        self.assertEqual(as_typed(), ('geneseeer: this copy runs as the system service; systemd gave up starting it, as it was started too often in a short '
                                      f'time. Start it with: {lifted} (or, to run it in this terminal: ./geneseeer serve)\n', False))
        self.assertIn(f'Not running: systemd gave up starting it, as it was started too often in a short time. Start it with: {lifted}', as_typed('status')[0])
        self.assertIn(f'Start it again with: {lifted}', as_typed('restore', 'geneseeer-20261128-054505')[0])
        state = ('inactive', 'success')
        # A unit that runs another program, or this one on another data folder (or on the one beside it), is not this copy's.
        for other in (f'[Service]\nExecStart=/opt/other/geneseeer serve\n{elsewhere}\n', f'[Service]\n{runs}\nEnvironment=GENESEEER_DATA=/srv/other\n', f'[Service]\n{runs}\n'):
            unit.write_text(other)
            self.assertNotIn(start, as_typed('stop')[0])
            self.assertEqual(as_typed()[1], True)

    def restart(self, frozen, argv, environ, tty=False, then=None, failing=False):
        """What start_again does (or then, given cli): ('execv', args), ('exit', code) or ('spawn', args), up to the step
        after which nothing more runs (an exit, or the process become the new one). failing: the new one cannot be
        started (as an exec, or a start, of a program file that is being replaced cannot)."""
        import errno
        from unittest import mock

        from config import cli, hosting
        did = []
        gone = lambda: any(step[0] in ('exit', 'execv') for step in did)

        def ended(code):                  # (the real one never returns: the process is gone, and nothing after it runs)
            if not gone():
                did.append(('exit', code))
            raise SystemExit('ended')

        def replaced(exe, args):            # the real one never returns: the process becomes the new one
            if failing:
                raise OSError(errno.ETXTBSY, 'Text file busy')
            did.append(('execv', args[1:]))
            raise SystemExit('replaced')

        def spawned(args):
            if failing:
                raise OSError(errno.ETXTBSY, 'Text file busy')
            did.append(('spawn', list(args)))
        with mock.patch.object(hosting, 'FROZEN', frozen), mock.patch.object(cli.sys, 'argv', ['geneseeer'] + argv), \
                mock.patch.dict(cli.os.environ, environ, clear=True), mock.patch.object(cli.sys.stdout, 'isatty', lambda: tty), \
                mock.patch.object(cli.os, 'execv', replaced), mock.patch.object(cli.os, '_exit', ended), \
                mock.patch.object(hosting, 'launch', spawned), \
                mock.patch.object(cli.os, 'getpid', lambda: 500), mock.patch.object(cli.os, 'getppid', lambda: 499):
            try:
                (then or (lambda cli: cli.start_again()))(cli)
            except SystemExit as leaving:
                if leaving.code not in ('replaced', 'ended'):
                    did.append(('exit', leaving.code))
        return did

    def test_from_source_a_restart_starts_over_in_place(self):
        self.assertEqual(self.restart(False, ['serve', '--port', '8001'], {}), [('execv', ['geneseeer', 'serve', '--port', '8001'])])
        # Run with no instructions it chose to serve, and it serves again: run again with none, it might choose otherwise
        # (found in review: once its unit is in place, plain ./geneseeer starts nothing, and the restart never came back).
        self.assertEqual(self.restart(False, [], {}), [('execv', ['geneseeer', 'serve'])])

    def test_the_binary_starts_a_fresh_server_and_leaves(self):
        self.assertEqual(self.restart(True, ['serve', '--port', '8001'], {}), [('spawn', ['serve', '--port', '8001']), ('exit', 0)])
        # Run with no instructions it had chosen to serve; the new one must not choose the tray instead.
        self.assertEqual(self.restart(True, [], {'DBUS_SESSION_BUS_ADDRESS': 'x', 'DISPLAY': ':0'}), [('spawn', ['serve']), ('exit', 0)])

    def test_a_restart_whose_stopping_is_given_up_on_still_starts_again(self):
        """Stopping waits for what is under way, but not for ever (cli.give_up): a request that does not end must not leave
        stopped a copy that was asked to restart. Given up on, it starts again as a restart that finished would (from a
        thread of its own, so it goes by os._exit), and only then goes; asked only to stop, it just goes."""
        from config import cli
        restarting = lambda cli: cli.give_up(True)
        self.assertEqual(self.restart(True, ['serve', '--port', '8001'], {}, then=restarting), [('spawn', ['serve', '--port', '8001']), ('exit', 0)])
        self.assertEqual(self.restart(True, ['serve'], {'SYSTEMD_EXEC_PID': '500'}, then=restarting), [('exit', cli.RESTART_CODE)])       # (systemd starts it again)
        self.assertEqual(self.restart(False, ['serve', '--port', '8001'], {}, then=restarting), [('execv', ['geneseeer', 'serve', '--port', '8001'])])
        self.assertEqual(self.restart(True, ['serve', '--port', '8001'], {}, then=lambda cli: cli.give_up(False)), [('exit', 0)])

    def test_a_restart_given_up_on_whose_new_one_cannot_start_still_ends_as_a_failure(self):
        """And if the new one cannot be started (cli.give_up), this one ends all the same, as a failure (1), for whatever
        looks after it to start it again, and says why in the log: it is never left running with nothing answering."""
        restarting = lambda cli: cli.give_up(True)
        for frozen in (False, True):            # (from source the exec fails; the binary's start of the new one does)
            with self.assertLogs('geneseeer', 'ERROR') as said:
                self.assertEqual(self.restart(frozen, ['serve', '--port', '8001'], {}, then=restarting, failing=True), [('exit', 1)])
            self.assertIn('could not be started again', said.output[0])

    def test_the_service_is_written_for_where_this_copy_is(self):
        import sys
        from unittest import mock

        from config import hosting
        import pwd
        with mock.patch.object(sys, 'executable', '/srv/school maps/geneseeer'), mock.patch.object(hosting, 'DATA', Path('/srv/school maps/geneseeer-data')), \
                mock.patch.object(hosting, 'FROZEN', True), mock.patch.object(hosting, 'load', lambda: {'backup_places': ['/mnt/nas/100% backups']}):
            unit = hosting.service_unit()
        for line in ('ExecStart="/srv/school maps/geneseeer" serve', 'WorkingDirectory=/srv/school maps', 'Environment=GENESEEER_SERVICE=1',
                     f'User={pwd.getpwuid(os.getuid()).pw_name}',                # whoever asks, by who they are and not by what the environment says
                     'ProtectSystem=full', 'ProtectHome=read-only', 'AmbientCapabilities=CAP_NET_BIND_SERVICE', 'RestartForceExitStatus=75', 'RestartPreventExitStatus=78',
                     # It may write to its data folder and where its backups go, and nowhere else. (A % is doubled: systemd reads one as its own.)
                     'ReadWritePaths="-/srv/school maps/geneseeer-data" "-/mnt/nas/100%% backups"'):
            self.assertIn(line + '\n', unit)
        with mock.patch.object(sys, 'argv', ['/srv/school maps/geneseeer']), mock.patch.object(sys, 'executable', '/srv/school maps/.venv/bin/python'), \
                mock.patch.object(hosting, 'FROZEN', False), mock.patch.object(hosting, 'DATA', Path('/srv/school maps/data')):
            self.assertIn('ExecStart="/srv/school maps/.venv/bin/python" "/srv/school maps/geneseeer" serve\n', hosting.service_unit())     # from the code: with its own Python
        with mock.patch.object(os, 'getuid', lambda: 0), mock.patch.object(hosting, 'DATA', Path('/srv/school maps/data')), self.assertRaises(ValueError) as refused:
            hosting.service_unit()                               # not for root to run
        self.assertIn('not as root', str(refused.exception))

    def test_a_restart_that_was_asked_for_is_not_taken_for_the_terminal_going_away(self):
        import signal
        from unittest import mock

        from config import cli, hosting
        self.assertTrue(cli.means_restart(hosting.RESTART, in_a_terminal=True))        # asked for, wherever it was started
        self.assertTrue(cli.means_restart(hosting.RESTART, in_a_terminal=False))
        self.assertTrue(cli.means_restart(signal.SIGHUP, in_a_terminal=False))         # systemd's reload
        self.assertFalse(cli.means_restart(signal.SIGHUP, in_a_terminal=True))         # the terminal was closed
        self.assertFalse(cli.means_restart(signal.SIGTERM, in_a_terminal=False))
        # A running server is asked with the signal its run file names.
        self.assertNotEqual(hosting.RESTART, signal.SIGHUP)
        self.assertEqual(hosting.signal_for('restart', {'pid': 1, 'restart': hosting.RESTART}), hosting.RESTART)
        self.assertEqual(hosting.signal_for('stop', {'pid': 1, 'restart': hosting.RESTART}), signal.SIGTERM)
        sent = []
        with mock.patch.object(hosting.threading, 'Timer', lambda delay, what, args: mock.Mock(start=lambda: sent.append((what, args[1])))), \
                mock.patch.object(hosting, 'MODE', 'server'):
            hosting.ask('restart')
            hosting.ask('stop')
        self.assertEqual(sent, [(os.kill, hosting.RESTART), (os.kill, signal.SIGTERM)])
        with mock.patch.object(hosting, 'running', lambda: {'pid': 4321, 'restart': hosting.RESTART}), mock.patch.object(cli.os, 'kill', lambda pid, sig: sent.append((pid, sig))), \
                mock.patch('builtins.print'):
            cli.tell('restart')
        self.assertEqual(sent[-1], (4321, hosting.RESTART))

    def unit_for(self, systemd):
        import sys
        from unittest import mock

        from config import hosting
        with mock.patch.object(sys, 'executable', '/srv/maps/geneseeer'), mock.patch.object(hosting, 'DATA', Path('/srv/maps/geneseeer-data')), \
                mock.patch.object(hosting, 'FROZEN', True), mock.patch.object(hosting, 'load', lambda: {'backup_places': []}), \
                mock.patch.object(hosting, 'systemd_version', lambda: systemd):
            return hosting.service_unit()

    def test_commands_are_named_as_they_are_typed_and_the_binary_lists_only_its_own(self):
        """Found on a district's server: messages named `geneseeer stop`, `sudo -u itadmin geneseeer status` and "Start it
        with: geneseeer", but the program is not on the PATH. They say it as it is typed: ./geneseeer in its own folder,
        its full path anywhere else and in the system's journal, with where its data is when that is not beside it.
        And the binary's help listed dev, test, manage and setup, which only the source has."""
        import argparse
        import contextlib
        import io
        import sys
        from unittest import mock

        from config import cli, hosting
        program = Path('/opt/geneseeer/geneseeer')

        def typed(*words, cwd=program.parent, journal=False, data=''):
            with mock.patch.object(hosting, 'FROZEN', True), mock.patch.object(sys, 'executable', str(program)), mock.patch.dict(os.environ, {'GENESEEER_DATA': data}), \
                    mock.patch.object(hosting, 'DATA', Path(data or '/opt/geneseeer/geneseeer-data')), mock.patch.object(hosting, 'under_systemd', lambda: journal), \
                    mock.patch.object(hosting.Path, 'cwd', lambda: cwd):
                return hosting.command(*words)
        self.assertEqual(typed('stop'), './geneseeer stop')
        self.assertEqual(typed('restore', 'geneseeer-20261128-054505', cwd=Path('/home/itadmin')), '/opt/geneseeer/geneseeer restore geneseeer-20261128-054505')
        self.assertEqual(typed('stop', journal=True), '/opt/geneseeer/geneseeer stop')
        self.assertEqual(typed('status', data='/srv/maps data'), "GENESEEER_DATA='/srv/maps data' ./geneseeer status")
        # As the messages say it: a second server in the folder of one running, and a command run as the wrong account.
        said = io.StringIO()
        with mock.patch.object(hosting, 'running', lambda: {'pid': 4321, 'port': 8000}), mock.patch.object(hosting, 'command', lambda *words: ' '.join(('./geneseeer',) + words)), \
                contextlib.redirect_stderr(said), self.assertRaises(SystemExit):
            cli.serve(argparse.Namespace(port=None))
        self.assertIn('already running here (process 4321, port 8000). Stop it with: ./geneseeer stop', said.getvalue())
        said = io.StringIO()
        with mock.patch.object(cli.os, 'geteuid', lambda: os.getuid() + 1), mock.patch.object(hosting, 'command', lambda *words: ' '.join(('./geneseeer',) + words)), \
                contextlib.redirect_stderr(said), self.assertRaises(SystemExit):
            cli.main(['status'])
        import pwd
        self.assertIn(f'Run this as {pwd.getpwuid(os.getuid()).pw_name}:  sudo -u {pwd.getpwuid(os.getuid()).pw_name} ./geneseeer status', said.getvalue())
        # The binary's help: its own commands, and none of the source's.
        for frozen, listed in ((True, False), (False, True)):
            said = io.StringIO()
            with mock.patch.object(hosting, 'FROZEN', frozen), contextlib.redirect_stdout(said), self.assertRaises(SystemExit):
                cli.main(['help'])
            for name in ('dev', 'test', 'manage', 'setup'):
                self.assertEqual(f'geneseeer {name} ' in said.getvalue(), listed, (frozen, name))
            self.assertIn('geneseeer restore FILE', said.getvalue())

    def test_shown_in_a_terminal_the_steps_to_install_the_service_are_said_again_below_it(self):
        """Found on a district's server: `./geneseeer service` printed its install steps at the top of 87 lines, and
        they scrolled out of sight. Shown in a terminal, they are said again below the unit (on stderr, so that what
        goes to `sudo tee` is the unit alone); sent anywhere else, the unit is all there is."""
        import contextlib
        import io
        import sys
        from unittest import mock

        from config import cli, hosting
        steps = ['/srv/maps/geneseeer               (once, manually, if it has never run: it creates its data folder and prints the setup link for the first admin account)',
                 '/srv/maps/geneseeer stop          (if a manually started copy is running)',
                 '/srv/maps/geneseeer service | sudo tee /etc/systemd/system/geneseeer.service', 'sudo systemctl enable --now geneseeer']
        for tty in (True, False):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(sys, 'executable', '/srv/maps/geneseeer'), mock.patch.object(hosting, 'DATA', Path('/srv/maps/geneseeer-data')), \
                    mock.patch.dict(os.environ, {'GENESEEER_DATA': ''}), mock.patch.object(hosting, 'FROZEN', True), \
                    mock.patch.object(hosting, 'load', lambda: {'backup_places': []}), mock.patch.object(hosting, 'systemd_version', lambda: 255), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(out, 'isatty', lambda: tty):
                cli.service(None)
            self.assertIn('\n'.join(f'#     {step}' for step in steps), out.getvalue())             # (at the unit's top, as ever)
            self.assertEqual(err.getvalue(), '\nTo install it:\n' + '\n'.join(f'    {step}' for step in steps) + '\n' if tty else '')

    def test_the_service_gives_up_on_a_start_that_cannot_work_and_never_on_restarts_asked_for(self):
        """Found in a second rehearsal of the move: the unit refused a sixth start within five minutes, and every restart
        asked for (Settings → Server, ./geneseeer restart, an update) is a start to systemd: after a boot and a start,
        four restarts, and systemd gave up on it until reset-failed. 30 within 5 minutes now: a loop of starts that fail,
        coming round every 6 to 10 seconds, is still given up on within those 5 minutes, and a person setting a server up
        restarts it a handful of times. The same in the unit written for every systemd it is written for."""
        for systemd in (None, 255, 239, 237):
            unit = self.unit_for(systemd)
            self.assertIn('\nStartLimitIntervalSec=900\nStartLimitBurst=30\n', unit.split('[Unit]')[1].split('[Service]')[0], systemd)
            self.assertIn('\nRestartSec=5\n', unit, systemd)
            self.assertIn('sudo systemctl reset-failed geneseeer && sudo systemctl start geneseeer', unit, systemd)

    def test_systemd_takes_the_service_as_it_is_written(self):
        """The unit, written for this machine's systemd, checked by systemd itself (systemd-analyze verify), where there is one."""
        import shutil
        import sys
        from unittest import mock

        from config import hosting
        if not (shutil.which('systemd-analyze') and shutil.which('true')):
            self.skipTest('needs systemd-analyze, which a machine with systemd has')
        folder = Path(tempfile.mkdtemp(prefix='geneseeer-tests-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with mock.patch.object(sys, 'executable', shutil.which('true')), mock.patch.object(hosting, 'DATA', Path('/srv/geneseeer-data')), \
                mock.patch.object(hosting, 'FROZEN', True), mock.patch.object(hosting, 'load', lambda: {'backup_places': []}), mock.patch.dict(os.environ, {'GENESEEER_DATA': ''}):
            (folder / 'geneseeer.service').write_text(hosting.service_unit())          # (a program that is there, outside /tmp, stands in for the binary)
        checked = subprocess.run(['systemd-analyze', 'verify', str(folder / 'geneseeer.service')], capture_output=True, text=True, timeout=60)
        # (systemd also speaks of the machine's own units as it loads them, such as a snapd or netplan unit's unknown
        # keys on Ubuntu: only what it says of this one counts.)
        said = [line for line in (checked.stdout + checked.stderr).splitlines() if 'geneseeer' in line]
        self.assertEqual((checked.returncode, said), (0, []))

    def test_the_service_is_written_for_the_systemd_it_will_run_under(self):
        """Found by installing it for real on a dozen systems: under Ubuntu 18.04's systemd (237) the unit as
        written for a current one killed the service as it started, for naming a list of calls 237 has never
        heard of. What an old systemd does not know is left out, and the unit says so."""
        current = self.unit_for(255)
        for line in ('Type=exec', 'SystemCallFilter=@system-service', 'ProtectProc=invisible', 'ProtectClock=true', 'ProtectKernelLogs=true', 'RestrictSUIDSGID=true'):
            self.assertIn(line + '\n', current)
        self.assertNotIn('does not know these lines', current)
        self.assertEqual(self.unit_for(None), current)                      # one that will not say which it is, is taken for a current one
        el8 = self.unit_for(239)                                            # (the enterprise systems of 2019)
        self.assertIn('Type=simple\n', el8)
        self.assertIn('\nSystemCallFilter=@system-service\n', el8)
        for line in ('ProtectProc=invisible', 'ProtectClock=true', 'ProtectKernelLogs=true', 'RestrictSUIDSGID=true'):
            self.assertNotIn('\n' + line + '\n', el8)
            self.assertIn(line, el8.split('[Unit]')[0])                     # named, where whoever installs it will read it
        self.assertIn('This system has systemd 239', el8)
        old = self.unit_for(237)
        self.assertNotIn('\nSystemCallFilter=', old)
        self.assertIn('\nSystemCallArchitectures=native\n', old)           # (that one it knows)
        self.assertIn('Type=simple\n', old)
        for line in ('ProtectSystem=full', 'ProtectHome=read-only', 'NoNewPrivileges=true', 'ReadOnlyPaths=/srv/maps', 'AmbientCapabilities=CAP_NET_BIND_SERVICE', 'WantedBy=multi-user.target'):
            self.assertIn(line + '\n', old)                                 # what it does know is all still asked of it
        self.assertTrue(old.endswith('WantedBy=multi-user.target\n'))

    def test_systemd_says_which_it_is(self):
        from unittest import mock

        from config import hosting
        answers = lambda text: mock.patch.object(hosting.subprocess, 'run', lambda *a, **k: mock.Mock(stdout=text))
        with answers('systemd 255 (255.4-1ubuntu8.6)\n+PAM +AUDIT\n'):
            self.assertEqual(hosting.systemd_version(), 255)
        with answers('systemd 237\n+PAM\n'):
            self.assertEqual(hosting.systemd_version(), 237)
        for nonsense in ('', 'bash: systemctl: command not found', 'systemd\n'):
            with answers(nonsense):
                self.assertIsNone(hosting.systemd_version())
        with mock.patch.object(hosting.subprocess, 'run', side_effect=FileNotFoundError):
            self.assertIsNone(hosting.systemd_version())

    def test_where_the_system_would_not_let_the_service_start_it_says_so_and_what_to_do(self):
        """Found the same way: on Fedora and the enterprise systems, SELinux does not let systemd run a program
        that is kept in a home folder. The unit is not written for one: asking says why, and how to move it."""
        import sys
        from unittest import mock

        from config import hosting
        with mock.patch.object(sys, 'executable', '/home/someone/geneseeer/geneseeer'), mock.patch.object(hosting, 'DATA', Path('/home/someone/geneseeer/geneseeer-data')), \
                mock.patch.object(hosting, 'FROZEN', True), mock.patch.object(hosting, 'load', lambda: {'backup_places': []}):
            with mock.patch.object(hosting, 'kept_from_services', lambda file: True), self.assertRaises(ValueError) as refused:
                hosting.service_unit()
            for part in ('SELinux', 'home folder', 'sudo mkdir /opt/geneseeer', 'mv /home/someone/geneseeer/* /opt/geneseeer/', 'restorecon -R /opt/geneseeer', './geneseeer service'):
                self.assertIn(part, str(refused.exception))
            with mock.patch.object(hosting, 'kept_from_services', lambda file: False):
                self.assertIn('ExecStart=/home/someone/geneseeer/geneseeer serve\n', hosting.service_unit())     # (where there is no such guard, a home folder is fine)
        # How it is told: the guard is on, and the file carries the mark of a home folder.
        marked = lambda label: mock.patch.object(hosting.os, 'getxattr', lambda file, name: label)
        guard = lambda state: mock.patch.object(hosting.Path, 'read_text', lambda self, *a, **k: state)
        with guard('1'), marked(b'unconfined_u:object_r:user_home_t:s0\x00'):
            self.assertTrue(hosting.kept_from_services('/home/someone/geneseeer/geneseeer'))
        with guard('1'), marked(b'unconfined_u:object_r:usr_t:s0\x00'):
            self.assertFalse(hosting.kept_from_services('/opt/geneseeer/geneseeer'))
        with guard('0'), marked(b'unconfined_u:object_r:user_home_t:s0\x00'):                  # the guard is there, and only watching
            self.assertFalse(hosting.kept_from_services('/home/someone/geneseeer/geneseeer'))
        with mock.patch.object(hosting.Path, 'read_text', side_effect=FileNotFoundError):        # no such guard on this system
            self.assertFalse(hosting.kept_from_services('/home/someone/geneseeer/geneseeer'))

    def test_under_systemd_the_binary_leaves_it_to_systemd(self):
        for environ in ({'SYSTEMD_EXEC_PID': '500'}, {'SYSTEMD_EXEC_PID': '499'}, {'GENESEEER_SERVICE': '1'}):
            self.assertEqual(self.restart(True, ['serve'], environ), [('exit', 75)], environ)
        # Something further up having been started by systemd (a terminal, the tray) is not the same thing.
        self.assertEqual(self.restart(True, ['serve'], {'SYSTEMD_EXEC_PID': '321', 'INVOCATION_ID': 'abc'}), [('spawn', ['serve']), ('exit', 0)])

    def test_a_hosting_file_that_holds_something_that_is_not_settings_is_said_to_be_broken(self):
        from config import hosting
        for junk in ('[]', 'null', '"x"', '{"port": 8123,}'):
            hosting.file().write_text(junk)
            hosting._read['stamp'] = None
            self.assertEqual((hosting.load()['port'], bool(hosting.broken())), (8000, True), junk)

    def test_a_port_that_cannot_be_used_says_why(self):
        r = self.client
        r.force_login(self.it)
        said = lambda port: r.post('/settings/server/', {'action': 'settings_save', 'port': port}, follow=True).content.decode()
        self.assertIn('1 to 65535', said('99999'))
        self.assertIn('1 to 65535', said('seven'))

    def test_the_tray_icon_starts_afresh_when_the_server_comes_back_from_an_update(self):
        from unittest import mock

        from config import hosting, tray
        icon = tray.Tray.__new__(tray.Tray)                 # (without a desktop to talk to)
        icon.bus, icon.revision, icon.was, icon.looked, icon.started, icon.problem, icon.program = mock.Mock(), 1, None, False, 0, '', 100
        server, stamp, afresh = {'pid': 5}, {'now': 100}, []
        with mock.patch.object(hosting, 'running', lambda: server and dict(server)), mock.patch.object(tray, 'program_changed', lambda: stamp['now']), \
                mock.patch.object(tray.Tray, 'start_afresh', lambda self: afresh.append(self.was)):
            icon.refresh()                                  # the icon comes up beside a running server
            server['pid'] = 6
            icon.refresh()                                  # a restart with the same program: the icon stays
            self.assertEqual(afresh, [])
            stamp['now'], server['pid'] = 200, 7
            icon.refresh()                                  # a restart after the program was replaced
            self.assertEqual(len(afresh), 1)


class NoticesTests(Base):
    def test_the_licenses_of_what_it_is_built_on_are_printed_and_shown(self):
        from config import notices
        said = notices.text()
        for name in ('Leaflet 1.9.4', 'Leaflet-Geoman 2.18.3', 'EB Garamond', 'DejaVu Sans 2.37', 'Django', 'cheroot', 'openpyxl', 'reportlab', 'pillow', 'whitenoise', 'jeepney'):
            self.assertIn(name, said)
        self.assertIn('Redistribution and use in source and binary forms', said)        # the terms themselves, not only their names
        self.assertIn('SIL OPEN FONT LICENSE', said)
        self.assertIn('Bitstream Vera Fonts Copyright', said)          # (the PDF exports' typeface)
        self.client.force_login(self.it)
        shown = self.client.get('/settings/server/?licenses')
        self.assertEqual(shown['Content-Type'], 'text/plain; charset=utf-8')
        self.assertIn('Leaflet 1.9.4', shown.content.decode())
        self.assertContains(self.client.get('/settings/server/'), 'href="?licenses"')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/settings/server/?licenses').status_code, 403)


class LogTests(Base):
    """The log is for what happened and what went wrong, and cannot be filled by whoever feels like it."""

    def line(self, name, level, text, **extra):
        import logging
        return logging.LogRecord(name, level, __file__, 1, text, (), None) if not extra else logging.makeLogRecord(
            {'name': name, 'levelno': level, 'levelname': logging.getLevelName(level), 'msg': text, **extra})

    def test_ordinary_refusals_are_left_out_and_real_errors_kept(self):
        import logging
        from inventory.security import Sparing
        keep = Sparing()
        self.assertFalse(keep(self.line('django.request', logging.WARNING, 'Not Found: /wp-login.php', status_code=404)))
        self.assertFalse(keep(self.line('django.request', logging.WARNING, 'Unauthorized: /api/floors/1/', status_code=401)))
        self.assertFalse(keep(self.line('django.request', logging.WARNING, 'Forbidden: /settings/buildings/', status_code=403)))
        self.assertTrue(keep(self.line('django.request', logging.ERROR, 'Internal Server Error: /', status_code=500)))
        self.assertTrue(keep(self.line('geneseeer.login', logging.WARNING, 'Wrong password for "it" from 10.20.0.9')))
        self.assertTrue(keep(self.line('geneseeer.change', logging.INFO, 'it changed the room "Lab" (notes)')))

    def test_an_error_is_one_line_in_the_log_and_the_same_error_is_not_said_over_and_over(self):
        import logging
        import sys
        from inventory.security import OneLine, Sparing
        try:
            raise LookupError('unknown encoding: zlib\nwith a second line')
        except LookupError:
            failed = logging.LogRecord('django.request', logging.ERROR, __file__, 1, 'Internal Server Error: %s', ('/accounts/login/',), sys.exc_info())
        failed.status_code = 500
        line = OneLine('%(message)s').format(failed)
        self.assertEqual(line, 'Internal Server Error: /accounts/login/ (LookupError: unknown encoding: zlib with a second line)')
        self.assertTrue(failed.exc_info)                                 # (left on the record, for errors.log)
        keep = Sparing()
        again = lambda: self.line('django.request', logging.ERROR, 'Internal Server Error: /accounts/login/', status_code=500)
        self.assertEqual([keep(again()) for _ in range(4)], [True, False, False, False])
        # The server busy for a moment is one line, whatever was asked for, and an error after it is still said. (Found in
        # the last pass over 1.2: a folder of photos opened by many at once filled the allowance errors have.)
        busy = [keep(self.line('django.request', logging.ERROR, f'Service Unavailable: /downloads/Trip/{n}.jpg', status_code=503)) for n in range(40)]
        self.assertEqual(busy, [True] + [False] * 39)
        self.assertTrue(keep(self.line('django.request', logging.ERROR, 'Internal Server Error: /people/', status_code=500)))
        # A flood of one sort of line does not use up another sort's allowance.
        for n in range(40):
            keep(self.line('django.security.DisallowedHost', logging.ERROR, f'Refused a request for junk{n}'))
        self.assertTrue(keep(self.line('django.security.csrf', logging.WARNING, 'Forbidden (CSRF token missing.): /settings/buildings/')))

    def test_what_the_security_checks_refuse_is_said_once_in_a_while_not_every_time(self):
        import logging
        from inventory.security import Sparing
        keep = Sparing()
        refused = lambda n: self.line('django.security.DisallowedHost', logging.ERROR, f'Refused a request for an address this server does not answer to: evil{n}.example')
        self.assertEqual([keep(refused(1)) for _ in range(5)], [True, False, False, False, False])        # the same line again and again
        once = refused(2)
        self.assertEqual((keep(once), keep(once)), (True, True))                # one line, asked about for each place it is written to
        self.assertEqual(sum(keep(refused(n)) for n in range(3, 500)), Sparing.MOST - 2)                 # and only so many different ones
        keep.said = {line: when - Sparing.WAIT - 1 for line, when in keep.said.items()}                  # ten minutes on
        self.assertTrue(keep(refused(1)))


class WebServerTests(Base):
    """What stands between the web server and the app (config/web.py)."""

    def ask(self, method='GET', path='/', length=None, body=b'', app=None, **more):
        """One request through web.Unread, to an app that reads `reads` bytes of what was sent."""
        import io
        from config import web

        class Stream(io.BytesIO):               # as the web server's own: it knows how much is left unread
            @property
            def remaining(self):
                return len(self.getvalue()) - self.tell()

        stream, said = Stream(body), []
        environ = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'wsgi.input': stream, **more}
        if length is not None:
            environ['CONTENT_LENGTH'] = str(length)

        def answer(environ, start_response):
            start_response('200 OK', [])
            return [b'ok']
        list(web.Unread(app or answer)(environ, lambda status, headers, exc_info=None: said.append(status)))
        return said[0], stream.remaining

    def test_a_large_body_nobody_asked_for_is_refused_and_a_small_one_left_unread_is_read_away(self):
        big = 2 * 1024 * 1024
        for method, path in (('GET', '/accounts/login/'), ('HEAD', '/'), ('DELETE', '/api/rooms/1/'), ('POST', '/static/inventory/map.js')):
            status, unread = self.ask(method, path, length=big, body=b'x' * big)
            self.assertEqual((status[:3], unread), ('413', big), method)         # refused, and not a byte of it read
        self.assertEqual(self.ask('GET', '/', HTTP_TRANSFER_ENCODING='chunked')[0][:3], '413')
        self.assertEqual(self.ask('POST', '/settings/backups/', length=big, body=b'x' * big), ('200 OK', 0))     # the app's to judge; what it left is read away
        self.assertEqual(self.ask('GET', '/', length=500, body=b'x' * 500), ('200 OK', 0))

        def refuses(environ, start_response):
            start_response('413 Request Entity Too Large', [])
            return []
        self.assertEqual(self.ask('POST', '/accounts/login/', length=big, body=b'x' * big, app=refuses), ('413 Request Entity Too Large', big))

    def test_the_web_server_library_is_the_one_this_was_made_for(self):
        import inspect
        from cheroot import connections, server
        self.assertTrue(hasattr(connections.ConnectionManager, '_from_server_socket'))      # see web.wait_to_be_spoken_to
        # (web.Unread tells the web server to hang up after a refusal, through the request its gateway holds; the
        # web server then answers without first reading what is left of what was sent, all of it in one piece.)
        self.assertIn('self.req = req', inspect.getsource(server.Gateway.__init__))
        sending = inspect.getsource(server.HTTPRequest.send_headers)
        self.assertLess(sending.index('if (not self.close_connection) and (not self.chunked_read):'), sending.index('self.rfile.read(remaining)'))
        import io
        from config import web
        read = web.NoUnderscores()(io.BytesIO(b'X-Forwarded-For: 10.20.0.9\r\nX_Forwarded_For: 6.6.6.6\r\nHost: maps.school.example\r\n\r\n'))
        self.assertEqual(read, {b'X-Forwarded-For': b'10.20.0.9', b'Host': b'maps.school.example'})        # the one with an underscore is not let pass for the other
        self.assertIn('_connections', server.HTTPServer.prepare.__code__.co_names + server.HTTPServer.__init__.__code__.co_names)
        # (web.InTime: each connection is made by the class the server names, and makes its reader with what it is given,
        # in place of which web.Hurried does what the library's own reader does; a read that waited too long is a 408.)
        from cheroot import makefile
        self.assertIn('ConnectionClass(self.server, s, mf)', inspect.getsource(connections.ConnectionManager._from_server_socket))
        self.assertIn("makefile(sock, 'rb', self.rbufsize)", inspect.getsource(server.HTTPConnection.__init__))
        self.assertIn('super().__init__(socket.SocketIO(sock, mode), bufsize)', inspect.getsource(makefile.StreamReader.__init__))
        self.assertIn("'timed out'", inspect.getsource(server.HTTPConnection.communicate))
        # (and its writer the same way, which web.Unhurried makes in its place: an answer goes out through the request's
        # connection's writer, which web.Patience finds through the gateway's request, and which writes to its socket.)
        self.assertIn("makefile(sock, 'wb', self.wbufsize)", inspect.getsource(server.HTTPConnection.__init__))
        self.assertIn('super().__init__(socket.SocketIO(sock, mode), bufsize)', inspect.getsource(makefile.StreamWriter.__init__))
        self.assertIn('self.raw.write(', inspect.getsource(makefile.BufferedWriter._flush_unlocked))
        self.assertIn('self.conn = conn', inspect.getsource(server.HTTPRequest.__init__))
        self.assertIn('self.conn.wfile.write(chunk)', inspect.getsource(server.HTTPRequest.write))

    def test_the_redirect_to_https_never_writes_a_line_of_the_visitors_into_its_answer(self):
        from unittest import mock
        from config import hosting, web
        said = []
        ask = lambda path, query='': web.to_https({'HTTP_HOST': 'localhost:80', 'PATH_INFO': path, 'QUERY_STRING': query},
                                                  lambda status, headers: said.append((status, dict(headers))))
        with mock.patch.object(hosting, 'own_names', lambda: ['localhost']):
            ask('/inventory/', 'view=list')
            ask('/\r\nSet-Cookie: sessionid=theirs')
            ask('/', 'a=b\r\nSet-Cookie: x=y')
        self.assertEqual(said[0], ('301 Moved Permanently', {'Location': 'https://localhost/inventory/?view=list', 'Content-Length': '0'}))
        self.assertEqual(said[1][1]['Location'], 'https://localhost/%0D%0ASet-Cookie:%20sessionid=theirs')      # one line, whatever was asked for
        self.assertEqual(said[2][0], '400 Bad Request')


class BusyTests(PeopleBase):
    """Many at once: a few requests are worked on at a time (web.Turns), and a save that still finds the database
    busy says so, to be sent again, rather than failing with an error page."""

    def test_a_few_requests_are_worked_on_at_once_and_uploads_take_no_turn(self):
        import threading
        import time
        from config import web
        inside, most, held = [0], [0], threading.Lock()

        def app(environ, start_response):
            with held:
                inside[0] += 1
                most[0] = max(most[0], inside[0])
            time.sleep(0.05)
            with held:
                inside[0] -= 1
            return [b'ok']

        def at_once(asks):
            inside[0] = most[0] = 0
            gated = web.Turns(app, most=2)
            threads = [threading.Thread(target=gated, args=(environ, None)) for environ in asks]
            [t.start() for t in threads]
            [t.join() for t in threads]
            return most[0]
        self.assertEqual(at_once([{'CONTENT_LENGTH': '120', 'QUERY_STRING': 'view=list'}] * 8), 2)
        self.assertEqual(at_once([{'PATH_INFO': '/', 'QUERY_STRING': 'view=list&export=pdf'}] * 8), 2)          # (the map, however it is asked for: no list to take away)
        self.assertEqual(at_once([{'CONTENT_LENGTH': str(2 * 1024 * 1024)}] * 4), 4)
        self.assertEqual(at_once([{'PATH_INFO': '/inventory/', 'QUERY_STRING': 'view=list&export=pdf'}] * 4), 2)          # (a list's export steps out in the app: exports.out_of_turn)

    def test_a_save_that_finds_the_database_busy_says_to_save_again(self):
        from unittest import mock
        from django.db import OperationalError
        from inventory import pages
        self.client.force_login(self.it)
        with mock.patch('inventory.people_page.save_people', side_effect=OperationalError('database is locked')):
            said = self.client.post('/people/', {'p1-first': 'x'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual(said, {'ok': False, 'message': pages.BUSY})
        with mock.patch('inventory.map_page.remove_device', side_effect=OperationalError('database is locked')):
            answer = self.client.delete(f'/api/devices/{self.pad.pk}/')
        self.assertEqual((answer.status_code, answer.json()), (503, {'error': pages.BUSY}))
