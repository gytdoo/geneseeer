"""How this copy looks: its name, its logo, its two colors and the colors of its cables.

All of it is set on Settings → Appearance and kept in the data folder (hosting.json, and the logo as a picture
under media/brand), so the program itself carries nothing that belongs to one place: a school district, a
business or a home each make it theirs there. With nothing set it is Geneseeer, green and gold, under the mark that
comes with the program (icons.py).

The two colors are the main one (buttons, links, headings) and the highlight (what wants attention). The
stylesheet mixes every shade the pages use of either from the one that was picked (tokens.css); what is seen to
here is that the one picked can be read: a main color too pale for white writing is darkened until it is not.
A dark page (dark.css) is given its own of each, worked out here from the same two: by_night.

Nothing here needs the rest of the app running, so the tray icon reads it too.
"""
import functools
import hashlib
import io
import os
import re

from config import hosting

from . import cables, icons

MAIN, HIGHLIGHT = hosting.FIELDS['color_main'][0], hosting.FIELDS['color_highlight'][0]       # what the stylesheet is written in
DARK, WHITE, BLACK = '#192128', '#ffffff', '#000000'      # (DARK: the dark writing a highlight is given where it reads better than white, the built-in one's too (tokens.css), near the pages' own; set here, so that what is checked is what is shown)
NIGHT = '#16191b'           # the surface of a dark page, before a little of the main color is mixed into it (dark.css says the same)
APART = 3.3                 # how far a button or a line must stand from that surface to be seen as a shape (3 to 1 is wanted, with a little to spare)
LOST = 1.5                  # ...and a logo, which is only to be made out: under this it is all but lost there
LIGHT = 0.8                 # how light the main color is where it is written on a dark page (0 black, 1 white)
LINE = 4.5                  # ...and a line drawn on the dark map: as far as writing, being thin, and broken
LOGO_SIZE = 512             # the most pixels a logo is kept at, on its longer side
LOOK = 64                   # ...and the size it is looked over at, to tell whether a dark page would lose it: enough to tell, and quick


# ---------- colors ----------

def parts(color):
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def darker(color, share):
    """The color with this share of black mixed into it (0 to 1)."""
    return '#' + ''.join(f'{round(a - a * share):02x}' for a in parts(color))


def contrast(one, other):
    """How well two colors stand apart, 1 to 21, as the accessibility guidelines reckon it: 4.5 is enough for writing."""
    def light(color):
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (p / 255 for p in parts(color))]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def readable(color):
    """The color, darkened step by step until white writing can be read on it."""
    for step in range(21):
        shade = darker(color, step / 20)
        if contrast(shade, WHITE) >= 4.5:
            return shade
    return BLACK


# A dark page: a color is made lighter with its hue kept, which a mix with white would wash out. Lightness, hue and
# strength are told apart as the eye has them (OKLab, the measure the stylesheets mix in).

def _lab(color):
    """The color as [how light it is, 0 to 1; and its two measures of hue and strength]."""
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (p / 255 for p in parts(color)))
    l, m, s = ((0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3), (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3),
               (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3))
    return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s]


def _shown(light, a, b):
    """...and back to a color a screen shows: None where no screen can."""
    l, m, s = (light + 0.3963377774 * a + 0.2158037573 * b) ** 3, (light - 0.1055613458 * a - 0.0638541728 * b) ** 3, (light - 0.0894841775 * a - 1.2914855480 * b) ** 3
    linear = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    if not all(-0.0001 <= c <= 1.0001 for c in linear):
        return None
    return '#' + ''.join(f'{round(255 * min(1, max(0, 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055))):02x}' for c in linear)


def at(color, light):
    """The color at this lightness (0 black, 1 white), its hue kept, with as much of its strength as a screen can
    show there."""
    _, a, b = _lab(color)
    for less in range(41):          # (what no screen can show loses strength a fortieth at a time, until one can; with none left it is a gray)
        shade = _shown(light, a * (1 - less / 40), b * (1 - less / 40))
        if shade:
            return shade
    return WHITE


