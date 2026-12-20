"""Settings → Backups (inventory/backups_page.py, backups.html, backups.js): the list, with what changed since the
backup before each; a backup's own page, with what is different now; Download with the parts chosen; one building's map
file and the models list from a backup; Keep and a note; the deleted files the backups still hold; and what is wrong,
said on the page and marked on Settings in every page's bar."""
import html
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from django.test import TransactionTestCase
from django.utils import timezone

from config import hosting
from inventory import backup_contents as contents, backups, downloads
from inventory.models import Building, Device, Product

from .base import Base, cookie, picture
from .test_public_links import upload

OUTSIDE = {'REMOTE_ADDR': '203.0.113.5'}


class PageBase(TransactionTestCase):
    """Northgate with a room and an access point in it, a model with its picture, and a file in Downloads."""

    def setUp(self):
        Base.setUp(self)
        self.client.force_login(self.it)
        self.model = Product(maker='Aruba', name='AP-515', picture=picture('ap 515.png'))
        self.model.save()
        Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-9', x=1, y=1)
        self.handbook = downloads.take(upload('Handbook.pdf', b'bytes of a handbook'), self.it)
        backups._lately[0] = 0.0                # (what the bar marks is found again: nothing kept from another test)

    def said(self, r):
        return ' '.join(str(m) for m in r.context['messages'])

    def post(self, action, page='/settings/backups/', **data):
        return self.client.post(page, {'action': action, 'confirm-password': 'x', **data}, follow=True)

    def page(self, path='/settings/backups/', **extra):
        r = self.client.get(path, follow=True, **extra)
        self.assertEqual(r.status_code, 200)
        return ' '.join(r.content.decode().split())

    def row(self, page, backup):
        """A backup's row in the list."""
        return next(part for part in page.split('<tr>') if f'href="/settings/backups/{backup.name}/"' in part)


