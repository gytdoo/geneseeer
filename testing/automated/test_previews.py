"""What a file of Downloads shows of itself (inventory/previews.py): who is shown it, what is read of a file nobody vouches for,
and how it is sent to be opened, looked at and played."""
import io
import os
import re
import struct
import time
import zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from django.contrib.auth.hashers import make_password
from django.utils.html import escape
from django.utils.http import http_date
from PIL import Image

from config import web
from inventory import downloads, icons, links, paths, pictures, previews, security
from inventory.models import Download, Folder

from .base import cookie
from .test_public_links import FETCH, OUTSIDE, LinksBase, upload


def picture(size=(900, 600), form='PNG', color=(30, 90, 200), **more):
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, form, **more)
    return out.getvalue()


def zipped(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(zipfile.ZipInfo(name, (2026, 11, 3, 9, 30, 0)), body)
    return out.getvalue()


class PreviewsBase(LinksBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        previews.copies().mkdir(parents=True, exist_ok=True)

    def put(self, name, body, **tie):
        return downloads.take(upload(name, body), self.it, **tie)

    def ask(self, f, how='', **headers):
        return self.client.get(self.path(f) + (f'?as={how}' if how else ''), headers=headers)


class OpenedTests(PreviewsBase):
    """A file at its own address: opened by the browser where it is what a browser opens, and saved where it is not."""

    def test_what_a_browser_opens_is_sent_as_what_it_is(self):
        for name, kind in (('a.pdf', 'application/pdf'), ('a.PNG', 'image/png'), ('a.jpeg', 'image/jpeg'), ('a.mp4', 'video/mp4'), ('a.mp3', 'audio/mpeg'), ('a.txt', 'text/plain; charset=utf-8')):
            r = self.ask(self.put(name, b'whatever is in it'))
            self.assertEqual((r.status_code, r['Content-Type'], r['Content-Disposition']), (200, kind, f'inline; filename="{name}"'))
            self.assertEqual((r['X-Content-Type-Options'], r['Cache-Control'], self.got(r)), ('nosniff', 'private, no-store', b'whatever is in it'))

    def test_a_page_or_a_drawing_never_is(self):
        # (opened at the app's address it would be a page of the app's, with whoever opened it logged in to it)
        for name in ('a.html', 'a.htm', 'a.svg', 'a.xhtml', 'a.xml', 'a.js', 'a.css', 'a.shtml', 'a.html.', 'a', 'a.pdf.html', 'a.json', 'a.docx', 'a.zip', 'a.csv', 'a.exe'):
            f = self.put(name, b'<script>alert(1)</script>')
            for how in ('', 'view', 'text', 'pdf'):
                r = self.ask(f, how)
                self.assertEqual((r.status_code, r['Content-Type'], r['Content-Disposition'].split(';')[0], r['X-Content-Type-Options']), (200, 'application/octet-stream', 'attachment', 'nosniff'), (name, how))
                self.assertIn('sandbox', r['Content-Security-Policy'])

    def test_only_a_pdf_may_stand_in_a_page_and_only_in_the_apps(self):
        for name in ('a.pdf', 'a.png', 'a.mp4', 'a.txt', 'a.bin'):
            r = self.ask(self.put(name, b'x'), 'view')
            self.assertEqual(r['X-Frame-Options'], 'SAMEORIGIN' if name == 'a.pdf' else 'DENY', name)
            self.assertNotIn('*', r['Content-Security-Policy'])
            self.assertEqual("frame-ancestors 'self'" in r['Content-Security-Policy'], name == 'a.pdf', name)

    def test_a_text_is_opened_in_the_letters_it_is_written_in(self):
        for body, said in (('Café'.encode(), 'utf-8'), ('Café'.encode('cp1252'), 'windows-1252'), ('Café'.encode('utf-16'), 'utf-16'), (b'\xef\xbb\xbfCaf\xc3\xa9', 'utf-8'), (bytes(range(256)), 'utf-8')):
            self.assertEqual(self.ask(self.put('menu.txt', body))['Content-Type'], f'text/plain; charset={said}', body)

    def test_the_log_says_which_was_viewed_and_which_was_downloaded(self):
        f = self.put('Plan.pdf', b'%PDF-')
        with self.assertLogs(security.downloads, 'INFO') as said:
            self.got(self.ask(f))
            self.got(self.ask(f, 'view'))
            self.got(self.ask(f, 'view'))           # (the same one again within ten minutes: the same line)
        self.assertEqual([line.split(':', 2)[2] for line in said.output], ['it downloaded "Plan.pdf"', 'it viewed "Plan.pdf"'])


class PlayedTests(PreviewsBase):
    """A video or a recording, a part at a time as the player asks."""

    def setUp(self):
        super().setUp()
        self.body = bytes(i * 7 % 251 for i in range(5000))
        self.video = self.put('Lesson.mp4', self.body)

    def part(self, said, how='view', **headers):
        return self.ask(self.video, how, range=said, **headers)

    def test_the_part_asked_for_is_the_part_given(self):
        for said, first, last in (('bytes=0-99', 0, 99), ('bytes=4000-', 4000, 4999), ('bytes=4000-99999', 4000, 4999), ('bytes=-10', 4990, 4999), ('bytes=-99999', 0, 4999), ('bytes=0-1', 0, 1), ('bytes=4999-4999', 4999, 4999)):
            r = self.part(said)
            self.assertEqual((r.status_code, r['Content-Range'], r['Content-Length'], r['Content-Type'], r['Accept-Ranges']),
                             (206, f'bytes {first}-{last}/5000', str(last - first + 1), 'video/mp4', 'bytes'), said)
            self.assertEqual(self.got(r), self.body[first:last + 1], said)

    def test_all_the_rest_of_it_comes_so_much_at_a_time(self):
        with mock.patch.object(downloads, 'PLAYED', 1000):
            self.assertEqual([(r['Content-Range'], self.got(r) == self.body[a:a + 1000]) for a in (0, 1000, 4500) for r in [self.part(f'bytes={a}-')]],
                             [('bytes 0-999/5000', True), ('bytes 1000-1999/5000', True), ('bytes 4500-4999/5000', True)])
            self.assertEqual(self.part('bytes=0-2999')['Content-Length'], '3000')          # (both ends named, given whole: some players take nothing less)

    def test_what_is_no_part_is_the_whole_and_what_is_past_the_end_is_refused(self):
        for said in ('', 'bytes=', 'bytes=-', 'bytes=9-3', 'bytes=0-1,5-9', 'lines=0-9', 'bytes=a-b', 'bytes=0-' + '9' * 400):
            r = self.part(said)
            self.assertEqual((r.status_code, r['Content-Length'], self.got(r) == self.body), (200, '5000', True), said)
        for said in ('bytes=5000-', 'bytes=99999-100000', 'bytes=-0'):
            r = self.part(said)
            self.assertEqual((r.status_code, r['Content-Range'], r.content), (416, 'bytes */5000', b''), said)

    def test_a_part_of_another_file_is_not_followed_by_a_part_of_this_one(self):
        mark = self.part('bytes=0-9')['ETag']
        self.assertEqual(self.part('bytes=10-19', **{'if-range': mark}).status_code, 206)
        self.assertEqual(self.part('bytes=10-19', **{'if-range': '"of the one before"'}).status_code, 200)

    def test_a_player_the_browser_made_at_its_link_is_given_parts_and_a_download_all_the_rest(self):
        browser = {'user-agent': 'Mozilla/5.0 (X11; Linux x86_64)'}
        with mock.patch.object(downloads, 'PLAYED', 1000):
            r = self.part('bytes=0-', '', **{'sec-fetch-dest': 'video'}, **browser)
            self.assertEqual((r.status_code, r['Content-Range']), (206, 'bytes 0-999/5000'))
            self.got(r)
            # (A download taken up again, of a video being saved as of any file: all the rest of it, or it would end short.)
            for how, headers in (('', {'sec-fetch-dest': 'document', **browser}), ('save', browser)):
                r = self.part('bytes=10-', how, **headers)
                self.assertEqual((r.status_code, r['Content-Range'], self.got(r)), (206, 'bytes 10-4999/5000', self.body[10:]), how)
        r = self.ask(self.put('tool.bin', b'12345'), 'view', range='bytes=1-')
        self.assertEqual((r.status_code, r['Content-Range'], self.got(r)), (206, 'bytes 1-4/5', b'2345'))

    def test_over_plain_http_where_no_browser_says_what_asks_a_part_asked_for_is_a_players(self):
        """Found in the last look at 1.2: at http://name:port a video opened by its link played, and every jump in it went
        back to its beginning: a browser says Sec-Fetch-Dest over HTTPS and to localhost alone."""
        with mock.patch.object(downloads, 'PLAYED', 1000):
            r = self.part('bytes=2000-', '', **{'user-agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'})
            self.assertEqual((r.status_code, r['Content-Range'], self.got(r)), (206, 'bytes 2000-2999/5000', self.body[2000:3000]))
            # (A download taken up again by a tool that asks once: all the rest of it, or its file would end short.)
            r = self.part('bytes=2000-', '', **{'user-agent': 'curl/8.16.0'})
            self.assertEqual((r.status_code, r['Content-Range'], self.got(r)), (206, 'bytes 2000-4999/5000', self.body[2000:]))
        self.assertEqual(self.ask(self.video).status_code, 200)          # (opened, not yet played: the page the browser makes a player of)

    def test_parts_have_places_of_their_own_given_back_as_each_has_gone(self):
        downloading = getattr(web.sending, 'gate', web.sending)
        places, free = web.playing._value, downloading._value
        kept = [self.part('bytes=0-') for _ in range(3)]
        self.assertEqual((web.playing._value, downloading._value), (places - 3, free))
        for r in kept:
            r.close()
        self.assertEqual(web.playing._value, places)
        with mock.patch.object(web, 'playing', mock.Mock(acquire=lambda blocking: False)):
            self.assertEqual(self.part('bytes=0-').status_code, 503)
        self.assertEqual(self.part('bytes=0-').status_code, 206)

    def test_the_log_says_once_that_it_was_viewed(self):
        with self.assertLogs(security.downloads, 'INFO') as said:
            for first in (0, 1000, 2000):
                self.got(self.part(f'bytes={first}-'))
        self.assertEqual([line.split(':', 2)[2] for line in said.output], ['it viewed "Lesson.mp4"'])

    def test_its_file_gone_it_is_not_there(self):
        Path(self.video.file.path).unlink()
        places = web.playing._value
        self.assertEqual((self.part('bytes=0-').status_code, web.playing._value), (404, places))


class TakenUpAgainTests(PreviewsBase):
    """Any file, downloaded on from where it stopped, and not sent again to a client that has it as it is (1.3.2: a
    computer's system image, 1.8 GB over Wi-Fi, and the list of updates it checks each day)."""

    def setUp(self):
        super().setUp()
        self.body = bytes(i * 13 % 256 for i in range(5000))
        self.image = self.put('system.btrfs.zst', self.body)

    def asked(self, how='', **headers):
        return self.ask(self.image, how, **headers)

    def head(self, **headers):
        return self.client.head(self.path(self.image), headers=headers)

    def test_any_part_is_given_and_says_which_it_is(self):
        for said, first, last in (('bytes=1234-', 1234, 4999), ('bytes=0-99', 0, 99), ('bytes=-100', 4900, 4999), ('bytes=4999-', 4999, 4999)):
            r = self.asked(range=said)
            self.assertEqual((r.status_code, r['Content-Range'], r['Content-Length'], r['Content-Type'], r['Content-Disposition'].split(';')[0], r['Accept-Ranges']),
                             (206, f'bytes {first}-{last}/5000', str(last - first + 1), 'application/octet-stream', 'attachment', 'bytes'), said)
            self.assertEqual(self.got(r), self.body[first:last + 1], said)
        for said in ('bytes=5000-', 'bytes=-0'):
            r = self.asked(range=said)
            self.assertEqual((r.status_code, r['Content-Range']), (416, 'bytes */5000'), said)
        r = self.asked(range='bytes=0-1,5-9')               # (one part at a time: asked for more, the whole)
        self.assertEqual((r.status_code, self.got(r) == self.body), (200, True))

    def test_whole_it_says_it_can_be_taken_in_parts_and_by_which_mark(self):
        whole = self.asked()
        self.got(whole)
        for r in (whole, self.head()):
            self.assertEqual((r.status_code, r['Content-Length'], r['Accept-Ranges'], r['ETag'], r['Last-Modified']),
                             (200, '5000', 'bytes', f'"{self.image.sha256}"', http_date(self.image.added.timestamp())))
        self.assertEqual(len(self.image.sha256), 64)

    def test_a_part_of_another_file_that_was_here_is_never_joined_to_this_one(self):
        r = self.asked()
        self.got(r)
        mark, when = r['ETag'], r['Last-Modified']
        for since, code in ((mark, 206), (when, 206), ('"the one before"', 200), (f'W/{mark}', 200), (http_date(time.time() - 86400), 200)):
            r = self.asked(range='bytes=100-', **{'if-range': since})
            self.assertEqual((r.status_code, self.got(r)), (code, self.body[100:] if code == 206 else self.body), since)

    def test_a_copy_the_client_has_is_not_sent_again_nor_noted_nor_given_a_place(self):
        r = self.asked()
        self.got(r)
        mark, when = r['ETag'], r['Last-Modified']
        downloading = getattr(web.sending, 'gate', web.sending)
        free = downloading._value
        with self.assertNoLogs(security.downloads, 'INFO'):
            for headers in ({'if-none-match': mark}, {'if-none-match': f'W/{mark}'}, {'if-none-match': f'"another", {mark}'}, {'if-none-match': '*'},
                            {'if-modified-since': when}):
                for r in (self.asked(**headers), self.head(**headers)):
                    self.assertEqual((r.status_code, r.content, r['ETag'], r['Last-Modified'], r.has_header('Content-Type')), (304, b'', mark, when, False), headers)
        self.assertEqual(downloading._value, free)
        # (Another mark, or another time: the file. A time after it was added too: a file put back from a backup keeps its
        # older time, found in the review of 1.3.2. A mark named, the time is not asked.)
        for headers in ({'if-none-match': '"another"'}, {'if-modified-since': http_date(time.time() - 86400)}, {'if-modified-since': http_date(time.time() + 60)},
                        {'if-none-match': '"another"', 'if-modified-since': when}):
            r = self.asked(**headers)
            self.assertEqual((r.status_code, self.got(r) == self.body), (200, True), headers)

    def test_a_download_taken_up_again_takes_a_download_place_and_is_noted(self):
        downloading = getattr(web.sending, 'gate', web.sending)
        places, free = web.playing._value, downloading._value
        with self.assertLogs(security.downloads, 'INFO') as said:
            r = self.asked(range='bytes=2500-')
        self.assertEqual((web.playing._value, downloading._value), (places, free - 1))
        self.assertEqual(self.got(r), self.body[2500:])
        r.close()
        self.assertEqual(downloading._value, free)
        self.assertEqual([line.split(':', 2)[2] for line in said.output], ['it downloaded "system.btrfs.zst"'])
        with mock.patch.object(web, 'sending', mock.Mock(acquire=lambda blocking: False)):
            self.assertEqual(self.asked(range='bytes=2500-').status_code, 503)

    def test_a_viewers_parts_are_a_look_and_a_tools_part_of_a_video_a_download(self):
        """Found in the review of 1.3.2: told that a file comes in parts, Firefox's PDF viewer reads one a part at a time,
        and each part was noted as a download and held a download's place. And a part of a video asked for by a tool that
        says it is no browser was taken for a player's: not noted."""
        downloading = getattr(web.sending, 'gate', web.sending)
        firefox = {'user-agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0'}
        manual = self.put('manual.pdf', b'%PDF-' + self.body)
        with self.assertLogs(security.downloads, 'INFO') as said:
            self.got(self.ask(manual, 'view', **firefox))
            places, free = web.playing._value, downloading._value
            r = self.ask(manual, 'view', range='bytes=4000-', **firefox)
            self.assertEqual((r.status_code, web.playing._value, downloading._value), (206, places - 1, free))
            self.got(r)
            r.close()
            video = self.put('Lesson.mp4', self.body)
            r = self.ask(video, '', range='bytes=1000-', **{'user-agent': 'Wget/1.25.0'})
            self.assertEqual((r.status_code, r['Content-Range'], web.playing._value, downloading._value), (206, 'bytes 1000-4999/5000', places, free - 1))
            self.got(r)
            r.close()
        self.assertEqual([line.split(':', 2)[2] for line in said.output], ['it viewed "manual.pdf"', 'it downloaded "Lesson.mp4"'])

    def test_by_its_public_link_as_well(self):
        self.outsider()
        tool = {'user-agent': 'Mach10-Update/0.1'}
        r = self.asked(range='bytes=4000-', **tool)
        self.assertEqual((r.status_code, r['Content-Range'], self.got(r)), (206, 'bytes 4000-4999/5000', self.body[4000:]))
        self.assertEqual(self.asked(**{'if-none-match': f'"{self.image.sha256}"'}, **tool).status_code, 304)


class PicturedTests(PreviewsBase):
    """A picture: a copy the server makes, kept, and never the file as it came."""

    def test_the_copies_are_small_and_kept(self):
        f = self.put('Gym.png', picture((2400, 1200)))
        for how, size in (('thumb', (400, 200)), ('picture', (1600, 800))):
            r = self.ask(f, how)
            self.assertEqual((r.status_code, r['Content-Type'], r['Content-Length'], r['X-Content-Type-Options']), (200, 'image/webp', str(len(r.content)), 'nosniff'))
            with Image.open(io.BytesIO(r.content)) as shown:
                self.assertEqual((shown.format, shown.size), ('WEBP', size))
            self.assertEqual(previews.copy_of(f.file.name, how).read_bytes(), r.content)
        with mock.patch('inventory.pictures.standard', side_effect=AssertionError('made again')):
            self.assertEqual(self.ask(f, 'thumb').status_code, 200)

    def test_a_small_one_is_not_made_larger(self):
        with Image.open(io.BytesIO(self.ask(self.put('Dot.gif', picture((12, 9), 'GIF')), 'picture').content)) as shown:
            self.assertEqual(shown.size, (12, 9))

    def test_the_browser_keeps_it_and_one_with_a_password_stays_nowhere(self):
        f = self.put('Gym.png', picture())
        r = self.ask(f, 'thumb')
        self.assertEqual((r['Cache-Control'], 'Cookie' in r['Vary']), ('private, max-age=86400', True))
        again = self.ask(f, 'thumb', **{'if-none-match': r['ETag']})
        self.assertEqual((again.status_code, again.content), (304, b''))
        self.assertEqual(self.ask(f, 'picture', **{'if-none-match': r['ETag']}).status_code, 200)
        self.set(f, 'password', 'open sesame')
        self.assertEqual(self.ask(f, 'thumb').status_code, 403)
        self.client.post(self.path(f), {'password': 'open sesame'})
        r = self.ask(f, 'thumb')
        self.assertEqual((r['Content-Type'], r['Cache-Control']), ('image/webp', 'private, no-store'))
        for at, inside in (('admins', None), ('public', True)):          # (nor one for admins only, nor one kept in the network, which would be there to be seen from outside it)
            self.set(f, at, inside=inside)
            self.assertEqual([self.ask(f, how)['Cache-Control'] for how in ('thumb', 'picture')], ['private, no-store'] * 2, at)

    def test_what_is_no_picture_is_not_there_and_not_opened_again(self):
        for name, body in (('Page.png', b'<html><script>alert(1)</script>'), ('Cut.png', picture()[:60]), ('Vector.gif', b'%!PS-Adobe-3.0')):
            f = self.put(name, body)
            self.assertTrue(previews.pictured(f))
            self.assertEqual(self.ask(f, 'thumb').status_code, 404)
            with mock.patch('inventory.pictures.standard', side_effect=AssertionError('opened again')):
                self.assertEqual(self.ask(f, 'thumb').status_code, 404)
            self.assertFalse(previews.pictured(f))
        self.assertEqual(self.ask(self.put('Tool.exe', picture()), 'thumb').status_code, 404)           # (by its ending, no picture)

    def test_one_that_brought_the_server_down_twice_is_left_alone(self):
        class Down(BaseException):
            pass
        f = self.put('Crafted.png', picture())
        for left in (1, 2):
            with mock.patch('inventory.pictures.standard', side_effect=Down), self.assertRaises(Down):          # (nothing after it is run, as in a server that is gone)
                previews.made(f, 'thumb')
            self.assertEqual((os.path.getsize(previews.tries_of(f.file.name)), previews.pictured(f)), (left, left < 2))
        self.assertEqual(self.ask(f, 'thumb').status_code, 404)
        innocent = self.put('Fine.png', picture())               # (one the server was stopped under is made the next time, and its count goes)
        with mock.patch('inventory.pictures.standard', side_effect=Down), self.assertRaises(Down):
            previews.made(innocent, 'thumb')
        self.assertEqual((self.ask(innocent, 'thumb').status_code, previews.tries_of(innocent.file.name).exists()), (200, False))

    def test_a_file_too_large_to_open_is_never_opened(self):
        f = self.put('Huge.png', picture())
        with mock.patch.object(previews, 'MOST_PICTURE', 100), mock.patch('inventory.pictures.standard', side_effect=AssertionError('opened')):
            self.assertEqual(self.ask(f, 'thumb').status_code, 404)
            Download.objects.filter(pk=f.pk).update(size=1)                 # (as small as a map file may say it is)
            self.assertEqual(self.ask(f, 'thumb').status_code, 404)

    def test_the_file_gone_is_no_fault_of_the_pictures_and_a_full_disk_shows_it_all_the_same(self):
        f, body = self.put('Gym.png', picture()), None
        at = Path(f.file.path)
        body = at.read_bytes()
        at.unlink()
        self.assertEqual((self.ask(f, 'thumb').status_code, previews.given_up(f.file.name)), (404, False))
        at.write_bytes(body)
        with mock.patch('os.replace', side_effect=OSError(28, 'No space left on device')):
            self.assertEqual(self.ask(f, 'thumb').status_code, 200)
        self.assertEqual([p.name for p in previews.copies().glob(f'{f.file.name}*')], [])

    def test_where_they_cannot_be_kept_at_all_none_is_made_and_that_is_said_once(self):
        """Found in the last look at 1.2: with the cache folder read-only, each look at a folder of photos wrote two lines
        a photo into the activity log."""
        files = [self.put(f'Gym {n}.png', picture()) for n in range(4)]
        with mock.patch.object(previews, '_unmade', security.Together()), mock.patch.object(previews, 'tries_of', lambda name: Path('/proc/nowhere/at/all')), self.assertLogs('geneseeer', 'WARNING') as said:
            for _ in range(2):
                self.assertEqual({self.ask(f, 'thumb').status_code for f in files}, {404})
        self.assertEqual([line for line in said.output if 'copy of a picture' in line], [said.output[0]])
        self.assertEqual(self.ask(files[0], 'thumb').status_code, 200)          # (it can be again: as ever)

    def test_only_so_many_wait_for_one(self):
        f = self.put('Gym.png', picture())
        with mock.patch.object(previews, '_room', mock.Mock(acquire=lambda blocking: False)):
            r = self.ask(f, 'thumb')
            self.assertEqual((r.status_code, r['Retry-After'], r['Cache-Control']), (503, '5', 'no-store'))
        self.assertEqual(self.ask(f, 'thumb').status_code, 200)

    def test_the_copies_go_with_the_file_and_the_unused_by_themselves(self):
        f, other = self.put('Gym.png', picture()), self.put('Field.png', picture())
        for x in (f, other):
            self.ask(x, 'thumb'), self.ask(x, 'picture')
        with self.captureOnCommitCallbacks(execute=True):
            f.delete()
        self.assertEqual(list(previews.copies().glob(f'{f.file.name}*')), [])
        self.assertEqual(len(list(previews.copies().glob(f'{other.file.name}*'))), 2)
        (previews.copies() / 'nobody-abcdefg.png.thumb.webp').write_bytes(b'x')
        old = previews.copy_of(other.file.name, 'picture')
        os.utime(old, (1, 1))
        previews.sweep()
        self.assertEqual(sorted(p.name for p in previews.copies().iterdir()), [f'{other.file.name}.thumb.webp'])

    def test_how_large_one_is_said_as_it_is_shown(self):
        turned = Image.Exif()
        turned[0x0112] = 6
        for name, body, size in (('a.png', picture((30, 20)), (30, 20)), ('a.gif', picture((30, 20), 'GIF'), (30, 20)), ('a.jpg', picture((30, 20), 'JPEG'), (30, 20)),
                                 ('b.jpg', picture((30, 20), 'JPEG', exif=turned), (20, 30)), ('a.webp', picture((30, 20), 'WEBP'), (30, 20)), ('b.webp', picture((30, 20), 'WEBP', lossless=True), (30, 20)),
                                 ('c.webp', picture((30, 20), 'WEBP', exif=turned), (30, 20)), ('broken.png', b'\x89PNG\r\n\x1a\nnothing', None), ('broken.webp', b'RIFF\0\0\0\0WEBPVP9 ', None)):
            self.assertEqual(previews.measured(self.put(name, body)), size, name)

    def test_one_cut_off_at_its_start_is_a_file_without_a_picture(self):
        lossy = picture((30, 20), 'WEBP')
        for body in (picture((30, 20)), picture((30, 20), 'GIF'), picture((30, 20), 'JPEG'), lossy, picture((30, 20), 'WEBP', lossless=True), picture((30, 20), 'WEBP', exif=Image.Exif())):
            for left in range(1, 40):
                size = pictures.measured(io.BytesIO(body[:left]))
                self.assertTrue(size is None or min(size) > 0, (body[:16], left, size))
        for n, body in enumerate((lossy[:20], lossy[:27], lossy[:26] + bytes(4) + lossy[30:], lossy[:28] + bytes(2) + lossy[30:])):          # (an upload broken off; one that says it is 0 wide, 0 high)
            f = self.put(f'Broken {n}.webp', body)
            r = self.client.get(f'/downloads/?file={quote(f.filename)}')
            self.assertEqual(r.status_code, 200, n)
            self.assertContains(r, f.filename)
            self.assertNotContains(r, '?as=picture')


class WhoTests(PreviewsBase):
    """Nobody is shown more of a file than they may download."""

    def setUp(self):
        super().setUp()
        self.photo = self.put('Gym.png', picture())

    def test_each_part_of_a_preview_asks_what_a_download_asks(self):
        for how in ('thumb', 'picture', 'view'):
            for access, inside, login, status in (('public', None, None, 200), ('signed', None, None, 302), ('admins', None, None, 302), ('admins', None, self.viewer, 404), ('signed', None, self.viewer, 200),
                                                  ('public', True, None, 302), ('public', True, self.viewer, 404)):
                self.outsider()
                if login:
                    self.client.force_login(login)
                self.set(self.photo, access, inside=inside)
                r = self.client.get(f'{self.path(self.photo)}?as={how}', REMOTE_ADDR=OUTSIDE)
                self.assertEqual(r.status_code, status, (how, access, inside, login))

    def test_a_password_is_asked_before_any_of_it_of_everyone(self):
        self.set(self.photo, 'password', 'open sesame')
        for login in (None, self.viewer, self.it):
            self.outsider()
            if login:
                self.client.force_login(login)
            for how, said in (('thumb', (403, False)), ('picture', (403, False)), ('view', (200, True)), ('', (200, True))):
                r = self.ask(self.photo, how)
                self.assertEqual((r.status_code, b'needs a password' in r.content, r['Content-Type'].split(';')[0]), (*said, 'text/html'), (login, how))
            self.client.post(self.path(self.photo), {'password': 'open sesame'})
            self.assertEqual([self.ask(self.photo, how)['Content-Type'] for how in ('thumb', 'picture', 'view')], ['image/webp', 'image/webp', 'image/png'])

    def test_a_login_is_asked_it_on_the_files_own_level_and_never_saves_the_page_that_asks(self):
        """Found in 1.1.0: pressing Download on a file with a password saved the page that asks it, under the file's name: the
        link was marked as a download. No Download is so marked now: its address saves the file, and a page that comes in
        the file's place (asked its password, or to log in) is a page, shown."""
        self.set(self.photo, 'password', 'open sesame')
        level = paths.file_page(self.photo, paths.Known())
        row = lambda: next(r for r in re.findall(r'<tr class="removable[^"]*".*?</tr>', self.client.get('/downloads/').content.decode(), re.S) if 'Gym.png' in r)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '0'
        self.assertEqual((row().count(f'href="{escape(level)}"'), 'as=save' in row()), (3, False))          # (its mark, its name and its arrow, all three)
        page = self.client.get(level)
        self.assertContains(page, '<b>Gym.png needs a password</b>')
        self.assertContains(page, f'formaction="{self.path(self.photo)}?as=page"')
        for absent in ('as=save', 'as=picture', 'as=thumb'):
            self.assertNotContains(page, absent)
        self.assertEqual((self.ask(self.photo, 'save').status_code, self.ask(self.photo, 'save')['Location']), (302, level))       # (pressed on a page drawn while it was given)
        for typed, said in (('tulips', ['Incorrect password.']), ('open sesame', [])):
            r = self.client.post(self.path(self.photo) + '?as=page', {'password': typed})
            self.assertEqual(r['Location'], level)
            page = self.client.get(level)
            self.assertEqual([str(m) for m in page.context['messages']], said)
        self.assertNotContains(page, 'Not saved.')
        self.assertContains(page, f'src="{self.path(self.photo)}?as=picture')
        self.assertIn(f'href="{self.path(self.photo)}?as=save"', row())
        for at in ('/downloads/', level):
            self.assertFalse([a for a in re.findall(r'<a [^>]*>', re.sub(r'="[^"]*"', '', self.client.get(at).content.decode())) if ' download' in a])
        r = self.ask(self.photo, 'save')
        self.assertEqual((r['Content-Disposition'], r['Content-Type']), ('attachment; filename="Gym.png"', 'application/octet-stream'))

    def test_someone_not_logged_in_is_asked_it_on_a_page_of_its_own_that_says_what_it_does(self):
        self.set(self.photo, 'password', 'open sesame')
        self.outsider()
        for how, says in (('', 'Open'), ('?as=save', 'Download'), ('?as=page', 'Open')):
            page = self.client.get(self.path(self.photo) + how)
            self.assertRegex(page.content.decode(), rf'<button type="submit" class="primary wide">.*?<span>{says}</span></button>')
        wrong = self.client.post(self.path(self.photo) + '?as=save', {'password': 'tulips'})
        self.assertContains(wrong, 'Incorrect password.')
        r = self.client.post(self.path(self.photo) + '?as=save', {'password': 'open sesame'})
        self.assertEqual(r['Location'], self.path(self.photo) + '?as=save')
        self.assertEqual(self.client.get(r['Location'])['Content-Disposition'], 'attachment; filename="Gym.png"')

    def test_a_video_begun_with_its_password_plays_to_its_end(self):
        video = self.put('Drill.mp4', b'0' * 5000, folder=self.hr)
        for f in (video, self.photo):
            self.set(f, 'password', 'open sesame')
        for f in (video, self.photo):
            self.client.post(self.path(f), {'password': 'open sesame'})
        part = lambda f, after: self.later(after, lambda: self.ask(f, 'view', range='bytes=100-199'))
        self.assertEqual([part(video, after).status_code for after in (0, links.GRANT + 60, links.PLAYS - 60)], [206, 206, 206])
        self.assertContains(part(video, links.PLAYS + 60), 'needs a password')
        self.assertContains(self.later(links.GRANT + 60, lambda: self.ask(video)), 'needs a password')           # (the whole of it, asked for anew)
        self.assertContains(part(self.photo, links.GRANT + 60), 'needs a password')                              # (nor any other kind)
        saved = lambda after: self.later(after, lambda: self.ask(video, 'save', range='bytes=100-199'))          # (nor to be saved, a part of it asked for:
        self.assertEqual((saved(0).status_code, saved(links.GRANT + 60).status_code), (206, 302))                 # its part while the password holds)

    def later(self, seconds, ask):
        at = time.time() + seconds
        with mock.patch('django.core.signing.time.time', return_value=at):
            return ask()

    def test_someone_elses_is_not_there(self):
        mine = self.put('Mine.png', picture(), account=self.it)
        self.client.force_login(self.viewer)
        for how in ('thumb', 'picture', 'view'):
            self.assertEqual(self.ask(mine, how).status_code, 404)


class ReadTests(PreviewsBase):
    """What is read of a file's own words: so much, and as words."""

    def test_text_in_the_letters_it_is_written_in(self):
        for body, lines in ((b'one\r\ntwo\rthree', 'one\ntwo\nthree'), ('Café'.encode(), 'Café'), ('Café “x”'.encode('cp1252'), 'Café “x”'), ('Café'.encode('utf-16'), 'Café'), ('Café'.encode('utf-8-sig'), 'Café'),
                            (b'\x1b[1mloud\x1b[0m', '␛[1mloud␛[0m'), ('safe\u202egnp.exe'.encode(), 'safegnp.exe')):
            self.assertEqual(previews.text(self.put('a.txt', body))['text'], lines, body)

    def test_what_is_no_text_is_not_shown_as_any(self):
        for body in (b'MZ\x90\0\x03', bytes(range(1, 256)) * 4, b'\xff\xfe\x00', b'\x89PNG\r\n\x1a\n\0'):
            self.assertIsNone(previews.text(self.put('a.txt', body)), body[:8])

    def test_only_so_much_of_it(self):
        f = self.put('long.log', b'a line of it\n' * 40_000)
        with mock.patch.object(previews, 'MOST_TEXT', 1000):
            read = previews.text(f)
            self.assertEqual((read['whole'], read['lines'], set(read['text'].split('\n'))), (False, 76, {'a line of it'}))          # (no line half there)
        read = previews.text(f, 4000)
        self.assertEqual((read['whole'], read['lines'], read['text'].count('\n')), (False, 4000, 3999))
        with mock.patch.object(previews, 'MOST_TEXT', 10):
            self.assertEqual(previews.text(self.put('one.txt', 'é'.encode() * 40))['text'], 'é' * 5)
            self.assertEqual(previews.text(self.put('odd.txt', b'a' + 'é'.encode() * 40))['text'], 'a' + 'é' * 4)                  # (cut in the middle of a letter)

    def test_a_key_is_told_from_any_other_text(self):
        self.assertTrue(previews.text(self.put('a.pem', b'-----BEGIN RSA PRIVATE KEY-----\nMII\n'))['secret'])
        self.assertFalse(previews.text(self.put('b.pem', b'-----BEGIN CERTIFICATE-----\nMII\n'))['secret'])

    def sheet(self, name, body):
        f = self.put(name, body if isinstance(body, bytes) else body.encode())
        return previews.sheet(f, previews.text(f))

    def test_a_sheet_whatever_stands_between_its_values(self):
        for name, body in (('a.csv', 'Room,Note\n101,"one, two"\n102,\n'), ('a.csv', 'Room;Note\n101;"one, two"\n102;\n'), ('a.tsv', 'Room\tNote\n101\tone, two\n102\t\n')):
            self.assertEqual(self.sheet(name, body), {'head': ['Room', 'Note'], 'rows': [['101', 'one, two'], ['102', '']], 'whole': True, 'count': 2, 'columns': 2}, body)

    def test_only_so_many_cells_of_it(self):
        read = self.sheet('wide.csv', '\n'.join(','.join('x' * 500 for _ in range(60)) for _ in range(4)))
        self.assertEqual((len(read['head']), len(read['head'][0]), read['columns'], read['whole']), (previews.MOST_COLUMNS, previews.MOST_CELL + 1, 60, False))
        read = self.sheet('long.csv', '\n'.join('1,2' for _ in range(5000)))
        self.assertEqual((len(read['rows']), read['count'], read['whole']), (previews.MOST_CELLS // 2, 4999, False))
        self.assertIsNone(self.sheet('empty.csv', '\n\n\n'))


class ZipTests(PreviewsBase):
    def test_what_is_in_it(self):
        f = self.put('Pack.zip', zipped(**{'Plan.docx': b'x' * 500, 'Slides/Week 1.pptx': b'y' * 90, 'Slides/': b'', '__MACOSX/._Plan.docx': b'z', 'Números.txt': b'n'}))
        read = previews.entries(f)
        self.assertEqual([(x['folder'], x['name'], x['size']) for x in read['files']], [('', 'Plan.docx', 500), ('Slides', 'Week 1.pptx', 90), ('', 'Números.txt', 1)])
        self.assertEqual((read['count'], read['size'], read['whole'], read['locked'], str(read['files'][0]['when'])), (3, 591, True, False, '2026-11-03 09:30:00'))

    def test_one_with_something_before_it_and_one_with_a_remark_after(self):
        body = zipped(**{'a.txt': b'a'})
        self.assertEqual(previews.entries(self.put('a.zip', b'#!/bin/sh\n' + body))['count'], 1)
        out = io.BytesIO(body)
        with zipfile.ZipFile(out, 'a') as z:
            z.comment = b'PK but a remark'
        self.assertEqual(previews.entries(self.put('b.zip', out.getvalue()))['count'], 1)
        self.assertEqual(previews.entries(self.put('c.zip', zipped())), {'files': [], 'count': 0, 'size': 0, 'whole': True, 'locked': False})

    def test_a_great_many_are_counted_and_the_first_of_them_listed(self):
        f = self.put('Many.zip', zipped(**{f'logs/{i}.log': b'x' for i in range(1200)}))
        read = previews.entries(f)
        self.assertEqual((len(read['files']), read['count'], read['whole'], read['size']), (1000, 1200, False, None))
        with mock.patch.object(previews, 'MOST_LIST', 500):
            read = previews.entries(f)
            self.assertEqual((0 < len(read['files']) < 10, read['count'], read['whole']), (True, 1200, False))

    def test_a_large_one_as_large_ones_are_written(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as z, mock.patch.object(zipfile, 'ZIP_FILECOUNT_LIMIT', 0):           # (every count and size in the record the large ones have)
            z.writestr('a.txt', b'a')
            z.close()
        self.assertIn(b'PK\x06\x06', out.getvalue())
        self.assertEqual(previews.entries(self.put('a.zip', out.getvalue()))['count'], 1)

    def test_anything_else_is_no_zip_and_takes_no_time_to_say_so(self):
        good = zipped(**{'a.txt': b'a', 'b.txt': b'b'})
        end = good.rindex(b'PK\x05\x06')
        for body in (b'PK\x03\x04 nothing', b'PK\x05\x06', b'x' * 70_000, good[:end - 4], good[:end] + b'PK\x05\x06' + b'\xff' * 18,
                     good[:end] + struct.pack('<4sHHHHLLH', b'PK\x05\x06', 0, 0, 2, 2, 4_000_000_000, 4_000_000_000, 0)):
            self.assertIsNone(previews.entries(self.put('a.zip', body)), body[:20])

    def test_names_that_would_mislead_are_only_names(self):
        f = self.put('a.zip', zipped(**{'../../etc/passwd': b'x', 'invoice\u202efdp.exe': b'x', '<b>bold': b'x'}))
        self.assertEqual([x['name'] for x in previews.entries(f)['files']], ['passwd', 'invoicefdp.exe', '<b>bold'])


class LevelTests(PreviewsBase):
    """A file's own level in Downloads: what it shows of each kind of file, what it covers, and what the log says of it."""

    def level(self, f, more='', **extra):
        self.client.cookies[cookie('editing')] = '0'
        r = self.client.get(paths.file_page(f, paths.Known()) + more, **extra)
        return r.context['preview'], re.search(r'<section class="listing" id="results" data-swap>(.*?)</section>', r.content.decode(), re.S).group(1)

    def test_a_picture_has_its_room_before_it_comes(self):
        for size, across, down in (((4000, 3000), 1600, 1200), ((300, 200), 300, 200), ((10, 5000), 3, 1600)):
            f = self.put('Gym.png', picture(size))
            shown, page = self.level(f)
            self.assertEqual((shown['kind'], shown['wide'], shown['high'], shown['across'], shown['down']), ('picture', *size, across, down))
            self.assertIn(f'<div class="preview" style="--wide:{across};--high:{down}"><img src="{self.path(f)}?as=picture&amp;v={f.sha256[:8]}" width="{across}" height="{down}" alt="{f.filename}">', page)
            self.assertIn(f'<b>{size[0]:,} × {size[1]:,}</b> pixels', page)
            self.assertIn("This picture can't be shown here", page)          # (waiting, unseen, should it fail: ui.js)

    def test_each_other_kind(self):
        for name, body, kind, said in (
                ('a.pdf', b'%PDF-1.7 and so on', 'pdf', 'data-pdf="/downloads/a.pdf?as=view"'), ('a.mp4', b'....ftyp', 'video', '<video src="/downloads/a.mp4?as=view" controls'),
                ('a.mp3', b'ID3', 'sound', '<audio src="/downloads/a.mp3?as=view" controls'), ('a.md', b'# One\n<b>two</b>', 'text', '>\n# One\n&lt;b&gt;two&lt;/b&gt;</pre>'),
                ('a.csv', b'Room,Name\n101,<i>Art</i>\n', 'sheet', '<thead><tr><th>Room</th><th>Name</th></tr></thead>\n  <tbody><tr><td>101</td><td>&lt;i&gt;Art&lt;/i&gt;</td></tr></tbody>'),
                ('a.zip', zipped(**{'Slides/Week 1.pptx': b'x' * 2000}), 'zip', '<div>Week 1.pptx<small>In Slides</small></div>'), ('empty.zip', zipped(), 'zip', 'Nothing in this zip')):
            shown, page = self.level(self.put(name, body))
            self.assertEqual(shown['kind'], kind, name)
            self.assertIn(said, page, name)
            self.assertIn(f'{name}?as=save"', page)
            self.assertEqual('target="_blank"' in page, name in ('a.pdf', 'a.mp4', 'a.mp3'), name)          # (Open, for what a browser opens by itself)

    def test_what_is_not_what_its_name_says_has_none(self):
        for name, body in (('a.pdf', b'<html>'), ('a.png', b'<html>'), ('a.zip', b'PK and no more'), ('a.txt', bytes(range(256)) * 9), ('a.docx', zipped(x=b'')), ('a.svg', b'<svg onload="alert(1)"/>'), ('a', b'\0\1\2')):
            shown, page = self.level(self.put(name, body))
            self.assertEqual(shown, {'kind': '', 'opens': False}, name)
            self.assertIn('No preview for this file', page)
            self.assertNotIn('alert', page)

    def test_a_configuration_and_a_private_key_are_covered_until_they_are_asked_for(self):
        key = b'-----BEGIN RSA PRIVATE KEY-----\nMIIsecret\n'
        config, of_model, other = self.put('run.cfg', b'enable secret tulips', device=self.ap1), self.put('notes.txt', b'password tulips', product=self.model), self.put('key.txt', key)
        for f, words, why in ((config, 'tulips', 'Configurations can hold passwords'), (of_model, 'tulips', 'Configurations can hold passwords'), (other, 'MIIsecret', 'This file holds a private key')):
            with self.assertNoLogs(security.downloads, 'INFO'):
                shown, page = self.level(f)
            self.assertEqual((shown['kind'], words in page, why in page), ('covered', False, True))
            self.assertIn(f'href="{escape(paths.file_page(f, paths.Known()))}&amp;show=1"', page)
            with self.assertLogs(security.downloads, 'INFO') as said:
                shown, page = self.level(f, '&show=1')
            self.assertEqual((shown['kind'], words in page), ('text', True))
            self.assertIn(f'it viewed "{f.filename}"', said.output[0])
        self.assertEqual(re.findall(r'href="[^"]*show=1', self.client.get(paths.file_page(config, paths.Known()) + '&show=1').content.decode()), [])       # (asked for of that one file: no link on its page asks it of another)

    def test_it_is_said_in_the_log_as_viewed_once_it_is_shown(self):
        for name, body in (('a.md', b'words'), ('a.csv', b'a,b\n1,2'), ('a.zip', zipped(x=b'1'))):
            f = self.put(name, body)
            with self.assertLogs(security.downloads, 'INFO') as said:
                self.level(f)
            self.assertEqual(said.output, [f'INFO:geneseeer.download:it viewed "{name}"'])
        f = self.put('a.png', picture())
        with self.assertNoLogs(security.downloads, 'INFO'):
            self.level(f), self.ask(f, 'thumb')
        with self.assertLogs(security.downloads, 'INFO') as said:
            self.ask(f, 'picture')
        self.assertEqual(said.output, ['INFO:geneseeer.download:it viewed "a.png"'])

    def test_kept_in_the_network_it_shows_nothing_outside_it(self):
        f = self.put('plan.md', b'the plan')
        self.set(f, 'public', inside=True)
        shown, page = self.level(f, REMOTE_ADDR=OUTSIDE)
        self.assertEqual((shown, 'the plan' in page, 'Available inside the network only.' in page, 'as=save' in page), ({'kind': 'away'}, False, True, False))
        self.assertIn('the plan', self.level(f)[1])

    def test_the_page_of_a_guarded_one_is_kept_by_no_browser(self):
        """Back would show it, words and all, to whoever uses the computer once its password is asked for again."""
        f = self.put('plan.md', b'the plan', folder=self.hr)
        says = lambda: self.client.get(paths.file_page(f, paths.Known()))['Cache-Control']
        self.assertEqual(says(), 'private, no-cache')
        for at, password, inside in (('password', 'open sesame', None), ('admins', '', None), ('public', '', True)):
            self.set(f, at, password, inside=inside)
            self.assertEqual(says(), 'private, no-store', at)
        self.set(f)
        Folder.objects.filter(pk=self.hr.pk).update(access='password', password=make_password('open sesame'))
        self.client.post(self.path(f), {'password': 'open sesame'})
        self.assertIn('the plan', self.level(f)[1])
        self.assertEqual(says(), 'private, no-store')                 # (a folder's password, given)
        self.assertEqual(self.client.get('/downloads/HR/')['Cache-Control'], 'private, no-cache')          # (a list shows nothing of what is in them)

    def test_one_whose_file_is_gone_says_so(self):
        for name, body in (('a.md', b'words'), ('a.zip', zipped(x=b'1')), ('a.pdf', b'%PDF-'), ('a.png', picture()), ('a.mp4', b'\0\0\0 ftyp'), ('a.docx', b'PK')):
            f = self.put(name, body)
            self.assertIn('as=save', self.level(f)[1], name)
            os.unlink(f.file.path)
            shown, page = self.level(f)
            self.assertEqual((shown['kind'], 'as=save' in page), ('gone', False), name)
            self.assertIn('The file is missing from the server', page)


class KindsTests(PreviewsBase):
    """A file with no picture to show is known by the icon of its kind (inventory/icons.py), which the ending of its
    name says; one of no kind known has the plain file."""

    def test_every_kind_has_an_icon_and_a_name_and_no_ending_is_of_two(self):
        self.assertEqual(set(icons.FILES), set(icons.KINDS))
        self.assertLessEqual(set(icons.FILES), set(icons.ICONS))
        self.assertNotIn('file', icons.FILES)             # (the plain file is what no kind has)
        endings = [e for said in icons.FILES.values() for e in said.split()]
        self.assertEqual(sorted(endings), sorted(set(endings)))
        self.assertEqual([e for e in endings if e != e.lower() or not e.isalnum()], [])
        self.assertLessEqual(previews.PICTURES, set(icons.FILES['image'].split()))            # (what is shown as a picture is one by its icon too)

    def test_a_kind_is_known_by_the_ending_of_the_name_alone(self):
        for name, icon, said in (('Setup.EXE', 'window', 'Program'), ('pack.tar.gz', 'archive', 'Archive'), ('macOS.dmg', 'disc', 'Disk image'), ('Budget 2026.xlsx', 'sheet', 'Spreadsheet'),
                                 ('Wi-Fi.mobileconfig', 'gear', 'Configuration'),           # (longer than an ending a name is split at, models.split_name: a configuration all the same)
                                 ('README', 'file', ''), ('.bashrc', 'file', ''), ('Report v1.2', 'file', ''), ('thing.zzz', 'file', ''), ('ends.', 'file', ''), ('', 'file', ''), (None, 'file', '')):
            self.assertEqual((icons.of_file(name), icons.kind_of(name)), (icon, said), name)

    def test_it_is_the_files_mark_wherever_files_are_listed(self):
        self.client.cookies[cookie('editing')] = '0'
        drawn = lambda icon: f'<span class="ico">{icons.svg(icon)}</span>'
        self.put('Setup.exe', b'MZ', folder=self.hr), self.put('thing.zzz', b'?', folder=self.hr), self.put('README', b'read me', folder=self.hr)
        listed = self.client.get('/downloads/HR/').content.decode()
        for name, mark in (('Setup.exe', drawn('window') + '<i>EXE</i>'), ('Handbook.pdf', drawn('doc') + '<i>PDF</i>'), ('thing.zzz', drawn('file') + '<i>ZZZ</i>'), ('README', drawn('file'))):
            self.assertRegex(listed, rf'<a class="filemark"[^>]*title="Open {re.escape(name)}"[^>]*>{re.escape(mark)}</a>', name)
        found = lambda q: next(r['mark'] for r in self.client.get(f'/api/search/?q={q}').json()['results'] if r['kind'] == 'file')
        self.assertEqual((found('setup'), found('readme')), (f'<span class="filemark">{icons.svg("window")}</span>', f'<span class="filemark">{icons.svg("file")}</span>'))
        self.put('run.cfg', b'hostname ap-1', device=self.ap1)
        self.assertEqual({x['filename']: x['icon'] for x in downloads.for_panel(self.ap1, self.it)['files']}, {'config.txt': 'doc', 'run.cfg': 'gear'})          # (in its panel on the map, which draws it: map.js)
        self.assertIn("${ui(f.icon || 'file')}</a>", (Path(downloads.__file__).parent / 'static/inventory/map.js').read_text())

    def test_where_nothing_of_a_file_can_be_shown_it_is_said_what_kind_it_is(self):
        level = lambda f: re.search(r'<section class="listing" id="results" data-swap>(.*?)</section>', self.client.get(paths.file_page(f, paths.Known())).content.decode(), re.S).group(1)
        self.client.cookies[cookie('editing')] = '0'
        for name, icon, ending, said in (('Setup.exe', 'window', '<i>EXE</i>', '<b>Program</b>'), ('macOS.dmg', 'disc', '<i>DMG</i>', '<b>Disk image</b>'), ('thing.zzz', 'file', '<i>ZZZ</i>', '<b>ZZZ</b> file'), ('README', 'file', '', '<b>File</b>')):
            page = level(self.put(name, b'\0\1\2'))
            self.assertIn(f'<span class="filemark huge"><span class="ico">{icons.svg(icon)}</span>{ending}</span>', page, name)
            self.assertIn(said, page, name)

    def test_what_a_zip_holds_is_listed_each_with_the_icon_of_its_kind(self):
        f = self.put('Pack.zip', zipped(**{'Plan.docx': b'x', 'Slides/Week 1.pptx': b'y', 'run': b'z'}))
        self.client.cookies[cookie('editing')] = '0'
        page = self.client.get(paths.file_page(f, paths.Known())).content.decode()
        for name, icon in (('Plan.docx', 'doc'), ('Week 1.pptx', 'slides'), ('run', 'file')):
            self.assertIn(f'<span class="filemark"><span class="ico">{icons.svg(icon)}</span></span><div>{name}', page, name)

    def test_the_design_reference_lists_every_kind(self):
        page = self.client.get('/design/').content.decode()
        for icon, name in icons.KINDS.items():
            self.assertIn(f'<li><span class="filemark"><span class="ico">{icons.svg(icon)}</span></span><span>{name}<small>.{icons.FILES[icon].split()[0]} ', page, name)
        self.assertIn('<span>Anything else</span>', page)


class SmallTests(PreviewsBase):
    """A picture's small copy in the place of its file's mark, wherever files are listed: for whoever may have the file."""

    def setUp(self):
        super().setUp()
        self.client.cookies[cookie('editing')] = '0'
        self.photo, self.plan = self.put('Gym.png', picture(), folder=self.hr), self.put('Plan.pdf', b'%PDF-', folder=self.hr)
        self.small = f'<img src="{self.path(self.photo)}?as=thumb&amp;v={self.photo.sha256[:8]}" alt="" loading="lazy" draggable="false">'

    def seen(self, at, **extra):
        return self.client.get(at, **extra).content.decode().count(self.small)

    def test_where_files_are_listed_a_picture_is_its_own_mark(self):
        self.assertEqual(self.seen('/downloads/HR/'), 1)
        self.assertEqual(self.seen('/downloads/HR/?file=Plan.pdf'), 1)                 # (beside another file open: in the panel)
        self.assertIn(self.small.replace(' draggable="false"', ''), next(r['mark'] for r in self.client.get('/api/search/?q=gym').json()['results'] if r['kind'] == 'file'))          # (nothing is carried from what the search finds)
        self.assertIn(f'{self.small}<span class="ico">{icons.svg("image")}</span><i>PNG</i></a>', self.client.get('/downloads/HR/').content.decode())         # (over the icon of its kind, which stands should it not come)
        self.client.force_login(self.it)
        for tie, at in (({'product': self.model}, f'/inventory/models/{self.model.pk}/'), ({'person': self.jane}, f'/people/{self.jane.pk}/')):
            f = self.put('Front.png', picture(), **tie)
            self.assertIn(f'src="{self.path(f)}?as=thumb&amp;v=', self.client.get(at).content.decode(), at)
        f = self.put('Port.png', picture(), device=self.ap1)
        self.assertEqual([x['thumb'] for x in downloads.for_panel(self.ap1, self.it)['files'] if x['filename'] == 'Port.png'], [f'{self.path(f)}?as=thumb&v={f.sha256[:8]}'])          # (in its panel on the map)

    def test_not_one_whose_password_is_still_to_be_given_nor_one_kept_away(self):
        self.set(self.photo, 'password', 'open sesame')
        self.assertEqual((self.seen('/downloads/HR/'), self.seen('/downloads/HR/?file=Plan.pdf')), (0, 0))
        self.client.post(self.path(self.photo), {'password': 'open sesame'})
        self.assertEqual((self.seen('/downloads/HR/'), self.seen('/downloads/HR/?file=Plan.pdf')), (1, 1))
        self.set(self.photo, 'public', inside=True)
        self.assertEqual((self.seen('/downloads/HR/', REMOTE_ADDR=OUTSIDE), self.seen('/downloads/HR/?file=Plan.pdf', REMOTE_ADDR=OUTSIDE), self.seen('/downloads/HR/')), (0, 0, 1))

    def test_withheld_it_is_withheld_everywhere_one_would_stand(self):
        of_model, of_person, of_device = self.put('Front.png', picture(), product=self.model), self.put('Badge.png', picture(), person=self.jane), self.put('Port.png', picture(), device=self.ap1)
        asked = lambda name: next(r['mark'] for r in self.client.get(f'/api/search/?q={name}', REMOTE_ADDR=self.at).json()['results'] if r['kind'] == 'file')
        page = lambda at: self.client.get(at, REMOTE_ADDR=self.at).content.decode()
        shown = lambda: [f'{self.path(f)}?as=thumb' in said for f, said in (
            (self.photo, asked('Gym')), (of_model, page(f'/inventory/models/{self.model.pk}/')), (of_person, page(f'/people/{self.jane.pk}/')), (of_device, page('/downloads/models/')),
            (of_device, str(self.client.get(f'/api/devices/{self.ap1.pk}/', REMOTE_ADDR=self.at).json()['files'])))]
        self.at = '127.0.0.1'
        self.assertEqual(shown(), [True] * 5)
        for f in (self.photo, of_model, of_person, of_device):
            self.set(f, 'password', 'open sesame')
        self.assertEqual(shown(), [False] * 5)
        for f in (self.photo, of_model, of_person, of_device):
            self.set(f, 'signed', inside=True)
        self.assertEqual(shown(), [True] * 5)
        self.at = OUTSIDE
        self.assertEqual(shown(), [False] * 5)

    def test_moved_to_a_stricter_folder_its_copies_follow_the_folder(self):
        self.assertEqual(self.ask(self.photo, 'thumb').status_code, 200)            # (made, and kept on the server)
        board = Folder.objects.create(name='Board', access='admins')
        self.assertTrue(self.save(self.it, '/downloads/HR/', **{f'f{self.photo.pk}-in': 'Board'})['ok'])
        self.photo.refresh_from_db()
        self.assertEqual(self.photo.folder, board)
        self.assertEqual((self.ask(self.photo, 'thumb').status_code, self.ask(self.photo, 'thumb')['Cache-Control']), (200, 'private, no-store'))
        self.client.force_login(self.viewer)
        self.assertEqual([self.ask(self.photo, how).status_code for how in ('thumb', 'picture', 'view', '')], [404] * 4)

    def test_in_a_folder_opened_by_its_link(self):
        Folder.objects.filter(pk=self.hr.pk).update(access='password', password=make_password('open sesame'))
        self.outsider()
        self.assertEqual(self.seen('/downloads/HR/'), 0)
        self.client.post('/downloads/HR/', {'password': 'open sesame'})
        self.assertEqual(self.seen('/downloads/HR/'), 1)
        self.assertEqual(self.ask(self.photo, 'thumb')['Content-Type'], 'image/webp')
        self.set(self.photo, 'password', 'a word of its own')
        self.assertEqual(self.seen('/downloads/HR/'), 0)

    def test_one_that_was_no_picture_keeps_its_mark_and_is_not_asked_for_again(self):
        f = self.put('Page.png', b'<html>')
        self.assertIn('Page.png?as=thumb', self.client.get('/downloads/').content.decode())
        self.assertEqual(self.ask(f, 'thumb').status_code, 404)
        self.assertNotIn('Page.png?as=thumb', self.client.get('/downloads/').content.decode())

    def test_a_see_through_one_hides_what_is_under_it(self):
        out = io.BytesIO()
        Image.new('RGBA', (90, 60), (30, 90, 200, 40)).save(out, 'PNG')
        f = self.put('Logo.png', out.getvalue())
        bands = lambda how: Image.open(io.BytesIO(self.ask(f, how).content)).getbands()
        self.assertEqual((bands('thumb'), bands('picture')), (('R', 'G', 'B'), ('R', 'G', 'B', 'A')))


class CardsTests(PreviewsBase):
    """What is open in Downloads as cards (?view=cards), each file under its picture: the same folders and files as its list."""

    def setUp(self):
        super().setUp()
        self.client.cookies[cookie('editing')] = '0'
        self.photo, self.plan = self.put('Gym.png', picture(), folder=self.hr), self.put('Plan.pdf', b'%PDF-', folder=self.hr)

    def cards(self, at, **extra):
        page = self.client.get(at, **extra)
        self.assertEqual((page.status_code, page.context['view']), (200, 'cards'))
        return re.findall(r'<article class="model[^"]*".*?</article>', page.content.decode().partition('id="results"')[2], re.S)

    def test_they_are_the_folders_then_the_files_of_the_list_in_its_order(self):
        Folder.objects.create(name='Forms', parent=self.hr)
        named = lambda cards: [re.search(r'title="Open ([^"]+)"', card)[1] for card in cards]
        self.assertEqual(named(self.cards('/downloads/HR/?view=cards')), ['Forms', 'Gym.png', 'Handbook.pdf', 'Plan.pdf'])
        self.assertEqual(named(self.cards('/downloads/HR/?view=cards&sort=-name')), ['Forms', 'Plan.pdf', 'Handbook.pdf', 'Gym.png'])
        self.assertNotIn('<table', self.client.get('/downloads/HR/?view=cards').content.decode())
        self.assertNotIn('<article', self.client.get('/downloads/HR/').content.decode())             # (a list, unless cards are asked for)
        self.assertEqual(self.client.get('/downloads/HR/?view=other').context['view'], 'list')

    def test_a_card_has_its_picture_or_its_icon_and_its_download(self):
        self.plan.tags.create(name='Forms', color='#1f6feb')
        gym, _, plan = self.cards('/downloads/HR/?view=cards')
        self.assertIn(f'<img src="{self.path(self.photo)}?as=thumb&amp;v={self.photo.sha256[:8]}"', gym)
        self.assertNotIn('<img', plan)
        self.assertIn(f'<span class="filemark"><span class="ico">{icons.svg("doc")}</span><i>PDF</i></span>', plan)          # (its ending under its icon: a card has the room)
        self.assertIn(f'href="{self.path(self.plan)}?as=save"', plan)
        self.assertRegex(plan, r'<span class="tagdot"[^>]*></span>Forms</span>')
        self.set(self.plan, 'password', 'open sesame')
        plan = self.cards('/downloads/HR/?view=cards')[2]
        self.assertIn('<span>Password</span>', plan)
        self.assertNotIn('as=save', plan)                # (asked for on its own level, where the card leads)

    def test_the_choice_goes_along_to_a_folder_a_file_and_back_up(self):
        Folder.objects.create(name='Forms', parent=self.hr)
        page = self.client.get('/downloads/HR/?view=cards').content.decode()
        self.assertIn('href="/downloads/HR/Forms/?view=cards"', page)
        self.assertIn('href="/downloads/HR/?file=Gym.png&amp;view=cards"', page)
        self.assertIn('<a class="layer" href="/downloads/?view=cards"', page)
        level = self.client.get('/downloads/HR/?file=Gym.png&view=cards').content.decode()
        up, beside = re.search(r'<a class="layer" href="([^"]*)"[^>]*title="Back to HR"', level)[1], re.search(r'href="([^"]*file=Plan.pdf[^"]*)"', level)[1]
        self.assertEqual(up, '/downloads/HR/?view=cards')
        self.assertIn('view=cards', beside)
        for at in re.findall(r'href="((?:/downloads/|\?)[^"]*)"', self.client.get('/downloads/HR/').content.decode()):           # (and a list's links say nothing of it, but for the switch)
            self.assertTrue('view=' not in at or at == '?view=cards', at)

    def test_edited_a_card_keeps_its_shape_and_changes_only_what_is_typed_in_it(self):
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        self.plan.notes = 'The fire plan.'
        self.plan.save()
        self.set(self.plan, 'signed')
        forms = Folder.objects.create(name='Forms', parent=self.hr)
        folder, gym, _, plan = self.cards('/downloads/HR/?view=cards')
        self.assertIn('data-drop="HR / Forms"', folder)
        self.assertIn(f'data-carry="o{forms.pk}-in"', folder)
        self.assertIn(f'data-carry="f{self.photo.pk}-in"', gym)
        self.assertIn('aria-label="Open Gym.png"', gym)             # (its name is a box: its picture opens it, for the keyboard too)
        self.assertEqual(re.findall(rf'name="f{self.plan.pk}-([a-z]+)"', plan), ['name', 'in', 'remove'])
        said = self.client.post('/downloads/HR/?view=cards', {f'f{self.plan.pk}-name': 'Fire plan', f'f{self.plan.pk}-in': 'HR / Forms', 'open': '/downloads/HR/?view=cards'}, headers=FETCH).json()
        self.assertTrue(said['ok'], said)
        self.plan.refresh_from_db()
        self.assertEqual((self.plan.filename, self.plan.folder, self.plan.notes, self.plan.access), ('Fire plan.pdf', forms, 'The fire plan.', 'signed'))

    def test_a_models_files_stand_apart_from_its_devices_own(self):
        self.client.force_login(self.it)
        self.put('Driver.zip', b'PK', product=self.model)
        self.put('Config.txt', b'hostname ap1', device=self.ap1)
        page = self.client.get('/downloads/models/?view=cards').content.decode()
        self.assertEqual(re.findall(r'<section class="kind"><h3>(.*?)</h3>', page), ['For every device of a model', 'Each device&#x27;s own'])
        self.assertEqual(page.count('<section class="kind">'), page.partition('id="results"')[2].count('</section>') - 1)          # (each closed)
        self.assertRegex(self.cards('/downloads/models/?view=cards')[-1], r'class="ref ref-device"')


class StepsTests(PreviewsBase):
    """From a file open in Downloads to the one before it and the one after, in the order of the list it was opened from."""

    def steps(self, at, **extra):
        nav = re.search(r'<nav class="steps".*?</nav>', self.client.get(at, **extra).content.decode(), re.S)
        return [(re.search(r'data-set="file=([^"]*)"', a) or [None, None])[1] for a in re.findall(r'<a .*?</a>', nav[0], re.S)] if nav else None

    def test_they_go_in_the_order_the_list_had_and_stop_at_its_ends(self):
        self.put('Gym.png', b'a' * 50, folder=self.hr)
        self.put('Annual plan.pdf', b'a' * 500, folder=self.hr)
        self.assertEqual(self.steps('/downloads/HR/?file=Annual plan.pdf'), [None, 'Gym.png'])
        self.assertEqual(self.steps('/downloads/HR/?file=Gym.png'), ['Annual plan.pdf', 'Handbook.pdf'])
        self.assertEqual(self.steps('/downloads/HR/?file=Handbook.pdf'), ['Gym.png', None])
        self.assertEqual(self.steps('/downloads/HR/?file=Gym.png&sort=size'), ['Handbook.pdf', 'Annual plan.pdf'])
        self.assertEqual(self.steps('/downloads/HR/?file=Gym.png&sort=-size'), ['Annual plan.pdf', 'Handbook.pdf'])
        page = self.client.get('/downloads/HR/?sort=-size&view=cards').content.decode()
        self.assertIn('href="/downloads/HR/?file=Gym.png&amp;sort=-size&amp;view=cards"', page)               # (opened from a list in that order)
        level = self.client.get('/downloads/HR/?file=Gym.png&sort=-size').content.decode()
        self.assertEqual(re.findall(r'data-set="file=([^"]+)"', level.partition('id="footing"')[2].partition('id="stage"')[0]), ['Annual plan.pdf', 'Gym.png', 'Handbook.pdf'])        # (and listed so in the panel)
        self.assertRegex(level, r'<a class="layer" href="/downloads/HR/\?sort=-size"[^>]*title="Back to HR"')

    def test_a_file_alone_where_it_is_has_none(self):
        self.assertIsNone(self.steps('/downloads/HR/?file=Handbook.pdf'))
        self.client.force_login(self.it)
        self.assertIsNone(self.steps(paths.file_page(self.firmware, paths.Known())))

    def test_none_of_them_is_one_the_login_may_not_have(self):
        secret = self.put('Payroll.xlsx', b'x', folder=self.hr)
        self.set(secret, 'admins')
        self.assertEqual(self.steps('/downloads/HR/?file=Handbook.pdf'), [None, 'Payroll.xlsx'])
        self.client.force_login(self.viewer)
        self.assertIsNone(self.steps('/downloads/HR/?file=Handbook.pdf'))
        self.assertNotIn('Payroll', self.client.get('/downloads/HR/?file=Handbook.pdf').content.decode())

    def test_a_password_given_leads_back_to_the_file_as_it_was_looked_at(self):
        f = self.put('Gym.png', picture(), folder=self.hr)
        self.set(f, 'password', 'open sesame')
        level = self.client.get('/downloads/HR/?file=Gym.png&sort=-size&view=cards').content.decode()
        to = re.search(r'formaction="([^"]*)"', level)[1].replace('&amp;', '&')
        self.assertEqual(to, '/downloads/HR/Gym.png?as=page&sort=-size&view=cards')
        self.assertRedirects(self.client.post(to, {'password': 'open sesame'}), '/downloads/HR/?file=Gym.png&sort=-size&view=cards', status_code=303)
