"""Updating the program: where a newer version is looked for, what is checked before it takes this one's place,
and what the Server page and the geneseeer command make of it. The releases are laid out by deploy/release.py,
as they are for real; the "programs" are small scripts that answer `version` the way the program does."""
import contextlib
import errno
import gzip
import hashlib
import http.client
import importlib.util
import io
import json
import os
import re
import resource
import shlex
import shutil
import signal
import sqlite3
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import zipfile
import zlib
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from config import VERSION, cli, hosting, signing, update
from testing import github_like, visitor
from .base import Base, cookie

spec = importlib.util.spec_from_file_location('release', Path(__file__).resolve().parents[2] / 'deploy' / 'release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def program(folder, version, name='geneseeer', build='test'):
    """Something that answers `version` as the program does, standing in for a build of it."""
    path = Path(folder) / name
    path.write_text(f'#!/bin/sh\necho "Geneseeer {version} (build {build})"\n')
    path.chmod(0o755)
    return path


class Answer:
    """An answer from an address, standing in for the network's: these bytes, a piece at a time (each after a pause,
    if one is given), then the end or, given one, the way the library says it failed; with the headers given."""

    def __init__(self, data=b'', failing=None, piece=1 << 16, pause=0.0, headers=None, chunked=False):
        self.data, self.failing, self.piece, self.pause, self.headers, self.chunked = data, failing, piece, pause, headers or {}, chunked

    def read1(self, most=-1):
        time.sleep(self.pause)
        if not self.data and self.failing:
            raise self.failing
        given = self.data[:min(self.piece, most if most >= 0 else self.piece)]
        self.data = self.data[len(given):]
        return given

    read = read1

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        pass


class TookTooLong(BaseException):
    """A test that ran past its time (not an Exception: nothing the updater catches)."""


def bounded(test, seconds=60, memory=512 * 2 ** 20):
    """What one test may take, in time and in memory more than the process holds as it begins. A stand-in for an
    answer that never ends (a MagicMock answers read1() with a MagicMock, which is true and empty, for ever) then
    fails its test in a second or so, rather than growing until the system stops the whole run (once, 7 GB)."""
    def late(number, frame):
        raise TookTooLong(f'it took more than {seconds} seconds')
    test.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, late))
    signal.setitimer(signal.ITIMER_REAL, seconds)
    test.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
    with contextlib.suppress(ValueError, OSError, StopIteration):
        held = next(int(line.split()[1]) * 1024 for line in Path('/proc/self/status').read_text().splitlines() if line.startswith('VmData:'))
        soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
        resource.setrlimit(resource.RLIMIT_DATA, (held + memory if hard == resource.RLIM_INFINITY else min(held + memory, hard), hard))
        test.addCleanup(resource.setrlimit, resource.RLIMIT_DATA, (soft, hard))


