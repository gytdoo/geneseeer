"""How this copy looks: its name, its logo, its two colors and the colors of its cables.

All of it is set on Settings → Appearance and kept in the data folder (hosting.json, and the logo as a picture
under media/brand), so the program itself carries nothing that belongs to one place: a school district, a
business or a home each make it theirs there. With nothing set it is Geneseeer, green and gold, under the mark that
comes with the program (icons.py).

The two colors are the main one (buttons, links, headings) and the highlight (what wants attention). The
stylesheet mixes every shade the pages use of either from the one that was picked (tokens.css); what is seen to
here is that the one picked can be read: a main color too pale for white writing is darkened until it is not.

Nothing here needs the rest of the app running, so the tray icon reads it too.
"""
import hashlib
import io
import os

from config import hosting

from . import cables, icons

MAIN, HIGHLIGHT = hosting.FIELDS['color_main'][0], hosting.FIELDS['color_highlight'][0]       # what the stylesheet is written in
DARK, WHITE, BLACK = '#192128', '#ffffff', '#000000'      # (DARK: the dark writing a highlight is given where it reads better than white, the built-in one's too (tokens.css), near the pages' own; set here, so that what is checked is what is shown)
LOGO_SIZE = 512             # the most pixels a logo is kept at, on its longer side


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


def css():
    """What a page adds to the stylesheet for this copy's colors; nothing when they are the ones it was written in."""
    saved = hosting.load()
    made = shades(saved['color_main'], saved['color_highlight'])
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