class ListTests(PageBase):

    def test_the_list_has_the_sort_menu_of_its_own_headings(self):
        """The backups are sorted on the page, by their headings: they have the Sort menu in their bar too, as the lists
        the server sorts have (a phone draws a list as cards, which have no headings). Each choice is a heading of the
        list, and the menu says the order the server drew the rows in."""
        self.client.cookies[cookie('editing')] = '0'
        backups.take('manual')
        Building.objects.create(name='Westgate')
        backups.take('manual')
        drawn = self.page()
        menu = re.search(r'<details class="menu sorts" data-sorts="backuplist">.*?</details>', drawn, re.S).group(0)
        self.assertIn('<span>Sort<span data-said>: Taken</span></span>', menu)
        self.assertIn('data-by="Taken" aria-current="true" title="Sort by taken">Taken<span class="dir" aria-hidden="true">↓</span></a>', menu)
        self.assertLess(drawn.index('<header class="listbar">', drawn.index('id="taken"')), drawn.index(menu))
        table = drawn[drawn.index('id="backuplist"'):]
        headings = re.findall(r'<th[^>]*><a href="#" role="button" class="sort" title="Sort by [^"]+">([^<]+)</a></th>', table[:table.index('</thead>')])
        self.assertEqual((re.findall(r'data-by="([^"]+)"', menu), headings), (headings, ['Taken', 'Type', 'Changes']))

    def test_the_list_says_what_changed_since_the_backup_before_each(self):
        first = backups.take('manual')
        Building.objects.create(name='Westgate')
        second = backups.take('manual')
        self.model.name = 'AP-635'
        self.model.save()
        third = backups.take('manual')
        page = self.page()
        changes = lambda backup: re.search(r'<td class="changes"[^>]*>(.*?)</td>', self.row(page, backup)).group(1)
        self.assertEqual([changes(b) for b in (third, second, first)], ['1 model', 'Westgate', '<span class="quiet">Oldest backup</span>'])
        self.assertEqual(re.findall(r'href="/settings/backups/([^/]+)/" data-down', page), [third.name, second.name, first.name])         # (newest first)
        self.assertIn(f'Last backup</span> <b>{backups.said_when(third)}</b> <small>Nothing has changed since</small>', page)
        self.assertIn('<span class="tag good">', page.split('id="taken"')[1].split('</p>')[0])          # (Healthy, in the bar)
        Building.objects.create(name='Eastgate')
        self.assertIn('<small>Changed since: 1 building</small>', self.page())

    def test_a_backup_neither_of_whose_neighbors_can_be_compared_says_nothing_it_cannot_know(self):
        """One that does not record what it holds (an earlier version's) records no buildings or models: what changed from it to the next is not known, and is
        not guessed at: the cell is empty, and its title says why. Until two backups one after the other can be
        compared, there is no Changes column at all (nor its sort): it could say nothing."""
        first = backups.take('manual')
        said = json.loads((first / 'backup.json').read_text())
        (first / 'backup.json').write_text(json.dumps({key: value for key, value in said.items() if key not in ('maps', 'models', 'contents', 'fingerprint')}))
        Building.objects.create(name='Westgate')
        second = backups.take('manual')
        page = self.page()
        self.assertNotIn('<td class="changes"', page)
        self.assertNotIn('data-by="Changes"', page)
        self.assertIn('data-by="Type"', page)
        Building.objects.create(name='Eastgate')
        third = backups.take('manual')
        page = self.page()
        cell = re.search(r'<td class="changes"[^>]*>', self.row(page, second)).group()
        self.assertEqual(cell, '<td class="changes" data-label="Changes" title="Not recorded: one of the two does not record what it holds">')
        self.assertIn('>Eastgate</td>', self.row(page, third))

    def test_the_newest_twelve_are_shown_until_all_are_asked_for(self):
        for n in range(14):
            Building.objects.create(name=f'Hall {n}')
            backups.take('manual')
        self.assertEqual(self.page().count('data-down title="Open this backup"'), 12)
        self.assertIn('Showing the newest 12 of 14.', self.page())
        self.assertEqual(self.page('/settings/backups/?all').count('data-down title="Open this backup"'), 14)

    def test_back_up_now_takes_one_and_says_whether_it_was_needed(self):
        self.assertEqual(self.said(self.post('backup_take')), 'Backup created and verified.')
        (one,) = backups.listing()
        self.assertEqual(self.said(self.post('backup_take')), f'Nothing has changed since the backup of {backups.said_when(one["path"])}: no new one was needed.')

    def test_storage_counts_what_backups_share_once_and_the_files_in_use_not_at_all(self):
        """A picture or file unchanged since the last backup is the same file in each (a hard link), and the very one in
        use: it takes no room of its own. The databases take room each."""
        a = backups.take('manual')
        Building.objects.create(name='Westgate')
        b = backups.take('manual')
        used, parts = backups.measure(backups.folder())
        held = {(f.stat().st_dev, f.stat().st_ino): f.stat().st_size for backup in (a, b) for f in backup.rglob('*')
                if f.is_file() and f.relative_to(backup).parts[0] not in ('media', 'files')}
        self.assertEqual(used, sum(held.values()))
        self.assertEqual(parts[a.name]['pictures'], (a / 'media' / self.model.picture.name).stat().st_size)
        self.assertEqual(parts[a.name]['downloads'], len(b'bytes of a handbook'))
        self.assertEqual(sorted(parts[a.name]), ['buildings', 'database', 'downloads', 'models', 'pictures', 'settings'])

    def test_a_viewer_never_sees_it_and_an_unknown_backup_is_said_to_be_gone(self):
        r = self.client.get('/settings/backups/geneseeer-20260101-000000/', follow=True)
        self.assertEqual((r.redirect_chain[-1][0], self.said(r)), ('/settings/backups/', 'That backup no longer exists.'))
        self.client.force_login(self.viewer)
        for page in ('/settings/backups/', '/settings/backups/geneseeer-20260101-000000/'):
            self.assertEqual(self.client.get(page).status_code, 403)

    def test_a_button_sends_the_page_back_to_a_backups_page_and_nowhere_else(self):
        taken = backups.take('manual')
        mine = f'/settings/backups/{taken.name}/'
        for asked, back in ((mine, mine), ('/settings/backups/?all', '/settings/backups/?all'), ('https://elsewhere.example/', '/settings/backups/'),
                            ('//elsewhere.example/settings/backups/', '/settings/backups/'), ('/settings/backups/../../admin/', '/settings/backups/')):
            r = self.client.post('/settings/backups/', {'action': f'backup_keep:{taken.name}', 'next': asked})
            self.assertEqual(r['Location'], back, asked)