class UpdateBase(Base):
    """A copy "in use" in one folder, and a folder where releases are published."""

    def setUp(self):
        super().setUp()
        bounded(self)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.repo, self.home = self.scratch / 'published' / 'geneseeer', self.scratch / 'server'
        self.home.mkdir()
        self.here = program(self.home, VERSION)
        self.was = self.here.read_bytes()
        update._seen.update(address=None, release=None)
        self.key = bytes(range(1, 33))                      # the publisher's signing key, for these tests: the program is told to trust it
        self._real_trusted = signing.TRUSTED
        for where, name, value in ((hosting, 'FROZEN', True), (update, 'program', lambda: self.here), (update, '_started_as', update._stamp(self.here)),
                                   (signing, 'TRUSTED', (signing.public(self.key).hex(),))):
            patched = mock.patch.object(where, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def publish(self, version, notes='', says=None):
        """A release of that version (whose program may say it is another)."""
        build = self.scratch / 'build'
        build.mkdir(exist_ok=True)
        return release.publish(program(build, says or version), self.repo, notes, version=version, today='2026-03-09', key=self.key)

    def say(self, text):
        """Make the latest release say this of itself (bytes), over the publisher's signature."""
        self.manifest.write_bytes(text)
        self.manifest.with_name('latest.json.sig').write_bytes(signing.sign(self.key, text))

    @property
    def manifest(self):
        return self.repo / 'releases' / 'latest' / 'download' / 'latest.json'

    def describe(self, **changes):
        """Change what the latest release says of itself."""
        said = json.loads(self.manifest.read_text())
        mine = said['files'][update.MACHINE]
        for key, value in changes.items():
            (mine if key in mine else said)[key] = value
        self.say(json.dumps(said).encode())

    def found(self):
        return update.newest(str(self.repo))

    def refused(self, what, *args):
        with self.assertRaises(update.Refused) as raised:
            what(*args)
        return str(raised.exception)

    def not_installed(self):
        """Why the latest release is not installed."""
        return self.refused(update.install, self.found(), str(self.repo))

    def assertUntouched(self):
        self.assertEqual(self.here.read_bytes(), self.was)
        self.assertEqual([p.name for p in self.home.iterdir()], ['geneseeer'])          # and nothing left lying beside it


class Web:
    """Stands in for the network: an https address that serves a folder of releases, noting what it was asked."""

    def __init__(self, root, address='https://updates.example.org/maps'):
        self.root, self.address, self.asked = Path(root), address, []

    def open(self, asked, timeout=None):
        self.asked.append(asked)
        assert asked.full_url.startswith(self.address + '/') and timeout, asked.full_url
        path = self.root / asked.full_url[len(self.address) + 1:]
        if not path.exists():
            raise urllib.error.HTTPError(asked.full_url, 404, 'Not Found', {}, None)
        return open(path, 'rb')


class VersionTests(SimpleTestCase):
    def test_versions_go_in_order_as_numbers_and_a_beta_comes_before_what_it_leads_to(self):
        in_order = ['0.9', '1.0.0-alpha', '1.0.0-beta', '1.0.0-beta.5', '1.0.0-beta.10', '1.0.0-rc.1', '1.0.0', '1.0.1', '1.2', '1.10.0', '2.0.0-beta.1', '2.0.0']
        for order in (update.order, release.order, visitor.order):         # the program's, the one releases are laid out by, and the walk's
            self.assertEqual(sorted(reversed(in_order), key=order), in_order)
            self.assertEqual(order('1.2'), order('1.2.0'))
        self.assertEqual([update.order(v) for v in in_order], [release.order(v) for v in in_order])
        self.assertEqual([update.order(v) for v in in_order], [visitor.order(v) for v in in_order])

    def test_this_programs_own_version_is_one_a_release_can_carry(self):
        self.assertTrue(re.fullmatch(update.A_VERSION, VERSION), VERSION)
        update.order(VERSION)


class WordingTests(SimpleTestCase):
    def test_how_much_came_is_said_in_megabytes_or_in_bytes_where_those_would_read_alike(self):
        self.assertEqual(update._amount(11 * 2 ** 20, 22 * 2 ** 20), '11.0 of 22.0 MB')
        self.assertEqual(update._amount(1_048_000, 1_049_000), '1,048,000 of 1,049,000 bytes')       # (not "1.0 of 1.0 MB")
        self.assertEqual(update._amount(0, 45), '0 of 45 bytes')
        self.assertEqual((update._span(120), update._span(30 * 60), update._span(30)), ('2 minutes', '30 minutes', '30 seconds'))


class AddressTests(Base):
    def setUp(self):
        super().setUp()
        bounded(self)

    def clean(self, at):
        return hosting.clean({**hosting.load(), 'update_source': at})['update_source']

    def test_the_update_address_is_an_https_address_or_a_folder(self):
        self.assertEqual(hosting.load()['update_source'], 'https://github.com/gytdoo/geneseeer')       # a new copy's: this program's own (asked only when someone asks: PageTests)
        self.assertEqual(self.clean(hosting.FIELDS['update_source'][0]), hosting.FIELDS['update_source'][0])
        self.assertEqual(self.clean(' https://github.com/someone/geneseeer/ '), 'https://github.com/someone/geneseeer')
        self.assertEqual(self.clean('https://updates.example.org:8443/maps'), 'https://updates.example.org:8443/maps')
        self.assertEqual(self.clean('/srv/school maps//releases/geneseeer/'), '/srv/school maps/releases/geneseeer')
        self.assertEqual(self.clean('///'), '/')                           # a folder, if an odd one: not "none"
        self.assertEqual(self.clean(''), '')
        for bad in ('http://github.com/someone/geneseeer', 'github.com/someone/geneseeer', 'releases/geneseeer', 'https://', 'https://name:word@example.org/x',
                    'https://example.org/x?token=1', 'https://example.org/x?', 'https://example.org/x#part', 'https://example.org/x#', 'ftp://example.org/x',
                    'https://exa mple.org/x', 'file:///srv/x', 'https://example.org/x\ny', 'x' * 400):
            with self.assertRaises(ValueError, msg=bad):
                self.clean(bad)

    def test_a_saved_address_that_cannot_be_used_is_a_new_copys_and_the_other_settings_stand(self):
        hosting.file().write_text(json.dumps({'port': 8123, 'update_source': 'http://example.org/x'}))
        self.assertEqual((hosting.load()['update_source'], hosting.load()['port']), (hosting.FIELDS['update_source'][0], 8123))
        hosting.file().write_text(json.dumps({'port': 8123, 'update_source': ''}))       # (taken away, it stays away: nothing is asked of anywhere)
        self.assertEqual(hosting.load()['update_source'], '')

    def test_https_is_spoken_with_certificates_checked_and_redirects_only_to_https(self):
        self.assertIn('https://', self.refused_open('http://example.org/geneseeer'))
        trusted = update._certificates()
        self.assertEqual((trusted.verify_mode, trusted.check_hostname), (ssl.CERT_REQUIRED, True))
        handlers = update._opener().handlers
        speaking = [h for h in handlers if isinstance(h, update.urllib.request.HTTPSHandler)]
        self.assertEqual([(h._context.verify_mode, h._context.check_hostname) for h in speaking], [(ssl.CERT_REQUIRED, True)])
        redirecting = [h for h in handlers if isinstance(h, update.urllib.request.HTTPRedirectHandler)]
        self.assertEqual([type(h) for h in redirecting], [update._HttpsOnly])                  # and no other that would follow anywhere
        asked = update.urllib.request.Request('https://example.org/geneseeer/releases/latest/download/latest.json')
        for elsewhere in ('http://example.org/elsewhere', 'file:///etc/passwd', 'ftp://example.org/x'):
            with self.assertRaises(update.Refused):
                redirecting[0].redirect_request(asked, None, 302, 'Found', {}, elsewhere)
        sent_on = redirecting[0].redirect_request(asked, None, 302, 'Found', {}, 'https://objects.example.org/kept/here')
        self.assertEqual(sent_on.full_url, 'https://objects.example.org/kept/here')

    def refused_open(self, address, opener=None):
        with mock.patch.object(update, '_opener', lambda: opener), self.assertRaises(update.Refused) as raised:
            update.newest(address)
        return str(raised.exception)

    def test_an_address_that_does_not_answer_as_it_should_says_so_in_a_sentence(self):
        def answering(what):
            def open(asked, timeout=None):
                if isinstance(what, BaseException):
                    raise what
                return io.BytesIO(what) if isinstance(what, bytes) else what           # (each thing asked for is answered afresh)
            return mock.Mock(open=open)
        at = 'https://updates.example.org/maps'
        untrusted = ssl.SSLCertVerificationError(1, 'certificate verify failed')
        untrusted.verify_message = 'self-signed certificate'
        looped = urllib.error.HTTPError(at, 302, urllib.request.HTTPRedirectHandler.inf_msg + 'Found', {}, None)          # (as urllib says it)
        for what, said in ((urllib.error.HTTPError(at, 404, 'Not Found', {}, None), 'Nothing is published at updates.example.org/maps yet, or the address is not right: there is nothing to update to.'),
                           (urllib.error.HTTPError(at, 503, 'Busy\x1b[2J', {}, None), 'returned an error (503).'),
                           (looped, f'{at} answered with too many redirects (a loop, or more than 10). Nothing was downloaded.'),
                           (urllib.error.HTTPError(at, 302, 'Found', {}, None), 'returned an error (302).'),          # (a redirect to nowhere)
                           (urllib.error.URLError(untrusted), 'certificate could not be verified (self-signed certificate)'),
                           (urllib.error.URLError(OSError(errno.ECONNREFUSED, 'Connection refused')), 'could not be reached (Connection refused)'),
                           (TimeoutError('timed out'), f'could not be reached (no answer in {update.PATIENCE} seconds)'),
                           (urllib.error.URLError(TimeoutError('_ssl.c:1067: The handshake operation timed out')), f'could not be reached (no answer in {update.PATIENCE} seconds)'),
                           (http.client.BadStatusLine('not\x1b[2Jhttp'), 'could not be reached (not [2Jhttp)'),
                           (update.Refused('The update address redirected to an address that is not HTTPS. Nothing was downloaded.'), 'The update address redirected')):
            answer = self.refused_open(at, answering(what))
            self.assertIn(said, answer)
            self.assertTrue(answer.isprintable(), answer)                   # (nothing from the far end reaches a terminal as anything but words)
        self.assertTrue(self.refused_open(at, answering(update.Refused('Just this.'))) == 'Just this.')        # said as it is, not wrapped in another sentence
        # One that answers and then stops, or answers at length with nothing in it:
        for failing in (ConnectionResetError(errno.ECONNRESET, 'Connection reset by peer'), TimeoutError('timed out'), http.client.IncompleteRead(b'{"vers')):
            self.assertIn('stopped answering', self.refused_open(at, answering(Answer(b'{"vers', failing))))
        self.assertIn('not signed by the publisher', self.refused_open(at, answering(b'{"version": "99.0.0"}')))        # (whatever it says: nothing unsigned is read)

    def test_what_a_release_says_of_itself_must_all_come_in_time_however_steadily_it_comes(self):
        at, said = 'https://updates.example.org/maps', b'{"version": "99.0.0", "tag": "v99.0.0", "files": {}}' * 20
        trickling = Answer(said, piece=8, pause=0.05)           # (a piece well within PATIENCE each time: some 7 seconds in all)
        began = time.monotonic()
        with mock.patch.object(update, 'LONGEST_SAID', 1):
            self.assertEqual(self.refused_open(at, mock.Mock(open=lambda asked, timeout=None: trickling)),
                             f'{at} answered too slowly: what its latest release says of itself did not all come within 1 seconds. Nothing was downloaded.')
        self.assertLess(time.monotonic() - began, 3)
        self.assertGreater(len(trickling.data), 0)              # (it was given up on before the end)


class NewestTests(UpdateBase):
    def test_a_release_is_laid_out_as_github_lays_them_out_and_the_latest_is_read_from_it(self):
        first = self.publish('98.0.0', 'The first.')
        made = self.publish('99.0.0', 'Faster   maps.\nAnd more.')
        self.assertEqual(sorted(p.name for p in made.iterdir()), ['SHA256SUMS', 'geneseeer', 'latest.json', 'latest.json.sig'])
        self.assertEqual(made, self.repo / 'releases' / 'download' / 'v99.0.0')
        self.assertEqual((self.repo / 'releases' / 'latest' / 'download').resolve(), made.resolve())
        self.assertTrue((first / 'geneseeer').exists())                     # the one before is still there to be had
        found = self.found()
        self.assertEqual({key: found[key] for key in ('version', 'tag', 'file', 'released', 'notes', 'newer')},
                         {'version': '99.0.0', 'tag': 'v99.0.0', 'file': 'geneseeer', 'released': '2026-03-09', 'notes': 'Faster maps. And more.', 'newer': True})
        binary = (made / 'geneseeer').read_bytes()
        self.assertEqual((found['size'], found['sha256']), (len(binary), hashlib.sha256(binary).hexdigest()))
        self.assertEqual((made / 'SHA256SUMS').read_text(), f'{found["sha256"]}  geneseeer\n')           # as `sha256sum -c` reads it

    def test_a_release_is_not_replaced_and_an_older_one_does_not_become_the_latest(self):
        self.publish('99.0.0')
        self.publish('99.0.0', 'Said again.')                               # the same binary again: only its notes change
        self.assertEqual(self.found()['notes'], 'Said again.')
        other = program(self.scratch, '99.0.0', 'another')
        other.write_text(other.read_text() + '# not the same file\n')
        with self.assertRaises(ValueError):
            release.publish(other, self.repo, version='99.0.0')
        older = self.publish('98.5.0', 'Added afterward.')                  # an older one, added late: there to be had, but not the latest
        self.assertTrue((older / 'geneseeer').exists())
        self.assertEqual(self.found()['version'], '99.0.0')
        self.publish('99.0.1')
        self.assertEqual(self.found()['version'], '99.0.1')

    def test_a_build_of_uncommitted_work_is_not_released_and_a_folder_in_the_links_place_stops_it_before_anything_is_written(self):
        with self.assertRaises(ValueError) as raised:
            release.publish(program(self.scratch, '99.0.0', 'dirty', build='4f4ec1e+changes'), self.repo)
        self.assertIn('not committed', str(raised.exception))
        self.assertFalse(self.repo.exists())
        self.assertEqual(release.publish(program(self.scratch, '99.0.0', 'clean', build='4f4ec1e'), self.repo).name, 'v99.0.0')        # (the binary says which version it is)
        latest = self.repo / 'releases' / 'latest' / 'download'
        latest.unlink()
        latest.mkdir()                                                      # the tree copied by something that does not copy links
        with self.assertRaises(ValueError):
            self.publish('99.1.0')
        self.assertFalse((self.repo / 'releases' / 'download' / 'v99.1.0').exists())

    def test_this_version_and_older_ones_are_not_newer(self):
        self.publish(VERSION)
        self.assertFalse(self.found()['newer'])
        self.describe(version='0.0.1')
        self.assertFalse(self.found()['newer'])

    def test_no_address_nothing_there_and_nothing_for_this_machine_each_say_so(self):
        self.assertIn('No update address', self.refused(update.newest, ''))
        self.assertEqual(self.refused(update.newest, str(self.repo)), f'{self.repo} is not a folder on this server. Check the update address.')
        self.repo.mkdir(parents=True)                                        # (a folder that is there, and holds no release yet)
        self.assertEqual(self.refused(update.newest, str(self.repo)), f'No release has been published at {self.repo} yet, so there is nothing to update to.')
        release.publish(program(self.scratch, '99.0.0', 'other'), self.repo, version='99.0.0', machine='linux-riscv64', key=self.key)
        self.assertIn('no download for this platform', self.refused(update.newest, str(self.repo)))

    def test_a_release_that_does_not_read_as_one_is_refused(self):
        self.publish('99.0.0')
        good = self.manifest.read_text()
        for change in ({'version': 'newest'}, {'version': '99.0.0; rm -rf /'}, {'version': '9' * 5000}, {'version': 99}, {'tag': '../../elsewhere'}, {'tag': 'v99/../..'},
                       {'file': '../geneseeer'}, {'file': '/bin/sh'}, {'file': '.hidden'}, {'file': ''}, {'size': 0}, {'size': '52'}, {'size': True}, {'size': update.MOST + 1},
                       {'sha256': 'abc'}, {'sha256': 'g' * 64}, {'sha256': None}, {'files': []}, {'files': {update.MACHINE: 'geneseeer'}}):
            self.say(good.encode())
            self.describe(**change)
            self.assertIn('not in the expected format', self.refused(update.newest, str(self.repo)), change)
        for text in ('', 'not json', '[]', '"x"', '{}', '{"files": 1}', '\xff\xfe', '[' * 60000):
            self.say(text.encode('latin-1'))
            self.assertIn('not in the expected format', self.refused(update.newest, str(self.repo)), text[:20])
        # Good in every way but its length: a description is a few lines, and one that is not is not read further.
        self.say(good.encode())
        self.describe(notes='x' * update.MOST_SAID)
        self.assertIn('does not match', self.refused(update.newest, str(self.repo)))            # (read no further than its limit, it is not what was signed)
        self.describe(notes='x' * 2000)
        self.assertEqual(len(self.found()['notes']), 600)

    def test_what_a_release_says_of_itself_is_shown_as_words_and_a_date_or_not_at_all(self):
        self.publish('99.0.0')
        self.describe(notes='Faster\x1b[2J maps.\n\tAnd\x00 more.', released='tomorrow <b>')
        found = self.found()
        self.assertEqual((found['notes'], found['released']), ('Faster [2J maps. And more.', ''))


class SourceTests(UpdateBase):
    """What a release publishes beside the binary: the source, and only what is meant to be published of it."""

    def test_what_is_published_is_the_commit_as_git_has_it_and_nothing_else_the_folder_holds(self):
        root = Path(__file__).resolve().parents[2]
        if not (root / '.git').exists():
            self.skipTest('not a git checkout: this is the source unpacked from a release')
        out = self.scratch / 'out'
        release.export('HEAD', out)                     # (what a release publishes: release.checked)
        published = [str(path.relative_to(out)) for path in sorted(out.rglob('*')) if path.is_file()]
        for path in ('geneseeer', 'LICENSE', 'README.md', 'requirements.txt', '.gitignore', 'config/update.py', 'inventory/models.py', 'deploy/build.sh', 'deploy/release.py',
                     'testing/automated/test_update.py', 'testing/automated/base.py', 'testing/walk.py', 'testing/visitor.py', 'testing/README.md',
                     'testing/browser.py', 'testing/crawl.py', 'testing/update.py', 'testing/service.py',
                     'SECURITY.md', 'CHANGELOG.md', '.github/ISSUE_TEMPLATE/bug_report.yml', 'docs/README.md', 'docs/install.md', 'docs/logo.svg',
                     'docs/screenshots/map.png'):
            self.assertIn(path, published)
        tops = {path.split('/')[0] for path in published}
        self.assertEqual(tops, {'geneseeer', 'LICENSE', 'README.md', 'SECURITY.md', 'CHANGELOG.md', 'requirements.txt', '.gitignore', '.github', 'config', 'inventory',
                                'deploy', 'testing', 'docs'})
        self.assertEqual(sorted(tops), sorted(release.git('ls-tree', '--name-only', 'HEAD', text=True).split()))
        # What is run as a program is marked as one, in the commit and so in the zip (release.source_zip): the hook as
        # well, which git runs only so marked (PushTests run it whatever its mode).
        self.assertEqual([path for path in ('geneseeer', 'deploy/build.sh', 'deploy/prepush.py') if not os.access(out / path, os.X_OK)], [])
        # What the folder holds beside it (the libraries, the build, an installation's data) is not the commit's.
        self.assertFalse([path for path in published if set(Path(path).parts) & {'.git', '.venv', '.build', 'dist', 'data', '__pycache__'}
                          or path.endswith(('.pyc', '.sqlite3', '.zip', '.pdf', '.pem'))])

    def test_names_are_looked_for_in_the_folders_above_the_repository_and_found_as_whole_words(self):
        # The list is the maintainer's own, kept outside the repository: here, two folders above a repository.
        repository = self.scratch / 'project' / 'somewhere' / 'source'
        repository.mkdir(parents=True)
        (self.scratch / 'project' / 'private').mkdir()
        (self.scratch / 'project' / 'private' / 'own-names.txt').write_text('# the place\nOakfield\n10.9.8.\n!hall\n\n')
        names, allowed = release.own_names(repository)
        self.assertEqual((names, allowed), ({'oakfield', '10.9.8.'}, {'hall'}))
        (repository / 'a.py').write_text("school = 'OAKFIELD Elementary'  # at 10.9.8.20\n")
        (repository / 'b.md').write_text('The oakfields of the north; version 110.9.8.1.\n')         # part of a longer word: not the name
        (repository / 'c.png').write_bytes(b'oakfield')                                               # not text: not read
        self.assertEqual(release.named(repository, ['a.py', 'b.md', 'c.png'], names), [('a.py', '10.9.8.'), ('a.py', 'oakfield')])
        (repository / 'e.yml').write_text('description: As kept at Oakfield.\n')                    # (an issue form, .github/ISSUE_TEMPLATE, is published too)
        self.assertEqual(release.named(repository, ['e.yml'], names), [('e.yml', 'oakfield')])
        self.assertEqual(release.named(repository, ['a.py'], set()), [])
        looking = release.looking_for(names)
        self.assertEqual([hit.lower() for hit in looking.findall('New at Oakfield: the oakfields map.')], ['oakfield'])         # what is said of a release is read the same way
        self.assertEqual(release.looking_for(set()).findall('anything at all'), [])
        # A name of two words is found however they are spaced, a line broken between them too; and only whole.
        (repository / 'd.md').write_text('Kept at Oakfield\nElementary, and at\tOakfield   Elementary; not at Oakfield Elementaryish.\n')
        self.assertEqual(release.named(repository, ['d.md'], {'oakfield elementary'}), [('d.md', 'oakfield elementary')])
        self.assertEqual(len(release.looking_for({'oakfield elementary'}).findall((repository / 'd.md').read_text())), 2)
        (self.scratch / 'alone').mkdir()
        self.assertEqual(release.own_names(self.scratch / 'alone'), (set(), set()))                   # no list, no installation: nothing to hold it to

    def test_a_release_carries_the_source_it_was_built_from_as_one_zip(self):
        import zipfile
        source = self.scratch / 'export'
        (source / 'deploy').mkdir(parents=True)
        (source / 'README.md').write_text('# The program\n')
        (source / 'deploy' / 'build.sh').write_text('#!/bin/sh\n')
        (source / 'deploy' / 'build.sh').chmod(0o755)
        once, again = self.scratch / 'once.zip', self.scratch / 'again.zip'
        release.source_zip(source, once, 'geneseeer-99.0.0', 1_700_000_000)
        release.source_zip(source, again, 'geneseeer-99.0.0', 1_700_000_000)
        self.assertEqual(once.read_bytes(), again.read_bytes())             # the same bytes each time: its checksum means something
        with zipfile.ZipFile(once) as packed:
            self.assertEqual(packed.namelist(), ['geneseeer-99.0.0/README.md', 'geneseeer-99.0.0/deploy/build.sh'])
            self.assertEqual([info.external_attr >> 16 & 0o777 for info in packed.infolist()], [0o644, 0o755])          # what runs still runs, unpacked
        made = release.publish(program(self.scratch, '99.0.0', 'built'), self.repo, 'With its source.', version='99.0.0', source=once, key=self.key)
        self.assertEqual(sorted(p.name for p in made.iterdir()), ['SHA256SUMS', 'geneseeer', 'geneseeer-99.0.0-source.zip', 'latest.json', 'latest.json.sig'])
        said = json.loads((made / 'latest.json').read_text())
        self.assertEqual(said['source'], {'file': 'geneseeer-99.0.0-source.zip', 'size': once.stat().st_size, 'sha256': hashlib.sha256(once.read_bytes()).hexdigest()})
        self.assertEqual((made / 'SHA256SUMS').read_text().split(), [said['files'][update.MACHINE]['sha256'], 'geneseeer', said['source']['sha256'], 'geneseeer-99.0.0-source.zip'])
        self.assertEqual(self.found()['version'], '99.0.0')                 # and the updater reads the release as before

    def test_a_binary_says_its_version_and_what_it_was_built_from(self):
        self.assertEqual(release.said_by(program(self.scratch, '99.0.0', 'a', build='abc1234')), ('99.0.0', 'abc1234'))
        plain = self.scratch / 'plain'
        plain.write_text('#!/bin/sh\necho "Geneseeer 99.0.0"\n')
        plain.chmod(0o755)
        self.assertEqual(release.said_by(plain), ('99.0.0', ''))
        plain.write_text('#!/bin/sh\necho "something else"\n')
        with self.assertRaises(ValueError):
            release.said_by(plain)


    def test_the_source_keeps_to_the_oldest_python_its_launcher_takes(self):
        """Run from the source, the program takes any Python from the one its launcher asks for on (./geneseeer), which
        is older than the one it is built and tested with. Nothing of the program may be written as only a newer Python
        reads it, nor call what only a newer one has: itertools.batched (3.12) once stopped every catalog import there."""
        import ast
        root = Path(__file__).resolve().parents[2]
        oldest = tuple(int(n) for n in re.search(r'sys\.version_info < \((\d+), (\d+)\)', (root / 'geneseeer').read_text()).groups())
        newer = {('itertools', 'batched'): (3, 12), ('datetime', 'UTC'): (3, 11), ('contextlib', 'chdir'): (3, 11), ('hashlib', 'file_digest'): (3, 11),
                 ('enum', 'StrEnum'): (3, 11), ('typing', 'Self'): (3, 11), ('typing', 'override'): (3, 12), ('asyncio', 'TaskGroup'): (3, 11),
                 ('logging', 'getLevelNamesMapping'): (3, 11), ('glob', 'translate'): (3, 13), ('copy', 'replace'): (3, 13), ('tomllib', None): (3, 11)}
        found = []
        for path in [root / 'geneseeer', *sorted((root / 'config').rglob('*.py')), *sorted((root / 'inventory').rglob('*.py'))]:
            tree = ast.parse(path.read_text(), feature_version=oldest)          # (what only a newer Python's grammar reads fails here)
            for node in ast.walk(tree):
                used = ([(node.value.id, node.attr)] if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        else [(node.module, alias.name) for alias in node.names] if isinstance(node, ast.ImportFrom)
                        else [(alias.name, None) for alias in node.names] if isinstance(node, ast.Import) else [])
                found += [f'{path.relative_to(root)}:{node.lineno} {".".join(filter(None, what))}' for what in used if newer.get(what, oldest) > oldest]
        self.assertEqual(found, [])


class PostingTests(SimpleTestCase):
    def test_the_commands_that_post_a_release_name_its_repository(self):
        """They are run in the release's folder, which is outside the repository: gh is told which one is meant, the one
        a new copy looks to for its updates."""
        told = (Path(__file__).resolve().parents[2] / 'deploy' / 'RELEASING.md').read_text() + release.__doc__
        commands = [line.strip() for line in told.splitlines() if line.strip().startswith('gh release ')]
        self.assertEqual(len(commands), 5)                      # (create and edit, in each; and the sample's upload)
        self.assertEqual(hosting.FIELDS['update_source'][0], 'https://github.com/gytdoo/geneseeer')
        for command in commands:
            self.assertRegex(command, r'^gh release (create|edit|upload) v1\.2\.3 -R gytdoo/geneseeer ')


PREPUSH = Path(__file__).resolve().parents[2] / 'deploy' / 'prepush.py'
AUTHORS = {'GIT_AUTHOR_NAME': 'The Geneseeer authors', 'GIT_AUTHOR_EMAIL': 'authors@geneseeer.invalid',
           'GIT_COMMITTER_NAME': 'The Geneseeer authors', 'GIT_COMMITTER_EMAIL': 'authors@geneseeer.invalid'}


@unittest.skipUnless(shutil.which('git') and shutil.which('python3'), 'needs git, and python3 to run the hook with')
class PushTests(SimpleTestCase):
    """deploy/prepush.py as git runs it, the repository's pre-push hook: a push that would publish a name of the place
    (from the list kept above the repository and the installation kept there, as deploy/release.py reads them), a
    home folder of this machine or a date that is not in UTC is refused, and nothing is sent. The names here are
    invented, as the list's are for the tests."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.top = top = Path(scratch.name)
        (top / 'private').mkdir()
        (top / 'private' / 'own-names.txt').write_text('# the place this copy of the project is kept for\nGlenwick Academy\nBramblecote\n')
        self.listed = top / 'private' / 'own-names.txt'
        (top / 'live' / 'geneseeer-data').mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(top / 'live' / 'geneseeer-data' / 'db.sqlite3')) as db, db:
            db.execute('create table inventory_person (first_name text, last_name text)')
            db.execute('create table inventory_building (name text)')
            db.execute("insert into inventory_person values ('Ottoline', 'Varga')")
            db.execute("insert into inventory_building values ('Harrowgate House')")
        self.repo, self.remote = top / 'github' / 'geneseeer' / 'source', top / 'remote.git'
        self.git(top, 'init', '-q', '--bare', str(self.remote))
        self.repo.mkdir(parents=True)
        self.git(self.repo, 'init', '-q', '-b', 'main')
        self.git(self.repo, 'remote', 'add', 'origin', str(self.remote))
        # The repository's own hook is a link to the file (its first lines say so), which git runs only if the file is
        # marked as a program; a source unpacked by something that drops the mark (Python's zipfile) would have every
        # push here sent unlooked-at. So the hook is made here, running the file as its first line does, whatever its mode.
        hook = self.repo / '.git' / 'hooks' / 'pre-push'
        hook.write_text(f'#!/bin/sh\nexec python3 {shlex.quote(str(PREPUSH))} "$@"\n')
        hook.chmod(0o755)

    def git(self, where, *args, env=None, hooks=True):
        settled = ['-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false']
        if hooks:           # (the public repository's own, whatever this account's git is set to)
            settled += ['-c', f'core.hooksPath={self.repo / ".git" / "hooks"}']
        return subprocess.run(['git', '-C', str(where), *settled, *args], capture_output=True, text=True,
                              env={**os.environ, **AUTHORS, 'GIT_CONFIG_NOSYSTEM': '1', 'TZ': 'UTC', **(env or {})})

    def commit(self, files=None, message='A change', when='2026-03-09T10:00:00+0000', where=None, **who):
        """A commit of those files (path: text or bytes), or of nothing new; its short name."""
        where = where or self.repo
        for path, content in (files or {}).items():
            (where / path).parent.mkdir(parents=True, exist_ok=True)
            (where / path).write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git(where, 'add', '-A')
        made = self.git(where, 'commit', '-q', '--allow-empty', '-m', message, env={'GIT_AUTHOR_DATE': when, 'GIT_COMMITTER_DATE': when, **who})
        self.assertEqual(made.returncode, 0, made.stderr)
        return self.git(where, 'rev-parse', '--short=7', 'HEAD').stdout.strip()

    def push(self, *refs):
        """(whether it was sent, what the hook said)."""
        done = self.git(self.repo, 'push', '-q', 'origin', *(refs or ['main']))
        return done.returncode == 0, done.stderr

    def on_the_remote(self):
        return self.git(self.remote, 'for-each-ref', '--format=%(refname)').stdout.split()

    def refused(self, *refs):
        sent, said = self.push(*refs)
        self.assertFalse(sent, said)
        self.assertIn('Not pushed', said)
        return said

    def each(self, cases):
        """Each case on its own, on top of a first commit that is clean: (what, the commit's files and the rest, what
        the hook must say of it). Each is refused, and nothing reaches the remote."""
        self.commit({'readme.txt': 'The first.\n'})
        for what, made, says in cases:
            with self.subTest(what):
                short = self.commit(**made)
                self.assertIn(says.format(short=short), self.refused())
                self.assertEqual(self.on_the_remote(), [])
                self.git(self.repo, 'reset', '-q', '--hard', 'HEAD~1')
                self.git(self.repo, 'clean', '-q', '-f', '-d')
        sent, said = self.push()
        self.assertTrue(sent, said)                       # (what was left was clean)

    def test_a_clean_history_is_pushed_and_said_to_have_been_looked_through(self):
        self.commit({'notes.txt': 'The first.\n'})
        self.commit({'notes.txt': 'The second.\n'})
        sent, said = self.push()
        self.assertTrue(sent, said)
        self.assertIn('2 commits and 0 tags looked through; nothing found', said)
        self.assertEqual(self.on_the_remote(), ['refs/heads/main'])

    def test_a_name_in_a_message_an_author_or_a_file_stops_the_push(self):
        self.each((('in a message', {'message': 'Moved the lab at Glenwick Academy'}, '{short} (message): a name of the place: glenwick academy'),
                   ('in a message, broken across two lines', {'message': 'Notes for Glenwick\nAcademy, over two lines'}, '{short} (message): a name of the place: glenwick academy'),
                   ('in the author', {'GIT_AUTHOR_NAME': 'Bramblecote Admin'}, '{short} (author): a name of the place: bramblecote'),
                   ('in the committer', {'GIT_COMMITTER_EMAIL': 'it@bramblecote.example'}, '{short} (committer): a name of the place: bramblecote'),
                   ('in a file', {'files': {'notes.txt': 'glenwick ACADEMY, room 4\n'}}, '{short} (notes.txt): a name of the place: glenwick academy'),
                   ('in a file, broken across two lines', {'files': {'notes.txt': 'at Glenwick\n  Academy\n'}}, '{short} (notes.txt): a name of the place: glenwick academy'),
                   ('a person on the map', {'files': {'notes.txt': 'see Varga\n'}}, '{short} (notes.txt): a name of the place: varga'),
                   ('a building on the map', {'files': {'notes.txt': 'met at the Harrowgate House\n'}}, '{short} (notes.txt): a name of the place: harrowgate house')))

    def test_a_name_in_a_path_or_in_what_git_takes_for_binary_stops_the_push(self):
        pdf = b'%PDF-1.4\n1 0 obj << /Length 40 /Filter /FlateDecode >> stream\n' + zlib.compress(b'BT (Notes for Bramblecote) Tj ET') + b'\nendstream\n'
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, 'w', zipfile.ZIP_DEFLATED) as made:
            made.writestr('word/document.xml', '<w:t>Glenwick Academy</w:t>')
        self.each((('the path of a file', {'files': {'docs/bramblecote.md': 'hello\n'}}, '{short} (the path docs/bramblecote.md): a name of the place: bramblecote'),
                   ('the path of an empty file', {'files': {'bramblecote.txt': ''}}, '{short} (the path bramblecote.txt): a name of the place: bramblecote'),
                   ('the path of a binary file', {'files': {'bramblecote.bin': b'x\0'}}, '{short} (the path bramblecote.bin): a name of the place: bramblecote'),
                   ('inside a picture', {'files': {'shot.png': b'\x89PNG\r\n\x1a\n\0\0 tEXt Author Bramblecote\n'}}, '{short} (shot.png): a name of the place: bramblecote'),
                   ('in a text git takes for binary', {'files': {'notes.md': b'\0\n# notes for Bramblecote\n'}}, '{short} (notes.md): a name of the place: bramblecote'),
                   ('in UTF-16', {'files': {'notes.txt': 'Notes for Bramblecote'.encode('utf-16')}}, '{short} (notes.txt): a name of the place: bramblecote'),
                   ('in a database', {'files': {'a.sqlite3': (self.top / 'live' / 'geneseeer-data' / 'db.sqlite3').read_bytes()}}, '{short} (a.sqlite3): a name of the place: ottoline varga'),
                   ('compressed in a PDF', {'files': {'a.pdf': pdf}}, '{short} (a.pdf): a name of the place: bramblecote'),
                   ('compressed in a zip', {'files': {'a.docx': packed.getvalue()}}, '{short} (a.docx): a name of the place: glenwick academy'),
                   ('compressed in a gzip', {'files': {'a.txt.gz': gzip.compress(b'kept at Bramblecote\n')}}, '{short} (a.txt.gz): a name of the place: bramblecote')))

    def test_a_home_folder_of_this_machine_stops_the_push_written_with_slashes_or_dashes(self):
        spec = importlib.util.spec_from_file_location('prepush', PREPUSH)
        prepush = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prepush)
        if not prepush.homes():
            self.skipTest('this account has no home folder of the usual kind to look for')
        home = prepush.homes()[0]
        self.each((('as a path', {'files': {'notes.txt': f'Kept in {home}/projects/maps\n'}}, f'{{short}} (notes.txt): a home folder: {home}'),
                   ('with dashes, as a folder named after it', {'files': {'notes.txt': f'/tmp/x{home.replace("/", "-")}-projects-maps/\n'}},
                    f'{{short}} (notes.txt): a home folder: {home.replace("/", "-")}')))
        self.commit({'notes.txt': 'C:\\Users\\it and /home/someone/geneseeer, examples of nobody\'s\n'})          # (invented: no home folder here)
        self.assertTrue(self.push()[0])

    def test_a_date_not_in_utc_stops_the_push_until_it_is_set_again_in_utc(self):
        short = self.commit({'notes.txt': 'The first.\n'}, when='2026-03-09T10:00:00-0500')
        self.assertIn(f'{short} (date): its dates carry the offset -0500, not UTC (+0000)', self.refused())
        self.git(self.repo, 'commit', '-q', '--amend', '--no-edit', '--date=now')         # (in UTC, as deploy/RELEASING.md says)
        self.assertTrue(self.push()[0])
        self.assertEqual(self.git(self.remote, 'log', '-1', '--format=%ad %cd', '--date=format:%z', 'main').stdout.split(), ['+0000', '+0000'])
        short = self.commit({'notes.txt': 'The second.\n'}, GIT_AUTHOR_DATE='2026-03-09T10:00:00-0600')          # (the author's date alone)
        self.assertIn(f'{short} (date): its dates carry the offset -0600, not UTC (+0000)', self.refused())

    def test_every_commit_new_to_the_remote_is_looked_through_not_only_the_last(self):
        self.commit({'readme.txt': 'The first.\n'})
        self.assertTrue(self.push()[0])
        short = self.commit({'c.txt': 'bad\n'}, message='Notes for Bramblecote')
        self.git(self.repo, 'rm', '-q', 'c.txt')
        self.commit(message='Clean again')
        self.assertIn(f'{short} (message): a name of the place: bramblecote', self.refused())
        self.assertEqual(self.git(self.remote, 'rev-list', '--count', 'main').stdout.strip(), '1')

    def test_only_what_the_remote_has_not_got_is_looked_through(self):
        self.commit({'notes.txt': 'Bramblecote, already published.\n'})
        self.assertTrue(self.git(self.repo, 'push', '-q', '--no-verify', 'origin', 'main').returncode == 0)       # (public already: not this check's to undo)
        self.commit({'readme.txt': 'The next.\n'})
        sent, said = self.push()
        self.assertTrue(sent, said)
        self.assertIn('1 commit and 0 tags looked through', said)

    def test_the_names_of_branches_and_tags_and_the_tags_a_tag_wraps_are_looked_through(self):
        self.commit({'readme.txt': 'The first.\n'})
        self.assertTrue(self.push()[0])
        tagging = lambda *args, when='2026-03-09T10:00:00+0000': self.git(self.repo, 'tag', *args, env={'GIT_COMMITTER_DATE': when})
        self.assertIn('refs/heads/bramblecote-notes (its name): a name of the place: bramblecote', self.refused('main:refs/heads/bramblecote-notes'))
        tagging('bramblecote-1')
        self.assertIn('refs/tags/bramblecote-1 (its name): a name of the place: bramblecote', self.refused('bramblecote-1'))
        tagging('-a', 'v1.0.0', '-m', 'For Glenwick Academy')
        self.assertIn('(tag): a name of the place: glenwick academy', self.refused('v1.0.0'))
        tagging('-a', 'v1.0.1', '-m', 'Clean', when='2026-03-09T10:00:00-0500')
        self.assertIn('(tag): its date carries the offset -0500, not UTC (+0000)', self.refused('v1.0.1'))
        tagging('-a', 'v1.0.2', '-m', 'A clean wrapper', 'v1.0.0')                   # (a tag of the tag that names the place)
        self.assertIn('(tag): a name of the place: glenwick academy', self.refused('v1.0.2'))
        tagging('-a', 'v1.0.3', '-m', 'Version 1.0.3')
        self.assertTrue(self.push('v1.0.3')[0])
        self.assertTrue(self.push(':refs/tags/v1.0.3')[0])                           # (a ref deleted sends nothing)
        self.assertEqual(self.on_the_remote(), ['refs/heads/main'])

    def test_by_hand_it_says_what_the_branch_would_publish(self):
        self.commit({'notes.txt': 'Glenwick Academy\n'}, when='2026-03-09T10:00:00+0100')
        by_hand = subprocess.run([sys.executable, str(PREPUSH)], capture_output=True, text=True, cwd=self.repo, env={**os.environ, 'GIT_CONFIG_NOSYSTEM': '1'})
        self.assertEqual(by_hand.returncode, 1)
        self.assertIn('(notes.txt): a name of the place: glenwick academy', by_hand.stderr)
        self.assertIn('(date): its dates carry the offset +0100', by_hand.stderr)

    def test_without_a_list_of_names_above_the_repository_nothing_is_pushed(self):
        self.commit({'notes.txt': 'Nothing of anyone.\n'})
        self.listed.unlink()
        self.assertIn('there is no list of names above this repository', self.refused())
        self.assertEqual(self.on_the_remote(), [])

    def test_a_repository_sealed_pushes_nowhere_not_even_without_its_hook(self):
        self.commit({'readme.txt': 'The first, published.\n'})
        self.assertTrue(self.push()[0])
        old = self.top / 'private' / 'history-before-1.0'
        old.mkdir()
        self.git(old, 'init', '-q', '-b', 'main', hooks=False)
        self.commit({'notes.txt': 'Notes for Bramblecote\n'}, where=old)
        self.git(old, 'remote', 'add', 'public', str(self.remote), hooks=False)
        sealing = subprocess.run([sys.executable, str(PREPUSH), '--seal', str(old)], capture_output=True, text=True, env={**os.environ, 'GIT_CONFIG_NOSYSTEM': '1'})
        self.assertEqual(sealing.returncode, 0, sealing.stderr)
        self.assertEqual(self.git(old, 'remote', hooks=False).stdout, '')
        for pushing in (['push', str(self.remote), 'main:refs/heads/old'], ['push', '--no-verify', str(self.remote), 'main:refs/heads/old'],
                        ['push', '--no-verify', '--mirror', str(self.remote)]):
            with self.subTest(' '.join(pushing[:-1])):
                self.assertNotEqual(self.git(old, *pushing, hooks=False).returncode, 0)
        self.assertEqual(self.on_the_remote(), ['refs/heads/main'])
        self.assertTrue(self.git(old, 'fetch', '-q', str(self.remote), 'main', hooks=False).returncode == 0)            # (it can still be read from)


class SignatureTests(UpdateBase):
    """An update is the publisher's or it is nothing: what a release says of itself must carry the signature of a
    key the program was built knowing, wherever it was fetched from."""

    def test_the_signing_is_ed25519_as_the_standard_and_others_have_it(self):
        # RFC 8032, 7.1: the first three of its own examples (key, its public half, message, signature).
        for secret, told, message, signature in (
                ('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60', 'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a', '',
                 'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b'),
                ('4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb', '3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c', '72',
                 '92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00'),
                ('c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7', 'fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025', 'af82',
                 '6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a')):
            secret, message, signature = bytes.fromhex(secret), bytes.fromhex(message), bytes.fromhex(signature)
            self.assertEqual(signing.public(secret).hex(), told)
            self.assertEqual(signing.sign(secret, message), signature)
            self.assertTrue(signing.verify(bytes.fromhex(told), message, signature))
            self.assertFalse(signing.verify(bytes.fromhex(told), message + b'.', signature))
            self.assertFalse(signing.verify(bytes.fromhex(told), message, signature[:10] + bytes([signature[10] ^ 1]) + signature[11:]))
            self.assertFalse(signing.verify(signing.public(bytes(32)), message, signature))             # another key's
        # What is not a key or not a signature is simply not one: nothing is raised.
        for key, signature in ((b'', bytes(64)), (bytes(32), b''), (b'\xff' * 32, bytes(64)), (bytes.fromhex(told), b'\xff' * 64), (bytes.fromhex(told), bytes(63))):
            self.assertFalse(signing.verify(key, b'anything', signature))

    @unittest.skipUnless(shutil.which('openssl'), 'needs the openssl command, to sign and check with something that is not this program')
    def test_openssl_takes_our_signatures_and_we_take_its(self):
        at = lambda name: str(self.scratch / name)
        run = lambda *args: subprocess.run(['openssl', *args], capture_output=True, check=True).stdout
        run('genpkey', '-algorithm', 'ed25519', '-out', at('key.pem'))
        key, told = run('pkey', '-in', at('key.pem'), '-outform', 'DER')[-32:], run('pkey', '-in', at('key.pem'), '-pubout', '-outform', 'DER')[-32:]
        (self.scratch / 'public.pem').write_bytes(run('pkey', '-in', at('key.pem'), '-pubout'))
        (self.scratch / 'said').write_bytes(b'{"version": "99.0.0"}\n')
        run('pkeyutl', '-sign', '-inkey', at('key.pem'), '-rawin', '-in', at('said'), '-out', at('theirs'))
        self.assertEqual(signing.public(key), told)
        self.assertTrue(signing.verify(told, b'{"version": "99.0.0"}\n', (self.scratch / 'theirs').read_bytes()))
        (self.scratch / 'ours').write_bytes(signing.sign(key, b'{"version": "99.0.0"}\n'))
        run('pkeyutl', '-verify', '-pubin', '-inkey', at('public.pem'), '-rawin', '-in', at('said'), '-sigfile', at('ours'))          # (raises if openssl will not have it)

    def test_the_program_itself_trusts_a_publisher(self):
        patched = mock.patch.object(signing, 'TRUSTED', self._real_trusted)          # as the source has it, not as these tests set it
        patched.start()
        self.addCleanup(patched.stop)
        self.assertGreaterEqual(len(signing.TRUSTED), 1)
        for key in signing.TRUSTED:
            self.assertIsNotNone(signing._unpacked(bytes.fromhex(key)), key)        # each is a key
        self.assertFalse(signing.trusted(b'anything', signing.sign(self.key, b'anything')))           # and a stranger's signature is nothing to it

    def test_only_a_release_signed_by_the_publisher_is_read(self):
        made = self.publish('99.0.0')
        self.assertTrue(self.found()['newer'])
        said, signature = made / 'latest.json', made / 'latest.json.sig'
        good = signature.read_bytes()
        self.assertEqual(len(good), 64)
        # A release with no signature, with someone else's, or with something that is not one.
        signature.unlink()
        self.assertIn('is not signed, so it cannot be trusted', self.refused(update.newest, str(self.repo)))
        for other in (signing.sign(bytes(32), said.read_bytes()), b'', b'x' * 64, good[:63], good + b'x', good.hex().encode()):
            signature.write_bytes(other)
            self.assertIn('not signed by the publisher', self.refused(update.newest, str(self.repo)), other[:8])
        # A release that says something other than what was signed, by so much as one figure of a checksum.
        signature.write_bytes(good)
        self.assertTrue(self.found()['newer'])
        truly = said.read_text()
        digest = json.loads(truly)['files'][update.MACHINE]['sha256']
        said.write_text(truly.replace(digest, ('0' if digest[0] != '0' else '1') + digest[1:]))
        self.assertIn('not signed by the publisher', self.refused(update.newest, str(self.repo)))
        # Nothing it says is so much as read before that is known.
        with mock.patch.object(update.json, 'loads', side_effect=AssertionError('read before it was trusted')):
            self.assertIn('not signed by the publisher', self.refused(update.newest, str(self.repo)))
        said.write_text(truly)
        # A program that trusts no key takes nothing; one whose list has a slip in it still takes its publisher's.
        with mock.patch.object(signing, 'TRUSTED', ()):
            self.assertIn('not signed by the publisher', self.refused(update.newest, str(self.repo)))
        with mock.patch.object(signing, 'TRUSTED', ('not a key', signing.public(bytes(32)).hex(), signing.public(self.key).hex())):
            self.assertTrue(self.found()['newer'])

    def test_what_is_installed_is_what_was_signed(self):
        # The address serves the publisher's signed release, and beside it a program of someone else's making.
        made = self.publish('99.0.0')
        found = self.found()
        (made / 'geneseeer').write_bytes(b'#!/bin/sh\necho "Geneseeer 99.0.0 (build other)"\n')
        self.assertIn('SHA-256', self.refused(update.install, found, str(self.repo)))                  # the signed description names another file
        self.assertUntouched()
        # They describe their own program, and sign that with their own key: it is never read.
        theirs = json.loads((made / 'latest.json').read_text())
        theirs['files'][update.MACHINE].update(size=(made / 'geneseeer').stat().st_size, sha256=hashlib.sha256((made / 'geneseeer').read_bytes()).hexdigest())
        (made / 'latest.json').write_text(json.dumps(theirs))
        (made / 'latest.json.sig').write_bytes(signing.sign(bytes(32), (made / 'latest.json').read_bytes()))
        self.assertIn('not signed by the publisher', self.refused(update.newest, str(self.repo)))
        hosting.save({'update_source': str(self.repo)})
        self.client.force_login(self.it)
        with mock.patch.object(hosting, 'MODE', 'server'), mock.patch.object(hosting, 'ask', lambda what: self.fail('restarted')):
            answer = self.client.post('/settings/server/', {'action': 'update_install:99.0.0', 'confirm-password': 'x'}, follow=True)
        self.assertIn('not signed by the publisher', ' '.join(str(m) for m in answer.context['messages']))
        self.assertUntouched()

    def test_the_key_releases_are_signed_with_is_found_checked_and_never_made_twice_or_inside_the_repository(self):
        kept = self.scratch / 'keys' / 'signing.key'
        kept.parent.mkdir()
        with mock.patch.dict(os.environ, {'GENESEEER_SIGNING_KEY': str(kept)}):
            with self.assertRaises(ValueError) as none:
                release.signing_key()
            self.assertIn('--new-key', str(none.exception))
            where, told = release.new_key()
            self.assertEqual((where, stat.S_IMODE(kept.stat().st_mode), len(told)), (kept, 0o600, 64))
            with self.assertRaises(ValueError) as stranger:                 # a key the source does not list signs nothing anyone would take
                release.signing_key()
            self.assertIn(told, str(stranger.exception))
            with mock.patch.object(signing, 'TRUSTED', (told,)):
                self.assertEqual(signing.public(release.signing_key()).hex(), told)
            with self.assertRaises(ValueError):                             # there is one: it is not replaced
                release.new_key()
            kept.write_text('not a key\n')
            with self.assertRaises(ValueError):
                release.signing_key()
        with mock.patch.dict(os.environ, {'GENESEEER_SIGNING_KEY': str(release.ROOT / 'signing.key')}), self.assertRaises(ValueError) as inside:
            release.new_key()
        self.assertIn('inside the repository', str(inside.exception))
        self.assertFalse((release.ROOT / 'signing.key').exists())


class InstallTests(UpdateBase):
    def test_an_update_puts_the_new_program_in_place_and_keeps_the_one_before(self):
        self.here.chmod(0o750)
        self.publish('99.0.0')
        self.assertEqual(update.install(self.found(), str(self.repo)), '')
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.assertEqual(stat.S_IMODE(self.here.stat().st_mode), 0o750)             # with the permissions the old one had
        self.assertEqual((self.home / 'geneseeer.previous').read_bytes(), self.was)
        self.assertTrue(os.access(self.home / 'geneseeer.previous', os.X_OK))      # renamed back, it runs
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['geneseeer', 'geneseeer.previous'])
        # Until the server has restarted into it, nothing more is installed over it: what is kept as the version
        # before would no longer be the version before.
        self.publish('99.1.0')
        self.assertIn('takes effect at the next restart', self.not_installed())
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.assertEqual((self.home / 'geneseeer.previous').read_bytes(), self.was)
        # Restarted, the next update keeps the version before it, not the one before that.
        with mock.patch.object(update, 'VERSION', '99.0.0'), mock.patch.object(update, '_started_as', update._stamp(self.here)):
            update.install(self.found(), str(self.repo))
        self.assertIn('Geneseeer 99.1.0', self.here.read_text())
        self.assertIn('Geneseeer 99.0.0', (self.home / 'geneseeer.previous').read_text())

    def test_it_is_fetched_over_https_from_where_github_keeps_a_release_and_says_nothing_of_who_asks(self):
        self.publish('99.0.0')
        web = Web(self.repo)
        with mock.patch.object(update, '_opener', lambda: web):
            update.install(update.newest(web.address), web.address)
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.assertEqual([asked.full_url for asked in web.asked], [f'{web.address}/releases/latest/download/latest.json', f'{web.address}/releases/latest/download/latest.json.sig',
                                                                   f'{web.address}/releases/download/v99.0.0/geneseeer'])
        self.assertEqual([asked.header_items() for asked in web.asked], [[], [], []])       # no name, no version, nothing of this copy
        self.assertEqual([asked.get_method() for asked in web.asked], ['GET', 'GET', 'GET'])

    def test_a_file_that_is_not_the_one_the_release_describes_is_not_installed(self):
        made = self.publish('99.0.0')
        found = self.found()
        true = (made / 'geneseeer').read_bytes()
        for swapped in (true.replace(b'99.0.0', b'99.0.1'), true + b'# and more\n', true[:-5], b''):        # same size but other bytes; longer; cut short; empty
            (made / 'geneseeer').write_bytes(swapped)
            self.assertIn('SHA-256', self.refused(update.install, found, str(self.repo)))
            self.assertUntouched()
        (made / 'geneseeer').unlink()
        self.assertIn('could not be read', self.refused(update.install, found, str(self.repo)))
        self.assertUntouched()

    def test_a_download_is_read_no_further_than_the_size_its_release_gives_and_one_cut_off_says_so(self):
        self.publish('99.0.0')
        found, real = self.found(), update._open

        class Endless(Answer):
            given = 0

            def read1(self, most):
                Endless.given += most
                assert Endless.given < 50_000_000, 'still reading'
                return b'x' * most
        with mock.patch.object(update, '_open', lambda address, path: Endless() if path.endswith('/geneseeer') else real(address, path)):
            self.assertIn('does not match the release', self.refused(update.install, found, str(self.repo)))
        self.assertLessEqual(Endless.given, found['size'] + 2 * 65536)
        self.assertUntouched()
        with mock.patch.object(update, '_open', lambda address, path: Answer(b'#!/bin', http.client.IncompleteRead(b''))):
            self.assertIn('The download was interrupted', self.refused(update.install, found, str(self.repo)))
        self.assertUntouched()

    def test_a_program_that_comes_too_slowly_is_given_up_on_however_steadily_it_comes(self):
        big = self.scratch / 'build' / 'geneseeer'
        big.parent.mkdir(exist_ok=True)
        big.write_bytes(b'#!/bin/sh\necho "Geneseeer 99.0.0 (build test)"\nexit 0\n' + b'#' * 4000 + b'\n')
        release.publish(big, self.repo, version='99.0.0', today='2026-03-09', key=self.key)
        found, real = self.found(), update._open
        trickling = Answer(big.read_bytes(), piece=100, pause=0.05)          # (a piece well within PATIENCE each time: two seconds in all)
        with mock.patch.object(update, 'LONGEST', 1), mock.patch.object(update, '_open', lambda address, path: trickling if path.endswith('/geneseeer') else real(address, path)):
            said = self.refused(update.install, found, str(self.repo))
        self.assertRegex(said, rf'^The download was too slow: [0-9,]+ of {found["size"]:,} bytes came in 1 seconds\. Nothing was changed; try again\.$')
        self.assertGreater(len(trickling.data), 0)
        self.assertUntouched()

    def test_a_length_that_is_no_plain_number_or_comes_with_chunks_is_not_gone_by(self):
        """What came is judged as it is where the answer's length is not a plain number (http.client does not go by
        it either) and where the answer comes in chunks, which carry lengths of their own; a length that is one,
        spaces aside, still tells a download cut short."""
        made = self.publish('99.0.0')
        found, whole, to = self.found(), (made / 'geneseeer').read_bytes(), self.scratch / 'fetched'

        def fetched(data, length, chunked=False):
            to.write_bytes(b'')
            with mock.patch.object(update, '_open', lambda address, path: Answer(data, headers={'Content-Length': length}, chunked=chunked)):
                update._fetch(found, str(self.repo), to)
            return to.read_bytes()
        for length in ('²', '٣', '9' * 5000, '-5', '1e3', '', '1' * 16, f'{len(whole)}, {len(whole)}'):
            with self.subTest(length=length[:20]):
                self.assertEqual(fetched(whole, length), whole)                     # (whole: taken, whatever the length said)
                self.assertIn('does not match the release', self.refused(fetched, whole[:9], length))
        self.assertEqual(fetched(whole, f' {len(whole)} '), whole)
        self.assertIn('The download was interrupted', self.refused(fetched, whole[:9], f' {len(whole)} '))
        self.assertIn('does not match the release', self.refused(fetched, whole[:9], str(len(whole)), True))

    def test_there_must_be_room_for_the_new_program_and_the_one_before(self):
        self.publish('99.0.0')
        with mock.patch.object(update.shutil, 'disk_usage', lambda where: mock.Mock(free=1024 * 1024)):
            self.assertIn('not enough free disk space', self.not_installed())
        self.assertUntouched()

    def test_a_program_that_does_not_run_here_or_is_not_the_version_it_is_released_as_is_not_installed(self):
        self.publish('99.0.0', says='98.0.0')
        self.assertIn('does not report version 99.0.0', self.not_installed())
        self.assertUntouched()
        for n, content in enumerate((b'not a program at all\n', b'#!/bin/sh\nexit 3\n', b'#!/no/such/interpreter\n', b'#!/bin/sh\nprintf "Geneseeer \\377\\376"\n')):
            made = self.publish(f'99.{n + 1}.0')
            (made / 'geneseeer').write_bytes(content)
            self.describe(size=len(content), sha256=hashlib.sha256(content).hexdigest())
            said = self.not_installed()
            self.assertTrue('does not run on this server' in said or 'does not report version' in said, said)
            self.assertIn('Nothing was changed', said)
            self.assertUntouched()

    def test_one_update_is_installed_at_a_time(self):
        self.publish('99.0.0')
        with update._alone(self.home):                                      # someone else is in the middle of one
            self.assertIn('Another update is being installed', self.not_installed())
            self.assertUntouched()
        update.install(self.found(), str(self.repo))                        # and once they are done, it goes ahead
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())

    def test_a_rename_that_fails_leaves_everything_as_it_was_the_older_previous_version_included(self):
        self.publish('99.0.0')
        (self.home / 'geneseeer.previous').write_text('the version before this one\n')
        really = os.replace

        def replace(what, by):
            if Path(by) == self.here:
                raise OSError(errno.EPERM, 'Operation not permitted')
            return really(what, by)
        with mock.patch.object(update.os, 'replace', replace):
            said = self.not_installed()
        self.assertIn('could not be installed (Operation not permitted). Nothing was changed.', said)
        self.assertEqual(self.here.read_bytes(), self.was)
        self.assertEqual((self.home / 'geneseeer.previous').read_text(), 'the version before this one\n')
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['geneseeer', 'geneseeer.previous'])

    def test_once_the_new_program_is_in_place_nothing_says_it_is_not(self):
        self.publish('99.0.0')
        (self.home / 'geneseeer.previous').mkdir()                          # in the way of the name the old one is kept under
        (self.home / 'geneseeer.previous' / 'something').write_text('x')
        with mock.patch.object(update.os, 'fsync', side_effect=lambda held: (_ for _ in ()).throw(OSError(errno.EINVAL, 'Invalid argument')) if os.path.isdir(f'/proc/self/fd/{held}') else None):
            note = update.install(self.found(), str(self.repo))             # (and a folder that cannot be asked to settle is no failure either)
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.assertIn('could not be kept as geneseeer.previous', note)
        aside = next(p for p in self.home.iterdir() if p.name.startswith('.geneseeer.previous-'))
        self.assertEqual(aside.read_bytes(), self.was)        # it is not lost: it is beside it, under the name the note gives
        self.assertIn(aside.name, note)

    def test_nothing_made_for_it_is_left_beside_the_program_when_it_cannot_go_on_and_a_download_cut_short_is_cleared(self):
        self.publish('99.0.0')
        found, made, asked = self.found(), tempfile.mkstemp, []

        def second_fails(*args, **kwargs):
            asked.append(1)
            if len(asked) == 2:
                raise OSError(errno.ENOSPC, 'No space left on device')
            return made(*args, **kwargs)
        with mock.patch.object(update.tempfile, 'mkstemp', second_fails):
            self.assertIn('No space left on device', self.refused(update.install, found, str(self.repo)))
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['geneseeer'])
        left = self.home / '.geneseeer.new-k3x9q2ab'
        left.write_bytes(b'half a download')                    # (the server stopped while one came in: what fills the disk, say)
        real = shutil.disk_usage
        with mock.patch.object(update.shutil, 'disk_usage', lambda place: real(place)._replace(free=0) if left.exists() else real(place)):
            update.install(found, str(self.repo))
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['geneseeer', 'geneseeer.previous'])

    def test_a_link_left_beside_the_program_is_never_written_through(self):
        self.publish('99.0.0')
        target = self.home.parent / 'not-the-program'
        target.write_text('left alone\n')
        for name in ('geneseeer.new', 'geneseeer.previous.new'):           # (the names it once wrote to, where anyone who can write here could have left one)
            (self.home / name).symlink_to(target)
        update.install(self.found(), str(self.repo))
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.assertEqual(target.read_text(), 'left alone\n')
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['geneseeer', 'geneseeer.new', 'geneseeer.previous', 'geneseeer.previous.new'])

    def test_only_something_newer_is_installed(self):
        self.publish(VERSION)
        self.assertIn('not newer', self.not_installed())
        self.describe(version='0.0.1')
        self.assertIn('not newer', self.not_installed())
        self.assertUntouched()

    @unittest.skipIf(os.geteuid() == 0, 'root may write anywhere')
    def test_a_copy_that_may_not_write_beside_itself_says_how_it_is_updated_instead(self):
        self.publish('99.0.0')
        self.home.chmod(0o555)
        self.addCleanup(self.home.chmod, 0o755)
        self.assertIn(f'cannot write to {self.home}', update.unable())
        self.assertIn('manually', self.not_installed())
        self.assertEqual(self.here.read_bytes(), self.was)
        # As a service it is the unit that keeps it out, and the account itself can: the command is given as it
        # has to be typed, with where the data is when that is not beside the program.
        with mock.patch.object(hosting, 'under_systemd', lambda: True), mock.patch.object(sys, 'executable', str(self.here)), \
                mock.patch.dict(os.environ, {'GENESEEER_DATA': '/var/lib/school maps'}), mock.patch.object(hosting, 'DATA', Path('/var/lib/school maps')):
            self.assertTrue(update.unable().endswith(f"'GENESEEER_DATA=/var/lib/school maps' {self.here} update"), update.unable())
        with mock.patch.object(hosting, 'under_systemd', lambda: True), mock.patch.object(sys, 'executable', str(self.here)), mock.patch.dict(os.environ, clear=True):
            self.assertTrue(update.unable().endswith(f':  {self.here} update'), update.unable())

    def test_a_copy_run_from_the_source_code_is_not_updated_from_a_release(self):
        self.publish('99.0.0')
        with mock.patch.object(hosting, 'FROZEN', False):
            self.assertIn('source code', update.unable())
            self.assertIn('source code', self.not_installed())
        self.assertUntouched()

    def test_the_documentation_a_refusal_points_to_is_there(self):
        """The refusals say where the documentation tells what to do instead (once the README's sections, now chapters
        in docs/): each chapter is there, with a heading of the name given."""
        root = Path(__file__).resolve().parents[2]
        named = re.findall(r'see (.+?) in (docs/[\w-]+\.md)', (root / 'config' / 'update.py').read_text())
        self.assertEqual(len(named), 2)
        for heading, chapter in named:
            self.assertIn(heading, re.findall(r'(?m)^#+ (.+)$', (root / chapter).read_text()), chapter)


class OverHttpsTests(UpdateBase):
    """An update from an address that answers as GitHub does (testing/github_like.py, on this machine): over https,
    its certificate checked, each file sent on by two redirects to a host of its own; and what goes wrong on the way,
    met by the network code itself. Nothing here stands in for the network: only the program being replaced is
    a stand-in."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tls = tempfile.mkdtemp(prefix='geneseeer-tests-')
        cls.addClassCleanup(shutil.rmtree, cls.tls, ignore_errors=True)
        try:
            github_like.certificates(cls.tls)
        except (OSError, RuntimeError):
            cls.tls = None

    def setUp(self):
        super().setUp()
        if not self.tls:
            self.skipTest('needs the openssl command, to make the certificates to test with')
        self.publish('99.0.0')
        self.heard = []

    @contextlib.contextmanager
    def github(self, *faults, trusted=True):
        """The releases served as GitHub serves them, with those faults; gives the update address. trusted: whether
        the authority their certificates are from is trusted (by SSL_CERT_FILE, as OpenSSL reads it)."""
        with github_like.serving(self.repo, faults, certificates_in=self.tls, say=self.heard.append) as (address, authority), \
                mock.patch.dict(os.environ, {'SSL_CERT_FILE': authority if trusted else os.devnull}):
            yield address

    def updated(self, address):
        """Why the latest release at the address is not installed."""
        return self.refused(lambda: update.install(update.newest(address), address))

    def test_it_is_found_and_installed_through_githubs_two_redirects_to_the_host_the_files_are_kept_on(self):
        with self.github() as address:
            found = update.newest(address)
            self.assertEqual((found['version'], found['newer']), ('99.0.0', True))
            self.assertEqual(update.install(found, address), '')
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        # latest.json and its signature, each from the latest release's address to that release's own and on to the
        # file; then the program, from its release's address (the tag latest.json gave) to the file
        self.assertEqual([line.split(' -> ')[1][:3] for line in self.heard], ['302', '302', '200'] * 2 + ['302', '200'])
        self.assertEqual(len({line.split()[0] for line in self.heard}), 2)                 # (two hosts)
        self.assertIn('/releases/latest/download/latest.json ->', self.heard[0])
        self.assertIn('/releases/download/v99.0.0/geneseeer ->', self.heard[6])

    def test_its_certificate_is_checked(self):
        with self.github(trusted=False) as address:
            said = self.refused(update.newest, address)
        self.assertIn('was not trusted: its certificate could not be verified', said)
        self.assertIn('Nothing was downloaded', said)
        self.assertFalse([line for line in self.heard if ' -> ' in line])                  # (nothing was asked of it)

    def test_a_redirect_to_an_address_that_is_not_https_is_not_followed(self):
        with self.github('http') as address:
            self.assertEqual(self.refused(update.newest, address), 'The update address redirected to an address that is not HTTPS. Nothing was downloaded.')
        self.assertFalse([line for line in self.heard if ' -> 200' in line])               # (the host the files are kept on was never asked)

    def test_what_was_changed_on_the_way_is_not_installed(self):
        for fault, said in (('signature', 'not signed by the publisher'), ('byte', 'its size or SHA-256 checksum is different. Nothing was changed.'),
                            ('size', 'its size or SHA-256 checksum is different. Nothing was changed.')):
            with self.subTest(fault), self.github(fault) as address:
                self.assertIn(said, self.updated(address))
            self.assertUntouched()

    def test_a_program_that_is_not_there_says_so_and_nothing_is_changed(self):
        with self.github('missing') as address:
            self.assertEqual(self.updated(address), f'{address}/releases/download/v99.0.0/geneseeer was not found (404). Nothing was changed.')
        self.assertUntouched()

    def test_a_download_whose_connection_is_closed_halfway_says_it_was_interrupted(self):
        with self.github('drop') as address:
            said = self.updated(address)
        self.assertTrue(said.startswith('The download was interrupted (the connection closed after '), said)
        self.assertTrue(said.endswith('Nothing was changed; try again.'), said)
        self.assertUntouched()

    def test_an_address_that_stops_answering_is_given_up_on_and_says_how_long_it_was_waited_for(self):
        # (five seconds: what comes before the wait, the handshakes and the first half, must not run into it on a busy machine)
        with mock.patch.object(update, 'PATIENCE', 5):
            with self.github('stall') as address:
                self.assertEqual(self.updated(address), 'The download was interrupted (no answer in 5 seconds). Nothing was changed; try again.')
            self.assertUntouched()
            with self.github('silent') as address:
                self.assertEqual(self.refused(update.newest, address), f'{address} could not be reached (no answer in 5 seconds).')

    def test_a_program_sent_with_no_length_in_chunks_or_not_is_installed(self):
        for way, said in (('chunked', ', in chunks'), ('unsized', ', with no length')):
            with self.subTest(way):
                self.here.write_bytes(self.was)
                (self.home / 'geneseeer.previous').unlink(missing_ok=True)
                update._started_as = update._stamp(self.here)           # (as if the server had started on it again)
                with self.github(way) as address:
                    self.assertEqual(update.install(update.newest(address), address), '')
                self.assertIn('Geneseeer 99.0.0', self.here.read_text())
                self.assertTrue(self.heard[-1].endswith(f' bytes{said}'), self.heard[-1])

    def test_certificates_kept_in_a_folder_are_made_again_before_they_run_out(self):
        kept = Path(tempfile.mkdtemp(prefix='geneseeer-tests-'))
        self.addCleanup(shutil.rmtree, kept, ignore_errors=True)
        first = [path.read_bytes() for path in github_like.certificates(kept)]
        self.assertEqual([path.read_bytes() for path in github_like.certificates(kept)], first)         # (used again)
        with mock.patch.object(github_like, 'CHECKEND', 40 * 24 * 3600):         # (made for 30 days: they would run out within 40)
            again = [path.read_bytes() for path in github_like.certificates(kept)]
        self.assertTrue(all(new != old for new, old in zip(again, first)))

    def test_a_download_in_chunks_cut_off_says_how_much_came(self):
        with self.github('chunked', 'drop') as address:
            said = self.updated(address)
        self.assertRegex(said, r'^The download was interrupted \(the connection closed after [0-9,]+ of [0-9,]+ bytes\)\. Nothing was changed; try again\.$')
        self.assertUntouched()

    def test_a_program_whose_address_redirects_in_a_loop_says_so(self):
        with self.github('loop') as address:
            self.assertEqual(self.updated(address), f'{address} answered with too many redirects (a loop, or more than 10). Nothing was downloaded.')
        self.assertUntouched()

    def test_a_program_that_trickles_in_is_given_up_on_as_a_whole(self):
        # (a piece every quarter of a second, well within PATIENCE each time, and three seconds for the whole)
        with mock.patch.object(update, 'LONGEST', 1), mock.patch.object(github_like, 'TRICKLE', (4, 0.25)), self.github('trickle') as address:
            said = self.updated(address)
        self.assertTrue(said.startswith('The download was too slow: '), said)
        self.assertTrue(said.endswith(' came in 1 seconds. Nothing was changed; try again.'), said)
        self.assertUntouched()


