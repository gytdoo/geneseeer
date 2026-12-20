"""The design core is the one place a color, a length or a timing is written, and these tests hold the rest of the
interface to it.

static/ui/tokens.css names every color, size, space and timing. Every other stylesheet and every template asks for
one of those by name, and every script for its colors and timings: a color, a length or a duration written in
another stylesheet, or a color or a duration in a script, is how a page comes to look unlike its neighbors, so here
it fails a test instead. The tints the stylesheet mixes from
an installation's two colors are worked out again here, for a spread of colors, and held to what can be read.

static/ui/dark.css gives the colors among those names the values of a dark page, and nothing else: it is held to
the day's names, to colors alone, and to what can be read, as the day's values are.
"""
import re
from pathlib import Path

from django.test import SimpleTestCase

import inventory
from inventory import appearance
from inventory.templatetags.assets import breakable, grows

HERE = Path(inventory.__file__).resolve().parent
TOKENS = HERE / 'static' / 'ui' / 'tokens.css'
NIGHT = HERE / 'static' / 'ui' / 'dark.css'            # the same names, with a dark page's colors
SHEETS = sorted(p for p in list((HERE / 'static' / 'ui').glob('*.css')) + list((HERE / 'static' / 'inventory').glob('*.css')) if p not in (TOKENS, NIGHT))
SCRIPTS = sorted(list((HERE / 'static' / 'ui').glob('*.js')) + list((HERE / 'static' / 'inventory').glob('*.js')))
TEMPLATES = sorted((HERE / 'templates').rglob('*.html'))

# The widths at which a layout changes: a window's (@media) and a part's own room (@container). A stylesheet
# cannot ask a token for these, so they are the one kind of length written outside tokens.css, and these are all of them.
WINDOWS = {'22.49rem', '24.24rem', '30rem', '47.99rem', '48rem', '59.99rem', '61.99rem', '89.99rem', '95.99rem'}        # (24.24: where the bar of a login with four sections and Edit has room for the logo; 30: a phone held upright; 95.99: a laptop's, where a list's columns close up; 89.99: narrower, where its addresses fold too)
ROOMS = {'19rem', '26rem', '30rem', '37rem', '46rem', '60rem', '10em'}          # (19: a panel made narrower than it starts; 37: a card that a list's row has become with room for two values side by side; 46: also where the map's tools go to their icons; 60: where a row's Download is its icon; 10em: a list's own ems, a tenth of the room its table needs, where its rows become cards: core.css, .tablewrap)

COLOR = re.compile(r'#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\((?!from var\()|(?<![\w-])(?:white|black|red|green|blue|gray|grey|yellow|orange|purple|pink|navy|silver)(?![\w-])')
# (A color worked out from a token, "oklch(from var(--tint) ...)", is not a color written here: it is let through.)
# A length is any size with a unit: one that follows the text (em) or is a share of the window (vh) as much as a
# fixed one, and one below nothing (-4px) as much as one above. All of the window (100vw, 100dvh) is not a size
# anyone chose, and neither is a share of what something stands in (%) or of what is left over (fr).
LENGTH = re.compile(r'(?<![\w.#])(?<![\w-]-)\d*\.?\d+(?:px|rem|pt|pc|cm|mm|in|em|ch|ex|vh|vw|dvh|dvw|svh|lvh|vmin|vmax)\b')
WHOLE = re.compile(r'(?<![\w.#-])100(?:vw|vh|dvh|dvw)\b')
TIME = re.compile(r'(?<![\w.#-])\d*\.?\d+m?s\b')


def bare(text):
    """A stylesheet without its comments."""
    return re.sub(r'/\*.*?\*/', '', text, flags=re.S)


def declarations(css):
    """Every "property: value" a stylesheet makes, apart from what stands in the line that opens an @-rule
    (the widths a layout changes at, held to their own list) and in @page (paper is measured in inches)."""
    css = re.sub(r'@page\s*\{[^}]*\}', '', css)
    css = re.sub(r'@(?:media|container|layer|font-face|keyframes|supports|import)[^{;]*', '', css)
    return [(name, value.strip()) for name, value in re.findall(r'(?<![\w-])([a-z-]+)\s*:\s*([^;{}]+)', css) if not value.lstrip().startswith(('is(', 'where(', 'not(', 'has('))]