class OneBackupTests(PageBase):

    def test_its_page_says_what_is_different_now_building_by_building(self):
        westgate = Building.objects.create(name='Westgate')
        taken = backups.take('manual')
        gone = westgate.pk
        westgate.delete()
        Building.objects.create(name='Eastgate')
        self.model.name = 'AP-635'
        self.model.save()
        page = self.page(f'/settings/backups/{taken.name}/')
        self.assertIn('<span>Changed since</span> <b>2 buildings, 1 model</b> <small>A restore brings these back as they were</small>', page)
        differ = page.split('id="differlist"')[1].split('</table>')[0]
        rows = {re.search(r'<b>([^<]+)</b>', row).group(1): row for row in differ.split('<tr>')[2:]}
        self.assertEqual(sorted(rows), ['Eastgate', 'Models list', 'Westgate'])
        self.assertIn('Not on the map now', rows['Westgate'])
        self.assertIn(f'name="building" value="{gone}"', rows['Westgate'])               # (as it was then: its map file)
        self.assertIn('Added since', rows['Eastgate'])
        self.assertNotIn('name="building"', rows['Eastgate'])             # (it was not there then: nothing to download)
        self.assertIn('1 model then', rows['Models list'])
        self.assertIn('name="only" value="models"', rows['Models list'])
        same = page.split('id="samebuildings"')[1].split('</details>')[0]
        self.assertIn('1 building the same as now', same)
        northgate = next(row for row in same.split('<tr>') if '<b>Northgate</b>' in row)
        self.assertIn('data-label="Rooms" data-value="1"', northgate)
        self.assertIn('data-label="Devices" data-value="1"', northgate)

    def test_one_the_same_as_now_says_so_and_offers_its_neighbors(self):
        first = backups.take('manual')
        Building.objects.create(name='Westgate')
        second = backups.take('manual')
        page = self.page(f'/settings/backups/{second.name}/')
        self.assertIn('<span>Changed since</span> <b>Nothing</b> <small>Same as now</small>', page)
        self.assertNotIn('id="differlist"', page)
        self.assertIn(f'href="/settings/backups/{first.name}/" title="Older: {backups.said_when(first)}"', page)
        self.assertIn('rel="next" role="link" tabindex="0" aria-disabled="true" aria-label="Newer backup"', page)

    def test_one_that_does_not_record_what_it_holds_restores_whole_and_says_why_nothing_is_compared(self):
        taken = backups.take('manual')
        said = json.loads((taken / 'backup.json').read_text())
        (taken / 'backup.json').write_text(json.dumps({key: value for key, value in said.items() if key not in ('maps', 'models', 'contents', 'fingerprint')}))
        page = self.page(f'/settings/backups/{taken.name}/')
        self.assertIn('<b>Not known</b> <small>What it holds is not recorded: it restores only as a whole</small>', page)
        self.assertNotIn('id="mapfile"', page)

    def test_keep_holds_it_until_it_is_deleted_and_a_note_is_kept_with_it(self):
        taken = backups.take('manual')
        mine = f'/settings/backups/{taken.name}/'
        self.assertEqual(self.said(self.post(f'backup_keep:{taken.name}', page=mine, next=mine)), 'Kept until you delete it.')
        self.assertTrue(backups.marks(taken)['keep'])
        page = self.page(mine)
        self.assertIn('<b>You delete it</b> <small>Marked Keep</small>', page)
        self.assertIn('aria-pressed="true"', page)
        self.assertIn('<span class="tag good" title="Kept until you delete it">', self.row(self.page(), taken))
        self.assertIn('No longer kept until you delete it: it thins out with the others.', self.said(self.post(f'backup_keep:{taken.name}', page=mine)))
        self.assertFalse(backups.marks(taken).get('keep'))
        self.post(f'backup_note:{taken.name}', page=mine, note='  Before   the   summer\nmove ' + 'x' * 100)
        self.assertEqual(backups.marks(taken)['note'], ('Before the summer move ' + 'x' * 100)[:80])
        self.assertIn('Before the summer move', self.row(self.page(), taken))
        self.client.cookies[cookie('editing')] = '0'
        self.assertIn('<span>Before the summer move', self.page(mine))
        self.assertNotIn('name="note"', self.page(mine))