class PageTests(UpdateBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def post(self, action, **data):
        return self.client.post('/settings/server/', {'action': action, **{key.replace('_password', '-password'): value for key, value in data.items()}}, follow=True)

    def said(self, response):
        return ' '.join(str(m) for m in response.context['messages'])

    def page(self):
        return self.client.get('/settings/server/').content.decode()

    def test_changing_the_address_takes_the_admins_password_and_applies_at_once(self):
        github = hosting.FIELDS['update_source'][0]                        # (a new copy's)
        self.assertIn(f'value="{github}"', self.page())
        with self.assertLogs('geneseeer', 'INFO') as logged:
            self.assertIn('Enter your password', self.said(self.post('settings_save', update_source=f'{self.repo}/')))
            self.assertIn('Incorrect password', self.said(self.post('settings_save', update_source=f'{self.repo}/', confirm_password='not it')))
            self.assertEqual(hosting.load()['update_source'], github)
            self.assertIn('Saved and applied', self.said(self.post('settings_save', update_source=f'{self.repo}/', confirm_password='x')))
        self.assertEqual(hosting.load()['update_source'], str(self.repo))
        self.assertEqual(hosting.waiting(), [])                             # nothing waits for a restart
        self.assertTrue(any(f'it changed the update address from {github} to {self.repo}' in line for line in logged.output), logged.output)
        self.assertFalse(any('changed hosting settings' in line for line in logged.output), logged.output)         # said once, not twice
        self.assertIn('https://', self.said(self.post('settings_save', update_source='http://example.org/geneseeer', confirm_password='x')))
        # The other settings on the page are saved as before, the address going along unchanged, with no password.
        with self.assertLogs('geneseeer', 'INFO') as logged:
            self.assertIn('Saved', self.said(self.post('settings_save', update_source=str(self.repo), hosts='maps.example.org')))
        self.assertEqual((hosting.load()['update_source'], hosting.load()['hosts']), (str(self.repo), ['maps.example.org']))
        self.assertTrue(any('it changed hosting settings: Extra names' in line for line in logged.output), logged.output)
        self.assertFalse(any('update address' in line for line in logged.output), logged.output)
        # Taking it away is a change like any other.
        self.assertIn('Enter your password', self.said(self.post('settings_save', update_source='')))
        self.assertEqual(hosting.load()['update_source'], str(self.repo))

    def test_the_address_is_typed_in_the_updates_card_and_saved_with_the_page(self):
        hosting.save({'update_source': str(self.repo)})
        page = self.page()
        card = page[page.index('id="updates"'):page.index('id="health"')]
        self.assertIn(f'name="update_source" form="serverform" value="{self.repo}"', card)
        self.assertNotIn('confirm-password', card)                         # (the page asks for the password as it saves)
        self.client.cookies[cookie('editing')] = ''                                 # Edit off: it is read, not typed
        page = self.page()
        card = page[page.index('id="updates"'):page.index('id="health"')]
        self.assertNotIn('<input', card)
        self.assertIn(f'<p class="v">{self.repo}</p>', card)

    def test_nothing_is_asked_of_the_address_until_someone_asks(self):
        hosting.save({'update_source': str(self.repo)})
        self.publish('99.0.0')
        with mock.patch.object(update, '_open', side_effect=AssertionError('asked')):
            page = self.page()
        self.assertIn('Not checked', page)
        self.assertNotIn('update_install', page)

    def test_a_new_copy_looks_to_this_programs_own_releases_and_only_when_asked(self):
        """A new copy's update address is this program's repository on GitHub: shown, and asked by Check for updates
        alone. (Here it is not reached: no test's updater opens anything beyond this machine, base.py.)"""
        github = 'https://github.com/gytdoo/geneseeer'
        self.assertEqual(hosting.load()['update_source'], github)
        with mock.patch.object(update, '_open', side_effect=AssertionError('asked')):
            page = self.page()
        card = page[page.index('id="updates"'):page.index('id="health"')]
        self.assertIn(f'name="update_source" form="serverform" value="{github}"', card)
        self.assertIn('Click Check for updates', card)
        self.assertNotIn('Set an update address first', card)
        self.assertIn(f'New copies start with <code>{github}</code>', page)          # (as the Help says)
        said = self.said(self.post('update_check'))
        self.assertIn(f'{github} could not be reached (github.com is beyond this machine', said)

    def test_with_nothing_published_at_the_address_the_check_says_so_plainly(self):
        """GitHub answers 404 for a repository with no release yet, or a private one, and Check for updates said "Failed."
        in red, naming the 404 (found in a move to a district's server). It is a plain notice that there is nothing to
        update to, and the card says no release is published yet. (A 404 on the program a release names is still an
        error: OverHttpsTests.)"""
        github = 'https://github.com/gytdoo/geneseeer'
        with mock.patch.object(update, '_opener', lambda: Web(self.scratch / 'nothing', github)):
            page = self.post('update_check').content.decode()
        self.assertIn('<p class="notice" role="status">Nothing is published at github.com/gytdoo/geneseeer yet, or the address is not right: there is nothing to update to.</p>', page)
        self.assertNotIn('Failed.', page)
        card = self.page()
        card = card[card.index('id="updates"'):card.index('id="health"')]
        self.assertIn('<span>Latest release</span> <b>None published yet</b>', card)
        self.assertNotIn('update_install', card)

    def test_checking_says_whether_there_is_something_newer_and_the_page_shows_what_was_found(self):
        hosting.save({'update_source': ''})                                 # (taken away)
        self.assertIn('No update address', self.said(self.post('update_check')))
        hosting.save({'update_source': str(self.repo)})
        self.assertIn('is not a folder on this server', self.said(self.post('update_check')))
        self.publish(VERSION)
        self.assertIn(f'Geneseeer is up to date (version {VERSION})', self.said(self.post('update_check')))
        page = self.page()
        self.assertIn('Up to date', page)
        self.assertNotIn('update_install', page)
        self.describe(version='0.0.1')                                      # only something older there: said as that, not as "up to date"
        self.assertIn(f'The installed version ({VERSION}) is newer than the latest release there (0.0.1)', self.said(self.post('update_check')))
        page = self.page()
        self.assertIn('Older than the installed version', page)
        self.assertNotIn('Up to date', page)
        self.assertNotIn('update_install', page)
        self.publish('99.0.0', 'Faster <maps>.')
        self.assertIn('Version 99.0.0 is available', self.said(self.post('update_check')))
        page = self.page()
        for part in ('value="update_install:99.0.0"', 'New in 99.0.0:', 'Faster &lt;maps&gt;.', 'Released Mar 9, 2026', 'data-ask-password', f'downloaded from {self.repo},'):
            self.assertIn(part, page)
        # (Update is Edit's: off, the release is still said, and the words that turn Edit on stand where the button would.)
        self.client.cookies[cookie('editing')] = '0'
        page = self.page()
        self.assertNotIn('update_install', page)
        for part in ('New in 99.0.0:', '<span class="hint"><button type="button" class="link" data-edit-on>Turn on Edit</button> to update to 99.0.0.</span>'):
            self.assertIn(part, page)
        self.client.cookies[cookie('editing')] = '1'
        # What was found at one address says nothing of another.
        hosting.save({'update_source': str(self.repo.parent)})
        self.assertIn('Not checked', self.page())

    def test_updating_takes_the_admins_password_installs_and_restarts_into_the_new_version(self):
        hosting.save({'update_source': str(self.repo)})
        self.publish('99.0.0')
        asked = []
        with mock.patch.object(hosting, 'MODE', 'server'), mock.patch.object(hosting, 'ask', asked.append), self.assertLogs('geneseeer', 'INFO') as logged:
            self.assertIn('password', self.said(self.post('update_install:99.0.0')).lower())
            self.assertIn('Incorrect password', self.said(self.post('update_install:99.0.0', confirm_password='not it')))
            self.assertEqual(asked, [])
            self.assertUntouched()
            done = self.client.post('/settings/server/', {'action': 'update_install:99.0.0', 'confirm-password': 'x'}).content.decode()
        self.assertEqual(asked, ['restart'])
        self.assertIn('Version 99.0.0 is installed', done)
        self.assertIn('data-back="http://testserver/settings/server/"', done)                  # the page waits for the server, then comes back by itself
        self.assertIn('<noscript><meta http-equiv="refresh"', done)                            # (by the clock, where there are no scripts to wait with)
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.assertEqual((self.home / 'geneseeer.previous').read_bytes(), self.was)
        self.assertTrue(any(f'it installed version 99.0.0 in place of {VERSION}, from {self.repo}' in line for line in logged.output), logged.output)
        self.assertNotIn('Updated to version', done)
        # While it waits, the page asks when the server started, to know the new one from the old: asked that
        # way the Server page says only that, the same way the waiting page was told it.
        said = re.search(r'data-started="([0-9.]+)"', done).group(1)
        for _ in range(3):
            asked = self.client.get('/settings/server/?started')
            self.assertEqual((asked.content.decode(), asked['Content-Type']), (said, 'text/plain; charset=utf-8'))
        self.assertEqual(said, str(hosting.STARTED))
        self.assertIn('Updated to version 99.0.0.', self.page())           # said where the page comes back to, by the version that is then running: the asking did not use it up
        self.assertNotIn('Updated to version', self.page())                # once

    def test_what_is_installed_is_what_the_admin_was_shown(self):
        hosting.save({'update_source': str(self.repo)})
        self.publish('99.0.0')
        self.post('update_check')
        self.publish('99.1.0')                                              # released since the page was drawn
        with mock.patch.object(hosting, 'MODE', 'server'), mock.patch.object(hosting, 'ask', lambda what: self.fail('restarted')):
            self.assertIn('The latest release is now version 99.1.0', self.said(self.post('update_install:99.0.0', confirm_password='x')))
            self.assertUntouched()
            self.assertIn('value="update_install:99.1.0"', self.page())    # and now it is shown
            self.describe(version=VERSION)
            self.assertIn('No newer version is available', self.said(self.post('update_install:99.1.0', confirm_password='x')))
        self.assertUntouched()

    def test_an_update_that_fails_changes_nothing_restarts_nothing_and_says_why(self):
        hosting.save({'update_source': str(self.repo)})
        made = self.publish('99.0.0')
        (made / 'geneseeer').write_bytes(b'#!/bin/sh\necho tampered\n')
        with mock.patch.object(hosting, 'MODE', 'server'), mock.patch.object(hosting, 'ask', lambda what: self.fail('restarted')):
            self.assertIn('SHA-256', self.said(self.post('update_install:99.0.0', confirm_password='x')))
        self.assertUntouched()
        # A server not started by the command could not restart into it: it is not installed either.
        self.publish('99.2.0')
        with mock.patch.object(hosting, 'MODE', ''):
            self.assertIn('cannot restart', self.said(self.post('update_install:99.2.0', confirm_password='x')))
        self.assertUntouched()

    def test_a_copy_that_cannot_replace_itself_shows_why_and_offers_no_button(self):
        hosting.save({'update_source': str(self.repo)})
        self.publish('99.0.0')
        with mock.patch.object(hosting, 'FROZEN', False), mock.patch.object(hosting, 'MODE', 'server'), mock.patch.object(hosting, 'ask', lambda what: self.fail('restarted')):
            self.post('update_check')
            page = self.page()
            self.assertIn('runs from the source code', page)
            self.assertNotIn('update_install', page)
            self.assertIn('source code', self.said(self.post('update_install:99.0.0', confirm_password='x')))
        self.assertUntouched()

    def test_view_only_logins_are_kept_out(self):
        hosting.save({'update_source': str(self.repo)})
        self.publish('99.0.0')
        self.client.force_login(self.viewer)
        for action in ('update_check', 'update_install:99.0.0'):
            self.assertEqual(self.client.post('/settings/server/', {'action': action, 'confirm-password': 'x'}).status_code, 403)
        self.assertEqual(self.client.post('/settings/server/', {'action': 'settings_save', 'update_source': '/tmp', 'confirm-password': 'x'}).status_code, 403)
        self.assertEqual(self.client.get('/settings/server/?started').status_code, 403)
        self.assertEqual(hosting.load()['update_source'], str(self.repo))
        self.assertUntouched()


class CommandTests(UpdateBase):
    def run_it(self, *args, running=None, typed=None):
        """`geneseeer update ...` as it is typed: what it printed, how it left (None: normally), and what it told
        the server. typed: what is answered when it asks (None: it is not run in a terminal)."""
        out, err, told = io.StringIO(), io.StringIO(), []
        left = None
        self.addCleanup(os.umask, os.umask(0o077))                          # (the command sets it for all it writes: put back afterward)
        with mock.patch.object(hosting, 'running', lambda: running), mock.patch.object(cli, 'tell', told.append), \
                mock.patch.object(cli.sys.stdin, 'isatty', lambda: typed is not None), mock.patch('builtins.input', lambda asking: out.write(asking) and typed), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(['update', *args])
            except SystemExit as leaving:
                left = leaving.code
        return out.getvalue() + err.getvalue(), left, told

    def test_with_nothing_published_the_command_says_so_and_leaves_as_a_success(self):
        """A folder that is there and holds no release yet; a folder that is not there is a wrong address, and an error."""
        hosting.save({'update_source': str(self.repo)})
        self.assertEqual(self.run_it('--check'), (f'geneseeer: {self.repo} is not a folder on this server. Check the update address.\n', 1, []))
        self.repo.mkdir(parents=True)
        for asked in (('--check',), ('--yes',)):
            self.assertEqual(self.run_it(*asked), (f'No release has been published at {self.repo} yet, so there is nothing to update to.\n', None, []))
        self.assertUntouched()

    def test_the_command_says_what_there_is_and_installs_it_once_it_is_told_to(self):
        said, left, _ = self.run_it('--check')                             # (a new copy's address: GitHub's, which no test reaches)
        self.assertIn('https://github.com/gytdoo/geneseeer could not be reached', said)
        self.assertEqual(left, 1)
        hosting.save({'update_source': ''})
        said, left, _ = self.run_it()
        self.assertIn('No update address', said)
        self.assertEqual(left, 1)
        hosting.save({'update_source': str(self.repo)})
        self.publish(VERSION)
        self.assertIn(f'Geneseeer {VERSION} is up to date.', self.run_it()[0])
        self.describe(version='0.0.1')
        self.assertIn(f'Geneseeer {VERSION} is newer than the latest release at {self.repo} (0.0.1)', self.run_it()[0])
        self.publish('99.0.0', 'Faster maps.')
        said, left, told = self.run_it('--check')
        self.assertIn(f'Version 99.0.0 is available at {self.repo}, released 2026-03-09.', said)
        self.assertIn('Faster maps.', said)
        self.assertEqual((left, told), (None, []))
        self.assertUntouched()
        # It replaces the program: whoever runs it is shown where it comes from, and says yes.
        said, left, told = self.run_it(typed='n')
        self.assertIn(f'Install version 99.0.0 from {self.repo} in place of {VERSION}? [y/N]', said)
        self.assertEqual((left, told), (1, []))
        self.assertUntouched()
        said, left, told = self.run_it()                                    # not in a terminal, and not told --yes
        self.assertIn('--yes', said)
        self.assertEqual((left, told), (1, []))
        self.assertUntouched()
        said, left, told = self.run_it(typed='y')
        self.assertIn('Installed', said)
        self.assertIn('Start it with', said)                                # no server was running: nothing to restart
        self.assertEqual((left, told), (None, []))
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())
        self.assertIn(f'version 99.0.0 installed in place of {VERSION}', (hosting.DATA / 'geneseeer.log').read_text())

    def test_a_running_server_is_restarted_into_the_new_version_and_a_failed_update_leaves_it_alone(self):
        hosting.save({'update_source': str(self.repo)})
        made = self.publish('99.0.0')
        true = (made / 'geneseeer').read_bytes()
        (made / 'geneseeer').write_bytes(b'#!/bin/sh\necho tampered\n')
        said, left, told = self.run_it('--yes', running={'pid': 1})
        self.assertIn('SHA-256', said)
        self.assertEqual((left, told), (1, []))
        self.assertUntouched()
        (made / 'geneseeer').write_bytes(true)
        said, left, told = self.run_it('--yes', running={'pid': 1})
        self.assertEqual((left, told), (None, ['restart']))
        self.assertIn('Geneseeer 99.0.0', self.here.read_text())

    def test_the_service_is_kept_from_its_own_program_wherever_that_is_unless_whoever_sets_it_up_says_otherwise(self):
        # A copy in a temporary folder cannot be the service at all: the service gets a temporary folder of its
        # own (PrivateTmp) and would not find its program. (Tried for real: systemd fails it at "NAMESPACE".)
        with mock.patch.object(sys, 'executable', '/tmp/tryout/geneseeer'), mock.patch.object(hosting, 'DATA', Path('/tmp/tryout/geneseeer-data')), \
                mock.patch.object(hosting, 'load', lambda: {'backup_places': []}), self.assertRaises(ValueError) as refused:
            hosting.service_unit()
        self.assertIn('under /tmp cannot run as a service', str(refused.exception))
        elsewhere = mock.patch.object(hosting, 'passing', lambda place: False)          # (these tests' own scratch folders are temporary ones)
        elsewhere.start()
        self.addCleanup(elsewhere.stop)
        with mock.patch.object(sys, 'executable', '/srv/maps/geneseeer'), mock.patch.object(hosting, 'DATA', Path('/srv/maps/geneseeer-data')), \
                mock.patch.object(hosting, 'load', lambda: {'backup_places': []}):
            unit = hosting.service_unit()
        # (/srv is not one of the places systemd's own protections make read-only: the unit says it itself.)
        self.assertIn('\nReadWritePaths=-/srv/maps/geneseeer-data\nReadOnlyPaths=/srv/maps\n#ReadWritePaths=/srv/maps\n', unit)
        self.assertIn('/srv/maps/geneseeer update ', unit)
        # Reached through a link, it is the folder the file is really in that is kept, since that is where an update is written.
        (self.scratch / 'bin').mkdir()
        (self.scratch / 'bin' / 'geneseeer').symlink_to(self.here)
        with mock.patch.object(sys, 'executable', str(self.scratch / 'bin' / 'geneseeer')), mock.patch.object(hosting, 'load', lambda: {'backup_places': []}):
            unit = hosting.service_unit()
        self.assertIn(f'\nReadOnlyPaths={self.home.resolve()}\n#ReadWritePaths={self.home.resolve()}\n', unit)
        self.assertIn(f'ExecStart={self.scratch / "bin" / "geneseeer"} serve\n', unit)
        # From the source code there is no program to update, and the unit is as it was.
        with mock.patch.object(hosting, 'FROZEN', False), mock.patch.object(sys, 'argv', ['/srv/maps/geneseeer']), mock.patch.object(sys, 'executable', '/srv/maps/.venv/bin/python'), \
                mock.patch.object(hosting, 'load', lambda: {'backup_places': []}):
            self.assertNotIn('ReadOnlyPaths', hosting.service_unit())