def lifted(color, least=APART):
    """The color as it is where it stands this far from a dark page's surface; made lighter a little at a time,
    its hue kept, until it does, where it would be lost there."""
    if contrast(color, NIGHT) >= least:
        return color
    start = _lab(color)[0]
    for step in range(1, 201):
        shade = at(color, min(1, start + step / 200))
        if contrast(shade, NIGHT) >= least:
            return shade
    return WHITE


def night(main, highlight):
    """This copy's two colors as a dark page has them, as {the stylesheet's name for it: the color}.
    The main color is the one a light page has (white reads on that one), lifted until it stands out from the dark
    surface as a button must, and no further, so that white still reads on it. Where it is written (a link, a
    heading) it is the same hue, light. The highlight is the one chosen, lifted only if it would be lost against
    the dark, with whichever of dark and white reads better on it, as by day."""
    high = lifted(highlight)
    on = DARK if contrast(DARK, high) >= contrast(WHITE, high) else WHITE
    return {'--main': lifted(readable(main)), '--main-ink': at(main, LIGHT), '--highlight': high, '--on-highlight': on if contrast(on, high) >= 4.6 else BLACK}


def by_night(main, highlight):
    """What a page tells the stylesheet of this copy's two colors where it is dark (dark.css), as shades() does for
    a light page: nothing for a color left as the stylesheets have it."""
    made = night(main, highlight)
    return {name: color for name, color in made.items() if (main != MAIN and name.startswith('--main')) or (highlight != HIGHLIGHT and 'highlight' in name)}


def shades(main, highlight):
    """What a page tells the stylesheet of this copy's two colors, as {the stylesheet's name for it: the color}.
    The stylesheet mixes every tint it needs from the two (tokens.css), so this is only the colors themselves:
    the main one, darkened if need be until white writing can be read on it, and the highlight, with whichever
    of dark and white reads better on it (black itself for the few colors neither reads on well enough). A color
    left as the stylesheet has it gives nothing."""
    out = {}
    if main != MAIN:
        out['--main'] = readable(main)
    if highlight != HIGHLIGHT:
        on = DARK if contrast(DARK, highlight) >= contrast(WHITE, highlight) else WHITE
        out.update({'--highlight': highlight, '--on-highlight': on if contrast(on, highlight) >= 4.6 else BLACK})       # (a color in the middle: only black is far enough from it; 4.5 to 1 is wanted, with a little to spare)
    return out


def css(dark=False):
    """What a page adds to the stylesheet for this copy's colors (dark: where the page is dark); nothing when they
    are the ones it was written in."""
    saved = hosting.load()
    made = (by_night if dark else shades)(saved['color_main'], saved['color_highlight'])
    return ':root,::backdrop{' + ';'.join(f'{name}:{color}' for name, color in made.items()) + '}' if made else ''         # (::backdrop: what dims the page holds the tokens itself, as tokens.css says)


def palette():
    """The colors as they stand, for what is drawn outside the pages (a PDF, the mark, the tray icon):
    {'bar': the main color, darker than the pages have it; 'highlight': the highlight}. (Worked out the same way for
    the main color the program comes with as for any other: a copy that saved that one looks as one that saved nothing.)"""
    saved = hosting.load()
    return {'bar': darker(readable(saved['color_main']), 0.35), 'highlight': saved['color_highlight']}


def cable_kinds():
    """The kinds of cable as the map draws them, each in the color set for it: [what it is filed as, what it is
    called, its color, how its line is broken, whether it is building wiring]."""
    chosen = hosting.load()['cable_colors']
    return [[key, label, chosen.get(key, color), dashes, to_panel] for key, label, color, dashes, to_panel in cables.KINDS]


def cables_by_night():
    """What a dark page adds for the kinds of cable: each one's color made lighter, its hue kept, until a thin line
    of it is seen on a dark floor (the colors were chosen for a light one). As a rule for what the map marks with
    the kind ("c-network": map.js): by day a line's color is written on the line itself, so a light page, and
    paper, know nothing of this."""
    return ''.join(f'.c-{key}{{stroke:{lifted(color, LINE)}}}' for key, _, color, *_ in cable_kinds() if re.fullmatch(r'#[0-9a-f]{6}', color))


# ---------- the name and the logo ----------

def name():
    return hosting.load()['site_name']


def media():
    return hosting.DATA / 'media'