class DownloadTests(PageBase):

    def test_a_backup_downloads_whole_or_without_the_parts_left_unchecked_and_never_without_its_database(self):
        (hosting.DATA / 'geneseeer.log').write_text('2026-12-18 09:00:00  [server] Started.\n')
        taken = backups.take('manual')
        got = self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}', 'confirm-password': 'x', 'parts-shown': '1', 'part': ['settings']})
        self.assertEqual(got['Content-Disposition'], f'attachment; filename="{taken.name}-without-pictures-gear-downloads-log.zip"')
        held = sorted(zipfile.ZipFile(io.BytesIO(b''.join(got.streaming_content))).namelist())
        self.assertEqual([name for name in held if name.split('/')[0] in ('media', 'files') or name.endswith('.log')], [])
        for kept in ('db.sqlite3', 'backup.json', 'contents.json.gz', 'models.json.gz', 'hosting.json', f'maps/{self.floor.building_id}.json.gz'):
            self.assertIn(kept, held)
        self.assertNotIn('marks.json', held)
        got = self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}', 'confirm-password': 'x', 'parts-shown': '1'})
        held = zipfile.ZipFile(io.BytesIO(b''.join(got.streaming_content))).namelist()
        self.assertEqual(sorted(name for name in held if not name.startswith('maps/')), ['backup.json', 'contents.json.gz', 'db.sqlite3', 'models.json.gz'])
        # Taken in again, it says what it holds: what was left out is not looked for, nor called missing.
        up = backups.take_in([b''.join(self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}', 'confirm-password': 'x',
                                                                                 'parts-shown': '1', 'part': ['gear', 'settings']}).streaming_content)])
        self.assertEqual((backups.told(up)['holds'], backups.verify(up)), (['database', 'settings'], []))

    def test_the_dialog_is_told_each_backups_parts_and_their_sizes(self):
        taken = backups.take('manual')
        found = re.search(r'data-download="%s"[^>]*data-sizes="([^"]*)"' % taken.name, self.page()).group(1)
        sizes = json.loads(html.unescape(found))
        self.assertEqual(sorted(sizes), ['buildings', 'database', 'downloads', 'gear', 'log', 'models', 'pictures', 'settings'])
        self.assertGreater(sizes['database'], (taken / 'db.sqlite3').stat().st_size)          # (and what is said of it beside it)
        self.assertEqual(sizes['pictures'], (taken / 'media' / self.model.picture.name).stat().st_size)
        page = self.page()
        dialog = page.split('id="downloadbox"')[1].split('</dialog>')[0]
        self.assertEqual(re.findall(r'name="part" value="(\w+)"', dialog), ['pictures', 'gear', 'downloads', 'settings', 'log'])
        self.assertIn('type="password" name="confirm-password"', dialog)

    def test_a_building_downloads_from_a_backup_as_its_map_file_then_from_anywhere_without_a_password(self):
        """A map file holds no accounts and no files, as a building's Export: it takes no password, and comes from
        outside the network too."""
        taken = backups.take('manual')
        pk = self.floor.building_id
        Building.objects.filter(pk=pk).update(name='Northgate High')
        got = self.client.post(f'/settings/backups/{taken.name}/', {'action': f'backup_download:{taken.name}', 'building': str(pk)}, **OUTSIDE)
        stamp = f'{timezone.localtime(backups.taken_at(taken)):%Y%m%d}'
        self.assertEqual(got['Content-Disposition'], f'attachment; filename="northgate-map-{stamp}.json"')
        data = json.loads(got.content)
        self.assertEqual((data['building']['name'], [r['name'] for f in data['floors'] for r in f['rooms']]), ('Northgate', ['Lab']))
        r = self.client.post(f'/settings/backups/{taken.name}/', {'action': f'backup_download:{taken.name}', 'building': '999', 'next': f'/settings/backups/{taken.name}/'}, follow=True)
        self.assertEqual((r.redirect_chain[-1][0], self.said(r)), (f'/settings/backups/{taken.name}/', 'That building is not in this backup.'))

    def test_the_models_list_downloads_as_a_catalog_file_that_brings_them_back(self):
        from inventory import catalog
        taken = backups.take('manual')
        got = self.client.post(f'/settings/backups/{taken.name}/', {'action': f'backup_download:{taken.name}', 'only': 'models'})
        self.assertRegex(got['Content-Disposition'], r'attachment; filename="geneseeer-catalog-\d{8}\.zip"')
        file = io.BytesIO(b''.join(got.streaming_content))
        with zipfile.ZipFile(file) as z:
            listed = json.loads(z.read('catalog.json'))
            self.assertEqual(([m['name'] for m in listed], z.namelist()), (['AP-515'], [f'pictures/{listed[0]["picture"]}', 'catalog.json']))
            self.assertNotIn('kept_as', listed[0])
        Product.objects.all().delete()
        self.assertEqual(catalog.bring_in(file)[0], 1)
        self.assertEqual(Product.objects.get().name, 'AP-515')

    def test_a_whole_backup_takes_the_password_and_the_network_and_is_noted(self):
        taken = backups.take('manual')
        self.assertIn('Enter your password', self.said(self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}'}, follow=True)))
        with self.assertLogs('geneseeer', 'INFO') as logged:
            got = self.client.post('/settings/backups/', {'action': f'backup_download:{taken.name}', 'confirm-password': 'x', 'parts-shown': '1', 'part': ['pictures']})
            b''.join(got.streaming_content)
        self.assertIn(f'it downloaded the backup {taken.name} without gear, downloads, settings, log', ' '.join(logged.output))


class EarlierVersionsTests(PageBase):
    """Backups an earlier version made (1.2's, as they say in their backup.json): left as they are, counted, deletable
    all at once, and restored only by that version (the user's decision for 1.3: nothing is read of them here)."""

    def setUp(self):
        super().setUp()
        self.place = backups.folder()
        first = backups.take('manual')
        said = json.loads((first / 'backup.json').read_text())
        (first / 'backup.json').unlink()
        (first / 'backup.json').write_text(json.dumps({**said, 'version': '1.2.0'}))
        second = self.place / 'geneseeer-20261101-020000-manual'
        shutil.copytree(first, second)
        self.earlier = [second, first]
        Building.objects.create(name='Westgate')
        self.taken = backups.take('manual')

    def test_they_are_left_as_they_are_and_only_counted(self):
        self.assertEqual(backups.backups_in(self.place), [self.taken])         # (and so the backup just taken is a new one: none of theirs stood for it)
        self.assertEqual(backups.earlier_in(self.place), sorted(self.earlier))
        self.assertEqual([backups.find(b.name) for b in self.earlier], [None, None])
        backups.thin(self.place, timezone.now() + timezone.timedelta(days=800))
        self.assertTrue(all(b.is_dir() for b in self.earlier))
        self.assertEqual([sorted(found) for found in backups.verify_all().values()], [[self.taken.name]])
        page = self.page()
        self.assertIn('<strong>2 backups from an earlier version.</strong> They are kept as they were and not listed here. '
                      'To restore one, go back to the version that made it.', page)
        self.assertNotIn(f'href="/settings/backups/{self.earlier[0].name}/"', page)
        self.assertEqual(self.said(self.client.get(f'/settings/backups/{self.earlier[0].name}/', follow=True)), 'That backup no longer exists.')

    def test_one_is_restored_only_by_the_version_that_made_it(self):
        import argparse
        import io
        from contextlib import redirect_stderr
        from config import cli
        with self.assertRaisesMessage(ValueError, 'This backup was made by Geneseeer 1.2.0: restore it with that version.'):
            backups.restore(self.earlier[0])
        with redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
            cli.restore(argparse.Namespace(file=self.earlier[0].name, with_settings=False))
        self.assertEqual(said.getvalue(), 'geneseeer: This backup was made by Geneseeer 1.2.0: restore it with that version.\n')
        self.assertEqual(sorted(Building.objects.values_list('name', flat=True)), ['Northgate', 'Westgate'])

    def test_delete_them_takes_the_password_and_removes_every_one(self):
        self.assertIn('value="earlier_delete"', self.page())
        self.assertIn('Enter your password', self.said(self.client.post('/settings/backups/', {'action': 'earlier_delete'}, follow=True)))
        self.assertTrue(all(b.is_dir() for b in self.earlier))
        self.assertEqual(self.said(self.post('earlier_delete')), '2 backups from earlier versions deleted.')
        self.assertEqual([b.exists() for b in self.earlier], [False, False])
        self.assertEqual(backups.backups_in(self.place), [self.taken])
        self.assertNotIn('from an earlier version', self.page())


    def test_a_record_that_could_not_be_read_for_a_moment_is_read_again(self):
        """Found in review: a read that failed (a network share's moment) was kept as the answer, and the backup taken
        for this version's from then on, to be thinned out as one. Thinning also asks again just before it removes."""
        old = self.earlier[0]
        backups._made_by.pop(old, None)
        with mock.patch('inventory.backups.json_in', return_value=(None, None)):
            self.assertIsNone(backups.earlier(old))
        self.assertEqual(backups.earlier(old), '1.2.0')
        with mock.patch('inventory.backups.weigh', return_value=[{'path': old, 'due': True}]):
            self.assertEqual(backups.thin(self.place), [])
        self.assertTrue(old.is_dir())

    def test_nothing_of_theirs_is_said_damaged_repaired_or_given_its_notes(self):
        old = self.earlier[0]
        maps = sorted((old / 'maps').iterdir())
        maps[0].unlink()
        maps[0].write_bytes(b'damaged')                    # (what Repair would make again, were it let near it)
        backups.note_checked({self.place: {old.name: [['db.sqlite3', 'damaged']]}})
        self.assertEqual(backups.damaged_now(), {})
        self.assertEqual(backups.repair(old.name), [])
        self.assertEqual(maps[0].read_bytes(), b'damaged')

    def test_delete_them_counts_backups_not_copies_and_names_a_location_it_could_not_reach(self):
        elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, elsewhere.parent, ignore_errors=True)
        backups.set_up(elsewhere)
        hosting.save({'backup_places': [str(elsewhere)]})
        for b in self.earlier:
            shutil.copytree(b, elsewhere / b.name)
        self.assertEqual(backups.remove_earlier(), (2, 0, []))
        self.assertEqual(backups.earlier_in(elsewhere), [])
        shutil.copytree(self.taken, elsewhere / 'geneseeer-20261101-030000-manual')
        moved = elsewhere / 'geneseeer-20261101-030000-manual'
        said = json.loads((moved / 'backup.json').read_text())
        (moved / 'backup.json').unlink()
        (moved / 'backup.json').write_text(json.dumps({**said, 'version': '1.1.0'}))
        with mock.patch('inventory.backups.reachable', side_effect=lambda place: place != elsewhere):
            self.assertEqual(self.said(self.post('earlier_delete')), f'0 backups from earlier versions deleted. {elsewhere} could not be reached: '
                                                                      'any there are deleted when this is asked again.')
        self.assertTrue(moved.is_dir())

