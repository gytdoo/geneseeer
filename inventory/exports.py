"""Turn the inventory or the people list into CSV, Excel or PDF."""
import csv
import ctypes
import io
import re
import threading
from datetime import date
from functools import wraps
from pathlib import Path

from django.http import HttpResponse
from django.utils.http import content_disposition_header

from config import web

from . import access, appearance, cables, security
from .models import Cable, Device, Room

UNPRINTABLE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')

WHERE = {'map': 'On the map', 'cart': 'In a cart', 'person': 'With a person', 'store': 'In storage'}

COLUMNS = ['Building', 'Location', 'Type', 'Name', 'Qty', 'Model', 'Assigned to', 'Memory', 'Storage', 'Connection', 'IP', 'Subnet',
           'Gateway', 'MAC', 'Serial', 'Jack', 'Switch', 'Port', 'Other cables', 'Notes']
# People's own export. The first and the last name stand apart at its end, for whatever reads the file back (an import
# takes them as they are: a whole name does not say where a first name of two words ends); a list to read has each name once.
PEOPLE = ['Name', 'Title', 'Email', 'Phone', 'Building', 'Room', 'Equipment', 'First name', 'Last name']          # (Title: a person's job title, as People calls it)
PEOPLE_READ = PEOPLE[:-2]
KINDS = ('csv', 'xlsx', 'pdf')      # the files a list can be taken away as


MADE = re.compile(r'[a-z0-9]{1,24}')          # what a page asks for a file with (made=), to be told when it begins to come

# The C library's malloc_trim (glibc's; elsewhere there is none): what Python has let go of goes back to the system. A
# whole district's file is made with a hundred megabytes or more, let go of once it is made; left to itself the
# library keeps that, and a server that has made one stays that much larger until it is restarted.
try:
    _give_back = ctypes.CDLL(None).malloc_trim
except (OSError, AttributeError):
    _give_back = None


def out_of_turn(*kinds):
    """For a list page: asked for as one of these files (?export=, the parameter itself) by a login that may take lists
    away as files (access.exports), it is made out of the request's turn (config/web.py, Turns), as a whole district's
    list takes a while to write and the turns are for pages. Asked for otherwise, or by any other login, it waits its
    turn as any page does: adding "export=" to an address goes round nothing. A file asked for with a mark (made=) comes
    with a cookie of that mark, by which the page that asked knows it has begun to come (ui.js: until then, its export
    menu says that the file is being made)."""
    def decorator(view):
        @wraps(view)
        def page(request, *args, **kwargs):
            if request.method in ('GET', 'HEAD') and request.GET.get('export') in kinds and access.exports(request.user):
                with web.aside(request.META):
                    answer = view(request, *args, **kwargs)
                if _give_back:
                    _give_back(0)
                if MADE.fullmatch(request.GET.get('made', '')) and answer.has_header('Content-Disposition'):
                    answer.set_cookie(access.cookie_name('made'), request.GET['made'], max_age=60, samesite='Lax')
                return answer
            return view(request, *args, **kwargs)
        return page
    return decorator


def location(room, floor, building_id, several):
    """Where a device is, within its building: its room (by its label) or, in a building with several floors, the
    floor it is on outside any room."""
    return room or (floor if building_id in several else '')


def address(ip, dhcp):
    """A device's IP address as it is listed: with "(DHCP)" when it is handed out, and last seen at that one."""
    return (f'{ip} (DHCP)' if ip else 'DHCP') if dhcp else ip or ''


# What a device's row is read from: bare columns. (Read as the device and all it mentions, it was a dozen objects for
# each device, and most of the time a whole district's file took.) A switch port is the one it lands on: through its
# wall jack when the jack is patched to one, else its own.
ROW = ('pk', 'person_id', 'floor__building__name', 'floor__building_id', 'floor__name', 'room__number', 'room__name', 'type__name', 'name', 'product_id',
       'product__maker', 'product__name', 'person__first_name', 'person__last_name', 'memory', 'storage', 'connection', 'ip', 'dhcp', 'subnet', 'gateway',
       'mac', 'serial', 'drop_id', 'drop__label', 'drop__x', 'drop__switch_port_id', 'notes')
PORT = ('name', 'switch__name', 'switch__floor__building__hidden', 'switch__type_id')


