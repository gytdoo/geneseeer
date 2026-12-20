"""Settings → Appearance: a copy's own name, logo and colors, kept with its data and not in the program."""
import io
import os
import re

from django.core.files.uploadedfile import SimpleUploadedFile
from django.template.loader import render_to_string
from PIL import Image

from config import hosting
from inventory import access, appearance
from .base import Base, picture


def logo(size=(900, 600), color=(180, 30, 30, 255), margin=100):
    """A logo as an upload: a block of color with an empty margin around it."""
    whole = Image.new('RGBA', size, (0, 0, 0, 0))
    whole.paste(Image.new('RGBA', (size[0] - 2 * margin, size[1] - 2 * margin), color), (margin, margin))
    out = io.BytesIO()
    whole.save(out, 'PNG')
    return SimpleUploadedFile('logo.png', out.getvalue(), content_type='image/png')


class AppearanceTests(Base):
    url = '/settings/appearance/'

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def save(self, **fields):
        r = self.client.post(self.url, fields, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def test_it_is_geneseeer_in_green_and_gold_until_told_otherwise(self):
        page = self.client.get('/').content.decode()
        self.assertIn('<title>Map – Geneseeer</title>', page)
        self.assertIn('<span class="wordmark">Geneseeer</span>', page)
        self.assertNotIn('<style>:root', page)                       # the stylesheet's own colors, with nothing laid over them
        self.assertEqual((appearance.MAIN, appearance.HIGHLIGHT), ('#047857', '#d9a521'))
        self.assertEqual((appearance.css(), appearance.palette()), ('', {'bar': '#034e39', 'highlight': '#d9a521'}))
        self.assertContains(self.client.get(self.url), 'Built-in mark')
        mark = self.client.get(appearance.logo_address())
        self.assertEqual((mark.status_code, mark['Content-Type'], '#034e39' in mark.content.decode()), (200, 'image/svg+xml', True))

    def test_a_copy_that_chose_the_colors_the_program_comes_with_looks_as_it_did_when_they_were_its_own(self):
        """Those two were a copy's own choice before they were the program's. A copy that saved them, and one that saved
        nothing, are drawn exactly as a copy that chose them was: the stylesheet is written in what a page lays over it
        for a pair that is chosen (shades), and the mark's dark is worked out from them alike. Only Reset colors is
        gone: there is nothing to put back."""
        from unittest import mock
        from .test_design import Tokens
        with mock.patch.multiple(appearance, MAIN='', HIGHLIGHT=''):          # (as for any pair a copy chooses)
            chosen = appearance.shades('#047857', '#d9a521')
            hosting.save({'color_main': '#047857', 'color_highlight': '#d9a521'})
            then = appearance.palette()
        self.assertEqual(chosen, {'--main': '#047857', '--highlight': '#d9a521', '--on-highlight': '#192128'})
        written = Tokens()
        self.assertEqual({name: written.color(name) for name in chosen}, chosen)
        self.assertEqual((appearance.css(), appearance.palette()), ('', then))
        self.assertNotIn('<style>:root', self.client.get('/').content.decode())
        self.assertNotContains(self.client.get(self.url), 'name="colors-reset"')
        # A copy with colors of its own is told they are changed, and can put the program's back.
        self.save(color_main='#1d4ed8', color_highlight='#f59e0b')
        self.assertContains(self.client.get(self.url), 'name="colors-reset"')
        self.save(**{'colors-reset': 'on'})
        self.assertEqual(((saved := hosting.load())['color_main'], saved['color_highlight'], appearance.css()), ('#047857', '#d9a521', ''))
        self.assertNotContains(self.client.get(self.url), 'name="colors-reset"')

    def test_a_name_of_its_own_is_on_every_page_and_before_logging_in(self):
        self.assertIn('Changed: Name.', self.save(site_name='  Lincoln   High  '))
        self.assertEqual(hosting.load()['site_name'], 'Lincoln High')
        for path, title in (('/', 'Map – Lincoln High'), ('/settings/buildings/', 'Buildings – Settings – Lincoln High'), ('/people/', 'People – Lincoln High')):
            self.assertContains(self.client.get(path), f'<title>{title}</title>', html=True)
        self.assertContains(self.client.get('/'), '<span class="wordmark">Lincoln High</span>')
        # A long one is given whole. (The bar's script sets it smaller to fit, and past a point on two lines: that is
        # looked at in a browser, by testing/crawl.py at every width.)
        self.save(site_name='Lincoln Unified School District')
        self.assertContains(self.client.get('/'), '<span class="wordmark">Lincoln Unified School District</span>')
        self.save(site_name='Lincoln Community Unit School Dist. 12')
        self.assertContains(self.client.get('/'), '<span class="wordmark">Lincoln Community Unit School Dist. 12</span>')
        self.save(site_name='Lincoln High')
        self.client.logout()
        self.assertContains(self.client.get('/accounts/login/'), '<span class="wordmark">Lincoln High</span>')
        self.assertNotContains(self.client.get('/accounts/login/'), 'Geneseeer')
        # Emptied, it is Geneseeer again; what is typed is shown as text, whatever it is.
        self.client.force_login(self.it)
        self.save(site_name='<b>Map</b>')
        self.assertContains(self.client.get('/'), '&lt;b&gt;Map&lt;/b&gt;')
        self.save(site_name='')
        self.assertEqual(hosting.load()['site_name'], 'Geneseeer')
        self.assertIn('up to 40 characters', self.save(site_name='x' * 41))

    def test_colors_are_worked_out_from_the_two_picked_and_kept_readable(self):
        self.assertIn('Changed: Main color, Highlight color.', self.save(color_main='#1d4ed8', color_highlight='#f59e0b'))
        page = self.client.get('/').content.decode()
        self.assertIn('--main:#1d4ed8', page)
        self.assertIn('--highlight:#f59e0b', page)
        # The page says only the two colors: every tint is mixed from them by the stylesheet (tokens.css; test_design
        # holds those mixes to what can be read).
        self.assertEqual(set(appearance.shades('#1d4ed8', '#f59e0b')), {'--main', '--highlight', '--on-highlight'})
        # A main color too pale for white writing is darkened until it can be read; the highlight keeps writing on it readable.
        for main in ('#ffe066', '#ffffff', '#7dd3fc', '#000000', '#ff0000'):
            for highlight in ('#111827', '#fde047', '#ffffff', '#7c3aed'):
                made = appearance.shades(main, highlight)
                self.assertGreaterEqual(appearance.contrast(made['--main'], '#ffffff'), 4.5, main)
                self.assertGreaterEqual(appearance.contrast(made['--on-highlight'], highlight), 4.5, highlight)
            # What is drawn outside the pages (a PDF's bar, the mark, the tray icon) takes the same color, darker still.
            hosting.save({'color_main': main})
            self.assertGreaterEqual(appearance.contrast(appearance.palette()['bar'], '#ffffff'), 7, main)
        self.assertEqual(appearance.shades('#111827', '#111827')['--on-highlight'], '#ffffff')
        # The PDF takes the color too; and both go back to how they came.
        self.assertEqual(self.client.get('/inventory/?export=pdf').status_code, 200)
        self.assertContains(self.client.get(self.url), 'name="colors-reset"')
        self.save(**{'colors-reset': 'on'})
        self.assertEqual((appearance.css(), hosting.load()['color_main']), ('', appearance.MAIN))
        self.assertIn('must be a color', self.save(color_main='red'))

    def test_a_page_asks_for_the_dark_values_as_this_browser_chose(self):
        """Every page holds the dark values (dark.css) under a condition: the system's own, until this browser
        chooses a theme (a cookie of this copy's, as Edit is); then always, or never. On a screen only: paper stays
        light. The condition is told the same to the stylesheet and to the browser itself."""
        auto, always, never = 'screen and (prefers-color-scheme: dark)', 'screen', 'not all'
        self.assertEqual(access.THEMES, {'': (auto, 'light dark'), 'light': (never, 'light'), 'dark': (always, 'dark')})
        asked = lambda page: re.findall(r'<link rel="stylesheet" href="/static/ui/dark\.css\?v=[0-9a-f]{10}" media="([^"]*)" data-theme>', page)
        told = lambda page: re.findall(r'<meta name="color-scheme" content="([^"]*)">', page)
        page = self.client.get('/inventory/').content.decode()
        self.assertEqual((asked(page), told(page)), ([auto], ['light dark']))
        self.assertLess(page.index('ui/tokens.css'), page.index('ui/dark.css'))            # (the same names: the later sheet is the one that holds)
        self.assertNotIn('<style', page.split('</head>')[0])                               # (the program's own colors: the two sheets say them)
        for chosen, when, scheme in (('dark', always, 'dark'), ('light', never, 'light'), ('', auto, 'light dark'), ('night', auto, 'light dark'), ('"><b>', auto, 'light dark')):
            self.client.cookies[access.cookie_name('theme')] = chosen
            page = self.client.get('/people/').content.decode()
            self.assertEqual((asked(page), told(page)), ([when], [scheme]), chosen)
            self.assertNotIn('<b>"', page.split('</head>')[0])
        # The cookie is this copy's: another copy's on the same machine, or one of the same name without the prefix, is not heard.
        del self.client.cookies[access.cookie_name('theme')]
        self.client.cookies['theme'] = 'dark'
        self.assertEqual(asked(self.client.get('/').content.decode()), [auto])
        del self.client.cookies['theme']
        # A copy with colors of its own says them for the night too, after the day's and under the same condition:
        # the main color lifted from the dark until it is seen there, and as writing; the highlight where it differs.
        self.save(color_main='#1b2a5c', color_highlight='#111827')
        self.client.cookies[access.cookie_name('theme')] = 'dark'
        head = self.client.get('/').content.decode().split('</head>')[0]
        night = appearance.night('#1b2a5c', '#111827')
        self.assertEqual(set(night), {'--main', '--main-ink', '--highlight', '--on-highlight'})
        self.assertNotEqual((night['--main'], night['--highlight']), ('#1b2a5c', '#111827'))
        self.assertIn('<style>:root,::backdrop{--main:#1b2a5c;--highlight:#111827;--on-highlight:#ffffff}</style>', head)
        by_night = '<style media="screen" data-theme>:root,::backdrop{' + ';'.join(f'{name}:{color}' for name, color in night.items()) + '}</style>'
        self.assertIn(by_night, head)
        self.assertLess(head.index('<style>:root'), head.index('ui/dark.css'))
        self.assertLess(head.index('ui/dark.css'), head.index(by_night))
        # Only what was chosen is said: a copy that changed its main color alone leaves the highlight to the sheets.
        self.save(color_main='#1b2a5c', color_highlight=appearance.HIGHLIGHT)
        self.assertEqual(appearance.css(dark=True), ':root,::backdrop{--main:%s;--main-ink:%s}' % (night['--main'], night['--main-ink']))
        # Before logging in it is the same (the login page, and what says that something went wrong, whose page is
        # drawn with no request to ask: as the system has it).
        self.client.logout()
        self.client.cookies[access.cookie_name('theme')] = 'dark'
        door = self.client.get('/login/').content.decode()
        self.assertEqual((asked(door), told(door)), ([always], ['dark']))
        self.assertIn('<style media="screen" data-theme>', door)
        for fault in ('400.html', '500.html'):
            page = render_to_string(fault)
            self.assertEqual((asked(page), told(page)), ([auto], ['light dark']), fault)
            self.assertIn(f'<style media="{auto}" data-theme>', page)

    def test_the_theme_is_chosen_in_the_menu_under_the_logins_name(self):
        """Auto, Light or Dark, the one this browser has marked: a login's menu has it, and a guest's. Each choice
        holds what the head is told for it, the same words the server uses, so that choosing changes the page it is
        done on as the next page will come; and the script keeps it under the name the server reads."""
        choices = lambda page: re.findall(r'<label title="([^"]*)"><input type="radio" name="theme" form="" value="([^"]*)" data-media="([^"]*)" data-scheme="([^"]*)"( checked)?>(\w+)</label>', page)
        expected = lambda now: [(about, value, *access.THEMES[value], ' checked' if value == now else '', said) for value, said, about in access.THEME_NAMES]
        self.assertEqual([said for _, said, _ in access.THEME_NAMES], ['Auto', 'Light', 'Dark'])
        self.assertEqual({value for value, _, _ in access.THEME_NAMES}, set(access.THEMES))
        page = self.client.get('/people/').content.decode()
        self.assertEqual(choices(page), expected(''))
        self.assertIn('<div class="choice"><span>', page)
        self.assertIn('<div class="viewswitch" role="radiogroup" aria-label="Theme">', page)
        for chosen in ('dark', 'light', 'nonsense'):
            self.client.cookies[access.cookie_name('theme')] = chosen
            self.assertEqual(choices(self.client.get('/people/').content.decode()), expected(chosen if chosen in access.THEMES else ''), chosen)
        # Kept by the browser, not with the login: another login through this browser finds it as it was left.
        self.client.cookies[access.cookie_name('theme')] = 'dark'
        self.client.force_login(self.viewer)
        self.assertEqual(choices(self.client.get('/', follow=True).content.decode()), expected('dark'))
        # The login page, which has no menu, has no switch (it follows the browser all the same: the test above).
        self.client.logout()
        self.assertEqual(choices(self.client.get('/accounts/login/').content.decode()), [])
        # A guest's menu has it too.
        access.set_guest(True)
        self.client.post('/accounts/login/', {'guest': '1'})
        page = self.client.get('/', follow=True).content.decode()
        self.assertIn('You are browsing as a <b>guest</b>.', page)
        self.assertEqual(choices(page), expected(''))
        with open(os.path.join(os.path.dirname(appearance.__file__), 'static', 'ui', 'ui.js')) as script:
            script = script.read()
        self.assertIn("setCookie('theme', box.value, box.value ? 31536000 : 0);", script)
        self.assertIn("document.querySelectorAll('[data-theme]').forEach((sheet) => { sheet.media = box.dataset.media; });", script)
        self.assertIn("document.querySelector('meta[name=color-scheme]')?.setAttribute('content', box.dataset.scheme);", script)

    def test_a_logo_is_never_written_over_where_it_stands_since_backups_share_it(self):
        """Backups hold the logo by a hard link to the same file. The same logo saved again leaves that file as it is;
        one that is not what its name says (a write cut short) is replaced by a new file moved into place, so the
        copies that share the old one keep it whole."""
        kept = appearance.keep_logo(logo())
        path = hosting.DATA / 'media' / kept
        held = path.with_name('held-by-a-backup.png')
        os.link(path, held)
        before = (path.stat().st_ino, path.stat().st_mtime_ns)
        self.assertEqual(appearance.keep_logo(logo()), kept)
        self.assertEqual((path.stat().st_ino, path.stat().st_mtime_ns), before)
        whole = path.read_bytes()
        path.write_bytes(whole[:40])                    # (its backups' copy cut short with it: they are one file)
        held.unlink()
        os.link(path, held)
        self.assertEqual(appearance.keep_logo(logo()), kept)
        self.assertEqual((path.read_bytes(), held.read_bytes()), (whole, whole[:40]))
        self.assertNotEqual(path.stat().st_ino, held.stat().st_ino)
        self.assertEqual([f.name for f in path.parent.iterdir() if f.name.startswith('.')], [])

    def test_a_logo_of_its_own_is_kept_with_the_data_and_shown_before_logging_in(self):
        self.assertIn('Changed: Logo.', self.save(logo=logo()))
        kept = hosting.load()['logo']
        file = appearance.logo_file()
        self.assertRegex(kept, r'^brand/logo-[0-9a-f]{12}\.png$')
        self.assertEqual(file, hosting.DATA / 'media' / kept)
        with Image.open(file) as held:
            self.assertEqual((held.format, held.size, held.mode), ('PNG', (512, 293), 'RGBA'))      # its margin trimmed off, no larger than it need be
        self.assertContains(self.client.get('/'), f'<span class="mark"><img src="/brand/{file.name}" alt=""></span>')
        self.assertContains(self.client.get(self.url), 'Uploaded logo')
        self.client.logout()
        self.assertContains(self.client.get('/accounts/login/'), f'href="/brand/{file.name}"')
        got = self.client.get(f'/brand/{file.name}')
        self.assertEqual((got.status_code, got['Content-Type'], got['Cache-Control'], got.content), (200, 'image/png', 'public, max-age=31536000, immutable', file.read_bytes()))
        # Nothing else is to be had there: no other file, by any way of asking.
        (hosting.DATA / 'media' / 'brand' / 'logo-0123456789ab.png').write_bytes(file.read_bytes())
        for other in ('logo-0123456789ab.png', '..%2F..%2Fsecret_key', 'mark.svg', 'hosting.json'):
            self.assertEqual(self.client.get(f'/brand/{other}').status_code, 404, other)
        # Replaced, the old picture goes (and the stray with it); taken off, the mark is back.
        self.client.force_login(self.it)
        self.save(logo=logo(color=(20, 60, 200, 255)))
        self.assertEqual([f.name for f in (hosting.DATA / 'media' / 'brand').iterdir()], [appearance.logo_file().name])
        self.assertNotEqual(appearance.logo_file().name, file.name)
        self.save(**{'logo-remove': 'on'})
        self.assertEqual((hosting.load()['logo'], appearance.logo_file(), list((hosting.DATA / 'media' / 'brand').iterdir())), ('', None, []))
        self.assertContains(self.client.get('/'), '<span class="mark"><svg')

    def test_a_logo_the_dark_would_lose_stands_on_a_light_plate_there(self):
        """A logo is shown in its own colors. One made for white paper (dark, on a clear ground) would be hard to make
        out on a dark bar, so the page says it is "plated" and the stylesheet lays the plate a model's picture has
        there behind it, which is nothing by day. What tells: a clear ground, most of what is drawn so near black that a
        dark surface swallows it, and most of its outline too."""
        from PIL import ImageDraw

        def drawn(*shapes, size=(400, 400), ground=(0, 0, 0, 0), ending='PNG'):
            whole = Image.new('RGBA', size, ground)
            pen = ImageDraw.Draw(whole)
            for how, box, color in shapes:
                getattr(pen, how)(box, fill=color)
            out = io.BytesIO()
            (whole if ending == 'PNG' else whole.convert('RGB')).save(out, ending)
            return SimpleUploadedFile(f'logo.{ending.lower()}', out.getvalue())
        navy, gold, white, red = (22, 40, 94, 255), (245, 180, 40, 255), (255, 255, 255, 255), (229, 57, 53, 255)
        whole, inner, heart = (0, 0, 399, 399), (30, 30, 369, 369), (150, 150, 249, 249)
        name = [('rectangle', (20 + 60 * n, 100, 26 + 60 * n, 300), navy) for n in range(6)]          # (thin upright strokes, as writing is)
        for said, logo_, plated in (
                ('a dark crest on a clear ground', drawn(('ellipse', whole, navy)), True),
                ('...with a little light in it', drawn(('ellipse', whole, navy), ('ellipse', heart, gold)), True),
                ('a name in thin dark strokes', drawn(*name), True),
                ('a dark crest with a light edge', drawn(('ellipse', whole, gold), ('ellipse', inner, navy)), False),
                ('a light crest with a dark edge', drawn(('ellipse', whole, navy), ('ellipse', inner, gold)), False),
                ('a bright one', drawn(('ellipse', whole, red)), False),
                ('a deep color, quieter there and still made out', drawn(('ellipse', whole, (130, 30, 30, 255))), False),
                ('a white one, made for a dark bar', drawn(('ellipse', whole, white)), False),
                ('a dark one on its own white ground', drawn(('ellipse', whole, navy), ground=white, ending='JPEG'), False),
                ('a dark block with no ground at all', drawn(('rectangle', whole, navy)), False)):
            self.assertIn('Logo.', self.save(logo=logo_), said)
            self.assertEqual(appearance.logo_plated(), plated, said)
            bar = self.client.get('/').content.decode()
            self.assertIn(f'<span class="mark{" plated" if plated else ""}"><img src="/brand/{appearance.logo_file().name}" alt=""></span>', bar, said)
        # Before logging in too, and on the page that says something went wrong; the mark that comes with the program
        # takes the page's own colors, and is never plated.
        self.save(logo=drawn(('ellipse', whole, navy)))
        self.assertIn('<span class="mark plated">', render_to_string('500.html'))
        self.client.logout()
        self.assertContains(self.client.get('/accounts/login/'), '<span class="mark plated"><img')
        self.client.force_login(self.it)
        self.save(**{'logo-remove': 'on'})
        self.assertFalse(appearance.logo_plated())
        self.assertContains(self.client.get('/'), '<span class="mark"><svg')
        # A file there that is no picture is shown as it stands (the browser's business), not asked about twice.
        (hosting.DATA / 'media' / 'brand').mkdir(parents=True, exist_ok=True)
        (hosting.DATA / 'media' / 'brand' / 'logo-0123456789ab.png').write_bytes(b'not a picture')
        hosting.save({'logo': 'brand/logo-0123456789ab.png'})
        self.assertFalse(appearance.logo_plated())
        self.assertContains(self.client.get('/'), '<span class="mark"><img src="/brand/logo-0123456789ab.png"')
        # The plate is the one name a dark page fills in: by day it is nothing, so a light page is as it was.
        with open(os.path.join(os.path.dirname(appearance.__file__), 'static', 'ui', 'core.css')) as sheet:
            self.assertIn('.mark.plated { border-radius: var(--r-1); background-color: var(--plate); box-shadow: 0 0 0 var(--s-0) var(--plate); }', sheet.read())

    def test_the_logo_in_use_sent_again_is_said_and_one_gone_from_the_data_folder_is_put_back(self):
        """A save that sends the very picture in use says so, rather than that there was nothing to save; and where that
        picture had gone from the data folder (the mark shown instead), it is put back, and the save says the logo
        changed, as it has on every page."""
        self.assertIn('Changed: Logo.', self.save(logo=logo()))
        self.assertEqual(self.save(logo=logo()), 'Saved. That logo is already in use.')
        appearance.logo_file().unlink()
        self.assertContains(self.client.get('/'), '<span class="mark"><svg')
        self.assertEqual(self.save(logo=logo()), 'Saved. Changed: Logo.')
        self.assertContains(self.client.get('/'), f'<span class="mark"><img src="/brand/{appearance.logo_file().name}" alt=""></span>')

    def test_what_is_not_a_picture_is_no_logo(self):
        for name, content in (('logo.svg', b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'), ('logo.png', b'not a picture at all')):
            self.assertIn('not a supported image', self.save(logo=SimpleUploadedFile(name, content)))
        clear = io.BytesIO()
        Image.new('RGBA', (40, 40), (0, 0, 0, 0)).save(clear, 'PNG')
        self.assertIn('entirely transparent', self.save(logo=SimpleUploadedFile('logo.png', clear.getvalue())))
        self.assertEqual(hosting.load()['logo'], '')
        # A logo by any other name is not one: only what was uploaded here.
        for wrong in ('brand/../../secret_key', '/etc/passwd', 'brand/logo.png', 'models/logo-0123456789ab.png'):
            with self.assertRaises(ValueError):
                hosting.clean({**hosting.load(), 'logo': wrong})
        # One that has gone missing from the data folder falls back to the mark instead of a broken picture.
        self.save(logo=logo())
        appearance.logo_file().unlink()
        self.assertContains(self.client.get('/'), '<span class="mark"><svg')

    def test_each_kind_of_cable_can_be_given_a_color(self):
        usual = {key: color for key, _, color, *_ in appearance.cables.KINDS}
        self.assertIn('Changed: Cable colors.', self.save(**{'cable-phone': '#AA0000', 'cable-network': usual['network']}))
        self.assertEqual(hosting.load()['cable_colors'], {'phone': '#aa0000'})                 # (one left as it comes is not a choice)
        told = {key: color for key, _, color, *_ in self.client.get('/').context['config']['cables']}
        self.assertEqual((told['phone'], told['network'], told['hdmi']), ('#aa0000', usual['network'], usual['hdmi']))
        self.assertContains(self.client.get(self.url), 'name="cable-phone" value="#aa0000"')
        self.assertIn('must each be a color', self.save(**{'cable-hdmi': 'purple'}))
        self.save(**{'cable-hdmi': '#123456'})
        self.assertEqual(hosting.load()['cable_colors'], {'hdmi': '#123456', 'phone': '#aa0000'})
        self.save(**{'cables-reset': 'on'})
        self.assertEqual((hosting.load()['cable_colors'], [c[2] for c in appearance.cable_kinds()]), ({}, list(usual.values())))

    def test_a_dark_page_draws_each_kind_of_cable_lighter(self):
        """The colors of the kinds of cable were chosen for a light floor: on a dark one a thin line of most of them
        would be lost. The map's page says, for a dark page only, each kind's color made lighter (its hue kept) for
        what the map marks with the kind; a line's color by day is written on the line, and is what paper gets."""
        floor = '#0c0e0f'               # (the dark map where nothing is drawn, before a little of the main color is mixed in: dark.css)
        usual = {key: color for key, _, color, *_ in appearance.cables.KINDS}
        self.assertLess(min(appearance.contrast(color, floor) for color in usual.values()), 2.5)           # (why: the darkest of them by day)
        rules = dict(re.findall(r'\.c-([a-z]+)\{stroke:(#[0-9a-f]{6})\}', appearance.cables_by_night()))
        self.assertEqual(list(rules), list(usual))
        hue = lambda color: (lambda r, g, b: 'red' if r > g and r > b else 'green' if g > b else 'blue')(*appearance.parts(color))
        for key, color in rules.items():
            self.assertGreaterEqual(appearance.contrast(color, floor), 4.5, key)
            self.assertEqual(hue(color), hue(usual[key]), key)
        self.assertEqual(appearance.lifted('#e5e7eb', appearance.LINE), '#e5e7eb')                           # (one light enough is left as it is)
        # In the page: under the condition the rest of the dark values are asked for under, and marked as they are,
        # so the theme chosen in the menu reaches it; on the map's page only.
        page = self.client.get('/').content.decode()
        self.assertIn('<style media="screen and (prefers-color-scheme: dark)" data-theme>' + appearance.cables_by_night() + '</style>', page.split('</head>')[0])
        self.assertNotIn('.c-network', self.client.get('/inventory/').content.decode())
        self.client.cookies[access.cookie_name('theme')] = 'light'
        self.assertIn('<style media="not all" data-theme>.c-network{', self.client.get('/').content.decode())
        # A color a place chose for a kind is lifted as the usual ones are.
        self.save(**{'cable-coax': '#201000'})
        chosen = dict(re.findall(r'\.c-([a-z]+)\{stroke:(#[0-9a-f]{6})\}', self.client.get('/').content.decode()))
        self.assertGreaterEqual(appearance.contrast(chosen['coax'], floor), 4.5)
        self.assertEqual({key: color for key, color in chosen.items() if key != 'coax'}, {key: color for key, color in rules.items() if key != 'coax'})
        # The map marks each line, and each sample of one (the legend's, the Layers box's), with its kind.
        with open(os.path.join(os.path.dirname(appearance.__file__), 'static', 'inventory', 'map.js')) as script:
            script = script.read()
        self.assertIn('className: `cable c-${w.key}${lit ? \' lit\' : \'\'}`', script)
        self.assertIn('<line class="c-${w.key}" x1="1"', script)

    def test_only_an_admin_changes_it_and_other_sections_leave_it_alone(self):
        self.save(site_name='Lincoln High', color_main='#1d4ed8')
        self.client.post('/settings/buildings/', {'newbuilding': 'Annex'})
        self.assertEqual((hosting.load()['site_name'], hosting.load()['color_main']), ('Lincoln High', '#1d4ed8'))
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post(self.url, {'site_name': 'Mine'}).status_code, 403)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(hosting.load()['site_name'], 'Lincoln High')

    def test_the_tray_icon_is_the_logo_or_the_mark_in_this_copys_colors(self):
        from config import tray
        for on in (True, False):
            width, height, pixels = tray.picture(24, on)
            self.assertEqual((width, height, len(pixels)), (24, 24, 24 * 24 * 4))
        mark = tray.picture(24, True)[2]
        self.save(color_main='#1d4ed8')
        self.assertNotEqual(tray.picture(24, True)[2], mark)                    # the mark follows the colors
        self.save(logo=logo(color=(180, 30, 30, 255)))
        width, height, pixels = tray.picture(48, True)
        self.assertEqual((width, height, len(pixels)), (48, 48, 48 * 48 * 4))
        middle = pixels[(24 * 48 + 24) * 4:(24 * 48 + 24) * 4 + 4]
        self.assertEqual(tuple(middle), (255, 180, 30, 30))                     # the logo itself, as the desktop wants it: alpha first
        self.assertNotEqual(tray.picture(48, False)[2], pixels)                 # and gray while the server is stopped

    def test_a_backup_holds_the_logo_with_the_other_pictures(self):
        from inventory import backups
        self.save(logo=picture('logo.png', size=(64, 64)))
        self.assertTrue(backups.PICTURE.match(f'media/{hosting.load()["logo"]}'))
        self.assertTrue(appearance.logo_file().is_file())


class NothingOfOnePlaceTests(Base):
    """The binary is the program and nothing else: deploy/geneseeer.spec packs inventory and config. Whatever
    is packed, comments and examples included, travels to every copy; and what is published (deploy/release.py:
    the program, how it is built, and how it is tested) is read by anyone. Neither names
    the place its maintainer keeps an installation of. The names to keep out are in a list that is not
    published itself, so where the source has been unpacked from a release there is nothing to hold it to."""

    def test_what_is_packed_and_what_is_published_name_no_place(self):
        import importlib.util
        from pathlib import Path
        root = Path(appearance.__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location('release', root / 'deploy' / 'release.py')
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        names, _ = release.own_names(root, live=False)                      # (the list alone: no test reads a real installation's data)
        if not names:
            self.skipTest('no list of names to hold the files to')
        published = [path for path in release.git('ls-files', '-z', root=root).decode().split('\0') if path and (root / path).is_file()]         # (what a commit of them publishes)
        packed = [path for path in published if path.startswith(('inventory/', 'config/'))]
        self.assertGreater(len(packed), 80)                                 # (it did look)
        self.assertGreater(len(published), len(packed) + 20)
        self.assertEqual(release.named(root, published, names), [], 'give the example another name: this is published')