def logo_file():
    """The logo this copy was given, as a file; None while it uses the mark that comes with the program."""
    kept = hosting.load()['logo']
    path = media() / kept if kept else None
    return path if path and path.is_file() else None


@functools.lru_cache(maxsize=8)
def _lost_by_night(path):
    """Whether the picture kept here would be lost on a dark page: it is drawn on a clear ground, and most of what
    is drawn, and most of its outline as well, is so near black that a dark surface swallows it (a crest or a name
    in black or navy, made for white paper). One with no clear ground brings its own; one with a light outline keeps
    its shape; one in a deep color that can still be made out is shown as it is. (Asked once for a picture: its name
    says what is in it.)"""
    from PIL import Image
    try:
        with Image.open(path, formats=['PNG']) as picture:
            picture = picture.convert('RGBA')
            picture.thumbnail((LOOK, LOOK), Image.Resampling.BOX)
            (wide, high), at = picture.size, picture.load()
    except Exception:           # (not the picture its name says it is: shown as it stands)
        return False
    drawn = {(x, y) for y in range(high) for x in range(wide) if at[x, y][3] >= 64}
    if len(drawn) == wide * high:
        return False
    known = {}

    def apart(spot):
        color = '#%02x%02x%02x' % at[spot][:3]
        if color not in known:
            known[color] = contrast(color, NIGHT) >= LOST
        return known[color]
    rim = [(x, y) for x, y in drawn if not {(x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)} <= drawn]
    return 2 * sum(map(apart, drawn)) < len(drawn) and 2 * sum(map(apart, rim)) < len(rim)


def logo_plated():
    """Whether this copy's logo stands on a light plate on a dark page, as it stands on white by day: a logo of its
    own that the dark would lose. The mark that comes with the program takes the page's colors, and needs none."""
    logo = logo_file()
    return bool(logo) and _lost_by_night(str(logo))


def mark():
    """The mark that comes with the program, in this copy's colors, as an SVG file."""
    colors = palette()
    return icons.mark_file(colors['bar'], colors['highlight'])


def logo_address():
    """Where a browser fetches the logo from (see security.brand). The address changes when the picture does, so a
    browser can keep what it fetched for good."""
    logo = logo_file()
    return f'/brand/{logo.name}' if logo else f'/brand/mark-{hashlib.sha256(mark().encode()).hexdigest()[:10]}.svg'


def keep_logo(file):
    """Keep an uploaded picture as the logo: a PNG of at most 512 pixels a side, with any empty margin around it
    trimmed off, under media/brand. Returns its name there, for the setting. ValueError if it is not a picture."""
    from PIL import Image, ImageOps

    from .pictures import FORMATS, NOT_ONE
    out = io.BytesIO()
    try:
        file.seek(0)
        with Image.open(file, formats=FORMATS) as picture:
            picture.seek(0)
            picture = ImageOps.exif_transpose(picture).convert('RGBA')
            edge = picture.getchannel('A').getbbox()
            if edge:
                picture = picture.crop(edge)
                picture.thumbnail((LOGO_SIZE, LOGO_SIZE), Image.Resampling.LANCZOS)
                picture.save(out, 'PNG', optimize=True)
    except Exception:           # whatever the file was, it was not a picture
        raise ValueError(NOT_ONE)
    if not edge:
        raise ValueError('That picture is entirely transparent: there is nothing in it to show.')
    data = out.getvalue()
    kept = f'brand/logo-{hashlib.sha256(data).hexdigest()[:12]}.png'
    path = media() / kept
    path.parent.mkdir(parents=True, exist_ok=True)
    # (Never written over where it stands: backups share it by a hard link, so a write cut short would damage their
    # copies too. The same logo saved again leaves it as it is; a file that is not what its name says is replaced by
    # a new one, made beside it and moved into place.)
    try:
        if path.read_bytes() == data:
            return kept
    except OSError:
        pass
    beside = path.with_name(f'.{path.name}.{os.getpid()}.new')
    beside.write_bytes(data)
    os.replace(beside, path)
    return kept


def sweep_logos():
    """Remove logos that are no longer the one in use: one that was replaced, or kept for a save that was refused."""
    now = hosting.load()['logo']
    for old in (media() / 'brand').glob('logo-*.png'):
        if f'brand/{old.name}' != now:
            old.unlink(missing_ok=True)