def device_rows(ids, see, jacks, several):
    """{device id: (whose it is, its row)} for the devices named (a batch: no more than the database takes in one
    question). see: what the reader is shown (access.visible_to), so that a switch they may not see is not named, nor
    what a cable runs to; jacks: whether they see wall jacks; several: the buildings with several floors, where
    something outside any room is said to be on its floor."""
    shown = lambda hidden, kind: hidden in see and (see.types is None or kind in see.types)          # (access.sees_gear, of the columns)
    connections = dict(Device._meta.get_field('connection').flatchoices)
    # What else is plugged into each, in a few words: "HDMI to Projector 3; Phone line to jack P1", leaving out a cable
    # to something the reader may not see.
    others = {}
    for pk, kind, jack, label, far, name, hidden, of in (Cable.objects.filter(device__in=ids).order_by('device', 'pk')
                                                         .values_list('device_id', 'kind', 'to_jack_id', 'to_jack__label', 'to_device_id', 'to_device__name',
                                                                      'to_device__floor__building__hidden', 'to_device__type_id')):
        if jack and jacks:
            others.setdefault(pk, []).append(f'{cables.NAMES[kind]} to jack {label}')
        elif far and shown(hidden, of):
            others.setdefault(pk, []).append(f'{cables.NAMES[kind]} to {name}')
    out = {}
    for (pk, person, building, building_id, floor, number, room, kind, name, product, maker, model, first, last, memory, storage, connection, ip, dhcp,
         subnet, gateway, mac, serial, drop, label, at, patched, notes, *ports) in Device.objects.filter(pk__in=ids).values_list(
            *ROW, *(f'drop__switch_port__{p}' for p in PORT), *(f'switch_port__{p}' for p in PORT)):
        port, switch, hidden, of = ports[:4] if patched else ports[4:]
        if switch is None or not shown(hidden, of):
            port = switch = None
        out[pk] = (person, [
            building, location(Room.label_of(number, room), floor, building_id, several), kind, name, 1, f'{maker} {model}'.strip() if product else '',
            f'{first} {last}'.strip() if person else '', memory, storage, connections.get(connection, connection), address(ip, dhcp),
            subnet, gateway or '', mac, serial,
            label if drop and at is not None and jacks else '',          # a cable with no jack has no label to show
            switch or '', port or '', '; '.join(others.get(pk, [])), notes,
        ])
    return out


def item_row(i, building, where):
    """Something held in a cart, carried by a person or kept in storage: the same columns, wiring left empty."""
    return [building, where, i.product.kind if i.product_id else '', i.label, i.quantity, i.label if i.product_id else '',
            i.person.name if i.person_id else '', i.memory, i.storage, '', '', '', '', '', '',
            '', '', '', '', i.notes]


def title_for(params, building=None, switch=None):
    """Human title for the current filter, e.g. 'Printer – Main Building'. The building and switch are the ones
    the reader picked and may see."""
    parts = []
    if params.get('kind'):
        parts.append(params['kind'])
    if params.get('where') in WHERE:
        parts.append(WHERE[params['where']].lower())
    if building:
        parts.append(building.name)
    if switch:
        parts.append('on ' + switch.name)
    if params.get('q'):
        parts.append(f'matching "{params["q"]}"')
    return ' – '.join(parts) if parts else 'Inventory'


def _filename(title, ext):
    safe = ''.join(c if c.isalnum() else '-' for c in title).strip('-').lower() or 'inventory'
    return f'{safe}-{date.today().isoformat()}.{ext}'


def _attach(response, title, ext):
    # (As a download's is written, downloads.handed_out: a title with letters outside Latin-1, a search for a name in
    # another script, is named as browsers read it, where the bare letters would make a header no browser could read.)
    response['Content-Disposition'] = content_disposition_header(True, _filename(title, ext))
    web.patient()                               # (a browser that stops taking it for a while is waited for, as for a download)
    return response


FORMULA = ('=', '+', '-', '@', '\t', '\r')          # what a spreadsheet may take a cell for a formula by, at its start


def formula_like(text):
    """Whether a spreadsheet could take this text for a formula: it starts with one of FORMULA, spaces or not."""
    return text[:1] in FORMULA or text.lstrip()[:1] in FORMULA


def safe_cell(value):
    """Stop spreadsheet apps from running a cell that starts like a formula: it is marked as text, with an apostrophe
    before it. So is one that starts with an apostrophe before such a start already, so that what reads the file back
    can take off the one apostrophe put on, and nothing that was typed."""
    text = UNPRINTABLE.sub(' ', str(value))          # stray control characters (pasted from Office) break Excel files
    return "'" + text if formula_like(text) or (text[:1] == "'" and formula_like(text[1:])) else text


def brief(value, most=300):
    """For the PDF: a cell too long for its row to fit on a page is cut short."""
    text = UNPRINTABLE.sub(' ', str(value))
    return text if len(text) <= most else text[:most].rstrip() + '…'