class ValuesTests(SimpleTestCase):
    def test_no_stylesheet_but_the_tokens_holds_a_value(self):
        self.assertGreaterEqual(len(SHEETS), 4)
        for sheet in SHEETS:
            for name, value in declarations(bare(sheet.read_text())):
                said = f'{sheet.name}: {name}: {value}'
                if name == 'content':
                    continue
                self.assertIsNone(COLOR.search(value), f'a color written outside tokens.css. {said}')
                self.assertIsNone(LENGTH.search(WHOLE.sub('', value)), f'a length written outside tokens.css. {said}')
                self.assertIsNone(TIME.search(value), f'a duration written outside tokens.css. {said}')
                self.assertNotIn('cubic-bezier', value, said)
                if name == 'z-index':
                    self.assertRegex(value, r'^(var\(--z-[a-z]+\)|auto|0)$', f'a layer of its own. {said}')
                if name == 'font-weight':
                    self.assertRegex(value, r'^(var\(--weight[a-z-]*\)|inherit)$', said)
                if name in ('font-family', 'font'):
                    self.assertRegex(value, r'var\(--font[a-z-]*\)|^inherit$', said)
                if name == 'box-shadow':
                    self.assertRegex(value, r'^(none|inherit)$|var\(--[a-z0-9-]+\)', said)

    def test_layouts_change_at_the_few_widths_there_are(self):
        for sheet in SHEETS + [TOKENS, NIGHT]:
            css = bare(sheet.read_text())
            for kind, allowed in (('media', WINDOWS), ('container', ROOMS)):
                for opening in re.findall(rf'@{kind}[^{{]*', css):
                    for width in re.findall(r'(?:min|max)-width:\s*([^)\s]+)', opening):
                        self.assertIn(width, allowed, f'{sheet.name}: {opening.strip()}')

    def test_the_tokens_are_all_used_and_all_there(self):
        """A value nobody asks for is one to forget to keep up; a name asked for that is not there draws nothing."""
        tokens = bare(TOKENS.read_text())
        named = set(re.findall(r'(--[a-z0-9-]+)\s*:', tokens))
        asked = set()
        for path in SHEETS + SCRIPTS + TEMPLATES + [TOKENS, NIGHT] + sorted(HERE.glob('*.py')) + sorted((HERE / 'templatetags').glob('*.py')):
            text = path.read_text()
            asked |= set(re.findall(r'var\((--[a-z0-9-]+)', text)) | set(re.findall(r'''(?:token|ms)\(['"`](--[a-z0-9-]+)''', text))
            asked |= {f'--{name}' for name in re.findall(r"(?:tone|inPx)\('([a-z0-9-]+)'\)", text)} | set(re.findall(r"'(--[a-z0-9-]+)'", text))
        local = {'--tint', '--part', '--size', '--turn', '--gap', '--line-label', '--room', '--panel-end', '--units', '--fy', '--fan', '--cards-under', '--held', '--drop', '--air', '--letters', '--reach', '--below', '--nearer', '--tall', '--out', '--over', '--cell', '--wide', '--high'}          # a part's own, set where it is used (--room: by map.js, as it measures; --panel-end: the panel's, in frame.css; --units: a band of a rack's front; --fy, --fan: the column an open holder's devices are spread on, by map.js; --cards-under: the room a list's table needs, by stack.js; --reach: how far into the window the search's box ends, by ui.js)
        self.assertEqual(sorted(asked - named - local), [], 'asked for, but not in tokens.css')
        self.assertEqual(sorted(named - asked), [], 'in tokens.css, but asked for nowhere')

    def test_a_part_never_gives_a_token_another_value(self):
        """A stylesheet may give a part a value of its own (--gap, --size), under a name of its own. Under a token's
        name, everything inside that part would be drawn with it: the edge of a box with a length, say."""
        named = set(re.findall(r'(--[a-z0-9-]+)\s*:', bare(TOKENS.read_text())))
        for sheet in SHEETS:
            again = set(re.findall(r'(?<![\w(-])(--[a-z0-9-]+)\s*:', bare(sheet.read_text()))) & named
            self.assertEqual(sorted(again), [], f'{sheet.name} gives a token a value of its own')

    def test_a_dark_page_changes_colors_and_nothing_else(self):
        """dark.css is the day's names over again with a dark page's colors: a name of its own there would be asked
        for nowhere, and a size, a space or a movement given another value there would make a dark page another
        layout. It says what tokens.css says to the same things (the page and what dims it), in the same layer,
        and tells the browser which it is, so that what the browser draws itself (a box to type in, a scrollbar)
        is dark with it."""
        day, night = bare(TOKENS.read_text()), bare(NIGHT.read_text())
        named = set(re.findall(r'(--[a-z0-9-]+)\s*:', day))
        given = re.findall(r'(--[a-z0-9-]+)\s*:\s*([^;]+);', night)
        self.assertGreater(len(given), 40)
        self.assertEqual(sorted({name for name, _ in given} - named), [], 'named in dark.css, but not in tokens.css')
        self.assertEqual(len(given), len({name for name, _ in given}), 'a name given twice in dark.css')
        for name, value in given:
            self.assertIsNone(TIME.search(value), f'{name}: {value}')
            if not name.startswith(('--shadow-', '--ring')):            # (a shadow is told with its lengths: the day's, kept)
                self.assertIsNone(LENGTH.search(value), f'{name}: {value}')
            if name.startswith('--room-'):                              # (how light and how strong a room's color is drawn: a share of what was chosen)
                self.assertRegex(value, r'^0?\.\d+$', name)
            else:
                self.assertTrue(COLOR.search(value) or 'var(--' in value, f'{name}: {value}')
        day_shadows = {name: re.sub(r'color-mix\([^()]*(?:\([^()]*\)[^()]*)*\)', '', value) for name, value in re.findall(r'(--(?:shadow-|ring)[a-z0-9-]*)\s*:\s*([^;]+);', day)}
        for name, value in given:
            if name.startswith(('--shadow-', '--ring')):
                self.assertEqual(re.sub(r'color-mix\([^()]*(?:\([^()]*\)[^()]*)*\)', '', value), day_shadows[name], f'{name}: a shadow of another size by night')
        self.assertEqual(re.findall(r'color-scheme:\s*(\w+)', day), ['light'])
        self.assertEqual(re.findall(r'color-scheme:\s*(\w+)', night), ['dark'])
        self.assertEqual(re.sub(r'\s+', ' ', re.sub(r'\{[^{}]*\}', '{}', night)).strip(), '@layer tokens { :root, ::backdrop {} }')
        self.assertIn('@layer tokens {\n  :root, ::backdrop {', day)

    def test_what_a_dark_page_lays_over_things_is_nothing_by_day(self):
        """Two of the names are layers a dark page lays over what is drawn: a white plate behind a model's picture
        (its maker made it to stand on white) and, in a browser that cannot work a color out, a veil of the dark
        floor over a room's. Elsewhere a room's color is drawn a share as light and as strong as it was chosen. By
        day each is nothing, and the shares are whole, so a light page is drawn as it always was; and a picture's own
        ground is said as a color, never as the whole background, which would take the plate away again."""
        day, night = Tokens(), Tokens(dark=True)
        self.assertEqual((day.said['--plate'], day.said['--map-veil']), ('transparent', 'transparent'))
        self.assertEqual((day.said['--room-light'], day.said['--room-strength']), ('1', '1'))
        self.assertEqual(night.said['--plate'], '#ffffff')
        self.assertRegex(night.said['--map-veil'], r'^color-mix\(in oklab, var\(--map-ground\) \d+%, transparent\)$')
        pictures = ('thumb', 'headshot', 'shot')
        plated = 0
        for sheet in SHEETS:
            for opening, body in re.findall(r'([^{};]+)\{([^{}]*)\}', bare(sheet.read_text())):
                subjects = [re.split(r'[\s>+~]+', one.strip())[-1] for one in opening.split(',')]
                if not any(re.search(rf'\.{name}(?![\w-])', subject) for subject in subjects for name in pictures):
                    continue
                self.assertNotRegex(body, r'(?<![\w-])background:', f'{sheet.name}: {opening.strip()}')
                plated += 'linear-gradient(var(--plate), var(--plate))' in body
        self.assertEqual(plated, 1)
        self.assertIn('.thumb, .head .headshot, .shot { background-image: linear-gradient(var(--plate), var(--plate)); }', bare((HERE / 'static' / 'ui' / 'core.css').read_text()))
        self.assertIn('.ref .sw { border-radius: var(--r-full); background-image: linear-gradient(var(--map-veil), var(--map-veil)); }', bare((HERE / 'static' / 'ui' / 'core.css').read_text()))
        self.assertIn('.patterns .veil { fill: var(--map-veil); }', bare((HERE / 'static' / 'inventory' / 'map.css').read_text()))
        worked_out = 'oklab(from var(--tint) calc(l * var(--room-light)) calc(a * var(--room-strength)) calc(b * var(--room-strength)))'
        self.assertIn(f'.ref .sw[style*="--tint"] {{ background: {worked_out}; }}', bare((HERE / 'static' / 'ui' / 'core.css').read_text()))          # (a list's dot and the plan: one color)
        self.assertIn(f'.patterns .floor {{ fill: {worked_out}; }} .patterns .floor + .veil {{ fill: none; }}', bare((HERE / 'static' / 'inventory' / 'map.css').read_text()))

    def test_a_mark_is_drawn_one_size_whoever_points(self):
        """A finger has its room round a mark, not a larger mark: a badge, a swatch or a file's ending as tall as a
        button was the largest thing in its row on a phone. (A color being chosen, .swatches, is a box to press.)"""
        marks, asked = ('minidev', 'sw', 'filemark', 'thumb', 'tagdot', 'goto'), 0
        for sheet in SHEETS:
            for opening, body in re.findall(r'([^{};]+)\{([^{}]*)\}', bare(sheet.read_text())):
                for one in opening.split(','):
                    subject = re.split(r'[\s>+~]+', one.strip())[-1]
                    if any(re.search(rf'\.{name}(?![\w-])', subject) for name in marks) and '.swatches' not in one:
                        asked += 1
                        self.assertNotRegex(body, r'(?:inline|block)-size:[^;]*var\(--(?:control|touch)', f'{sheet.name}: {one.strip()}')
        self.assertGreater(asked, 20)

    def test_a_list_is_cards_by_its_own_room(self):
        """The rules that make cards of a list's rows stand once, in a query of the list's own room, which asks in the
        list's ems: what the list's table needs, which stack.js reads off it, is given to the list as its font size.
        The stylesheet and the script must name it alike."""
        core = bare((HERE / 'static' / 'ui' / 'core.css').read_text())
        self.assertEqual(core.count('@container list (max-width: 10em) {'), 1)
        # (Every list is cards on a phone, where no table fits, and on a sheet of paper too narrow for one: nowhere else
        # is it the window that decides. And a card with room for two values side by side is asked of the same room.)
        self.assertEqual(re.findall(r'@media [^{]*\{ \.tablewrap \{ font-size: [^}]*\} \}', core), ['@media screen and (max-width: 30rem), print and (max-width: 59.99rem) { .tablewrap { font-size: calc(100vw / 10); } }'])
        self.assertEqual(core.count('@container list (max-width: 10em) and (min-width: 37rem) {'), 1)
        self.assertEqual(core.count('container: list / inline-size; font-size: calc(var(--cards-under, 0%) / 10); --cards-under: initial;'), 1)
        # (So is a card of one column, a phone's: there a row's counts stand on one line, each with what it counts after
        # it. A list with the Sort menu in its bar is named for it, and keeps no line of headings over its cards; and
        # no list is in a box that scrolls by itself: it is whole, as its page is long.)
        self.assertEqual(core.count('@container list (max-width: 10em) and (not (min-width: 37rem)) {'), 1)
        self.assertIn("table.stack tbody td[data-unit]::after { content: ' ' attr(data-unit);", core)
        self.assertIn('table.stack:not([id]) thead:has(.sort[role=button]):not(:has(+ tbody > tr:only-child)) { display: block; }', core)
        drawn = [template.read_text() for template in TEMPLATES]
        named = {name for text in drawn for name in re.findall(r'<table class="list stack[^"]*" id="([a-z]+)"', text)}
        self.assertEqual(named, {name for text in drawn for name in re.findall(r"\{% sortmenu '([a-z]+)'", text)})
        self.assertTrue(named)
        self.assertFalse([sheet.name for sheet in SHEETS if '.scrolls' in sheet.read_text()] + [text[:40] for text in drawn if 'tablewrap scrolls' in text])
        self.assertIn("setProperty('--cards-under'", (HERE / 'static' / 'ui' / 'stack.js').read_text())

    def test_nothing_in_a_row_moves_as_it_is_typed_in(self):
        """A list being edited keeps its columns while it is typed in. No box of a row is sized by what is typed in it:
        the place to add a mention, as wide as its words elsewhere, has its column's width in a row. And what opens in
        a row (a password's box) or stands under a name (a folder and an access, side by side) asks the list for no
        room of its own."""
        core = bare((HERE / 'static' / 'ui' / 'core.css').read_text())
        self.assertIn('table.list .fields > input.addchip { inline-size: 100%; max-inline-size: var(--field); field-sizing: fixed; }', core)
        self.assertIn('.reachbox.inrow > .secret { inline-size: 0; min-inline-size: 100%; }', core)
        self.assertRegex(core, r'\.fields\.beside \{[^}]*contain: inline-size;')
        for sheet in SHEETS:
            sized = re.findall(r'[^{}]+\{[^{}]*field-sizing: content[^{}]*\}', bare(sheet.read_text()))
            self.assertEqual([rule for rule in sized if 'table' in rule.partition('{')[0]], [], sheet.name)

    def test_a_narrow_panel_sets_a_label_over_what_it_labels(self):
        """In a panel made narrower than it starts a line's label stands over its value, or over its box, on every
        page: the rule is the core's, asked of the panel's own width, and no page's sheet has one of its own for it."""
        core = bare((HERE / 'static' / 'ui' / 'core.css').read_text())
        self.assertIn('@container (max-width: 19rem) { :is(.panel, .foot) .line { grid-template-columns: minmax(0, 1fr); } }', core)          # (a file's lines are in the panel's foot)
        for sheet in SHEETS:
            if sheet.name != 'core.css':
                self.assertNotRegex(bare(sheet.read_text()), r'\.panel [a-z]*\.line\b[^{}]*\{[^{}]*grid-template-columns', sheet.name)

    def test_the_panels_foot_stands_under_the_stage_on_a_phone(self):
        """What is about the page as a whole (its help, Downloads' storage) is written in the panel's foot, after the
        panel in the side column: under the panel on a computer, and on a phone, where the column is no box and its two
        parts stand in the frame themselves, after the stage. The map's column stays a box (a sheet under the map),
        its foot in it. No page writes its help in the panel, and the reading order is not said by reading-flow: with
        a column that is no box, Chromium then passes over the whole stage."""
        base = (HERE / 'templates' / 'inventory' / 'base.html').read_text()
        self.assertRegex(base, r'(?s)<aside class="side"[^>]*>{% block side %}<div class="panel">{% block panel %}{% endblock %}</div>.*?<div class="foot">{% block foot %}{% endblock %}</div>{% endblock %}</aside>')
        self.assertIn('<div id="panel" class="panel" tabindex="-1"></div>\n<div id="foot" class="foot"></div>', (HERE / 'templates' / 'inventory' / 'map.html').read_text())
        for path in TEMPLATES:
            text = path.read_text()
            if '{% help %}' in text:
                panel = text.split('{% block panel %}', 1)[-1].split('{% endblock %}', 1)[0] if '{% block panel %}' in text else ''
                self.assertNotIn('{% help %}', panel, path.name)
                self.assertLess(text.index('{% block foot %}'), text.index('{% help %}'), path.name)
        frame = bare((HERE / 'static' / 'ui' / 'frame.css').read_text())
        phone = frame.split('@media (max-width: 47.99rem) {', 1)[1].split('@media', 1)[0]
        for rule in ('.frame { display: flex; flex-direction: column; align-items: stretch; }', '.side { display: contents;', '.stage { order: 1;', '.foot { order: 2;'):
            self.assertIn(rule, phone)
        self.assertIn('@media (min-width: 48rem) { .if-narrow { display: none; } }', frame)          # (the way to the help in the account's menu: there only)
        self.assertIn('.mapbody .side { display: block;', bare((HERE / 'static' / 'inventory' / 'map.css').read_text()))
        for sheet in SHEETS:
            self.assertNotIn('reading-flow', bare(sheet.read_text()), sheet.name)

    def test_a_template_comment_is_closed_on_its_own_line(self):
        """{# ... #} is a comment on one line only: one carried over a line is not one, and is drawn as text (in the
        head, it would end the head there, and what follows would fall into the page). A longer one is {% comment %}."""
        for path in TEMPLATES:
            for n, line in enumerate(path.read_text().splitlines(), 1):
                self.assertFalse(line.count('{#') > line.count('#}'), f'{path.name}:{n}: a comment left open at the end of its line')

    def test_every_movement_says_how_long_it_takes_and_how_it_moves(self):
        """A transition or an animation names its length and its curve, both the core's: one that names no curve takes
        the browser's own, and moves unlike its neighbors (nine did, until 1.2). `linear` is the one curve written out:
        a fade is even."""
        def parts(value):               # (at its commas, but for those inside a var(): "var(--fan, fanout) ...")
            depth, part = 0, ''
            for c in value:
                depth += (c == '(') - (c == ')')
                if c == ',' and not depth:
                    yield part.strip()
                    part = ''
                else:
                    part += c
            yield part.strip()
        seen = 0
        for sheet in SHEETS:
            for name, value in declarations(bare(sheet.read_text())):
                if name not in ('transition', 'animation') or value == 'none':
                    continue
                for part in parts(value):
                    seen += 1
                    said = f'{sheet.name}: {name}: {part}'
                    self.assertRegex(part, r'var\(--t-[a-z0-9-]+\)', f'how long it takes is not the core\'s. {said}')
                    self.assertRegex(part, r'var\(--ease(?:-[a-z]+)?\)|(?<![\w-])linear(?![\w-])', f'no curve named: the browser\'s own. {said}')
                    self.assertNotRegex(part, r'(?<![\w-])(?:ease|ease-in|ease-out|ease-in-out|step-start|step-end)(?![\w-])', f'a curve of the browser\'s. {said}')
        self.assertGreater(seen, 60)

    def test_templates_style_nothing_themselves(self):
        """A template says what a thing is (its class) and, where a color or a share is data, hands it over as a
        custom property: style="--tint:#aabbcc". How anything looks is the stylesheets' business alone. (A style element
        that only brings stylesheets in, each into its layer, is a link that can name a layer, which a link cannot:
        the map's page brings the map library's in so.)"""
        brought_in = r'''<style>(?:\s*(?:\{% if \w+ %\}\s*)?@import url\("\{% asset '[\w/.-]+' %\}"\) layer\(\w+\);(?:\{% endif %\})?)+</style>'''
        for path in TEMPLATES:
            text = path.read_text()
            for style in re.findall(r'\sstyle="([^"]*)"', text):
                self.assertRegex(style, r'^(--[a-z-]+:[^;]+;?)+$', f'{path.name}: style="{style}"')
            self.assertNotIn('<style', re.sub(brought_in, '', text), f'{path.name}: a stylesheet of its own')
        self.assertIn('<style', re.sub(brought_in, '', '<style>@import url("x.css") layer(vendor); b { color: red }</style>'))       # (and nothing more than that passes)

    def test_a_file_is_chosen_with_the_apps_own_picker(self):
        """A box to choose a file in is the app's own everywhere: label.filepick, which says on itself what was chosen, or
        a picture pressed to replace it (label.pic). The browser's own, "Choose Files  No file chosen", is drawn only as
        the base draws plain HTML, and the design page shows it so."""
        for path in TEMPLATES + SCRIPTS:
            if path.name == 'design.html':
                continue
            text = path.read_text()
            for found in re.finditer(r'type="file"', text):
                label = text.rfind('<label', 0, found.start())
                self.assertTrue(label >= 0 and '</label>' not in text[label:found.start()] and re.match(r'<label class="(?:filepick|pic)\b', text[label:]),
                                f'{path.name}: a box for a file that is not the app\'s own picker: {text[max(0, found.start() - 100):found.end()]}')

    def test_scripts_draw_with_the_cores_values(self):
        for path in SCRIPTS:
            text = path.read_text()
            said = path.name
            self.assertEqual(re.findall(r'''(?<=['"`\s:(,=])#(?:[0-9a-fA-F]{3}){1,2}\b''', text), [], f'{said}: a color written in a script')
            self.assertEqual(re.findall(r'\b(?:rgba?|hsla?)\(', text), [], said)
            self.assertNotIn('cubic-bezier', text, said)
            self.assertEqual(re.findall(r'duration:\s*\d', text), [], f'{said}: a movement timed by the script, not the core')
            # A wait is the core's (how long typing rests, a tick stays, a message stands: UI.ms('--t-...')), or a
            # mechanism's own, which then has a name that says what it is: never a number where it is used.
            self.assertEqual(re.findall(r'set(?:Timeout|Interval)\([^\n]*,\s*\d{3,}\)|^\s*\},\s*\d{3,}\);', text, flags=re.M), [], f'{said}: a wait written as a number')
            for style in re.findall(r'\sstyle="([^"]*)"', text):
                self.assertRegex(style, r'^(--[a-z-]+:[^;]+;?)+$', f'{said}: style="{style}"')


