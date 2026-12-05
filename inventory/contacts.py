"""Contact lists: People written out for the address books of Apple, Google and Microsoft, and contact lists read
back in, from those or from People itself.

Out, from the People list's Export menu (people_page): everyone listed as one vCard file (3.0, which Apple's
Contacts, Google Contacts and Outlook all read: a card each, with their photo if asked for), or as a CSV file in the
columns Google Contacts or Outlook take in (GOOGLE, OUTLOOK: those of the sample file each publishes for importing).
Each holds what the People list shows the login, as its other exports do: an address only for a login shown
addresses, a number only for one shown numbers, rooms only in the buildings it is shown. A cell a spreadsheet could
take for a formula is marked as text (exports.safe_cell), but for a phone number, in which nothing could run, and
which an address book would otherwise keep with the mark on it. Each file is written as it is sent, a few hundred
people at a time (listed), in the order of their names: a list of tens of thousands, photos and all, is never in
memory at once.

In, from the People list's Add menu (people_page.people_import): a vCard file (2.1, 3.0 or 4.0, any number of
contacts in it), Google's and Outlook's CSV, People's own CSV export, or any CSV whose first row names its columns
plainly. It is read a line at a time as it arrives (read), and held as plain contacts until it is imported, the
photos in it in a file of their own beside them (hold, Held). plan() weighs each contact against People as the login
is shown them: whom it would add, whom it would update (found by their address, or else by their name) and whom it
would skip, and why; bring_in() makes those changes once they are confirmed, for the contacts left in, a lot at a
time, each holding the database a moment (LOT), so that other saves go on meanwhile. Nothing is changed before that,
and nothing the login may not change: an address or a number only by one shown them, a room only in a building it is
shown (as people.set_rooms has it), the people already here only with Edit on. A field the file leaves empty is left
as it is: an import fills in and corrects, and never empties. Each person is based in one building (people.move): the
one the file's Building column names exactly, else the one its department names exactly (where these exports write the
building: Google's Organization Department, Outlook's Department, a card's ORG after the company), else their first
room's; rooms it names in another are left out, and said.

What comes in is held to bounds and to text: a file of MOST_BYTES and MOST_CONTACTS at the most, in UTF-8 (with its
mark or without), UTF-16 or Windows-1252; a zip (such as an Excel workbook), a PDF or XML is turned away with a word on
what to send instead. A photo is taken only as the file holds it (a web address given for one is never followed),
and only through pictures.py. Nothing in a file is ever run: what looks like a formula is text, as all else is.
"""
import base64
import binascii
import codecs
import csv
import hashlib
import io
import json
import os
import quopri
import re
import secrets
import shutil
import time
import unicodedata
import uuid
from collections import Counter, defaultdict, namedtuple
from itertools import chain
from urllib.parse import unquote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import OperationalError, transaction
from django.db.models import Prefetch
from django.http import StreamingHttpResponse

from config import hosting

from . import access, appearance, exports, logins, people, pictures, security
from .models import Building, Person, Room, usual_email
from .pages import BUSY, batches, by_text, seen

MOST_BYTES = 250 * 1024 * 1024      # the largest file taken in (a request may bring 260 MB at the most: security.Limits)
MOST_CONTACTS = 50_000              # and the most contacts in it
MOST_PHOTO = 12 * 1024 * 1024       # the most one photo may take in the file, as it is written there (some 9 MB of picture)
MOST_LINE = 64 * 1024               # the most of one line of a vCard, folded lines and all, that is read (a photo's, MOST_PHOTO more): past it, the rest is passed over
MOST_ROW = 1024 * 1024              # and of one line of a CSV
CELL = 300                          # the most of one value of a contact kept from a file: more than any field holds (one longer is refused as too long)
MOST_CELL = 1000                    # the most of a cell that names rooms or buildings,
MOST_PIECES = 50                    # in as many pieces at the most
MOST_SAID = 10                      # the most addresses, numbers or room cells of one contact read
SHOWN = 60                          # the most of a value from a file that a note says back
PHOTO_SIZE = 320                    # the most pixels a photo is written out at, on its longer side: as an address book shows one
HELD = 3                            # the contact lists held for previews, for each login: an older one goes as another comes
BATCH = 100                         # the contacts an import's first lot makes, saved together; the lots after it are as many as take about LOT
LOT = 0.25                          # about how long, in seconds, a lot holds the database: what another save may wait for its turn
PAUSE = 0.12                        # and how long the database is let go of between two lots: longer than another save waits between two looks for its turn
ROOM = 'X-GENESEEER-ROOM'           # the rooms of a card: a vCard has no place of its own for where at work someone is
KINDS = {'vcf': ('vCard', 'vcf', 'text/vcard'), 'google': ('Google CSV', 'csv', 'text/csv'), 'outlook': ('Outlook CSV', 'csv', 'text/csv')}
MARK = '\N{ZERO WIDTH NO-BREAK SPACE}'          # what a file written in UTF-16, or by Excel in UTF-8, begins with, to say so

# The columns of the files Google Contacts and Outlook take in, in their order: those of the sample each publishes for
# importing (Google's template, linked from its help on importing contacts; the sample CSV linked from Microsoft's
# "Create or edit .csv files to import into Outlook").
GOOGLE = ['Name Prefix', 'First Name', 'Middle Name', 'Last Name', 'Name Suffix', 'Phonetic First Name', 'Phonetic Middle Name', 'Phonetic Last Name',
          'Nickname', 'File As', 'E-mail 1 - Label', 'E-mail 1 - Value', 'Phone 1 - Label', 'Phone 1 - Value', 'Address 1 - Label', 'Address 1 - Country',
          'Address 1 - Street', 'Address 1 - Extended Address', 'Address 1 - City', 'Address 1 - Region', 'Address 1 - Postal Code', 'Address 1 - PO Box',
          'Organization Name', 'Organization Title', 'Organization Department', 'Birthday', 'Event 1 - Label', 'Event 1 - Value', 'Relation 1 - Label',
          'Relation 1 - Value', 'Website 1 - Label', 'Website 1 - Value', 'Custom Field 1 - Label', 'Custom Field 1 - Value', 'Notes', 'Labels']
OUTLOOK = ['Title', 'First Name', 'Middle Name', 'Last Name', 'Suffix', 'Company', 'Department', 'Job Title', 'Business Street', 'Business Street 2',
           'Business Street 3', 'Business City', 'Business State', 'Business Postal Code', 'Business Country/Region', 'Home Street', 'Home Street 2',
           'Home Street 3', 'Home City', 'Home State', 'Home Postal Code', 'Home Country/Region', 'Other Street', 'Other Street 2', 'Other Street 3',
           'Other City', 'Other State', 'Other Postal Code', 'Other Country/Region', "Assistant's Phone", 'Business Fax', 'Business Phone',
           'Business Phone 2', 'Callback', 'Car Phone', 'Company Main Phone', 'Home Fax', 'Home Phone', 'Home Phone 2', 'ISDN', 'Mobile Phone', 'Other Fax',
           'Other Phone', 'Pager', 'Primary Phone', 'Radio Phone', 'TTY/TDD Phone', 'Telex', 'Account', 'Anniversary', "Assistant's Name",
           'Billing Information', 'Birthday', 'Business Address PO Box', 'Categories', 'Children', 'Directory Server', 'E-mail Address', 'E-mail Type',
           'E-mail Display Name', 'E-mail 2 Address', 'E-mail 2 Type', 'E-mail 2 Display Name', 'E-mail 3 Address', 'E-mail 3 Type', 'E-mail 3 Display Name',
           'Gender', 'Government ID Number', 'Hobby', 'Home Address PO Box', 'Initials', 'Internet Free Busy', 'Keywords', 'Language', 'Location',
           "Manager's Name", 'Mileage', 'Notes', 'Office Location', 'Organizational ID Number', 'Other Address PO Box', 'Priority', 'Private',
           'Profession', 'Referred By', 'Sensitivity', 'Spouse', 'User 1', 'User 2', 'User 3', 'User 4', 'Web Page']

# A phone number as it is dialed, and nothing else: digits and the signs written between them, an extension at the end.
# Nothing in one can run in a spreadsheet (no name, no link, nothing to call), so it is written as it is: an address
# book would keep the mark that a formula gets as part of the number.
DIALED = re.compile(r'\+?[0-9 ().\-/]*[0-9][0-9 ().\-/]*(?: ?(?:x|ext\.?) ?[0-9]+)?', re.I)


# ---------- out: People as contacts ----------

def room_named(room):
    """A room as a contact list names it, which an import reads back: its label and its building, as people.room_names has it."""
    return f'{room.label or "Room"} ({room.floor.building.name})'


def listed(everyone, user):
    """Everyone an export of People holds (everyone: those the list shows the login), as the contact lists write them:
    how many, and each of them, put in the order of their names from their bare names, then fetched whole a few
    hundred at a time as they are written. Each as {'person', 'email', 'phone', 'rooms' (as room_named has them),
    'building' (its name)}: an address, a number, a building and its rooms only where the login is shown them, as the
    People list shows them."""
    see = access.visible_to(user)
    shows_email, shows_phone = access.has(user, 'people_email'), access.has(user, 'people_phone')
    domain = people.domain()
    common = people.shared(domain) if shows_email else frozenset()
    order = [pk for pk, *_ in sorted(everyone.order_by().values_list('pk', 'last_name', 'first_name'), key=lambda bare: (by_text(bare[1], bare[2]), bare[0]))]

    def each():
        for some in batches(order):
            found = Person.objects.select_related('building').prefetch_related(Prefetch('rooms', Room.objects.select_related('floor__building'))).in_bulk(some)
            for p in (found[pk] for pk in some if pk in found):          # (one deleted meanwhile is left out)
                building = people.building_of(p, see)
                rooms = [room for room in p.rooms.all() if building is not None and room.floor.building_id == building.pk]
                yield {'person': p, 'email': p.address(domain, common) if shows_email else '', 'phone': p.phone if shows_phone else '',
                       'rooms': [room_named(room) for room in rooms], 'building': building.name if building else ''}
    return len(order), each()