class DeletedFilesTests(PageBase):

    def test_a_deleted_file_is_listed_where_it_was_and_removed_from_every_backup_with_the_password(self):
        hosting.save({'backup_deleted': '30'})
        backups.take('manual')
        kept, name = self.handbook.file.name, self.handbook.filename
        self.handbook.delete()
        Building.objects.create(name='Westgate')
        backups.take('manual')
        page = self.page()
        listed = page.split('id="gonelist"')[1].split('</table>')[0]
        self.assertIn(f'<b>{name}</b><small class="folds">General</small>', listed)
        self.assertIn(f'value="file_remove:{kept}"', listed)
        self.assertIn('Enter your password', self.said(self.client.post('/settings/backups/', {'action': f'file_remove:{kept}'}, follow=True)))
        self.assertRegex(self.said(self.post(f'file_remove:{kept}')), r'^Removed from every backup: [\d.]+ (KB|MB|GB) freed in each location\.$')
        self.assertEqual(backups.deleted(), [])
        self.assertNotIn('id="gonelist"', self.page())

    def test_where_a_file_was_is_said_as_downloads_shows_it(self):
        from inventory.models import Folder, Person
        hall = Building.objects.create(name='Westgate')
        guides = Folder.objects.create(name='Guides', building=hall)
        files = {
            'general': downloads.take(upload('a.pdf'), self.it, folder=Folder.objects.create(name='HR')),
            'building': downloads.take(upload('b.pdf'), self.it, building=hall, folder=Folder.objects.create(name='Maps', parent=guides, building=hall)),
            'model': downloads.take(upload('c.pdf'), self.it, product=self.model),
            'device': downloads.take(upload('d.pdf'), self.it, device=Device.objects.get(name='AP-9')),
            'person': downloads.take(upload('e.pdf'), self.it, person=Person.objects.create(first_name='Sam', last_name='Ortiz')),
        }
        taken = backups.take('manual')
        self.assertEqual({key: backups.was_in(taken, f.file.name) for key, f in files.items()},
                         {'general': ('a.pdf', 'General / HR'), 'building': ('b.pdf', 'Buildings / Westgate / Guides / Maps'), 'model': ('c.pdf', 'Aruba AP-515 (model)'),
                          'device': ('d.pdf', 'AP-9 (device)'), 'person': ('e.pdf', 'Sam Ortiz (staff member)')})
        self.assertEqual(backups.was_in(taken, 'nothing-here.pdf'), (None, ''))