# ---------- what a rule costs a browser ----------

def selectors(css):
    """Every selector of every rule in a stylesheet (given without its comments), however deep in @media or
    @layer it stands: each rule's list taken apart at its commas."""
    css = re.sub(r'@(?:keyframes|font-face|page)[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}', '', css)
    found = []
    for opening in re.findall(r'([^{};]+)\{', css):
        if opening.strip().startswith('@'):
            continue
        found += [' '.join(one.split()) for one in apart(opening, ',') if one.strip()]
    return found


def apart(text, at):
    """text taken apart at each of the characters in `at` that stands outside any brackets."""
    pieces, depth, piece = [], 0, ''
    for char in text:
        depth += (char in '([') - (char in ')]')
        if char in at and not depth:
            pieces.append(piece)
            piece = ''
        else:
            piece += char
    return pieces + [piece]


def last_part(selector):
    """The end of a selector: what names the element itself, after the last of ' ', '>', '+' and '~'."""
    return apart(re.sub(r'\s*([>+~])\s*', r'\1', selector.strip()), ' >+~')[-1]


def filed_under(part):
    """What a browser files a rule under, going by the end of its selector: an id, a class, an attribute, a tag, or
    one of the few states and pseudo-elements it keeps apart. '' if nothing: the rule is tried on every element."""
    if re.search(r'::(?:placeholder|file-selector-button|backdrop|marker|-webkit-[a-z-]+)', part):
        return 'pseudo-element'
    part = re.sub(r'::[a-z-]+', '', part)
    outside, inside, depth, held = '', [], 0, ''
    for char in part:                               # what stands outside any :is(), :where(), :not(), :has(), and what is in each
        if char == '(':
            depth += 1
            if depth == 1:
                held = ''
                continue
        elif char == ')':
            depth -= 1
            if not depth:
                inside.append(held)
                outside += '()'
                continue
        if depth:
            held += char
        else:
            outside += char
    plain = re.sub(r':[a-z-]+\(\)', '', outside)
    for sign, kind in (('#', 'id'), ('.', 'class'), ('[', 'attribute')):
        if sign in plain:
            return kind
    if re.match(r'[A-Za-z]', plain):
        return 'tag'
    for name, held in zip(re.findall(r':([a-z-]+)\(\)', outside), inside):         # :where(x), of one thing, is filed as x is
        if name in ('is', 'where') and len(apart(held, ',')) == 1 and filed_under(last_part(held)):
            return filed_under(last_part(held))
    return 'state' if re.search(r':(?:focus|focus-visible|root|link|visited|any-link)\b', plain) else ''