class Said:
    """Where csv.writer writes a row: nowhere; the row is handed back, to be sent as it is written (answer)."""
    def write(self, row):
        return row


def answer(kind, listed, title, who, photos=False):
    """The contact list a page's address asks for (?export=vcf, google or outlook; photos=1 for a vCard with photos), as
    a download written as it is sent, noted in the activity log as every export is; None if it asks for none of these.
    listed: what listed() gave."""
    if kind not in KINDS:
        return None
    (count, each), (said, ending, kind_of) = listed, KINDS[kind]
    security.log.info('%s exported "%s" as %s (%s rows)', who or 'Someone', title, said + (' with photos' if kind == 'vcf' and photos else ''), count)
    org = appearance.name() if appearance.name() != hosting.FIELDS['site_name'][0] else ''        # (this copy's own name, where one was given)
    if kind == 'vcf':
        return exports._attach(StreamingHttpResponse((card(one, org, photos) for one in each), content_type=f'{kind_of}; charset=utf-8'), title, ending)
    writer = csv.writer(Said(), lineterminator='\r\n')
    columns, row = (GOOGLE, google_row) if kind == 'google' else (OUTLOOK, outlook_row)
    lines = chain([MARK + writer.writerow(columns)],          # (the mark tells Outlook and Excel the file is UTF-8, as the People list's own CSV has it)
                  (writer.writerow([phone_cell(value) if name in ('Phone 1 - Value', 'Business Phone') else exports.safe_cell(value) for name, value in zip(columns, row(one, org))])
                   for one in each))
    return exports._attach(StreamingHttpResponse(lines, content_type=f'{kind_of}; charset=utf-8'), f'{title} {"Google" if kind == "google" else "Outlook"}', ending)


def phone_cell(value):
    return value if DIALED.fullmatch(value) else exports.safe_cell(value)


def google_row(one, org):
    """A person as a row of Google's CSV, in its columns (GOOGLE): their building as their department, their rooms as a
    field of its own, called Room."""
    p, row = one['person'], dict.fromkeys(GOOGLE, '')
    row.update({'First Name': p.first_name, 'Last Name': p.last_name, 'Organization Name': org, 'Organization Title': p.role, 'Organization Department': one['building']})
    if one['email']:
        row.update({'E-mail 1 - Label': 'Work', 'E-mail 1 - Value': one['email']})
    if one['phone']:
        row.update({'Phone 1 - Label': 'Work', 'Phone 1 - Value': one['phone']})
    if one['rooms']:
        row.update({'Custom Field 1 - Label': 'Room', 'Custom Field 1 - Value': ' ::: '.join(one['rooms'])})       # (Google's own way of putting several in one cell)
    return [row[name] for name in GOOGLE]


def outlook_row(one, org):
    """A person as a row of Outlook's CSV, in its columns (OUTLOOK): their building as their department, their rooms as
    their office."""
    p, row = one['person'], dict.fromkeys(OUTLOOK, '')
    row.update({'First Name': p.first_name, 'Last Name': p.last_name, 'Company': org, 'Department': one['building'], 'Job Title': p.role,
                'Business Phone': one['phone'], 'Office Location': '; '.join(one['rooms'])})
    if one['email']:
        row.update({'E-mail Address': one['email'], 'E-mail Type': 'SMTP', 'E-mail Display Name': p.name})
    return [row[name] for name in OUTLOOK]


def written(value):
    """A value as a vCard writes it (RFC 2426, 4): a backslash, a comma and a semicolon escaped, a line break as \\n."""
    value = exports.UNPRINTABLE.sub(' ', str(value)).replace('\\', '\\\\').replace(',', '\\,').replace(';', '\\;')
    return re.sub(r'\r\n|\r|\n', r'\\n', value)


def folded(line):
    """A line of a vCard as it is written: 75 octets at the most, the rest on lines that each begin with a space
    (RFC 2426, 2.6), never cut within a letter."""
    if line.isascii():
        return '\r\n '.join([line[:75]] + [line[at:at + 74] for at in range(75, len(line), 74)]) + '\r\n'
    pieces, piece, size, room = [], '', 0, 75
    for letter in line:
        width = len(letter.encode())
        if size + width > room:
            pieces.append(piece)
            piece, size, room = '', 0, 74          # (the space that begins a further line is one of its 75)
        piece += letter
        size += width
    return '\r\n '.join(pieces + [piece]) + '\r\n'


def uid(person):
    """A card's own identifier (RFC 6350, 6.7.6), the same in every export from this copy: worked out from the person's
    number here and this copy's secret, so that it says nothing of either."""
    digest = hashlib.blake2s(f'person {person.pk}'.encode(), digest_size=16, key=settings.SECRET_KEY.encode()[:32]).digest()
    return uuid.UUID(bytes=digest, version=4)


def card(one, org, photos):
    """One person as a vCard (3.0): their name, this copy's name and their building (as company and department),
    their role, address, number and rooms, and their photo, as a JPEG, if asked for (photos) and they have one."""
    p = one['person']
    lines = ['BEGIN:VCARD', 'VERSION:3.0', 'PRODID:-//Geneseeer//People//EN', f'N:{written(p.last_name)};{written(p.first_name)};;;', f'FN:{written(p.name)}']
    if org or one['building']:
        lines.append('ORG:' + ';'.join(written(part) for part in ((org, one['building']) if one['building'] else (org,))))
    if p.role:
        lines.append(f'TITLE:{written(p.role)}')
    if one['email']:
        lines.append(f'EMAIL;TYPE=INTERNET,WORK:{written(one["email"])}')
    if one['phone']:
        lines.append(f'TEL;TYPE=WORK,VOICE:{written(one["phone"])}')
    lines += [f'{ROOM}:{written(room)}' for room in one['rooms']]
    jpeg = pictures.as_jpeg(p.photo, PHOTO_SIZE) if photos and p.photo else b''
    if jpeg:
        lines.append('PHOTO;ENCODING=b;TYPE=JPEG:' + base64.b64encode(jpeg).decode())
    lines += [f'UID:urn:uuid:{uid(p)}', 'END:VCARD']
    return ''.join(folded(line) for line in lines)


# ---------- in: a contact list as plain contacts ----------

class Contact:
    """One contact as a file has it, in People's terms: a first and a last name, a role, its addresses (the one People
    keeps first: email), a number, the rooms named (as written: a cell may name several) and the buildings beside them
    (People's own export), its departments (a card's ORG after the company, a CSV's Department column), where its photo
    is in the file of the list's photos ((where it starts, how long it is), or None), and what was left out of it, and
    why (notes). Each value no longer than CELL, a cell of rooms than MOST_CELL."""
    def __init__(self, n):
        self.n, self.first, self.last, self.role, self.email, self.phone = n, '', '', '', '', ''
        self.emails, self.rooms, self.buildings, self.departments, self.photo, self.notes = [], [], [], [], None, []

    @property
    def name(self):
        return ' '.join(f'{self.first} {self.last}'.split())

    def kept(self):
        """As a held list keeps it (Held)."""
        return [self.n, self.first, self.last, self.role, self.emails, self.phone, self.rooms, self.buildings, self.departments, self.photo, self.notes]

    @classmethod
    def again(cls, kept):
        c = cls(kept[0])
        c.first, c.last, c.role, c.emails, c.phone, c.rooms, c.buildings, c.departments, c.photo, c.notes = kept[1:]
        c.email, c.photo = (c.emails or [''])[0], tuple(c.photo) if c.photo else None
        return c


Found = namedtuple('Found', 'kind contacts said')      # what kind of file it was, its contacts in its order, what is said of the whole of it

NEWLINE = re.compile(r'\r\n|\r|\n')
CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')
MISSING = '\N{REPLACEMENT CHARACTER}'           # what a letter that could not be read is shown as


def plain(text, most=CELL):
    """Text as People keeps it: on one line, runs of spaces made one, with nothing unprintable in it; and no longer than
    most letters (more than any field holds: one longer is still refused as too long)."""
    return ' '.join(CONTROL.sub(' ', str(text)[:most * 2]).split())[:most]


def said_back(text):
    """A value from a file as a note quotes it: shortened, so that a huge one is never written back into a page."""
    return text if len(text) <= SHOWN else text[:SHOWN - 1] + '…'