class StorageTests(PageBase):
    """Storage counts each backup's files from a walk remembered until the backup changes (backups.walked), and the
    files in use afresh at every look."""

    def test_a_backups_walk_is_remembered_until_it_changes(self):
        hosting.save({'backup_deleted': '30'})
        big = downloads.take(upload('Big.pdf', b'x' * 200_000), self.it)
        first = backups.take('manual')
        place, kept = first.parent, big.file.name
        big.delete()                            # (its file in use goes with it: the backups' copy alone takes its room now)
        Building.objects.create(name='Westgate')
        second = backups.take('manual')
        before, parts = backups.measure(place)
        real = os.walk
        with mock.patch('os.walk', side_effect=real) as walk:
            self.assertEqual(backups.measure(place), (before, parts))
        self.assertEqual([c.args[0] for c in walk.call_args_list if str(c.args[0]).startswith(str(place))], [])     # (no backup walked again)
        self.post(f'file_remove:{kept}')        # (taken out of every backup, and marked so: walked afresh)
        removed = backups.measure(place)[0]
        self.assertAlmostEqual(removed, before - 200_000, delta=1000)                  # (but what its marks now say)
        live, copy = Path(self.model.picture.path), first / 'media' / self.model.picture.name
        size, pictures = live.stat().st_size, parts[first.name]['pictures']
        copy.unlink()                           # (one of the backup's copies lost, then repaired: a copy of its own now, which takes room)
        backups.repair(first.name)
        self.assertEqual(backups.measure(place), (removed + size, backups.measure(place)[1]))
        self.assertEqual(backups.measure(place)[1][first.name]['pictures'], pictures)
        live.unlink()                           # (the picture in use gone, as the sweep does: the other backup's copy takes room now, the backups unchanged)
        self.assertEqual(backups.measure(place)[0], removed + 2 * size)
        copy.unlink()                           # (changed by hand: found at the night's check)
        self.assertEqual(backups.measure(place)[0], removed + 2 * size)
        backups.verify_all()
        self.assertEqual(backups.measure(place)[0], removed + size)
        self.assertEqual(backups.measure(place)[1][first.name].get('pictures', 0), pictures - size)
        shutil.rmtree(second)                   # (gone: not kept in mind)
        backups.measure(place)
        self.assertNotIn(str(second), backups._walked)
        self.assertIn(str(first), backups._walked)