# The rules that cannot be filed, each on purpose. The reset is for every element. A box that lays out all it
# holds names them by `> *`: the browser turns that away by the box's own name, without trying it. What a box of
# content holds is spaced by one rule (core.css, "flow"), measured to cost nothing that can be told.
FOR_ALL = {'*', '::before', '::after'}
ITS_OWN = re.compile(r'^[.#][\w.#-]+ > \*$')
FLOW = ':where(.panel, .panel > form, .card, .flow, .helpbody, .pop.form, .stage, .center, .listing) > :where(:not([hidden], [type=hidden], script, datalist, template) ~ *)'

# What holds a whole list or a whole page. :has() asks about what is inside something, and a browser asks again
# each time anything inside changes: of a row, a cell or a chip that is nothing; of one of these it is every row
# of the list, drawn again as each arrives.
HOLDS_MUCH = {'listing', 'tablewrap', 'stage', 'panel', 'side', 'frame', 'cards', 'models', 'center', 'html', 'body', 'main', 'form', 'table', 'aside'}


class CostTests(SimpleTestCase):
    def test_every_rule_can_be_filed(self):
        """A browser files each rule under the last thing its selector names, a tag or a class, and tries it only on
        elements of that kind. A rule that ends in a list (:where(h1, h2), :is(a, button)), in `*` or in a bare
        state (:hover, :not(.x)) cannot be filed, and is tried on every element of every page: ninety of those
        would make the pages several times slower to draw. Each thing listed is written as a selector of its own."""
        for sheet in SHEETS:
            for selector in selectors(bare(sheet.read_text())):
                if selector in FOR_ALL or selector == FLOW or ITS_OWN.match(selector):
                    continue
                self.assertTrue(filed_under(last_part(selector)), f'{sheet.name}: "{selector}" names no tag or class at its end: it would be tried on every element')

    def test_has_is_never_asked_of_what_holds_a_list(self):
        for sheet in SHEETS:
            for selector in selectors(bare(sheet.read_text())):
                for before in re.findall(r'([\w.#\[\]="-]*):has\(', selector):
                    names = set(re.findall(r'[.#]([\w-]+)', before)) | set(re.findall(r'^[a-z]+', before))
                    self.assertFalse(names & HOLDS_MUCH, f'{sheet.name}: "{selector}" asks :has() of {sorted(names & HOLDS_MUCH)}, which holds a whole list or page')

    def test_the_tests_above_can_tell(self):
        filed = {'.card > .title': 'class', 'table.list td': 'tag', ':where(h1)': 'tag', ':where(.fact > span:first-child)': 'tag', '[hidden]': 'attribute', '#panel > nav': 'tag',
                 'input::placeholder': 'pseudo-element', ':focus-visible': 'state', ':where(button):hover': 'tag', '.viewswitch > [aria-current]': 'attribute'}
        for selector, kind in filed.items():
            self.assertEqual(filed_under(last_part(selector)), kind, selector)
        for selector in (':where(h1, h2)', '.x > :is(a, button)', '.x > *', ':hover', '.x:has(.y) > :not(.z)', ':where(input, select):disabled', '[data-row] > :first-child'):
            self.assertEqual(filed_under(last_part(selector)), '', selector)
        self.assertEqual(selectors('@media (max-width: 5rem) { a, b:is(c, d) > e { x: y; } } @keyframes k { from { x: y; } } f { x: y; }'), ['a', 'b:is(c, d) > e', 'f'])


# ---------- the names of the pieces ----------

# Classes that mark something for a script to find, or say how it stands, and that no stylesheet has to dress.
# (ghost: a row of the panel's stack closing up as it goes, stack.js: restack; add: a menu whose form adds something
# new, whose boxes are sent only with what they add: forms.py, which reads a page as its script does; switched: a page
# drawn again because Edit was switched, on which stack.js slides Undo and Save from how the bar stood.)
HOOKS = {'undo', 'printing', 'ghost', 'add', 'switched', 'c-'}           # (c-: a cable's kind, begun in the script and ended by the data, "c-network": what a dark page draws lighter, by rules the server makes, appearance.cables_by_night)
# Classes a stylesheet dresses that are put on from what the data says (a jack's state, a row of free ports) or
# by the map library, so that no template or script spells them out as a class.
FROM_DATA = {'free', 'lit', 'cable', 'mixed', 'plain', 'sure', 'legend', 'mapbody', 'mapstage', 'marker-icon', 'ref-device', 'holder', 'gear'}       # (holder: a marker that stands for more than itself: a rack's, a cart's, a shelf's, a stack's; gear: one of the network's own places, a marker at any distance)


def classes_given():
    """Every class a template or a script gives an element: {name: where}."""
    given = {}
    def note(names, where):
        for name in names.split():
            if re.fullmatch(r'[a-zA-Z][\w-]*', name):
                given.setdefault(name, where)
    for path in TEMPLATES:
        text = re.sub(r'\{#.*?#\}|\{% comment %\}.*?\{% endcomment %\}', '', path.read_text(), flags=re.S)
        for value in re.findall(r'class="([^"]*)"', text):
            note(re.sub(r'\{%.*?%\}|\{\{.*?\}\}', ' ', value), path.name)
        for value in re.findall(r"\bcls='([^']*)'|\{% sorter '[^']*' '([^']*)'", text):          # (handed to a tag that writes it: a column's heading)
            note(' '.join(value), path.name)
    for path in SCRIPTS + [HERE / 'templatetags' / 'assets.py', HERE / 'icons.py']:
        text = path.read_text()
        for value in re.findall(r'class=\\?"([^"]*)"', text):
            note(re.sub(r'\$\{[^}]*\}|\{[^}]*\}', ' ', value), path.name)
        for inside in re.findall(r'classList\.(?:add|remove|toggle|contains)\(([^)]*)\)', text):
            note(' '.join(re.findall(r"'([\w-]+)'", inside)), path.name)
        note(' '.join(re.findall(r"\bmarkAs\(.*?, '([\w-]+)', ", text)), path.name)          # (map.js: a marker marked, and sized by it)
        for value in re.findall(r"className\s*[:=]\s*[`'\"]([^`'\"]*)", text):
            note(re.sub(r'\$\{[^}]*\}', ' ', value), path.name)
    return given