def refuse_odd(head):
    """ValueError, saying what to send instead, for a file whose start says it is no text at all."""
    if head[:4] in (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08'):
        raise ValueError('This is a zip file, such as an Excel workbook. Save it as CSV, or export the contacts as a vCard, and import that.')
    if head[:8] == b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
        raise ValueError('This is an Excel workbook. Save it as CSV, and import that.')
    if head[:5] == b'%PDF-':
        raise ValueError('This is a PDF. Import a vCard (.vcf) or CSV file instead.')
    if head[:2] == b'\x1f\x8b':
        raise ValueError('This is a compressed file. Import the vCard (.vcf) or CSV file inside it.')


def written_in(head):
    """How a file that does not say so is written, by its start: as its mark says (UTF-8, UTF-16); UTF-16 without one,
    where the start has an empty byte beside each letter (a Latin script's); else UTF-8 (read): Windows-1252 only where
    it does not read as UTF-8 at all (not_utf8)."""
    if head.startswith(codecs.BOM_UTF8):
        return 'utf-8-sig'
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return 'utf-16'
    part = head[:4096]
    if len(part) > 1 and part.count(0) * 3 > len(part):
        return 'utf-16-le' if part[1::2].count(0) >= part[0::2].count(0) else 'utf-16-be'
    return 'utf-8'


def not_utf8(stream):
    """Of a file that does not read as UTF-8 throughout: how many letters of it cannot be read, where it is UTF-8 all
    the same (some of its letters past ASCII read as UTF-8: a file with a stray byte pasted into it), or None where none
    of it is (a file written in Windows-1252, as Excel and Outlook write a CSV on a computer set up in English: every
    letter past ASCII a byte UTF-8 cannot read). Read through a piece at a time."""
    stream.seek(0)
    decoder, good, bad = codecs.getincrementaldecoder('utf-8')('replace'), 0, 0
    while True:
        piece = stream.read(1 << 20)
        text = decoder.decode(piece, final=not piece)
        wrong = text.count(MISSING)
        bad, good = bad + wrong, good + len(text) - len(text.encode('ascii', 'ignore')) - wrong
        if not piece:
            return bad if good else None


def read(stream, photos):
    """A contact list as plain contacts (Found), read from an open file a line at a time, never all of it at once, each
    line only so far (lines_in); the photos in it written to `photos` (an open file) as they come, each kept there by
    where it starts and how long it is (Contact.photo). ValueError, saying why, for a file that cannot be taken in."""
    head = stream.read(65536)
    if not head.strip():
        raise ValueError('The file is empty.')
    refuse_odd(head)
    encoding = written_in(head)
    sample = head.decode(encoding, 'replace')
    if '\x00' in sample or len(CONTROL.findall(sample)) * 100 > len(sample):
        raise ValueError('This file is not a contact list: it is not text. Import a vCard (.vcf) or CSV file.')
    lead = sample.lstrip(MARK + ' \t\r\n')
    if lead[:1] == '<':
        raise ValueError('This is XML or a web page, which is not read. Import a vCard (.vcf) or CSV file instead.')
    try:
        return parse(stream, photos, encoding, 'strict' if encoding.startswith('utf-8') else 'replace', lead)
    except UnicodeDecodeError:              # (not all of it UTF-8)
        pass
    bad = not_utf8(stream)
    if bad is None:
        return parse(stream, photos, 'cp1252', 'replace', lead)
    found = parse(stream, photos, encoding, 'replace', lead)
    found.said.append(f'{bad:,} {"letter" if bad == 1 else "letters"} of the file could not be read, and {"is" if bad == 1 else "are"} shown as {MISSING}.')
    return found


def parse(stream, photos, encoding, errors, lead):
    """The file read through, as the kind of file its start (lead) says it is."""
    stream.seek(0)
    photos.seek(0)
    photos.truncate()
    text = io.TextIOWrapper(stream, encoding=encoding, errors=errors, newline='')
    try:
        if re.match(r'BEGIN:VCARD', lead, re.I):
            return from_vcards(lines_in(text, MOST_LINE, photo_line), photos)
        return from_csv(lines_in(text, MOST_ROW), NEWLINE.split(lead, 1)[0])
    finally:
        text.detach()                  # (the file itself is left open, for whoever opened it)


def lines_in(text, most, longest=None):
    """The lines of an open text, each read so far at the most: `most` letters, or for a line that may be longer, that
    many as longest(its start) says (a vCard's photo, written on one line). What is past that is passed over a piece at
    a time and never held: however long a line is, it takes no more room than that."""
    while True:
        line = text.readline(most)
        if not line:
            return
        if len(line) >= most and line[-1] not in '\r\n':          # (a line longer than most: what is left of it to come)
            room, pieces = (longest(line) if longest else most) - len(line), [line]
            while True:
                piece = text.readline(most)
                if room > 0:
                    pieces.append(piece[:room])
                    room -= len(piece)
                if not piece or piece[-1] in '\r\n':
                    break
            line = ''.join(pieces)
        yield line


def too_many():
    return ValueError(f'This file has more than {MOST_CONTACTS:,} contacts. Split it into smaller files, and import each.')


# ----- vCard -----

HEAD = re.compile(r'(?:[A-Za-z0-9-]+\.)?([A-Za-z0-9-]+)')         # a property's name, after its group if it has one (item1.EMAIL)
BOUNDS = re.compile(r'(?:BEGIN|END):VCARD', re.I)                 # where a card begins or ends: a line that always stands as one
ENCODINGS = {'QUOTED-PRINTABLE', 'BASE64', 'B', '8BIT', '7BIT'}
USED = {'BEGIN', 'END', 'VERSION', 'N', 'FN', 'ORG', 'TITLE', 'ROLE', 'EMAIL', 'TEL', 'PHOTO', ROOM}       # the properties read; the rest are passed over unread


def photo_line(start):
    """How much of a line of a vCard is read, by its start: of a photo, as much as one may take; of anything else, MOST_LINE."""
    found = HEAD.match(start)
    return MOST_PHOTO + MOST_LINE if found and found.group(1).upper() == 'PHOTO' else MOST_LINE


def unfolded(lines):
    """The lines of a vCard file put back together, of the properties read (USED): a line that begins with a space or a
    tab goes on from the one before it (RFC 6350, 3.2), and so does the line after a quoted-printable value that ends
    in = (vCard 2.1); but a BEGIN or an END line always stands as itself, whatever came before it. A line is read only
    so far, its folds and all (MOST_LINE, or what a photo may take). Of any other property, its name alone (a card of
    nothing but an ORG, a company's, is still a card; AGENT says that a card inside it follows)."""
    pieces, going, kept, quoted, last, size, room = [], False, False, False, '', 0, MOST_LINE
    for line in lines:
        line = line.rstrip('\r\n')
        bound = BOUNDS.fullmatch(line.strip()) is not None
        soft = quoted and last.endswith('=')
        if going and not bound and (soft or line[:1] in (' ', '\t')):
            piece = line if soft else line[1:]
            if kept and size < room:
                if soft:
                    pieces[-1] = pieces[-1][:-1]
                pieces.append(piece[:room - size])
                size += len(piece)
            last = piece
            continue
        if going and kept:
            yield ''.join(pieces)
        found = HEAD.match(line.strip() if bound else line)
        name = found.group(1).upper() if found else ''
        kept, room = name in USED, photo_line(line)
        if found and not kept:
            yield found.group(1) + ':'
        quoted = 'QUOTED-PRINTABLE' in line.partition(':')[0].upper()
        pieces, going, last, size = [line.strip() if bound else line[:room]] if kept else [], True, line, len(line)
    if going and kept:
        yield ''.join(pieces)


def property_of(line):
    """One line of a vCard as (its name, its parameters, its value), or None for a line that is no property. The name in
    capitals, its group left off; the parameters as {NAME: [values]}, those of TYPE, ENCODING and VALUE in small
    letters (vCard 2.1's bare ones, TEL;WORK;VOICE, under the parameter they are of); the value as it is written."""
    found = HEAD.match(line)
    if not found:
        return None
    name, at, params = found.group(1).upper(), found.end(), {}
    while line[at:at + 1] == ';':
        at = start = at + 1
        quoted = False
        while at < len(line) and (quoted or line[at] not in ';:'):          # (a quoted value may hold either: vCard 4.0)
            quoted ^= line[at] == '"'
            at += 1
        key, equals, given = line[start:at].partition('=')
        key = key.strip().upper()
        if not equals:
            key, given = ('ENCODING' if key in ENCODINGS else 'TYPE'), key
        values = [value.strip().strip('"') for value in (given.split(',') if key == 'TYPE' else [given])]
        params.setdefault(key, []).extend(value.lower() if key in ('TYPE', 'ENCODING', 'VALUE') else value for value in values if value)
    if line[at:at + 1] != ':':
        return None
    return name, params, line[at + 1:]


def decoded(params, value):
    """A property's value as text: quoted-printable undone, in the character set the property names (vCard 2.1)."""
    if 'quoted-printable' not in params.get('ENCODING', ()):
        return value
    data = quopri.decodestring(value.encode('utf-8'))
    for charset in (*params.get('CHARSET', ())[:1], 'utf-8'):
        try:
            return data.decode(charset)
        except (LookupError, UnicodeDecodeError):           # (a set nobody knows, or one that is not of text at all)
            pass
    return data.decode('cp1252', 'replace')


def unescaped(value):
    r"""A text value with its escapes undone: \n a line break (made a space, as all of People is one line), \, \; \\ themselves."""
    return re.sub(r'\\(.)', lambda m: ' ' if m.group(1) in 'nN' else m.group(1), value, flags=re.S)


def apart(value, at=';'):
    """A structured value (N, ORG) taken apart at each `at` that is not escaped."""
    parts, start, i = [], 0, 0
    while i < len(value):
        if value[i] == '\\':
            i += 2
            continue
        if value[i] == at:
            parts.append(value[start:i])
            start = i + 1
        i += 1
    return parts + [value[start:]]


def from_vcards(lines, photos):
    """The contacts of a vCard file: each card, in its order. A card inside another (vCard 2.1's AGENT, right after it)
    is passed over; a BEGIN anywhere else means that the card before it ended without its END, and so does the file's
    end: it is still a card, and those after it are read. A line that is no property is passed over; a card of nothing
    but its version is none."""
    contacts, said, depth, card, before = [], set(), 0, [], ''

    def close():
        if any(prop[0] != 'VERSION' for prop in card):
            contacts.append(from_card(len(contacts) + 1, card, said, photos))
            if len(contacts) > MOST_CONTACTS:
                raise too_many()
    for line in unfolded(lines):
        found = property_of(line)
        if not found:
            continue
        name, params, value = found
        if name in ('BEGIN', 'END') and value.strip().upper() == 'VCARD':
            if name == 'BEGIN' and depth and before == 'AGENT':
                depth += 1                  # (a card inside a card)
            elif name == 'BEGIN':
                if depth:
                    close()                 # (the card before it ended without its END)
                depth, card = 1, []
            elif depth:
                depth -= 1
                if not depth:
                    close()
                    card = []
        elif depth == 1:
            card.append(found)
        before = name
    if depth:
        close()
    if not contacts:
        raise ValueError('This file has no contacts in it.')
    return Found('vCard', contacts, sorted(said))


def from_card(n, props, said, photos):
    """One card as a contact. Its addresses in the order People takes them (ranked: the first is the one it keeps);
    the number People keeps (ranked); its departments, the parts of its ORG after the company; a photo as the card
    holds it (photo_of)."""
    c = Contact(n)
    emails, phones, full, title, role = [], [], '', '', ''
    for name, params, value in props:
        if name in ('N', 'FN', 'TITLE', 'ROLE', 'EMAIL', 'TEL', 'ORG', ROOM):
            value = decoded(params, value)
        if name == 'N':
            parts = [plain(' '.join(unescaped(piece) for piece in apart(part, ','))) for part in apart(value)[:2]]
            c.last, c.first = (parts + ['', ''])[:2]
        elif name == 'FN':
            full = plain(unescaped(value))
        elif name == 'TITLE':
            title = plain(unescaped(value))
        elif name == 'ROLE':
            role = plain(unescaped(value))
        elif name == 'EMAIL' and len(emails) < MOST_SAID:
            emails.append((set(params.get('TYPE', ())) | ({'pref'} if 'PREF' in params else set()), plain(unescaped(value))))
        elif name == 'TEL' and len(phones) < MOST_SAID:
            phones.append((set(params.get('TYPE', ())) | ({'pref'} if 'PREF' in params else set()), dialed(plain(unescaped(value)))))
        elif name == ROOM and len(c.rooms) < MOST_SAID:
            c.rooms.append(plain(unescaped(value), MOST_CELL))
        elif name == 'ORG' and not c.departments:
            c.departments = [unit for unit in (plain(unescaped(part)) for part in apart(value)[1:MOST_SAID + 1]) if unit]
        elif name == 'PHOTO' and not c.photo:
            photo_of(c, params, value, said, photos)
    if not (c.first or c.last):
        c.first, c.last = Person.split(full)
    if c.first and not c.last:
        c.first, c.last = '', c.first
    c.role = title or role
    c.emails, c.phone = ranked(emails, EMAIL), (ranked(phones, PHONE) or [''])[0]
    c.email = (c.emails or [''])[0]
    return c


def dialed(value):
    """A phone number as People keeps it, as it is dialed: vCard 4.0 may write one as an address (tel:+1-555-0100;ext=12)."""
    if not value.lower().startswith('tel:'):
        return value
    number, _, rest = value[4:].partition(';')
    ext = re.search(r'(?:^|;)ext=([^;]+)', rest, re.I)
    return plain(unquote(number) + (f' ext. {unquote(ext.group(1))}' if ext else ''))


def photo_of(c, params, value, said, photos):
    """A card's photo, if the card holds it (base64, as vCard 2.1 and 3.0 write it, or a data address, as 4.0 does) and
    it says it is a picture that would be taken (pictures.looks_like_one): written to the file of the list's photos. One
    given as a web address is never fetched: that is said once, for the whole file."""
    value = value.strip()
    if value[:5].lower() == 'data:':
        head, comma, value = value.partition(',')
        if not comma or ';base64' not in head.lower():
            c.notes.append('Photo left out: it is not in the file as a picture.')
            return
    elif not {'b', 'base64'} & set(params.get('ENCODING', ())):
        if value:
            said.add('A photo given as a web address is left out: it is never fetched.')
        return
    data = re.sub(r'\s+', '', value)
    if len(data) > MOST_PHOTO:
        c.notes.append(f'Photo left out: it is larger than {MOST_PHOTO * 3 // 4 // 1024 ** 2} MB.')
        return
    try:
        data = base64.b64decode(data + '=' * (-len(data) % 4), validate=True)
    except (binascii.Error, ValueError):
        c.notes.append('Photo left out: it could not be read.')
        return
    wrong = pictures.looks_like_one(data)
    if wrong:
        c.notes.append(f'Photo left out: {wrong}')
        return
    c.photo = (photos.tell(), len(data))
    photos.write(data)


# What an address or a number is said to be, as a card's TYPE, a column's name or a Google label has it: the first of
# these words found in it says which is taken, in this order (a fax or a pager is never taken; one of none, between).
# ("internet" says nothing: nearly every card's address is called that, and counted as a preference it put the one a card prefers level with the rest.)
EMAIL = [{'work', 'business', 'office', 'school'}, {'pref', 'primary', 'main', 'default'}, set(), {'other'}, {'home', 'personal'}]
PHONE = [{'work', 'business', 'office', 'school'}, {'pref', 'primary', 'main', 'voice'}, set(), {'mobile', 'cell', 'iphone', 'car', 'radio', 'other'}, {'home', 'personal'}]
NEVER = {'fax', 'pager', 'telex', 'tty', 'tdd', 'assistant', 'textphone', 'minicom'}


def ranked(choices, ranks):
    """Several (what each is said to be, as a set of words; the value), in the order People takes them: by ranks, then
    in the file's order, each once (a fax or a pager never). One cell may hold several, as Google writes them: "a@x ::: b@y"."""
    placed = []
    for words, value in choices:
        words = {word.lower().strip('*_$!<> ') for word in words}
        if words & NEVER:
            continue
        rank = next((at for at, these in enumerate(ranks) if these & words), 2)
        placed += [(rank, len(placed), one.strip()) for one in value.split(':::')[:MOST_SAID] if one.strip()]
    return list(dict.fromkeys(value for _, _, value in sorted(placed)))[:MOST_SAID]


# ----- CSV -----

def key_of(header):
    """A column's name, plain: "E-mail 1 - Value" is "email 1 value"."""
    return re.sub(r'[^a-z0-9]+', ' ', header[:200].lower()).strip().replace('e mail', 'email')


def unmarked(value):
    """A cell as it was before an export marked it as text (exports.safe_cell): the apostrophe put before what a
    spreadsheet could take for a formula taken off again, and nothing that was typed."""
    return value[1:] if value[:1] == "'" and (exports.formula_like(value[1:]) or (value[1:2] == "'" and exports.formula_like(value[2:]))) else value


FIRST = ('first name', 'given name', 'firstname', 'givenname', 'first', 'forename')
LAST = ('last name', 'family name', 'surname', 'lastname', 'familyname', 'last')
WHOLE = ('name', 'full name', 'fullname', 'display name', 'contact name')
ROLE = ('role', 'job title', 'jobtitle', 'organization title', 'organization 1 title', 'position', 'job')
ROOMS = ('room', 'rooms', 'office location', 'office', 'room number')
BUILDINGS = ('building', 'buildings')
DEPARTMENTS = ('organization department', 'organization 1 department', 'department')         # (Google's, its older one's, Outlook's)
LABELED = re.compile(r'(email|phone|custom field) (\d+) (value|label|type)')          # Google's: "Phone 1 - Label" and "Phone 1 - Value"


Columns = namedtuple('Columns', 'first last whole role emails phones rooms buildings departments fields')


def columns_of(header):
    """Which column of a CSV holds what, by the words of its first row. Names: First Name and Last Name, or Name. A
    job title: Role, Job Title or the like, or Title (as People's own export calls it; Outlook's is the Mr. or the Dr.
    before a name, and is taken only in a file with no Job Title or the like). Each
    column of addresses and of numbers, with what it is said to be: by its name (Business Phone) or, as Google writes
    them, by the label beside it in each row. Rooms, the buildings People's own export puts beside them, and a
    department (where Google's and Outlook's exports from People put the building)."""
    keys = [key_of(h) for h in header]
    at = lambda names: next((keys.index(name) for name in names if name in keys), None)
    pairs = defaultdict(dict)
    for i, key in enumerate(keys):
        found = LABELED.fullmatch(key)
        if found:
            pairs[(found.group(1), found.group(2))][found.group(3)] = i
    labeled = {i for pair in pairs.values() for i in pair.values()}
    emails, phones, fields = [], [], []
    for (kind, _), pair in sorted(pairs.items(), key=lambda item: (item[0][0], int(item[0][1]))):
        if 'value' in pair:
            {'email': emails, 'phone': phones, 'custom field': fields}[kind].append((pair['value'], pair.get('label', pair.get('type')), set()))
    for i, key in enumerate(keys):
        words = set(key.split())
        if i in labeled or words & {'type', 'label', 'display', 'name', 'status'}:
            continue
        if 'email' in words or key in ('mail', 'e mail'):
            emails.append((i, None, words))
        elif words & {'phone', 'telephone', 'tel', 'mobile', 'cell', 'cellphone', 'extension'}:
            phones.append((i, None, words))
    role = at(ROLE)
    return Columns(at(FIRST), at(LAST), at(WHOLE), role if role is not None else at(('title',)), emails[:MOST_SAID], phones[:MOST_SAID],
                   [i for i, key in enumerate(keys) if key in ROOMS][:MOST_SAID], [i for i, key in enumerate(keys) if key in BUILDINGS][:MOST_SAID],
                   [i for i, key in enumerate(keys) if key in DEPARTMENTS][:MOST_SAID], fields[:MOST_SAID])


def from_csv(lines, first):
    """The contacts of a CSV file: a row each after the first, which names the columns. Commas, semicolons (a CSV
    written where the comma is a decimal point) or tabs, whichever the first row (first) has most of outside quotes."""
    outside = re.sub(r'"[^"]*"', '', first)
    rows = csv.reader(lines, delimiter=max((',', ';', '\t'), key=lambda one: (outside.count(one), one == ',')))
    contacts = []
    try:
        header = next((cells for cells in rows if any(cell.strip() for cell in cells)), None)
        if not header:
            raise ValueError('The file is empty.')
        header[0] = header[0].lstrip(MARK)
        if len(header) <= 2 and header[0].strip().lower().startswith('sep='):          # (a spreadsheet's own first line, saying what parts its cells: the columns' names follow it)
            header = next((cells for cells in rows if any(cell.strip() for cell in cells)), None) or ['']
        cols = columns_of(header)
        if cols.first is None and cols.last is None and cols.whole is None:
            raise ValueError('The first row of this file names no column of names (First Name and Last Name, or Name), so it cannot be read as a contact list. '
                             'Import a vCard (.vcf), or a CSV whose first row names its columns.')
        for cells in rows:
            if any(cell.strip() for cell in cells):
                contacts.append(from_row(len(contacts) + 1, cells, cols))
                if len(contacts) > MOST_CONTACTS:
                    raise too_many()
    except csv.Error as e:
        raise ValueError(f'Line {rows.line_num} of this file cannot be read as CSV ({e}).') from None
    if not contacts:
        raise ValueError('This file has no contacts in it.')
    keys = {key_of(h) for h in header}
    kind = ('People export' if [h.strip() for h in header][:len(exports.PEOPLE)] == exports.PEOPLE
            else 'Google CSV' if keys & {'organization title', 'email 1 value', 'given name', 'family name', 'phone 1 value'}
            else 'Outlook CSV' if 'email address' in keys and keys & {'job title', 'business phone'}
            else 'CSV')
    return Found(kind, contacts, [])


SUFFIXES = {'jr', 'sr', 'ii', 'iii', 'iv', 'md', 'phd', 'esq'}          # what follows a name after a comma without being a first name: "Garner, Jr."


def whole_name(name):
    """A name from one column, as (first, last): "Stone, John" is John Stone, as staff lists write names (the first
    name after the one comma, unless what stands there is a suffix); any other as Person.split has it."""
    last, comma, first = name.partition(',')
    if comma and last.strip() and first.strip() and ',' not in first and first.strip().lower().replace('.', '') not in SUFFIXES:
        return first.strip(), last.strip()
    return Person.split(name)


def from_row(n, cells, cols):
    """One row of a CSV as a contact."""
    get = lambda at, most=CELL: plain(unmarked(cells[at][:most * 2]), most) if at is not None and at < len(cells) else ''
    c = Contact(n)
    c.first, c.last = get(cols.first), get(cols.last)
    if not (c.first or c.last):
        c.first, c.last = whole_name(get(cols.whole))
    elif not c.last:
        c.first, c.last = '', c.first
    c.role = get(cols.role)
    said = lambda label, words: words | set(key_of(get(label)).split()) if label is not None else words
    c.emails = ranked([(said(label, words), get(at)) for at, label, words in cols.emails], EMAIL)
    c.email, c.phone = (c.emails or [''])[0], (ranked([(said(label, words), get(at)) for at, label, words in cols.phones], PHONE) or [''])[0]
    c.rooms = [get(at, MOST_CELL) for at in cols.rooms if get(at)] + [get(at, MOST_CELL) for at, label, _ in cols.fields if key_of(get(label)) in ROOMS and get(at)]
    c.buildings = [get(at, MOST_CELL) for at in cols.buildings if get(at)]
    c.departments = [get(at) for at in cols.departments if get(at)]
    return c


# ---------- the list between its preview and its import ----------

class Held:
    """A contact list chosen for import, held until it is imported (hold): what it was called and what kind of file it
    was, what was said of the whole of it, its contacts, those left out of it so far (their numbers in the file), its
    photos in a file beside it, and what importing it would do, as worked out for its preview (plan_for). Kept in
    uploads/, which is swept of what is a day old: the files of one list are kept the same age (in_step), so that they
    go together. Claimed by the import that is made of it (claim), so that it is made once."""
    def __init__(self, path):
        self.path, kept = path, json.loads(path.read_text())
        self.name, self.kind, self.said, self.left = kept['name'], kept['kind'], kept['said'], set(kept['left'])
        self.contacts = [Contact.again(c) for c in kept['contacts']]

    @staticmethod
    def write(path, name, found, left=(), create=True):
        """The list written down: as a new one (create), or over itself (FileNotFoundError where it is held no longer)."""
        made = os.open(path, os.O_WRONLY | os.O_TRUNC | (os.O_CREAT if create else 0), 0o600)
        with open(made, 'w') as out:
            json.dump({'name': name, 'kind': found.kind, 'said': found.said, 'left': sorted(left), 'contacts': [c.kept() for c in found.contacts]}, out)
        Held.in_step(path)

    @staticmethod
    def in_step(path):
        """The files beside a list made as new as it, so that they are swept with it, never before it."""
        for beside in (path.with_suffix('.photos'), path.with_suffix('.plan')):
            try:
                os.utime(beside)
            except FileNotFoundError:
                pass

    def leave(self, left):
        """Those left out of it, as the preview now has them. FileNotFoundError where it is held no longer (claimed by
        its import, or gone): this never brings a list back."""
        self.left = set(left)
        Held.write(self.path, self.name, Found(self.kind, self.contacts, self.said), self.left, create=False)

    def photo(self, contact):
        """A contact's photo, as the bytes of the picture."""
        at, size = contact.photo
        with open(self.path.with_suffix('.photos'), 'rb') as photos:
            photos.seek(at)
            return photos.read(size)

    def plan_for(self, user, fresh=False):
        """What importing it would do (Plan), for this login: as worked out the first time it was asked for, and kept
        beside it while the login is shown what it was shown then (sight), so that every look at its preview and every
        Show more draws the same, quickly; worked out afresh (fresh) when its import is confirmed, and kept so."""
        kept = self.path.with_suffix('.plan')
        if not fresh:
            try:
                plan_kept = json.loads(kept.read_text())
                if plan_kept['sight'] == sight(user):
                    by_n = {c.n: c for c in self.contacts}
                    return Plan([Weighed.again(row, by_n) for row in plan_kept['rows']], plan_kept['logins'])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        worked = plan(self.contacts, user)
        made = os.open(kept, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(made, 'w') as out:
            json.dump({'sight': sight(user), 'rows': [w.kept() for w in worked.rows], 'logins': worked.logins}, out)
        return worked

    def claim(self):
        """Whether this import is this request's to make: true for the one that takes the list first (its file is moved
        aside, at once, as the import begins); false for a second confirmation, a retry or a double click."""
        try:
            os.rename(self.path, self.path.with_suffix('.taken'))
        except FileNotFoundError:
            return False
        os.utime(self.path.with_suffix('.taken'))          # (a day from now before it is swept, the files beside it too)
        Held.in_step(self.path)
        return True

    def give_back(self, stale=False):
        """The list, claimed by an import that did not go through (or not all of it), held for its preview again; what
        importing it would do worked out again for it, where the import made some of it (stale)."""
        if stale:
            self.path.with_suffix('.plan').unlink(missing_ok=True)
        try:
            os.rename(self.path.with_suffix('.taken'), self.path)
        except FileNotFoundError:           # (swept meanwhile, a day on)
            return
        Held.write(self.path, self.name, Found(self.kind, self.contacts, self.said), self.left)


def hold(upload, user):
    """A contact list just chosen, read (ValueError, saying why, for one that cannot be taken in: nothing is kept, and
    nothing else held is let go of) and held for its preview and its import as this login's (Held), a day at the most,
    what importing it would do worked out once (Held.plan_for). Once it is held, this login's older ones beyond HELD go.
    The word its preview's address carries."""
    if upload.size > MOST_BYTES:
        raise ValueError(f'This file is larger than {MOST_BYTES // 1024 ** 2} MB. Split it into smaller files, and import each.')
    folder = hosting.uploads()
    if shutil.disk_usage(folder).free - 2 * upload.size < security.Limits.SPARE:
        raise ValueError('The server\'s disk is all but full. Delete files or backups that are no longer needed, then try again.')
    token = secrets.token_hex(16)
    kept = folder / f'contacts-{user.pk}-{token}.json'
    photos = kept.with_suffix('.photos')
    try:
        with open(os.open(photos, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600), 'w+b') as out:
            upload.seek(0)
            found = read(upload.file, out)
        Held.write(kept, plain(upload.name, 200), found)
        if not photos.stat().st_size:
            photos.unlink()
        Held(kept).plan_for(user)
    except BaseException:
        let_go(token, user)
        raise
    mine = sorted((path for path in folder.glob(f'contacts-{user.pk}-*.json') if path != kept), key=age)
    for old in mine[:max(len(mine) - HELD + 1, 0)]:
        let_go(old.stem.rpartition('-')[2], user)
    return token


def age(path):
    try:
        return path.stat().st_mtime
    except FileNotFoundError:           # (let go of meanwhile)
        return 0


def held(token, user):
    """The list hold() gave this login that word for (Held), or None: one gone (imported, being imported, or swept), or
    never this login's."""
    if not re.fullmatch(r'[0-9a-f]{32}', token or ''):
        return None
    try:
        return Held(hosting.uploads() / f'contacts-{user.pk}-{token}.json')
    except (OSError, ValueError, KeyError, TypeError):
        return None


def let_go(token, user):
    """A held list that has been imported, or is no longer wanted: its files go."""
    if re.fullmatch(r'[0-9a-f]{32}', token or ''):
        for ending in ('.json', '.taken', '.photos', '.plan'):
            (hosting.uploads() / f'contacts-{user.pk}-{token}{ending}').unlink(missing_ok=True)


def gone(token, user):
    """Why a list hold() gave this login that word for is not there to preview or import (held: None)."""
    if re.fullmatch(r'[0-9a-f]{32}', token or '') and (hosting.uploads() / f'contacts-{user.pk}-{token}.taken').exists():
        return 'This import is already under way.'
    return 'This import is already done, or no longer open. To import the file, choose it again.'


# ---------- weighing a contact list against People ----------

def fold(text):
    """Text as names and roles are compared: the same letters however they are written down (in Unicode's one form,
    NFC), in no particular case, so that "TANYA GRIFFIN" is Tanya Griffin, and an é typed as e and its accent is an é."""
    return unicodedata.normalize('NFC', ' '.join(str(text).split())).casefold()


def named(cells, find):
    """What cells name, each taken apart where it joins several (", " in People's own export, "; " in Outlook's, " ::: "
    in Google's), the longest run of pieces that names something taken first, so that a name with a comma in it is
    still one name: ([what find found], [the pieces that named nothing]). A cell is read so far (MOST_CELL), in so many
    pieces (MOST_PIECES): however long it is, it takes a moment."""
    found, unknown = [], []
    for cell in cells[:MOST_SAID]:
        bits = re.split(r'(\s*(?:[,;]|:::)\s*)', cell[:MOST_CELL].strip())
        pieces, joins = bits[0::2][:MOST_PIECES], bits[1::2][:MOST_PIECES]
        i = 0
        while i < len(pieces):
            for j in range(min(len(pieces), i + 12), i, -1):           # (a name of a dozen pieces at the most)
                hit = None if ':::' in ''.join(joins[i:j - 1]) else find(''.join(pieces[k] + (joins[k] if k < j - 1 else '') for k in range(i, j)))
                if hit is not None:
                    found.append(hit)
                    i = j
                    break
            else:
                if pieces[i].strip():
                    unknown.append(pieces[i].strip())
                i += 1
    return found, unknown


class Rooms:
    """The rooms a login is shown, as a contact list names them: by a room's whole name ("22 – Lab (Main Building)", as
    room_named writes it: people.room_names), or by its label within the building
    the row bases them in (People's own export has the two in columns of their own), one of a person's own rooms there
    first."""
    def __init__(self, see):
        self.see, self.names = see, people.room_names(see)
        self.whole = {fold(name): (pk, name) for pk, name in self.names.items()}
        self._labels = self._in = None

    def building_of(self, pk):
        """The building a room is in (its id), read for every room this login is shown the first time one is asked."""
        if self._in is None:
            self._in = dict(Room.objects.filter(floor__building__hidden__in=self.see).values_list('pk', 'floor__building_id'))
        return self._in.get(pk)

    def labels(self):
        """{a room's label: [(its id, its building's name as compared, its whole name)]}, read the first time a row needs it."""
        if self._labels is None:
            self._labels = defaultdict(list)
            for pk, number, name, building in Room.objects.filter(floor__building__hidden__in=self.see).values_list('pk', 'number', 'name', 'floor__building__name'):
                self._labels[fold(Room.label_of(number, name) or 'Room')].append((pk, fold(building), f'{Room.label_of(number, name) or "Room"} ({building})'))
        return self._labels

    def find(self, text, buildings, own):
        """(the id, the whole name) of the room this text names, or None. A label alone is looked for in the buildings
        given (as compared: the one the row names, else the one the person is based in), not in a building they leave."""
        key = fold(text)
        if key in self.whole:
            return self.whole[key]
        for room in own:
            if key == fold(room_named(room)) or (key == fold(room.label or 'Room') and fold(room.floor.building.name) in buildings):
                return room.pk, room_named(room)
        if buildings:
            inside = [(pk, said) for pk, building, said in self.labels().get(key, ()) if building in buildings]
            if len(inside) == 1:
                return inside[0]
        return None

    def read(self, contact, buildings, own):
        """The rooms a contact names: ([(id, whole name)], [what named no room this login is shown])."""
        return named(contact.rooms, lambda text: self.find(text, buildings, own))


class Weighed:
    """One contact weighed against People (plan): what importing it would do. kind: add, update or skip (why says why);
    whom it is, for an update or for one with nothing new (person: their id; how: found by their 'address' or by their
    'name'); sets: what of the person would be set, and was: those of their fields as they stood then (what an import
    leaves as it now is, should it be otherwise by the time it is made); changes: the same as the preview says it,
    (what, as it is, as it would be); building: the building they would be based in (its id) where that changes, for
    one already here, and based, its name; was_building, theirs as it stood (what an import leaves as it then is,
    should they have been moved meanwhile); rooms: the rooms the file names that
    are found there, which they would be based in where that changes (as set_rooms has it), was_rooms: those of their
    rooms that names stand for, as they stood, where: the rooms found, by their whole names, and apart: those found in
    another building, which are left out (someone is based in one building). A photo is the
    contact's own (contact.photo), and goes to someone who has none. Whether it can be imported as things are (offered:
    an update only with Edit on) is said as the preview is drawn and as it is confirmed."""
    def __init__(self, contact):
        self.contact, self.kind, self.person, self.how, self.why = contact, 'skip', None, '', ''
        self.sets, self.was, self.changes, self.rooms, self.was_rooms, self.where, self.notes, self.listed = {}, {}, [], None, None, [], list(contact.notes), []
        self.building = self.was_building = None
        self.based, self.apart = '', []
        self.column = []                # (while it is weighed: the buildings its Building column names, found here, in its order, else its department's)
        self.offered = False

    def kept(self):
        """As the plan kept beside a held list keeps it (Held.plan_for)."""
        return [self.contact.n, self.kind, self.person, self.how, self.why, self.sets, self.was, self.changes, self.rooms, self.was_rooms, self.where, self.notes, self.listed,
                self.building, self.was_building, self.based, self.apart]

    @classmethod
    def again(cls, kept, contacts):
        w = cls(contacts[kept[0]])
        (w.kind, w.person, w.how, w.why, w.sets, w.was, w.changes, w.rooms, w.was_rooms, w.where, w.notes, w.listed, w.building, w.was_building, w.based, w.apart) = kept[1:]
        w.changes = [tuple(change) for change in w.changes]
        return w


Plan = namedtuple('Plan', 'rows logins')          # a Weighed for each contact, in the file's order; how many of those to add would be given an email login

TWICE = 'Listed twice in the file: this second one is left out.'
UNSEEN = 'Not added: no building given, nor a room of one, is a building your account is shown, so you would not see them.'
IN_USE = 'already in use here'
USUAL_IN_USE = f'Their usual address (first initial and last name) is {IN_USE}, so they have none until one is entered for them.'
USUAL_NEITHERS = 'Their usual address (first initial and last name) would be someone else\'s too, so it will be neither\'s until one is entered for each.'
USUAL_SAID = {'in use': USUAL_IN_USE, 'neither': USUAL_NEITHERS}
NEW_USUAL_SAID = {'in use': f'Their new usual address (first initial and last name) is {IN_USE}, so they will have none until one is entered for them.',
                  'neither': 'Their new usual address (first initial and last name) would be someone else\'s too, so it will be neither\'s until one is entered for each.'}
MEANWHILE = 'Changed by someone else meanwhile, and left as it is'       # (what bring_in says, of those it does not do as planned)
EMAIL_GONE = 'Their email was left out, as the address is in use here by now'
NOT_ADDED = 'Not added, as the building they would be based in is not one your account is shown any longer'
DELETED = 'Not updated, as they were deleted meanwhile'
APART = 'Their rooms in another building than the one they are based in were left out'


def quoted(names):
    names = [f'"{said_back(name)}"' for name in names[:3]] + ([f'{len(names) - 3} more'] if len(names) > 3 else [])
    return ', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else names[0]


def sight(user):
    """What a login is shown and may do, as far as a plan goes by it: a plan worked out for one sight is drawn for no other
    (nor once another building is hidden, or shown again)."""
    see = access.visible_to(user)
    return [user.pk, sorted(see), sorted(see.types) if see.types is not None else None, access.has(user, 'people_email'), access.has(user, 'people_phone'),
            access.can(user, 'people', 'edit'), people.sees_everyone(user), logins.on(), people.domain(), sorted(Building.objects.filter(hidden=True).values_list('pk', flat=True))]


def plan(contacts, user):
    """What importing these contacts would do, for this login, as People stands (Plan). Each contact is found among those
    the login is shown (people.shown_to), by any of its addresses (where the login is shown addresses) or else by its
    name, as names are compared (fold), in an index of their bare names and addresses read at once; those found are then
    read whole a few hundred at a time, and weighed (weigh_update). With neither found, it would be added: by a login
    shown some buildings only (sees_everyone), only into a room in one of them, or it would never see them. Only what
    the login is shown is weighed: an address, a number, a room in a building it is shown. What the file leaves empty is
    left as it is. An address in the file that is in use here (people.in_use), shown to the login or not, is left out:
    an import takes none. A usual address goes as people.shared has it: one a login holds stays its holder's, and
    the newcomer has none; one two people would be given, neither having a login with it, is neither's. Said so in
    a note, where the login is shown addresses."""
    see = access.visible_to(user)
    shows_email, shows_phone, everyone = access.has(user, 'people_email'), access.has(user, 'people_phone'), people.sees_everyone(user)
    domain, own = people.domain(), access.own_person(user)
    common = people.shared(domain)
    in_use, held = people.in_use(domain, common), people.logins_held()
    login_names = {name.lower(): whose for name, whose in get_user_model().objects.values_list('username', 'account__person_id')}      # (the logins' names, on or off: a local account's, its person None)
    claimed = lambda address, pk: any(found.get(address.lower(), pk or 0) != (pk or 0) for found in (in_use, login_names))       # (somebody else's address, or a login's name)
    by_address, by_name, who = defaultdict(list), defaultdict(list), {}
    for pk, first, last, role, email in people.shown_to(user).order_by().values_list('pk', 'first_name', 'last_name', 'role', 'email'):
        whole, usual = ' '.join(f'{first} {last}'.split()), usual_email(first, last, domain)
        address = (email or common.usual(pk, usual)).lower()          # (as Person.address has it)
        if address:
            by_address[address].append(pk)
        by_name[fold(whole)].append(pk)
        who[pk] = (whole, role)
    rooms = Rooms(see)
    names = dict(Building.objects.filter(hidden__in=see).values_list('pk', 'name'))
    buildings = {fold(name): (pk, name) for pk, name in names.items()}
    taken, new, out, found, usuals, giving = set(), {}, [], [], Counter(), set()      # (those already here an earlier contact was; those it would add, by their addresses and by their names; the addresses of those it would add, typed in or usual; the addresses it would type in)
    for c in contacts:
        w = Weighed(c)
        out.append(w)
        name = c.name
        if not c.last:
            w.why = 'No name.'
            continue
        if len(c.first) > 60 or len(c.last) > 60:
            w.why = 'The name is longer than People keeps (60 letters for a first or a last name).'
            continue
        emails, phone, role = [], c.phone if shows_phone else '', c.role
        for at, address in enumerate(c.emails if shows_email else []):
            try:
                validate_email(address)
                if len(address) > 254:
                    raise ValidationError('too long')
                emails.append(address)
            except ValidationError:
                if not at:
                    w.notes.append(f'Email left out: "{said_back(address)}" is not a valid address.')
        if len(phone) > 40:
            w.notes.append('Phone left out: it is longer than 40 characters.')
            phone = ''
        if len(role) > 100:
            w.notes.append('Title left out: it is longer than 100 characters.')
            role = ''
        email = emails[0] if emails else ''
        w.sets = {'first_name': c.first, 'last_name': c.last, 'role': role, 'email': email, 'phone': phone, 'emails': emails}       # (as the file has them; for one found, weigh_update keeps what differs)
        person, how = None, ''
        for address in emails:                          # (by any of its addresses, the one People takes first, first)
            same = by_address.get(address.lower(), [])
            same = [pk for pk in same if fold(who[pk][0]) == fold(name)] or same if len(same) > 1 else same
            if len(same) > 1:
                w.why = f'{len(same)} people have the address {said_back(address)}.'
                break
            if same:
                person, how = same[0], 'address'
                break
        if w.why:
            continue
        if person is None:
            same = by_name.get(fold(name), [])
            if len(same) > 1 and role:
                same = [pk for pk in same if fold(who[pk][1]) == fold(role)] or same
            if len(same) > 1:
                w.why = f'{len(same)} people are called {name} ({", ".join(who[pk][1] or "no title" for pk in same[:6])}). Give the file their email addresses to tell them apart.'
                continue
            person, how = (same[0], 'name') if same else (None, '')
        # (The buildings its Building column names, found here, in its order; else the one a department of it names
        # exactly, as the vCard, Google and Outlook exports write a person's building.)
        w.column = named(c.buildings, lambda text: buildings.get(fold(text)))[0] or [buildings[fold(unit)] for unit in c.departments if fold(unit) in buildings][:1]
        w.listed = sorted({fold(name) for _, name in w.column})
        if person is not None:
            if person in taken:
                w.why = TWICE
                continue
            taken.add(person)
            w.person, w.how = person, how
            found.append(w)
            continue
        # (The same name and another address is someone else; and so is one of another role or number, where the two
        # have neither in common: two people of one name, not one listed twice.)
        if (any(('address', address.lower()) in new for address in emails)
                or any(not (theirs and email) and not told_apart(known, (role, phone)) for theirs, *known in new.get(('name', fold(name)), []))):
            w.why = TWICE
            continue
        hits, unknown = rooms.read(c, set(w.listed), [])
        home = w.column[0][0] if w.column else rooms.building_of(hits[0][0]) if hits else None
        if not everyone and home is None:
            w.why = UNSEEN
            continue
        hits = one_building(w, hits, home, rooms, names)
        w.building, w.based = home, names.get(home, '')
        for address in emails:
            new[('address', address.lower())] = True
        new.setdefault(('name', fold(name)), []).append((email, role, phone))
        w.kind, w.sets = 'add', {key: value for key, value in w.sets.items() if key != 'emails'}
        if email and claimed(email, None):            # (someone's here, shown to the login or not, or a login's name: never taken from them)
            w.notes.append(f'Email left out: the address is {IN_USE}.')
            w.sets['email'] = email = ''
        usual = '' if email else usual_email(c.first, c.last, domain).lower()
        if usual and shows_email and usual_goes(usual, None, common, in_use, held):
            w.notes.append(USUAL_SAID[usual_goes(usual, None, common, in_use, held)])
        if email or usual:
            usuals[email.lower() or usual] += 1
        if email:
            giving.add(email.lower())
        if hits:
            w.rooms, w.where = sorted({pk for pk, _ in hits}), [said for _, said in hits]
        if unknown:
            w.notes.append(f'Left out: {quoted(unknown)}, which is not a room here that your account can assign.')
    for some in batches(found):
        whole = Person.objects.select_related('building').prefetch_related(Prefetch('rooms', Room.objects.select_related('floor__building'))).in_bulk([w.person for w in some])
        for w in some:
            weigh_update(w, whole[w.person], rooms, see, domain, common, in_use, giving, held, shows_email, own, claimed, names)
    # Two to be added who would both be given one usual address: it is neither's. And who would be given an email
    # login: each added with an address of their own, typed in or by default, and each here given one who had none.
    given = 0
    for w in out:
        if w.kind == 'add':
            usual = '' if w.sets['email'] else usual_email(w.sets['first_name'], w.sets['last_name'], domain).lower()
            if usual and usuals[usual] > 1 and shows_email and not usual_goes(usual, None, common, in_use, held):
                w.notes.append(USUAL_NEITHERS)
            given += bool(w.sets['email'] or (usual and usual not in in_use and usual not in common and usuals[usual] == 1))
        elif w.kind == 'update':
            given += any(what == 'Email' and not was for what, was, _ in w.changes)
    return Plan(out, given if logins.on() else 0)


def told_apart(one, other):
    """Whether two contacts of one name are two people, by the role and the number of each: one of the two differs where
    both give it, and neither is the same in both (the same role, or the same number, says they are one)."""
    both = [(fold(a), fold(b)) for a, b in zip(one, other) if a and b]
    return bool(both) and all(a != b for a, b in both)


def one_building(w, hits, home, rooms, names):
    """Of the rooms a contact names (hits: [(id, whole name)]), those in the one building they would be based in (home:
    its id); the others are left out, and said: someone is based in one building."""
    w.apart = [said for pk, said in hits if rooms.building_of(pk) != home]
    if w.apart:
        w.notes.append(f'Left out: {quoted(w.apart)}, in another building than {names.get(home, "the one they are based in")}. Someone is based in one building.')
    return [(pk, said) for pk, said in hits if rooms.building_of(pk) == home]


def usual_goes(usual, pk, common, in_use, held):
    """Whether a usual address that someone would be given (pk: their id; None, someone to be added) would not be
    theirs, as people.shared has it: 'in use' (somebody's already, typed in or held by their login, or one two others
    share: they have none), 'neither' (somebody's by default, with no login holding it: it would be neither's), or
    '' (theirs)."""
    owner = in_use.get(usual)
    if owner == pk or (owner is None and usual not in common):
        return ''
    if owner is None or usual in common.typed or people.holder([owner], usual, held) == owner:
        return 'in use'
    return 'neither'


def weigh_update(w, person, rooms, see, domain, common, in_use, giving, held, shows_email, own=None, claimed=None, names=None):
    """What importing a contact would change of someone already here: what the file says of them that differs from what
    People has (and the login is shown), as it is compared (fold: not a matter of capitals, nor of how a letter is
    written down); nothing the file leaves empty. Their address is not changed to one in use by someone else, nor to one
    the file gives someone else (giving). A usual address follows a new name, as a rename anywhere does: where it would
    not be theirs (usual_goes), a note says so; but the importer's own (own: their person's id) stays as it is, as
    their profile keeps it on a new name, since they log in with it. The building its Building column names, else its
    department, else its first room's, is theirs: one based in another moves there (names: the buildings the login is
    shown, {id: name}), unless they are based in one the login is not shown. With nothing to change, it is skipped."""
    c, wanted, w.sets = w.contact, w.sets, {}
    if fold(c.name) != fold(person.name):
        w.sets.update(first_name=c.first, last_name=c.last)
        w.changes.append(('Name', person.name, c.name))
    if wanted['role'] and fold(wanted['role']) != fold(person.role):
        w.sets['role'] = wanted['role']
        w.changes.append(('Title', person.role, wanted['role']))
    address = person.address(domain, common)
    if wanted['emails'] and address.lower() not in {one.lower() for one in wanted['emails']}:
        if (claimed or (lambda address, pk: in_use.get(address.lower(), pk) != pk))(wanted['email'], person.pk):
            w.notes.append(f'Email left as it is: {said_back(wanted["email"])} is {IN_USE}.')
        elif wanted['email'].lower() in giving:
            w.notes.append(f'Email left as it is: {said_back(wanted["email"])} is given to someone else in this file.')
        else:
            w.sets['email'] = wanted['email']
            w.changes.append(('Email', address, wanted['email']))
            giving.add(wanted['email'].lower())
    if 'first_name' in w.sets and 'email' not in w.sets and person.pk == own:
        w.notes.append('Your own address stays as it is: you log in with it.')
    elif 'first_name' in w.sets and 'email' not in w.sets and not person.email and shows_email:          # (their usual address, with the new name)
        usual = usual_email(c.first, c.last, domain).lower()
        goes = usual_goes(usual, person.pk, common, in_use, held) if usual else 'in use'
        if goes:
            w.notes.append(NEW_USUAL_SAID[goes][:-1] + ('; their email login is off until then.' if person.pk in held else '.'))
        elif usual != address.lower():
            w.notes.append(f'Their address becomes {usual} with the new name.')
    if wanted['phone'] and wanted['phone'] != ' '.join(person.phone.split()):
        w.sets['phone'] = wanted['phone']
        w.changes.append(('Phone', person.phone, wanted['phone']))
    w.was, w.was_building = {field: getattr(person, field) for field in ('first_name', 'last_name', 'role', 'email', 'phone')}, person.building_id
    names = names or {}
    shown = people.building_of(person, see)
    hidden = person.building_id is not None and shown is None          # (based in a building the login is not shown: left there, as it is not told of it)
    own = list(person.rooms.all()) if shown is not None else []          # (all in their building: none, to a login not shown it)
    look = set(w.listed) or ({fold(shown.name)} if shown is not None else set())         # (where a room's label alone is looked for: the building the row names, else theirs)
    hits, unknown = rooms.read(c, look, own) if c.rooms and not hidden else ([], [])
    home = w.column[0][0] if w.column else rooms.building_of(hits[0][0]) if hits and not unknown else None
    if hidden and (w.column or c.rooms):
        w.notes.append('Building and rooms left as they are: they are based in a building your account is not shown.')
    elif home is not None and home != getattr(shown, 'pk', None):
        w.building, w.based = home, names.get(home, '')
        w.changes.append(('Building', shown.name if shown else '', w.based))
        if own and not hits:
            w.notes.append(f'Their rooms in {shown.name} are let go: someone is based in one building.')
    if unknown and w.building is None:
        w.notes.append(f'Rooms left as they are: {quoted(unknown)} is not a room here that your account can assign.')
        hits = []
    elif unknown:
        w.notes.append(f'Left out: {quoted(unknown)}, which is not a room here that your account can assign.')
    if hits:
        hits = one_building(w, hits, w.building or getattr(shown, 'pk', None), rooms, names)
        w.where = [said for _, said in hits]
        now = {room.pk for room in person.rooms.all()}
        planned = {pk for pk, _ in hits}
        # (As set_rooms: what no name stands for stays, where they stay. Where none of the rooms named is in the
        # building they stay in, their rooms are left as they are: an import never empties, and the note says why.)
        if w.building is not None or (planned and planned | {pk for pk in now if pk not in rooms.names} != now):
            w.rooms, w.was_rooms = sorted(planned), sorted(pk for pk in now if pk in rooms.names)
            w.changes.append(('Rooms', ', '.join(room_named(room) for room in own), ', '.join(w.where)))
    if c.photo and not person.photo:            # (a photo fills in where there is none: one they have is theirs)
        w.changes.append(('Photo', '', 'Added'))
    if w.changes:
        w.kind = 'update'
    else:
        w.why = 'Nothing new.'


def offered(weighed, editing):
    """Which of the contacts can be imported as things are: those it would add, and those it would update with Edit on."""
    for w in weighed:
        w.offered = w.kind == 'add' or (w.kind == 'update' and editing)
    return weighed


def mark(weighed, editing):
    """A mark of what an import would do (pages.seen), drawn with its preview: its confirmation is refused if People
    changed meanwhile, or Edit was switched (which says whether those already here are updated), so that what is done
    is what was shown."""
    return seen(bool(editing), *[(w.contact.n, w.kind, w.person or 0, sorted(w.sets.items()), w.changes, w.building, w.rooms) for w in weighed])


LABELS = {'first_name': 'name', 'last_name': 'name', 'role': 'title', 'email': 'email', 'phone': 'phone'}


def bring_in(weighed, chosen, user, kept):
    """The import, confirmed: each contact chosen (chosen: their numbers in the file) that can be imported is added or
    updated as plan() weighed it, and nothing else. A lot at a time, each saved whole on its own and holding the
    database about LOT (those it adds written in one go), with a PAUSE between lots, so that other saves have their
    turn; each lot's photos are made into the one form (pictures.standard) before the lot is saved, not while it holds
    the database; the email logins are brought in step once, at the end. Each lot reads its people as they stand then
    (update): what someone else changed after the preview was drawn is left as it now is; an address in use by then
    is not taken; one deleted is not updated; one to be added, by a login shown some buildings only, is added only
    into a building it is still shown. Nothing is written into anyone else's record: whose a usual address is, is worked
    out where addresses are (people.shared). (added, changed, unread: the names of those added, of those changed, of
    those whose photo could not be read; meanwhile: what was not done as planned, or left out, {what is said of it: [whose]};
    stopped: why it stopped, if it did, what was saved before staying saved; moves: who was based in another building,
    as people.moved_said takes them.)"""
    chosen = [w for w in weighed if w.offered and w.contact.n in chosen]
    if not chosen:
        raise ValidationError('Nothing was chosen to import. Check the contacts to import, then Import.')
    added, changed, unread, meanwhile, moves = [], [], [], defaultdict(list), []
    see, everyone = access.visible_to(user), people.sees_everyone(user)
    names, own = people.room_names(see), access.own_person(user)
    shown = set(Building.objects.filter(hidden__in=see).values_list('pk', flat=True))          # (the buildings it may base someone in, as they now stand)
    mine = '' if own is None or user.username.startswith(logins.PARKED) else user.username          # (the address the importer logs in with)
    most, at, size = Person._meta.get_field('photo').most, 0, BATCH
    with logins.at_the_end():
        while at < len(chosen):
            lot = chosen[at:at + size]
            made, missed = {}, []
            for w in lot:
                if w.contact.photo:
                    try:
                        made[w.contact.n] = pictures.standard(io.BytesIO(kept.photo(w.contact)), most)
                    except (ValidationError, OSError):
                        missed.append(w.contact.name)
            done, later, new, moving, started = [], defaultdict(list), [], [], time.monotonic()
            try:
                with pictures.only_if_saved(), transaction.atomic():
                    admins_kept = logins.watching_admins(user)          # (an email login that has Settings is changed by an admin alone)
                    here = Person.objects.prefetch_related('rooms').in_bulk([w.person for w in lot if w.person])
                    rooms = set(Room.objects.filter(pk__in={pk for w in lot for pk in w.rooms or ()}).values_list('pk', flat=True)) & set(names)       # (those still here)
                    asked = [w.sets['email'].lower() for w in lot if w.sets.get('email')]
                    holding, held, login_names = people.holders(asked), once(people.logins_held), {}
                    for some in batches(asked):
                        login_names.update(get_user_model().objects.filter(username__in=some).values_list('username', 'account__person_id'))
                    taken = lambda address, pk: (people.whose(address.lower(), holding.get(address.lower(), ([], [])), held) not in (None, pk)       # (an address in use by now:
                                                 or (address.lower() in login_names and login_names[address.lower()] != pk))                     # someone's, or a login's name)
                    for w in lot:
                        if w.person:
                            person = here.get(w.person)
                            if person is None:
                                later[DELETED].append(w.contact.name)
                            elif how := update(person, w, names, rooms, taken, made, later, mine if person.pk == own else '', see, moving):
                                done.append(('update' if how is True else 'moved', person.name))
                                if w.apart:
                                    later[APART].append(person.name)
                            continue
                        home = w.building if w.building in shown else None
                        if not everyone and home is None:
                            later[NOT_ADDED].append(w.contact.name)
                            continue
                        person = Person(**w.sets, building_id=home)
                        if person.email and taken(person.email, None):
                            later[EMAIL_GONE].append(person.name)
                            person.email = ''
                        if w.contact.n in made:
                            pictures.keep(person.photo, made[w.contact.n])
                        clean(person, w)
                        new.append((person, set(w.rooms or ()) & rooms if home is not None else set()))          # (its rooms, all in its building)
                        done.append(('add', person.name))
                        if w.apart:
                            later[APART].append(person.name)
                    Person.objects.bulk_create([person for person, _ in new])            # (those it adds, in one go: their logins come at_the_end)
                    Person.rooms.through.objects.bulk_create([Person.rooms.through(person_id=person.pk, room_id=room) for person, theirs in new for room in theirs])
                    admins_kept({w.person for w in lot if w.person})
            except (ValidationError, ValueError) as e:
                return added, changed, unread, meanwhile, ' '.join(e.messages if isinstance(e, ValidationError) else [str(e)]), moves
            except OperationalError as e:               # (the database still busy with other saves after waiting its turn: this lot was not written)
                if 'locked' not in str(e):
                    raise
                return added, changed, unread, meanwhile, BUSY, moves
            for kind, name in done:             # (one only moved is said as a move: moves)
                if kind != 'moved':
                    (added if kind == 'add' else changed).append(name)
            unread += missed
            moves += moving
            for what, whom in later.items():
                meanwhile[what] += whom
            at, size = at + len(lot), next_lot(len(lot), time.monotonic() - started)
            if at < len(chosen):
                time.sleep(PAUSE)
    return added, changed, unread, meanwhile, '', moves


def update(person, w, names, rooms, taken, made, later, mine='', see=None, moves=None):
    """One already here, as a lot reads them, updated as weighed: each of name, role, email and phone as planned unless
    someone has changed it since the plan (w.was: it is left as it now is, and said, in later); the building they are
    based in (people.move: see, the buildings the importer is shown) and their rooms there as set_rooms would have them
    (names: the rooms a name stands for; rooms: those of the lot still here), unless someone changed those since; a
    photo if they still have none. An address in use by someone else by now (taken) is not given them. The importer's
    own entry (mine: the address they log in with) keeps that address on a new name, as their profile keeps it
    (logins.keep_address). Only what changes is saved. Whether anything of them changed: 'moved' for one who was only
    moved to another building (given rooms there or not), which is said as a move, put in moves, and not as a change.
    Someone moved meanwhile (w.was_building) keeps where they are based and their rooms, and that is said, in later."""
    saved = set()
    for label in dict.fromkeys(LABELS[field] for field in w.sets):
        fields = [field for field in w.sets if LABELS[field] == label]
        if any(getattr(person, field) != w.was.get(field) for field in fields):
            later[MEANWHILE].append(f'{person.name}\'s {label}')
        elif label == 'email' and taken(w.sets['email'], person.pk):
            later[EMAIL_GONE].append(person.name)
        else:
            for field in fields:
                setattr(person, field, w.sets[field])
            saved |= set(fields)
    if mine and 'first_name' in saved and 'email' not in saved:
        typed = person.email
        logins.keep_address(person, mine)
        if person.email != typed:
            saved.add('email')
    moved = went = False
    if w.building is not None or w.rooms is not None:
        now = {room.pk for room in person.rooms.all()}
        home = Building.objects.filter(pk=w.building, hidden__in=see).first() if w.building is not None else None
        if person.building_id != w.was_building or (w.building is not None and home is None):
            later[MEANWHILE].append(f'{person.name}\'s building')
        elif w.rooms is not None and {pk for pk in now if pk in names} != set(w.was_rooms or ()):
            later[MEANWHILE].append(f'{person.name}\'s rooms')
        else:
            if home is not None:            # (based there now: their rooms in the building they leave are let go)
                was = person.building if person.building_id is not None else None
                people.move(person, home, see)
                now, moved, went = {room.pk for room in person.rooms.all()}, True, True
                if moves is not None:
                    moves.append((person.name, was, home))
            if w.rooms is not None:
                wanted = (set(w.rooms) & rooms) | {pk for pk in now if pk not in names}       # (as set_rooms: only rooms a name stands for change)
                if wanted != now:
                    person.rooms.set(wanted)
                    moved = True
    if w.contact.n in made and not person.photo:
        pictures.keep(person.photo, made[w.contact.n])
        saved.add('photo')
    if saved:
        clean(person, w, saved)
        person.save(update_fields=sorted(saved))
    return True if saved or (moved and not went) else 'moved' if went else False


def once(ask):
    """ask(), asked the first time it is wanted, and then kept."""
    kept = []
    return lambda: kept[0] if kept else kept.append(ask()) or kept[0]


def clean(person, w, fields=None):
    """A person checked as a save checks them (fields: only these, of one already here)."""
    try:
        person.full_clean(exclude=None if fields is None else [f.name for f in Person._meta.fields if f.name not in fields])
    except ValidationError as e:
        raise ValidationError(f'{person.name or w.contact.name}: {" ".join(e.messages)}') from None


def next_lot(size, took):
    """How many contacts an import's next lot takes: as many as would hold the database about LOT, judged by the last
    (size of them, which took that long)."""
    return max(10, min(1000, round(size * LOT / max(took, 0.001))))


def some(names):
    """Names as a save says them (pages.changed_note): the first six, and how many more."""
    return f'{", ".join(names[:6])}{f" and {len(names) - 6} more" if len(names) > 6 else ""}'