def answer(kind, rows, title, columns=COLUMNS, sheet='Inventory', who='', **for_pdf):
    """The export a page's address asks for (?export=csv, xlsx or pdf) as a download; None if it asks for none.
    A list taken away as a file is noted in the activity log, with who took it (who)."""
    if kind in KINDS:
        if callable(rows):                      # (a list that is only worth gathering in full when it is asked for as a file)
            rows = rows()
        security.log.info('%s exported "%s" as %s (%s rows)', who or 'Someone', title, kind, len(rows))
        return {'csv': lambda: as_csv(rows, title, columns), 'xlsx': lambda: as_xlsx(rows, title, columns, sheet),
                'pdf': lambda: as_pdf(rows, title, columns, **for_pdf)}[kind]()


def as_csv(rows, title, columns=COLUMNS):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response.write('\ufeff')            # the mark that tells Excel the file is UTF-8: without it a dash or an accented name comes out as two wrong letters
    writer = csv.writer(response)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([safe_cell(v) for v in row])
    return _attach(response, title, 'csv')


def as_xlsx(rows, title, columns, sheet):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    # Written a row at a time, as it goes (write_only), never held whole as cells: a district's sheet held whole took
    # longer to make than to write out, and many times the memory. What the sheet says of itself (its columns' widths,
    # the heading kept in sight, the filter over it) is said before its rows.
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(sheet)
    for i, col in enumerate(columns, start=1):
        longest = max([len(col)] + [len(str(r[i - 1])) for r in rows])
        ws.column_dimensions[get_column_letter(i)].width = min(longest + 2, 50)
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = f'A1:{get_column_letter(len(columns))}{len(rows) + 1}'

    def cell(value, **said):
        made = WriteOnlyCell(ws, value=value)
        for key, how in said.items():
            setattr(made, key, how)
        return made
    bold = Font(bold=True)
    ws.append([cell(col, font=bold) for col in columns])
    give_way = web.beside()
    # A spreadsheet's cell says what it holds: a count is a number, and text is text, kept as typed. Text that starts
    # like a formula is a text cell marked as Excel marks one typed after an apostrophe (quotePrefix): it runs nothing,
    # even once edited. A CSV, which says no such thing, has such text marked instead (safe_cell).
    for row in rows:
        give_way()
        values = [v if isinstance(v, (int, float)) and not isinstance(v, bool) else UNPRINTABLE.sub(' ', str(v)) for v in row]
        ws.append([cell(v, data_type='s', quotePrefix=True) if isinstance(v, str) and v.lstrip()[:1] in ('=', '+', '-', '@') else v for v in values])
    out = io.BytesIO()
    wb.save(out)
    response = HttpResponse(
        out.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return _attach(response, title, 'xlsx')


# The PDF's own typeface, carried with the program beside its license (DejaVu Sans, vendor/fonts): the fonts every PDF
# reader has hold the letters of Windows-1252 alone, and draw a black square for any other (Ł, ő, a Greek or Cyrillic
# name). It has the Latin, Greek and Cyrillic alphabets whole; what it lacks (Chinese, say) still comes out as a box.
FONTS = Path(__file__).resolve().parent / 'static' / 'inventory' / 'vendor' / 'fonts'
REGULAR, BOLD = 'DejaVuSans', 'DejaVuSans-Bold'
_reading = threading.Lock()


def typeface():
    """The PDF's fonts, given to ReportLab the first time a PDF is made (once: read again under a PDF being written,
    one would take the other's place halfway through it)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    with _reading:
        if REGULAR not in pdfmetrics.getRegisteredFontNames():
            for name in (REGULAR, BOLD):
                pdfmetrics.registerFont(TTFont(name, str(FONTS / f'{name}.ttf')))
            pdfmetrics.registerFontFamily(REGULAR, normal=REGULAR, bold=BOLD, italic=REGULAR, boldItalic=BOLD)


# The rows of a long table given to a page at a time, to begin with (as_pdf): more than a page holds, at 15 points a row
# at the least on a page with 528 for it.
WINDOW = 50


def as_pdf(rows, title, columns=COLUMNS, keep=None, widths=None, counted=('line', 'lines')):
    """counted: what a row is called, one and several, for the line under the title."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    # The PDF is for presenting, so it keeps the columns people read and drops the rest.
    keep = keep or ['Building', 'Location', 'Type', 'Name', 'Qty', 'Model', 'IP', 'Switch', 'Port', 'Notes']
    widths = widths or [0.9, 1.6, 0.9, 1.5, 0.4, 1.4, 1.0, 0.9, 0.5, 0.9]
    idx = [columns.index(c) for c in keep]

    typeface()
    styles = getSampleStyleSheet()
    cell = styles['BodyText'].clone('cell', fontName=REGULAR, fontSize=7.5, leading=9)
    head = cell.clone('head', fontName=BOLD, textColor=colors.white)
    # A cell whose text fits on one line of its column is written as it is, in the same letters at the same size on a line
    # as high: only one that has to be broken over lines is a Paragraph, which is far slower to make and lay out (every
    # cell a Paragraph was most of a whole district's PDF, in time and in memory). Text that a Paragraph would show
    # otherwise (spaces run together, none at its ends, a letter that is not printed) is one too.
    room = [w * inch - 12 for w in widths]          # (a cell's padding: 6 points on each side)

    give_way = web.beside()

    def written(value, n):
        text = brief(value)
        if text.isprintable() and text == ' '.join(text.split()) and stringWidth(text, REGULAR, 7.5) <= room[n]:
            return text
        return Paragraph(escape(text), cell)
    heading = [Paragraph(c, head) for c in keep]
    data = []
    for row in rows:
        give_way()
        data.append([written(row[i], n) for n, i in enumerate(idx)])
    style = TableStyle([
        ('FONTNAME', (0, 0), (-1, -1), REGULAR),          # (the table's own, set as each cell is drawn: otherwise a reader's font is named, though no letter is in it)
        ('FONTSIZE', (0, 1), (-1, -1), 7.5),              # (what is written as it is, at a Paragraph cell's size)
        ('LEADING', (0, 1), (-1, -1), 9),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(appearance.palette()['bar'])),          # the installation's own color for the headings; the pale rows and faint lines are the page's own (it is always white)
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f1f6f3')]),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d6dfda')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ])

    heights = [None] * (len(data) + 1)          # each row's height, the heading's first, once ReportLab has worked it out

    class Rows(Flowable):
        """The table, given to the page a window of rows at a time, from the row `at`. ReportLab splits a table at the
        foot of a page into that page's rows and a new table of all the rest, which is made again for every page: a
        district's thousand pages spent longer on that than on being drawn. A window of the rows splits as the whole of
        them would (a page takes what fits under its heading, and a window holds more: one a page could hold whole is
        made larger), the next window begins with the rest, and a row's height, once worked out, is not worked out again."""

        def __init__(self, at=0):
            super().__init__()
            self.at, self.hAlign = at, 'CENTER'         # (placed on the page as a table is)

        def table(self, many):
            made = Table([heading, *data[self.at:self.at + many]], colWidths=[w * inch for w in widths], repeatRows=1,
                         rowHeights=[heights[0], *heights[self.at + 1:self.at + 1 + many]])
            made.setStyle(style)
            made.canv = getattr(self, 'canv', None)          # (as the page has given it to this one)
            return made

        def wrap(self, availWidth, availHeight):
            give_way()                                  # (once a page)
            many = WINDOW
            while True:
                self.whole = self.table(many)
                width, height = self.whole.wrap(availWidth, availHeight)
                laid = self.whole._rowHeights           # (the heights it worked out, kept for the next window)
                heights[0], heights[self.at + 1:self.at + len(laid)] = laid[0], laid[1:]
                if height > availHeight or self.at + many >= len(data):
                    return width, height
                many *= 2

        def split(self, availWidth, availHeight):
            if getattr(self, 'whole', None) is None:            # (asked to split without being laid out first: as the page would lay it out)
                self.wrap(availWidth, availHeight)
            parts = self.whole.split(availWidth, availHeight)
            if not parts:
                return []
            at = self.at + parts[0]._nrows - 1          # (where this page's rows end, its heading aside)
            return [parts[0], Rows(at)] if at < len(data) else [parts[0]]

        def drawOn(self, canvas, x, y, _sW=0):
            self.whole.drawOn(canvas, x, y, _sW)

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(letter), title=title, initialFontName=REGULAR,          # (its own font from the start: none of a reader's is named)
                            leftMargin=0.5 * inch, rightMargin=0.5 * inch,
                            topMargin=0.5 * inch, bottomMargin=0.5 * inch)
    doc.build([
        Paragraph(escape(title), styles['Title'].clone('title', fontName=BOLD)),
        Paragraph(f'{len(rows)} {counted[len(rows) != 1]} · generated {date.today():%B %-d, %Y}', styles['Normal'].clone('under', fontName=REGULAR)),
        Spacer(1, 0.2 * inch),
        Rows(),
    ])
    return _attach(HttpResponse(out.getvalue(), content_type='application/pdf'), title, 'pdf')