def classes_styled():
    styled = set()
    for sheet in SHEETS:
        for selector in re.findall(r'([^{}]+)\{', bare(sheet.read_text())):
            styled |= set(re.findall(r'\.([a-zA-Z][\w-]*)', selector))
    return styled


class NamesTests(SimpleTestCase):
    def test_every_class_given_is_one_the_core_knows(self):
        """A class written into a page that no stylesheet knows is how an element comes to be drawn in nobody's
        style: a name left over from before, or one made up on the spot. Each is a piece of the core, or a hook."""
        given, styled = classes_given(), classes_styled()
        strangers = sorted(f'{name} ({where})' for name, where in given.items() if name not in styled and name not in HOOKS)
        self.assertEqual(strangers, [])

    def test_nothing_is_styled_that_nothing_is(self):
        given, styled = classes_given(), classes_styled()
        unused = sorted(name for name in styled if name not in given and name not in FROM_DATA and not name.startswith('leaflet-'))
        self.assertEqual(unused, [])


class DistanceTests(SimpleTestCase):
    """What stands on the map is drawn by how far out the map is: map.js reckons a marker's size and marks the map (far,
    dots), and map.css leaves off what a small one has no room for."""
    script = (HERE / 'static' / 'inventory' / 'map.js').read_text()
    sheet = bare((HERE / 'static' / 'inventory' / 'map.css').read_text())

    def drawn(self):
        """The script's own sum, with its own numbers: how wide a device's marker is at a scale (pixels to the foot), and
        whether it has its icon."""
        tokens = {name: float(size) * 16 for name, size in re.findall(r'--(marker(?:-least|-gear)?):\s*([\d.]+)rem;', TOKENS.read_text())}
        close, slower = (float(re.search(rf'const {name} = ([\d.]+);', self.script)[1]) for name in ('CLOSE', 'SLOWER'))
        dots = float(re.search(r'const SMALL = \{ far: [\d.]+, dots: ([\d.]+) \};', self.script)[1])

        def at(scale):
            share = min(1, (scale / close) ** slower)
            return max(share * tokens['marker'], tokens['marker-least']), share >= dots
        return tokens, at

    def test_a_marker_shrinks_with_its_room_but_more_slowly(self):
        """From close up to the largest floor there is: it never grows on the way out, never takes a step the eye would
        catch, and never covers so much of the floor that a classroom (some thirty feet) has no place left for its name."""
        tokens, at = self.drawn()
        scales = [8 * 0.95 ** n for n in range(80)]           # (8 pixels to the foot, as close as a small room is come in on, to 0.14)
        for near, out in zip(scales, scales[1:]):
            was, now = at(near)[0], at(out)[0]
            self.assertLessEqual(now, was, out)
            self.assertGreater(now / was, 0.95, out)
            if now > tokens['marker-least']:
                self.assertLess(now / out, 13, f'feet of the floor covered at {out:.2f}')
        self.assertEqual(at(5), (tokens['marker'], True))
        self.assertTrue(0.6 < at(2.5)[0] / at(5)[0] < 0.7)          # (the plan halved, a third off a marker)

    def test_a_small_marker_can_still_be_made_out(self):
        """An icon is drawn no smaller than it can be read, a dot no smaller than it can be seen and pressed, and what is
        to be found on a whole floor keeps its icon."""
        tokens, at = self.drawn()
        self.assertGreaterEqual(min(at(0.05 * n)[0] for n in range(1, 120) if at(0.05 * n)[1]), 14.9)
        self.assertGreaterEqual(at(0.01)[0], 8)
        self.assertGreaterEqual(tokens['marker-gear'], 16)

    def test_what_stays_a_marker_far_out_is_said_the_same_in_every_rule(self):
        """A dot is every device's marker but the network's own places, the one that is chosen and one that would take
        a drag: a rule that left one of them out would draw it half a dot, and the script gives the same three their
        least size. And the wall jacks go with the dots."""
        rules = [selector.strip() for selector in selectors(self.sheet) if re.search(r'#map\.dots .*\.dev\b', selector)]
        self.assertGreaterEqual(len(rules), 3)
        for selector in rules:
            self.assertIn('.dev:not(.gear, .chosen, .target)', selector, selector)
        least = self.script[self.script.index('const leastOf = '):].split('};', 1)[0]
        self.assertEqual(re.findall(r"contains\('(\w+)'\)", least.split('return', 2)[2]), ['gear', 'chosen', 'target'])
        self.assertRegex(self.sheet, r'#map\.dots \.leaflet-marker-icon:has\(> \.jack:not\(\.chosen\)\), #map\.dots \.leaflet-tooltip\.ofjack \{ display: none; \}')

    def test_paper_has_every_marker(self):
        """What goes with the distance goes on the screen: a page printed from a whole floor has its markers whole, and
        its wall jacks, which nothing on paper can be pointed at to name."""
        stack, far = [], []
        for head, brace in re.findall(r'([^{}]*)([{}])', self.sheet):
            if brace == '}':
                stack.pop()
                continue
            if re.search(r'#map\.(?:far|dots)\b', head):
                far.append((head.strip(), [rule for rule in stack if rule.startswith('@media')]))
            stack.append(head.strip())
        self.assertGreaterEqual(len(far), 5)
        for selector, inside in far:
            self.assertEqual(inside[:1], ['@media screen'], selector)


class ViewTests(SimpleTestCase):
    """What a camera sees is drawn faintly, and whole for the camera that is open, being tried or pointed at."""
    script = (HERE / 'static' / 'inventory' / 'map.js').read_text()
    sheet = bare((HERE / 'static' / 'inventory' / 'map.css').read_text())

    def test_a_view_is_faint_on_the_screen_alone(self):
        """Nothing on paper can be pointed at: a printed floor has every view whole. And faint is a token, less than whole."""
        stack, views = [], []
        for head, brace in re.findall(r'([^{}]*)([{}])', self.sheet):
            if brace == '}':
                stack.pop()
                continue
            if '.leaflet-views-pane path' in head:
                views.append((head.strip(), [rule for rule in stack if rule.startswith('@media')]))
            stack.append(head.strip())
        self.assertEqual([selector for selector, inside in views], ['.leaflet-views-pane path', '.leaflet-views-pane path.lit'])
        for selector, inside in views:
            self.assertEqual(inside, ['@media screen'], selector)
        self.assertRegex(self.sheet, r'\.leaflet-views-pane path \{ opacity: var\(--view-rest\);')
        rest = float(re.search(r'--view-rest:\s*([\d.]+);', TOKENS.read_text()).group(1))
        self.assertTrue(0.2 <= rest < 1, rest)

    def test_a_view_is_whole_for_the_camera_that_is_open_tried_or_pointed_at(self):
        self.assertIn("cone.getElement()?.classList.toggle('lit', selectedKey === `d${id}` || previewed?.id === id || pointedAt === id);", self.script)
        # (and each of the three says so as it changes: a view drawn, a camera chosen or let go of, the pointer or the keyboard come or gone)
        self.assertGreaterEqual(len(re.findall(r'\blight\((?:cone|was|cones\.get\(d\.id\))\)', self.script)), 4)
        for event in ('pointerover', 'pointerout', 'focusin', 'focusout'):
            self.assertIn(f"map.getPane('markerPane').addEventListener('{event}'", self.script)


class LegendTests(SimpleTestCase):
    def test_the_legend_begins_folded_and_says_what_it_is(self):
        """Open, the legend lies over a corner of the plan: it is a pill until it is asked for, and the pill says
        Legend. Open (and so on paper), its first line says which way north is."""
        script = (HERE / 'static' / 'inventory' / 'map.js').read_text()
        sheet = bare((HERE / 'static' / 'inventory' / 'map.css').read_text())
        self.assertIn("<details ${store.get('legendOpen', false) ? 'open' : ''}><summary class=\"north\"", script)
        self.assertRegex(script, r'</svg><b>Legend</b><span class="way">North \$\{[^}]+\}</span><span class="chev">')
        self.assertIn('.legend details:not([open]) > .north > .way, .legend details[open] > .north > b { display: none; }', sheet)
        self.assertRegex(sheet, r'@media print \{(?:[^{}]|\{[^{}]*\})*\.legend \.north > \.chev \{ display: none; \}')


class EditLineTests(SimpleTestCase):
    def test_a_phones_edit_line_comes_down_over_the_map_which_is_not_moved(self):
        """On the map only the tools along its top go with a phone's line for Undo and Save: the stage is not moved
        (the map would be measured on its way), and the map settles once the line is there."""
        slide = (HERE / 'static' / 'ui' / 'stack.js').read_text()
        script = (HERE / 'static' / 'inventory' / 'map.js').read_text()
        sheet = bare((HERE / 'static' / 'inventory' / 'map.css').read_text())
        self.assertIn("const what = onMap ? '.mapbars' : '.frame';", slide)
        self.assertNotIn("'#stage'", slide)
        self.assertIn("new MutationObserver(lineMoved).observe(topbar, { attributes: true, attributeFilter: ['data-slide'] });", script)
        self.assertIn('&& !holding && !lineMoving) measure();', script)
        self.assertIn('|| holding || lineMoving ||', script)
        self.assertIn('.mapbody .topbar.compact[data-slide] .editacts > div { z-index: var(--z-panel); }', sheet)