class TroubleTests(PageBase):

    def test_all_well_is_said_once_and_nothing_is_marked(self):
        backups.take('manual')
        self.assertEqual(backups.trouble(), [])
        page = self.page()
        self.assertNotIn('the backups need attention', page)
        self.assertIn('Healthy</span>', page)

    def test_a_location_away_is_said_and_marked_on_settings_in_every_pages_bar(self):
        elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, elsewhere.parent, ignore_errors=True)
        backups.set_up(elsewhere)
        hosting.save({'backup_places': [str(elsewhere)]})
        backups.take('manual')
        shutil.rmtree(elsewhere)
        self.assertEqual(backups.trouble(), ['away'])
        page = self.page()
        self.assertIn(f'<strong>A backup location is unreachable.</strong> <code>{elsewhere}</code> did not answer.', page)
        self.assertIn('<span class="tag warn">1 location unreachable</span>', page)
        self.assertIn('<span class="tag warn">Unreachable</span>', page)
        for path in ('/', '/settings/server/'):
            bar = self.page(path)
            self.assertIn('title="Settings: the backups need attention" aria-label="Settings, the backups need attention"', bar)
        self.assertIn('<b class="due" title="The backups need attention"><span aria-hidden="true">!</span><span class="sr"> the backups need attention</span></b>',
                      self.page('/settings/server/'))           # (and the Backups section, in Settings' panel)
        self.client.force_login(self.viewer)                # (nothing an admin is to see to, said to someone who cannot)
        self.assertNotIn('class="due', self.page('/'))

    def test_a_damaged_backup_is_said_with_where_and_repaired_from_a_sound_copy(self):
        elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, elsewhere.parent, ignore_errors=True)
        backups.set_up(elsewhere)
        hosting.save({'backup_places': [str(elsewhere)]})
        taken = backups.take('manual')
        (taken / 'db.sqlite3').unlink()
        (taken / 'db.sqlite3').write_bytes(b'something else altogether')
        backups.verify_all()
        self.assertEqual(backups.trouble(), ['damaged'])
        page = self.page()
        self.assertIn('<strong>1 backup is damaged.</strong>', page)
        locations = page.split('id="places"')[1].split('</details>')[0]
        self.assertEqual(locations.count('<span class="tag bad">1 damaged</span>'), 1)           # (in this server's copy alone)
        self.assertIn('<span class="tag bad">Damaged</span>', self.row(page, taken).replace(' title="A copy of it failed verification: its page says which part, and where"', ''))
        own = self.page(f'/settings/backups/{taken.name}/')
        self.assertIn("<strong>This server's copy is damaged.</strong> The copy on <code>%s</code> is intact." % elsewhere, own)
        self.assertIn('<b>In 1 of 2 locations</b> <small>db.sqlite3 damaged</small>', own)
        self.assertEqual(self.said(self.post('backup_repair')), 'Repaired from a sound copy, and verified again: the backups are intact.')
        self.assertEqual((backups.trouble(), backups.verify(taken)), ([], []))

    def test_a_location_that_could_not_take_every_backup_is_said_with_why(self):
        elsewhere = Path(tempfile.mkdtemp()) / 'share'
        self.addCleanup(shutil.rmtree, elsewhere.parent, ignore_errors=True)
        backups.set_up(elsewhere)
        hosting.save({'backup_places': [str(elsewhere)]})
        backups.take('manual')
        self.addCleanup(backups.behind.clear)
        backups.behind[str(elsewhere)] = 'No space left on device'
        self.assertEqual(backups.trouble(), ['behind'])
        page = self.page()
        self.assertIn(f'<strong>A backup location could not take every backup.</strong> <code>{elsewhere}</code>: No space left on device.', page)
        self.assertIn('<span class="tag warn">1 location behind</span>', page)

    def test_scheduled_backups_failing_are_said_with_why_but_never_in_developer_mode(self):
        hosting.save({'backup_every': 'hour'})
        backups.take('manual')
        with mock.patch.object(backups, 'stood', return_value=0.0), mock.patch.dict(backups.failure, {'at': 0.0, 'said': 'No space left on device'}):
            self.assertEqual(backups.trouble(), ['overdue'])
            page = self.page()
            self.assertRegex(page, r'<strong>The last \d+ scheduled backups failed\.</strong> No space left on device\. Nothing is thinned out until a backup is taken again\.')
            self.assertIn('<span class="tag bad">Failing</span>', page)
            with mock.patch.object(hosting, 'MODE', 'dev'):
                self.assertEqual(backups.trouble(), [])


