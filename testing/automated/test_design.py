"""The design core is the one place a color, a length or a timing is written, and these tests hold the rest of the
interface to it.

static/ui/tokens.css names every color, size, space and timing. Every other stylesheet and every template asks for
one of those by name, and every script for its colors and timings: a color, a length or a duration written in
another stylesheet, or a color or a duration in a script, is how a page comes to look unlike its neighbors, so here
it fails a test instead. The tints the stylesheet mixes from
an installation's two colors are worked out again here, for a spread of colors, and held to what can be read.
"""
import re
from pathlib import Path

from django.test import SimpleTestCase

import inventory
from inventory import appearance

HERE = Path(inventory.__file__).resolve().parent
TOKENS = HERE / 'static' / 'ui' / 'tokens.css'
SHEETS = sorted(p for p in list((HERE / 'static' / 'ui').glob('*.css')) + list((HERE / 'static' / 'inventory').glob('*.css')) if p != TOKENS)
SCRIPTS = sorted(list((HERE / 'static' / 'ui').glob('*.js')) + list((HERE / 'static' / 'inventory').glob('*.js')))
TEMPLATES = sorted((HERE / 'templates').rglob('*.html'))

# The widths at which a layout changes: a window's (@media) and a part's own room (@container). A stylesheet
# cannot ask a token for these, so they are the one kind of length written outside tokens.css, and these are all of them.
WINDOWS = {'22.49rem', '24.24rem', '30rem', '47.99rem', '48rem', '59.99rem', '61.99rem', '74.99rem', '89.99rem', '95.99rem'}        # (24.24: where the bar of a login with four sections and Edit has room for the logo; 30: a phone held upright; 95.99: a laptop's, where a list's columns close up; 89.99: narrower, where its addresses and buttons fold too)
ROOMS = {'19rem', '26rem', '30rem', '46rem', '10em'}          # (19: a panel made narrower than it starts; 46: also where the map's tools go to their icons; 10em: a list's own ems, a tenth of the room its table needs, where its rows become cards: core.css, .tablewrap)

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
        for sheet in SHEETS + [TOKENS]:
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
        for path in SHEETS + SCRIPTS + TEMPLATES + [TOKENS] + sorted(HERE.glob('*.py')) + sorted((HERE / 'templatetags').glob('*.py')):
            text = path.read_text()
            asked |= set(re.findall(r'var\((--[a-z0-9-]+)', text)) | set(re.findall(r'''(?:token|ms)\(['"`](--[a-z0-9-]+)''', text))
            asked |= {f'--{name}' for name in re.findall(r"tone\('([a-z0-9-]+)'\)", text)} | set(re.findall(r"'(--[a-z0-9-]+)'", text))
        local = {'--tint', '--part', '--size', '--turn', '--gap', '--line-label', '--room', '--panel-end', '--units', '--fy', '--fan', '--cards-under', '--held'}          # a part's own, set where it is used (--room: by map.js, as it measures; --panel-end: the panel's, in frame.css; --units: a band of a rack's front; --fy, --fan: the column an open holder's devices are spread on, by map.js; --cards-under: the room a list's table needs, by stack.js)
        self.assertEqual(sorted(asked - named - local), [], 'asked for, but not in tokens.css')
        self.assertEqual(sorted(named - asked), [], 'in tokens.css, but asked for nowhere')

    def test_a_part_never_gives_a_token_another_value(self):
        """A stylesheet may give a part a value of its own (--gap, --size), under a name of its own. Under a token's
        name, everything inside that part would be drawn with it: the edge of a box with a length, say."""
        named = set(re.findall(r'(--[a-z0-9-]+)\s*:', bare(TOKENS.read_text())))
        for sheet in SHEETS:
            again = set(re.findall(r'(?<![\w(-])(--[a-z0-9-]+)\s*:', bare(sheet.read_text()))) & named
            self.assertEqual(sorted(again), [], f'{sheet.name} gives a token a value of its own')

    def test_a_list_is_cards_by_its_own_room(self):
        """The rules that make cards of a list's rows stand once, in a query of the list's own room, which asks in the
        list's ems: what the list's table needs, which stack.js reads off it, is given to the list as its font size.
        The stylesheet and the script must name it alike."""
        core = bare((HERE / 'static' / 'ui' / 'core.css').read_text())
        self.assertEqual(core.count('@container list (max-width: 10em) {'), 1)
        self.assertEqual(core.count('container: list / inline-size; font-size: calc(var(--cards-under, 0%) / 10); --cards-under: initial;'), 1)
        self.assertIn("setProperty('--cards-under'", (HERE / 'static' / 'ui' / 'stack.js').read_text())

    def test_a_template_comment_is_closed_on_its_own_line(self):
        """{# ... #} is a comment on one line only: one carried over a line is not one, and is drawn as text (in the
        head, it would end the head there, and what follows would fall into the page). A longer one is {% comment %}."""
        for path in TEMPLATES:
            for n, line in enumerate(path.read_text().splitlines(), 1):
                self.assertFalse(line.count('{#') > line.count('#}'), f'{path.name}:{n}: a comment left open at the end of its line')

    def test_templates_style_nothing_themselves(self):
        """A template says what a thing is (its class) and, where a color or a share is data, hands it over as a
        custom property: style="--tint:#aabbcc". How anything looks is the stylesheets' business alone."""
        for path in TEMPLATES:
            text = path.read_text()
            for style in re.findall(r'\sstyle="([^"]*)"', text):
                self.assertRegex(style, r'^(--[a-z-]+:[^;]+;?)+$', f'{path.name}: style="{style}"')
            self.assertNotIn('<style', text, f'{path.name}: a stylesheet of its own')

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
HOOKS = {'undo', 'printing', 'ghost', 'add', 'switched'}
# Classes a stylesheet dresses that are put on from what the data says (a jack's state, a row of free ports) or
# by the map library, so that no template or script spells them out as a class.
FROM_DATA = {'free', 'lit', 'cable', 'mixed', 'plain', 'sure', 'legend', 'mapbody', 'mapstage', 'marker-icon', 'ref-device', 'holder'}       # (holder: a marker that stands for more than itself: a rack's, a cart's, a shelf's, a stack's)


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
    for path in SCRIPTS + [HERE / 'templatetags' / 'assets.py', HERE / 'icons.py']:
        text = path.read_text()
        for value in re.findall(r'class=\\?"([^"]*)"', text):
            note(re.sub(r'\$\{[^}]*\}|\{[^}]*\}', ' ', value), path.name)
        for inside in re.findall(r'classList\.(?:add|remove|toggle|contains)\(([^)]*)\)', text):
            note(' '.join(re.findall(r"'([\w-]+)'", inside)), path.name)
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
    """tokens.css as the browser reads it: each name's value, with the names it asks for filled in and its mixes mixed."""

    def __init__(self, **chosen):
        root = re.search(r':root[^{]*\{(.*?)\n  \}', bare(TOKENS.read_text()), re.S).group(1)
        self.said = {name: value.strip() for name, value in re.findall(r'(--[a-z0-9-]+)\s*:\s*([^;]+);', root)}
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
        for main, highlight in tried:
            tokens = Tokens(**appearance.shades(main, highlight))
            for writing, ground, least in self.PAIRS:
                stands = appearance.contrast(tokens.color(writing), tokens.color(ground))
                self.assertGreaterEqual(round(stands, 2), least, f'{writing} on {ground}, with main {main} and highlight {highlight}: {stands:.2f}')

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