class PhoneLegendTests(SimpleTestCase):
    def test_on_a_phone_the_legend_lies_over_the_plan(self):
        """A phone's map is too small to stand a plan beside the legend: there it is shown (a pill, as anywhere),
        nothing is fitted about it, and it is no taller than the map leaves it."""
        script = (HERE / 'static' / 'inventory' / 'map.js').read_text()
        sheet = bare((HERE / 'static' / 'inventory' / 'map.css').read_text())
        self.assertNotRegex(sheet, r'max-width: 47\.99rem\) \{[^{}]*\.legend \{ display: none')
        self.assertIn('const over = Boolean(key) && window.UI.narrow.matches;', script)
        self.assertIn('for (const [left, bottom] of key && !over ?', script)
        self.assertRegex(sheet, r'@media screen \{(?:[^{}]|\{[^{}]*\})*\.legend \{ max-block-size: calc\(100% - [^;]+\); overflow-y: auto;')


class CountTests(SimpleTestCase):
    def test_a_count_on_a_mark_is_drawn_one_way(self):
        """How many a rack, a cart or a stack holds, and how many jacks a wall plate has, are one kind of number on a
        mark: one rule draws both."""
        sheet = bare((HERE / 'static' / 'inventory' / 'map.css').read_text())
        heads = [' '.join(rule.split()) for rule in re.findall(r'([^{}]+)\{', sheet) if re.search(r'\.jack \.count\b', rule)]
        self.assertEqual(heads, ['.dev .count, .jack .count'])


class TagSquareTests(SimpleTestCase):
    def test_a_tags_square_has_one_ink_on_every_color(self):
        """A tag is one of seven colors, the program's own. The icon on its square, at its heading, is white on all of
        them: the ink worked out from each color, as for a color someone chose, came out dark on two and light on five."""
        core = bare((HERE / 'static/ui/core.css').read_text())
        self.assertIn('.tile-icon.tinted.oftag { border-color: transparent; color: var(--on-main); }', core)
        self.assertLess(core.index('.tile-icon.tinted { color: oklch(from var(--tint'), core.index('.tile-icon.tinted.oftag {'))          # (after the rule it answers, and weightier)
        for name in ('_mark.html', '_headname.html'):
            drawn = re.findall(r"""<span class="tile-icon tinted([^"]*)"[^>]*>\{% icon 'tag' %\}""", (HERE / 'templates/inventory' / name).read_text())
            self.assertEqual(drawn, [' oftag'], name)


class SmallerTests(SimpleTestCase):
    def test_what_is_off_is_grayed(self):
        """A login or a port that is disabled is a state, not an alarm: its chip is gray, quieter than the green of
        what is on, and no longer the one solid chip on its page. What wants looking at (a certificate running out, a
        name not in DNS yet, a place for backups that cannot be reached) is not "off"."""
        core = bare((HERE / 'static/ui/core.css').read_text())
        self.assertIn('.tag.off { border-color: var(--line-strong); background: var(--line); color: var(--ink); }', core)
        for selector, body in re.findall(r'(\.tag[^{]*)\{([^}]*)\}', core):
            self.assertNotIn('--of-off', body, selector)
        self.assertNotIn('tag off', (HERE / 'templates/inventory/server.html').read_text())

    def test_a_phones_map_tools_keep_their_places_as_edit_is_switched(self):
        """The zoom buttons and Print step aside for the edit tools: they stand together before Rotate, Layers and
        Measure, which so stay under the finger."""
        sheet = bare((HERE / 'static/inventory/map.css').read_text())
        self.assertRegex(sheet, r'\.editing \.maptools > \.group, \.editing #printbtn \{ display: none; \}\s*'
                                r'\.maptools > \.group \{ order: -2; \}\s*\.maptools > #printbtn \{ order: -1; \}')

    def test_a_dot_between_two_things_stays_with_the_first(self):
        """Where a line folds, it folds after the dot: a line that begins with one reads as a bullet of a list."""
        script = (HERE / 'static/inventory/map.js').read_text()
        self.assertIn('several ? `${here.building}\\u00A0· ${here.name.length > 16', script)          # (and a short floor's name stays whole)
        self.assertIn('`${modelLink(d.model_id, d.model)}\\u00A0· <span class="keep">${esc(t.name)}</span>`', script)


class GrowingBoxTests(SimpleTestCase):
    def test_every_box_for_more_than_a_line_grows_with_its_words(self):
        """Notes, and a name where its place is narrow, are typed in a box that folds them as the page does ({% grows %},
        .grows): a box of one line showed a slice of what was being changed, and one of a fixed height the first two
        lines of it. So no page and no script writes a textarea of its own."""
        self.assertEqual([path.name for path in TEMPLATES if '<textarea' in path.read_text()], [])
        self.assertEqual({path.name: path.read_text().count('<textarea') for path in SCRIPTS if '<textarea' in path.read_text()}, {'map.js': 1})          # (notesBox, the same piece drawn by the map's script)
        for path in TEMPLATES:
            for box in re.findall(r'<input[^>]*name="[^"]*notes?"[^>]*>', path.read_text()):
                self.fail(f'{path.name}: a box of one line for notes: {box}')

    def test_what_holds_the_box_open_is_what_is_in_it(self):
        """The words written again behind the box (data-said) are its own, as is what an empty one says (data-hint), and
        neither is taken for markup."""
        said = grows('f', 3, '-notes', said='<b> "one"\n& two', hint='e.g. "this"', label='Notes on x', most=200)
        self.assertEqual(said, '<span class="grows" data-said="&lt;b&gt; &quot;one&quot;\n&amp; two" data-hint="e.g. &quot;this&quot;"><textarea name="f3-notes" rows="1" cols="15" '
                               'placeholder="e.g. &quot;this&quot;" aria-label="Notes on x" maxlength="200">\n&lt;b&gt; &quot;one&quot;\n&amp; two</textarea></span>')
        name = grows('f3-name', said='Handbook', one=True, required=True, label='Name of Handbook.pdf', ending='.pdf', warns='It has a link.', cls='title', least=12)
        self.assertEqual(name, '<span class="grows title" data-said="Handbook"><textarea name="f3-name" rows="1" cols="12" aria-label="Name of Handbook.pdf, before .pdf" '
                               'data-warns="It has a link." data-one spellcheck="false" autocomplete="off" required>\nHandbook</textarea></span>')
        self.assertIn(' cols="10">\n</textarea>', grows('x', said=None))
        self.assertIn(' cols="64">', grows('x', said='n' * 90))