class PlainWordsTests(PageBase):

    def test_a_backup_let_go_of_whose_time_has_passed_is_said_to_go_at_the_next_backup(self):
        made = []
        for minute in (0, 30):                              # (the first shows no day's start: its time came long ago)
            old = backups.folder() / f'geneseeer-20200101-02{minute:02}00'
            old.mkdir()
            (old / 'db.sqlite3').write_bytes(b'')
            (old / 'backup.json').write_text(json.dumps({'taken': f'2020-01-01T02:{minute:02}:00-06:00', 'holds': ['database'], 'fingerprint': '0' * 64}))
            made.append(old)
        backups.mark(made[0], keep=True)
        backups.take('manual')
        page = f'/settings/backups/{made[0].name}/'
        self.assertEqual(self.said(self.post(f'backup_keep:{made[0].name}', page=page, next=page)),
                         'No longer kept until you delete it. Its time has passed, so it is deleted at the next scheduled backup.')

    def test_one_whose_account_of_what_it_holds_cannot_be_read_says_so_and_is_said_damaged(self):
        taken = backups.take('manual')
        (taken / 'contents.json.gz').unlink()
        (taken / 'contents.json.gz').write_bytes(b'not packed')
        page = self.page(f'/settings/backups/{taken.name}/')
        self.assertIn('What it holds cannot be read: it restores only as a whole', page)
        self.assertNotIn('is not recorded', page)
        self.assertEqual(backups.damaged_now()[taken.name][str(backups.folder())], [['contents.json.gz', 'damaged']])

    def test_the_verified_tile_says_how_many_were_read_back_and_when_the_rest_are(self):
        tile = lambda: re.search(r'<span>Verified</span>.*?</div>', self.page()).group(0)
        first = backups.take('manual')
        Building.objects.create(name='Westgate')
        backups.take('manual')
        self.assertIn('All 2 backups', tile())                     # (each is read back as it is written)
        kept = json.loads((backups.folder() / backups.CHECKED).read_text())
        del kept['places'][str(backups.folder())][first.name]           # (one not read back yet: from before the update, say)
        (backups.folder() / backups.CHECKED).write_text(json.dumps(kept))
        self.assertRegex(tile(), r'1 of 2 backups.*The rest tonight · ')
        kept['places'][str(backups.folder())] = {}
        (backups.folder() / backups.CHECKED).write_text(json.dumps(kept))
        self.assertRegex(tile(), r'Not yet.*Tonight, then every night')

    def test_what_changed_since_is_said_alike_on_the_list_and_a_backup_s_page(self):
        from inventory.backups_page import since_said
        said = lambda fingerprint: {'maps': {}, 'digests': {'models': {}, 'people': {}, 'files': {}, 'rest': 'a'}, 'fingerprint': fingerprint}
        self.assertEqual(since_said(said('1'), said('2')), '')              # (a row made again as it was is no change)
        self.assertEqual(since_said({'fingerprint': '1'}, said('2')), 'Other changes')          # (too little recorded to tell)
        self.assertEqual(since_said({'fingerprint': '2'}, said('2')), '')


class LiveDescriptionTests(PageBase):

    def test_how_the_data_stands_now_is_described_as_a_backup_of_it_would_be(self):
        taken = backups.take('manual')
        now = contents.as_it_stands()
        said = contents.described(taken, backups.told(taken))
        self.assertEqual((now['fingerprint'], now['maps'], now['digests']), (said['fingerprint'], said['maps'], said['digests']))
        Building.objects.create(name='Westgate')
        self.assertNotEqual(contents.as_it_stands()['fingerprint'], said['fingerprint'])
        self.assertEqual(contents.changes(said, contents.as_it_stands())['buildings'], ['Westgate'])