class SearchTests(SimpleTestCase):
    def test_a_path_is_broken_after_a_slash_and_an_address_at_its_at(self):
        """Found in the 1.2 look: on a phone a backup location's folder broke wherever the line ended, "backu" over
        "ps"; and in the last pass over it, a file's ending: "Announcement.m4" over "a"."""
        self.assertEqual(breakable('jdoe@example.org'), 'jdoe<wbr>@example.org')
        self.assertEqual(breakable('/mnt/nas/backups'), '/<wbr>mnt/<wbr>nas/<wbr>backups')
        self.assertEqual(breakable('C:\\Backups\\<old>'), 'C:\\<wbr>Backups\\<wbr>&lt;old&gt;')
        self.assertEqual((breakable('Announcement.m4a'), breakable('a.tar.gz'), breakable('.env')), ('Announcement<wbr>.m4a', 'a.tar<wbr>.gz', '.env'))
        self.assertEqual((breakable('Enrollment guide.pdf'), breakable('Our announcement.m4a')), ('Enrollment guide.pdf', 'Our announcement<wbr>.m4a'))          # (a short last word goes to the next line whole: ".pdf" was left on a line alone)
        self.assertEqual((breakable('it'), breakable('')), ('it', ''))
        self.assertEqual(breakable('0123abcd' * 8), '<wbr>'.join(['0123abcd'] * 8))          # (a file's SHA-256: its lines end where a group of it does)

    def test_a_rows_buttons_are_the_same_ones_read_and_edited(self):
        """Found in the 1.2 look: with Edit on, a file's and a backup's Download became a bare icon, and read in a
        laptop's window two buttons stood one over the other. They stand on one line, and what makes one an icon is the
        room its list has, never Edit."""
        sheets = {p.name: p.read_text() for p in SHEETS}
        for name, text in sheets.items():
            self.assertNotRegex(text, r'\.editing[^{]*download[^{]*\{ display: none', name)
        self.assertNotRegex(sheets['core.css'], r'td\.end \.actions[^{]*\{ flex-wrap: wrap')

    def test_turn_on_edit_is_pressed_where_it_is_said(self):
        """Found in the 1.2 look: some places that say "Turn on Edit" had it as a button that does, and others in plain
        words, which send whoever reads them to look for the switch."""
        said = 0
        for path in TEMPLATES:
            text = path.read_text()
            for at in re.finditer('Turn on Edit', text):
                said += 1
                self.assertEqual(text[:at.start()].rsplit('<', 1)[-1], 'button type="button" class="link" data-edit-on>', f'{path.name}: {text[at.start() - 60:at.end() + 30]}')
        self.assertGreater(said, 10)

    def test_what_the_search_finds_is_named_in_full(self):
        """Names of a kind begin alike (CAM-PRIMARY-PLAYGROUND-NORTH, -SOUTH): cut short, eight results read the same.
        A name takes a second line where it must; nothing in the list of results is cut with an ellipsis. What stands
        at the end (an address, how many there are) shares the name's line, and where it is has the whole width under
        them."""
        frame = bare((HERE / 'static/ui/frame.css').read_text())
        for selector, body in re.findall(r'(#findresults[^{]*)\{([^}]*)\}', frame):
            self.assertNotIn('text-overflow', body, selector)
            self.assertNotIn('nowrap', body, selector)
        self.assertRegex(frame, r'#findresults \.what b \{[^}]*overflow-wrap: anywhere;')
        script = (HERE / 'static/ui/ui.js').read_text()
        self.assertIn('<div><div><span><b>${told(r.name)}</b>', script)
        self.assertIn("${under(r) && `<small>${under(r)}</small>`}</div></a>`", script)
        self.assertIn("r.where.split(', ').map((part) => `<span>${esc(part)}</span>`).join(', ')", script)
        self.assertIn('#findresults small > span { display: inline-block; }', frame)


class BarTests(SimpleTestCase):
    def test_a_phones_bar_is_not_taken_for_a_wider_one(self):
        """The bar is measured form by form, from none on. On a phone nothing is measured, and its one form stays on:
        taken off even for a moment, the page is laid out three times as it comes in, not once."""
        script = (HERE / 'static/ui/stack.js').read_text()
        first = re.search(r'const measure = \(\) => \{(.*?)if \(PHONE\.matches\) return', script, re.S).group(1)
        self.assertIn("plain(PHONE.matches ? ['compact'] : []);", first)
        self.assertNotRegex(first, r'(form|plain)\(\[\]\)')

    def test_the_forms_the_bar_takes_are_the_ones_drawn(self):
        """The bar's script measures each form the bar may take and sets it; the stylesheet draws it. A form named by
        one alone would never show, or change nothing; one the script did not take off again would stay on."""
        script = (HERE / 'static/ui/stack.js').read_text()
        named = set(re.findall(r"'([a-z-]+)'", re.search(r'const FORMS = (\[.*?\]);', script).group(1)))
        self.assertEqual(named, {'short-who', 'snug', 'unnamed', 'tight', 'short-edit', 'compact'})
        taken_off = set(re.findall(r"'([a-z-]+)'", re.search(r'bar\.classList\.remove\(([^)]*)\)', script).group(1)))
        self.assertEqual(taken_off, named)
        frame = bare((HERE / 'static/ui/frame.css').read_text())
        drawn = {name for said in re.findall(r'\.topbar((?:\.[a-z-]+|:(?:is|not)\([^)]*\))+)', frame) for name in re.findall(r'\.([a-z-]+)', said)}
        self.assertLessEqual(named, drawn)
        # (No width of window says which sections, names or buttons the bar shows: only how close its pieces stand,
        # and a phone's two narrowest screens, where the logo goes.)
        for width, rules in re.findall(r'@media \(max-width: ([0-9.]+rem)\) \{((?:[^{}]|\{[^{}]*\})*)\}', frame):
            for selector in re.findall(r'([^{};]*\.topbar[^{]*)\{', rules):
                self.assertIn((width, ' '.join(selector.split())), {('59.99rem', '.topbar'), ('24.24rem', '.topbar:has(.editswitch):has(nav > a:nth-child(4)) > .brand')}, selector)

    def test_settings_is_in_the_bar_or_in_the_account_menu(self):
        """A phone's bar has no room for Settings among the sections: its link is written twice, and each form of
        the bar shows one of the two."""
        bar = (HERE / 'templates/inventory/_bar.html').read_text()
        self.assertEqual(len(re.findall(r'<a class="unless-compact" href="\{% url \'settings\' %\}"', bar)), 1)
        self.assertEqual(len(re.findall(r'<a class="if-compact" href="\{% url \'settings\' %\}"', bar)), 1)
        frame = bare((HERE / 'static/ui/frame.css').read_text())
        self.assertIn('.topbar.compact .unless-compact, .topbar:not(.compact) .if-compact { display: none; }', frame)

    def test_the_count_on_a_phones_account_button_stays_in_the_window(self):
        """The count of who waits stands a little over the corner of what leads to them. A phone's account button
        reaches the top of the window: there the count stands at the button's own top, where all of it is seen."""
        frame = bare((HERE / 'static/ui/frame.css').read_text())
        self.assertIn('.topbar nav a > .due, .who > summary > .due { position: absolute; inset-block-start: calc(var(--s-1) * -1);', frame)
        self.assertIn('.topbar.compact .who > summary > .due { inset-block-start: 0; }', frame)


class PageTests(SimpleTestCase):
    def test_a_page_draws_its_scrollbar_whether_or_not_it_scrolls_and_the_map_has_none(self):
        """Every page keeps the scrollbar's place, so the bar does not shift from a short page to a long one, and
        draws the scrollbar in it: room kept with nothing in it reads as a page cut off at its right edge. The map
        never scrolls, and keeps no place for one."""
        root = re.search(r'(?<![\w-])html \{[^{}]*\}', bare((HERE / 'static/ui/core.css').read_text())).group(0)
        self.assertIn('overflow-y: scroll;', root)
        self.assertNotIn('scrollbar-gutter', root)
        self.assertIn('html { overflow-y: auto; }', bare((HERE / 'static/inventory/map.css').read_text()))

    def test_a_copied_link_says_what_it_does_by_its_button(self):
        """Whom a copied link lets in is said aloud and where it was pressed, in a note that goes by itself: not
        under the bar, where a save says what it did."""
        script = (HERE / 'static/ui/ui.js').read_text()
        pressed = script[script.index("const button = e.target.closest('button[data-copy]');"):]
        pressed = pressed[:pressed.index('\n  });')]
        self.assertIn('announce(said);', pressed)
        self.assertIn('if (link) copiedNote(button, said);', pressed)
        self.assertNotIn('editnote', pressed)
        self.assertRegex(bare((HERE / 'static/ui/core.css').read_text()), r'\.copiednote \{ position: fixed; z-index: var\(--z-over\);[^{}]*pointer-events: none;')


# ---------- the tints the stylesheet mixes, worked out again ----------

def _linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _oklab(color):
    r, g, b = (_linear(int(color[i:i + 2], 16) / 255) for i in (1, 3, 5))
    l, m, s = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b, 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b, 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    l, m, s = l ** (1 / 3), m ** (1 / 3), s ** (1 / 3)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _hex(lab):
    L, a, b = lab
    l, m, s = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    back = lambda c: 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return '#' + ''.join(f'{round(255 * min(1, max(0, back(max(0, c))))):02x}' for c in rgb)


class Tokens:
    """tokens.css as the browser reads it: each name's value, with the names it asks for filled in and its mixes mixed.
    (dark: as a dark page has them, dark.css laid over it.)"""

    def __init__(self, dark=False, **chosen):
        self.said = {}
        for sheet in (TOKENS, NIGHT) if dark else (TOKENS,):
            root = re.search(r':root[^{]*\{(.*?)\n  \}', bare(sheet.read_text()), re.S).group(1)
            self.said.update({name: value.strip() for name, value in re.findall(r'(--[a-z0-9-]+)\s*:\s*([^;]+);', root)})
        self.said.update(chosen)

    def color(self, name):
        return self._value(self.said[name])

    def _value(self, text):
        text = text.strip()
        while 'var(' in text:
            text = re.sub(r'var\((--[a-z0-9-]+)\)', lambda m: self.said[m.group(1)], text)
        if text in ('white', 'black'):
            return '#ffffff' if text == 'white' else '#000000'
        if text.startswith('#'):
            return text
        inner = re.fullmatch(r'color-mix\(in oklab,\s*(.+)\)', text, re.S).group(1)
        depth, cut = 0, None
        for n, char in enumerate(inner):            # the comma between the two colors, not one inside either of them
            depth += (char == '(') - (char == ')')
            if char == ',' and not depth:
                cut = n
        one, other = inner[:cut].strip(), inner[cut + 1:].strip()
        share = re.search(r'\s(\d+(?:\.\d+)?)%$', one)
        first = float(share.group(1)) / 100
        a, b = _oklab(self._value(one[:share.start()])), _oklab(self._value(re.sub(r'\s\d+(?:\.\d+)?%$', '', other)))
        return _hex(tuple(x * first + y * (1 - first) for x, y in zip(a, b)))


class ReadableTests(SimpleTestCase):
    # What is written on what, and how far apart they must stand (4.5 for writing, 7 for the text itself, 3 for the edge of a box).
    PAIRS = [('--ink', '--surface', 7), ('--ink', '--ground', 7), ('--ink', '--sunken', 7), ('--ink', '--main-soft', 7), ('--ink', '--highlight-soft', 7),
             ('--ink-2', '--surface', 4.5), ('--ink-2', '--ground', 4.5), ('--ink-2', '--sunken', 4.5), ('--ink-2', '--main-soft', 4.5),
             ('--ink-3', '--surface', 4.5), ('--ink-3', '--sunken', 4.5), ('--ink-3', '--ground', 4.5), ('--ink-3', '--main-soft', 4.5), ('--ink-3', '--main-wash', 4.5), ('--edge', '--surface', 3),
             ('--main-ink', '--surface', 4.5), ('--main-ink', '--main-soft', 4.5), ('--main-ink', '--main-wash', 4.5), ('--main-ink', '--sunken', 4.5),
             ('--on-main', '--main', 4.5), ('--on-main', '--main-deep', 4.5), ('--on-main', '--of-off', 4.5),
             ('--highlight-ink', '--highlight-soft', 4.5), ('--highlight-ink', '--highlight-wash', 4.5), ('--highlight-ink', '--surface', 4.5), ('--on-highlight', '--highlight', 4.5),
             ('--danger', '--surface', 4.5), ('--danger', '--danger-soft', 4.5), ('--danger-deep', '--danger-soft', 4.5), ('--on-danger', '--danger', 4.5),
             ('--good', '--good-soft', 4.5), ('--info', '--info-soft', 4.5)]
    # What a dark page asks beyond those: there the main color and the highlight are also seen as shapes against the
    # dark (a button, a line, a ring: 3 to 1, a button on a menu a little less), the main color is also written on
    # the page itself and on what floats over it, as all writing is, and a room's outline stands on the dark map.
    BY_NIGHT = [('--main', '--surface', 3), ('--main', '--raised', 2.8), ('--highlight', '--surface', 3), ('--main-ink', '--ground', 4.5), ('--main-ink', '--raised', 4.5),
                ('--ink', '--raised', 7), ('--ink-2', '--raised', 4.5), ('--ink-3', '--raised', 4.5), ('--ink-3', '--highlight-soft', 4.5), ('--of-outline', '--map-ground', 4.5)]

    def test_the_mixer_here_mixes_as_a_browser_does(self):
        self.assertEqual((_hex(_oklab(appearance.MAIN)), _hex(_oklab('#ffffff')), _hex(_oklab('#000000'))), (appearance.MAIN, '#ffffff', '#000000'))
        mixed = Tokens(**{'--a': 'color-mix(in oklab, #ff0000 50%, #0000ff)'}).color('--a')
        self.assertEqual(mixed, '#8c53a2')                 # what browsers give for red and blue, half and half, in oklab

    def test_whatever_two_colors_are_chosen_what_is_written_can_be_read(self):
        mains = [appearance.MAIN, '#0f766e', '#1b2a5c', '#000000', '#ffffff', '#ffe066', '#7dd3fc', '#ff0000', '#6d28d9', '#b45309']
        highlights = [appearance.HIGHLIGHT, '#e0b020', '#f59e0b', '#111827', '#fde047', '#ffffff', '#7c3aed', '#16a34a']
        # Those, each with each; and every one of the 216 "web-safe" colors (six steps of red, of green and of blue)
        # as the main color and as the highlight, so that no band of colors in between goes untried.
        steps = ('00', '33', '66', '99', 'cc', 'ff')
        every = ['#' + r + g + b for r in steps for g in steps for b in steps]
        tried = [(main, highlight) for main in mains for highlight in highlights] + [(color, highlights[0]) for color in every] + [(mains[0], color) for color in every]
        self.assertEqual(len(tried), 512)
        for main, highlight in tried:
            # (by day, and by night: on a dark page, with the two as the server gives them for one)
            for when, tokens, pairs in (('', Tokens(**appearance.shades(main, highlight)), self.PAIRS),
                                        (' on a dark page', Tokens(dark=True, **appearance.night(main, highlight)), self.PAIRS + self.BY_NIGHT)):
                for writing, ground, least in pairs:
                    stands = appearance.contrast(tokens.color(writing), tokens.color(ground))
                    self.assertGreaterEqual(round(stands, 2), least, f'{writing} on {ground}{when}, with main {main} and highlight {highlight}: {stands:.2f}')

    def test_the_two_colors_the_program_comes_with_read_on_the_page(self):
        """The pair a copy has until it chooses its own (tokens.css, and the same as the hosting file's defaults): white
        writing on the main color (a button), the main color as writing on the page (a link, a heading), and writing on
        the highlight. (The gold itself stands only about 2 to 1 against the page, as it did for any copy that chose it:
        it is drawn as edges, rings and fills, never as writing.)"""
        tokens = Tokens()
        self.assertEqual((tokens.color('--main'), tokens.color('--highlight')), (appearance.MAIN, appearance.HIGHLIGHT))
        for writing, ground, least in (('#ffffff', '--main', 4.5), ('--main', '--ground', 4.5), ('--main', '--surface', 4.5), ('--main-ink', '--ground', 4.5),
                                       ('--on-highlight', '--highlight', 4.5)):
            stands = appearance.contrast(*(tokens.color(c) if c.startswith('--') else c for c in (writing, ground)))
            self.assertGreaterEqual(round(stands, 2), least, f'{writing} on {ground}: {stands:.2f}')

    def test_a_dark_page_has_the_two_colors_as_the_server_would_give_them(self):
        """What dark.css says of the pair the program comes with is what the server works out for any pair
        (appearance.night): a copy that chose that pair itself looks, by night too, as one that chose nothing. And
        what the rule is for holds for the built-in pair and for hard ones: the main color stands out from the dark
        surface as a button does, white is still read on it, and it is written in its own hue, lighter."""
        tokens, made = Tokens(dark=True), appearance.night(appearance.MAIN, appearance.HIGHLIGHT)
        self.assertEqual({name: tokens.color(name) for name in made}, made)
        self.assertEqual(appearance.by_night(appearance.MAIN, appearance.HIGHLIGHT), {})
        self.assertEqual(set(appearance.by_night('#1b2a5c', appearance.HIGHLIGHT)), {'--main', '--main-ink'})
        self.assertEqual(set(appearance.by_night(appearance.MAIN, '#111827')), {'--highlight', '--on-highlight'})
        self.assertEqual(tokens.said['--surface'], f'color-mix(in oklab, var(--main) 4%, {appearance.NIGHT})')
        for main in (appearance.MAIN, '#1b2a5c', '#000000', '#ffffff', '#ffe066', '#ff0000', '#7a0019'):
            made = appearance.night(main, '#111827')
            self.assertGreaterEqual(appearance.contrast(made['--main'], appearance.NIGHT), 3.25, main)
            self.assertGreaterEqual(round(appearance.contrast(made['--main'], '#ffffff'), 2), 4.5, main)
            self.assertGreaterEqual(appearance.contrast(made['--highlight'], appearance.NIGHT), 3.25, main)
            self.assertGreaterEqual(appearance.contrast(made['--on-highlight'], made['--highlight']), 4.5, main)
        # The hue is kept as a color is made lighter (a mix with white would leave a navy gray): a navy's stays blue,
        # a maroon's red; and what has no hue (black, white, a gray) is given none.
        hue = lambda color: (lambda r, g, b: 'red' if r > g and r > b else 'green' if g > b else 'blue')(*appearance.parts(color))
        self.assertEqual([hue(appearance.night(main, appearance.HIGHLIGHT)[name]) for main in ('#1b2a5c', '#7a0019', '#14532d') for name in ('--main', '--main-ink')],
                         ['blue', 'blue', 'red', 'red', 'green', 'green'])
        for gray in ('#000000', '#ffffff', '#808080'):
            self.assertEqual(len(set(appearance.parts(appearance.night(gray, appearance.HIGHLIGHT)['--main-ink']))), 1, gray)
