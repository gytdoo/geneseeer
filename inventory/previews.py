"""What a file of Downloads shows of itself before it is downloaded: on its own level there, and as the small picture
beside its name in a list.

Whoever may download a file may look at it, and nobody else. What a preview is made of is asked for at the file's own
address (?as=), where it passes every question a download does (links.given): who its link lets in, the network, the
password. What the page itself holds of a file (its text, the rows of a sheet, what is in a zip) is read once the same
questions have been asked for that page (links.look).

Nobody knows what is in an uploaded file, so nothing here trusts one, nor spends more on it than was set beforehand:

    a picture    is never sent as it came: the server makes a copy of it, at most so large (SIZES), and keeps it
    text         is read up to so much of its start, and stands in the page as text, whatever it says (.html, .svg)
    a sheet      (.csv) is so many cells of that same start
    a zip        says what is in it by its own list, of which so much is read; nothing in it is ever unpacked
    a PDF        is shown by the browser's own viewer, which is walled off from the page it stands in
    video, sound are played by the browser from the file itself, a piece at a time (downloads.handed_out)

Of everything else nothing is shown but what kind of file it is."""
import codecs
import csv
import io
import logging
import os
import struct
import threading
import time
from datetime import datetime

from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse, HttpResponseNotModified
from django.utils.crypto import constant_time_compare

from config import hosting, web

from . import pictures, security
from .models import split_name

log = logging.getLogger('geneseeer')

# What a browser opens by itself, by a file's ending, and the one type each is sent as. Opened by its link, such a file
# is shown by the browser and anything else is downloaded (downloads.handed_out). A page (.html) or a drawing (.svg)
# that somebody uploaded is not among them: opened at the app's address, it would be a page of the app's.
OPENS = {
    'pdf': 'application/pdf', 'txt': 'text/plain',
    'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp', 'gif': 'image/gif',
    'mp4': 'video/mp4', 'm4v': 'video/mp4', 'webm': 'video/webm', 'mov': 'video/quicktime', 'ogv': 'video/ogg',
    'mp3': 'audio/mpeg', 'm4a': 'audio/mp4', 'aac': 'audio/aac', 'wav': 'audio/wav', 'ogg': 'audio/ogg', 'oga': 'audio/ogg', 'opus': 'audio/ogg', 'flac': 'audio/flac',
}
KINDS = {'application': 'pdf', 'image': 'picture', 'video': 'video', 'audio': 'sound', 'text': 'text'}
PICTURES = {of for of, opens in OPENS.items() if opens.startswith('image/')}
# (written as text, and no use to anyone as it is written)
UNREADABLE = {'svg', 'rtf', 'ps', 'eps', 'ai', 'dxf', 'step', 'stp', 'stl', 'obj'}


def opened(f):
    """A file, opened to be read: for itself, not the one its row holds open while it is being sent (downloads.handed_out)."""
    return f.file.storage.open(f.file.name, 'rb')


def ending(f):
    """A file's ending, in small letters: what it is taken for, until it is opened."""
    return split_name(f.filename)[1].lower()


def opened_as(f):
    """The type a browser is told, of a file it opens by itself; '' for one it is to save."""
    return OPENS.get(ending(f), '')


def kind(f):
    """What a file is shown as: 'picture', 'pdf', 'video', 'sound', 'zip', 'sheet'; 'text' for anything else that may
    turn out to be text once it is opened; '' for what will not."""
    of = ending(f)
    return KINDS[OPENS[of].split('/')[0]] if of in OPENS else 'zip' if of == 'zip' else 'sheet' if of in ('csv', 'tsv') else '' if of in UNREADABLE else 'text'


# ---------- text, and a sheet (.csv) ----------

MOST_TEXT = 128 * 1024          # bytes read of a file's start
MOST_LINES = 4000
MOST_CELLS, MOST_COLUMNS, MOST_CELL = 6000, 40, 300
MARKS = ((codecs.BOM_UTF8, 'utf-8'), (codecs.BOM_UTF16_LE, 'utf-16-le'), (codecs.BOM_UTF16_BE, 'utf-16-be'))
ODD = bytes(n for n in range(32) if n not in b'\t\n\f\r\x1b') + b'\x7f'         # (what hardly stands in a text, and is all through anything else)
# What has no look of its own is shown by a sign that stands for it; what would turn the letters after it about
# (a direction told to text) is let go of, as in a name (models.UNSAID).
SIGNS = {n: 0x2400 + n for n in range(32) if chr(n) not in '\t\n'} | {127: 0x2421} | dict.fromkeys(range(128, 160), 0xFFFD) | dict.fromkeys((*range(0x202A, 0x202F), *range(0x2066, 0x206A)), None)


def written_in(start, whole):
    """How the start of a file is written ('utf-8', 'utf-16-le', 'cp1252'), with how long the mark before it is; None
    where it is not text. whole: the start is all of it (cut short, its last letter may be too)."""
    for mark, name in MARKS:
        if start.startswith(mark):
            break
    else:
        mark, name = b'', 'utf-8'
        if b'\0' in start or len(start) - len(start.translate(None, ODD)) > len(start) // 100:
            return None
    try:
        codecs.getincrementaldecoder(name)().decode(start[len(mark):], whole)
    except UnicodeDecodeError:
        return ('cp1252', 0) if name == 'utf-8' else None           # (a file from an older Windows, whose letters say nothing of themselves)
    return name, len(mark)


def start_of(f, most=None):
    """(the first bytes of a file, MOST_TEXT of them if it is not said how many, whether they are all of it)"""
    most = most or MOST_TEXT
    with opened(f) as file:
        start = file.read(most + 1)
    return start[:most], len(start) <= most


def is_pdf(f):
    """Whether a file says it is a PDF, where a viewer looks for it: in its first thousand bytes."""
    return b'%PDF-' in start_of(f, 1024)[0]


def charset(f):
    """What a browser is told its text is written in, as it opens it (downloads.handed_out)."""
    said = written_in(*start_of(f, 64 * 1024))
    return {'cp1252': 'windows-1252'}.get(said[0], said[0].removesuffix('-le').removesuffix('-be')) if said else 'utf-8'


def text(f, most_lines=None):
    """A file's first part as text ({'text', 'lines': how many of them, 'whole': whether that is all of it, 'secret': whether a
    private key is in it}), or None where it is not text. most_lines: no more of it than so many lines."""
    start, whole = start_of(f)
    said = written_in(start, whole)
    if not said:
        return None
    written = codecs.getincrementaldecoder(said[0])('replace').decode(start[said[1]:], whole).replace('\r\n', '\n').replace('\r', '\n').translate(SIGNS)
    if not whole:                   # (no line of it half there, where there is another)
        written = written[:written.rfind('\n') + 1] or written
    lines = written.split('\n')
    if not lines[-1]:
        lines.pop()
    if most_lines and len(lines) > most_lines:
        lines, whole = lines[:most_lines], False
    return {'text': '\n'.join(lines), 'lines': len(lines), 'whole': whole, 'secret': 'PRIVATE KEY-----' in written}


def sheet(f, read):
    """The rows of a file whose values stand apart by commas, or by what its first line has most of ({'head': the first row, 'rows':
    those after it, 'whole', 'count': how many there are, 'columns'}), out of its text (read: text); None where it has none."""
    first = read['text'].split('\n', 1)[0]
    apart = '\t' if ending(f) == 'tsv' else max(',;\t|', key=first.count)
    try:
        rows = [row for row in csv.reader(io.StringIO(read['text']), delimiter=apart) if row]
    except csv.Error:
        return None
    if not rows:
        return None
    columns = max(len(row) for row in rows)
    across = min(columns, MOST_COLUMNS)
    cut = [[cell if len(cell) <= MOST_CELL else cell[:MOST_CELL] + '…' for cell in row[:across]] + [''] * (across - len(row)) for row in rows[:max(MOST_CELLS // across, 1) + 1]]
    return {'head': cut[0], 'rows': cut[1:], 'whole': read['whole'] and len(cut) == len(rows) and across == columns, 'count': len(rows) - 1 if read['whole'] else 0, 'columns': columns}


# ---------- what is in a zip ----------

MOST_LIST = 1024 * 1024         # bytes read of a zip's own list
MOST_ENTRIES = 1000


def entries(f):
    """What a zip says is in it ({'files': [{'name', 'folder', 'ending', 'size', 'when'}], 'count', 'size': how large they
    are unpacked, where all were read, 'whole', 'locked': whether it takes a password}), or None where it is no zip.

    Read by hand from the list at its end, and no more than MOST_LIST of it: the library that comes with Python reads
    all there is before it says anything, three seconds and a hundred megabytes of memory for a zip of 200,000 files."""
    with opened(f) as z:
        size = z.seek(0, os.SEEK_END)
        z.seek(max(size - 65_557, 0))               # (its last record, and the longest remark there may be after it)
        tail = z.read()
        at = tail.rfind(b'PK\x05\x06')
        if at < 0 or len(tail) - at < 22:
            return None
        count, length, start = struct.unpack_from('<HLL', tail, at + 10)
        end = size - len(tail) + at
        if 0xFFFF == count or 0xFFFFFFFF in (length, start):            # (a large one says so in a record before that one)
            before = tail[at - 20:at] if at >= 20 else b''
            if before[:4] != b'PK\x06\x07':
                return None
            z.seek(min(struct.unpack_from('<Q', before, 8)[0], size))
            large = z.read(56)
            if len(large) < 56 or large[:4] != b'PK\x06\x06':
                return None
            count, length, start = struct.unpack_from('<QQQ', large, 32)
        for begins in (start, end - length):        # (something put before the zip moves all of it: then its list ends where its last record begins)
            z.seek(min(max(begins, 0), size))
            listed = z.read(min(length, MOST_LIST))
            if listed[:4] == b'PK\x01\x02':
                break
        else:
            return {'files': [], 'count': 0, 'size': 0, 'whole': True, 'locked': False} if not count else None
    files, here, read, locked = [], 0, 0, False
    while len(files) < MOST_ENTRIES and here + 46 <= len(listed) and listed[here:here + 4] == b'PK\x01\x02':
        marks, _, at_time, at_date, _, _, unpacked, named, extra, remark = struct.unpack_from('<HHHHLLLHHH', listed, here + 8)
        raw, more = listed[here + 46:here + 46 + named], listed[here + 46 + named:here + 46 + named + extra]
        if len(raw) < named:
            break
        here, read = here + 46 + named + extra + remark, read + 1
        try:
            name = raw.decode()
        except UnicodeDecodeError:
            name = raw.decode('cp437')
        name = name.translate(SIGNS).replace('\\', '/').lstrip('/')
        if name.endswith('/') or not name or name.startswith('__MACOSX/'):          # (a folder; what a Mac adds beside each file)
            continue
        while unpacked == 0xFFFFFFFF and len(more) >= 12:            # (over 4 GB: said among what is added to its line)
            what, long = struct.unpack_from('<HH', more)
            if what == 1:
                unpacked = struct.unpack_from('<Q', more, 4)[0]
                break
            more = more[4 + long:]
        folder, _, own = name.rpartition('/')
        locked = locked or bool(marks & 1)
        files.append({'name': own, 'folder': folder, 'ending': split_name(own)[1].upper()[:5], 'size': unpacked, 'when': dated(at_date, at_time)})
    whole = read >= count
    return {'files': files, 'count': len(files) if whole else count, 'size': sum(x['size'] for x in files) if whole else None, 'whole': whole, 'locked': locked}


def dated(day, time):
    """A zip's day and time as a date; None where they are none."""
    try:
        return datetime((day >> 9) + 1980, day >> 5 & 15, day & 31, time >> 11, time >> 5 & 63)
    except ValueError:
        return None


# ---------- pictures: the copies that are shown ----------

SIZES = {'thumb': 400, 'picture': 1600}         # pixels, on the longer side: beside a name or on a card; on the file's own level
MOST_PICTURE = 64 * 1024 * 1024                 # bytes: a larger file is not opened to be looked at
WAITING = 24                                    # requests that may wait for a copy at once, each a worker of the web server's (web.WORKERS)
_making, _room = threading.Lock(), threading.BoundedSemaphore(WAITING)
_unmade = security.Together()                   # (said once in ten minutes, however many pictures there are and however often they are looked at)


def copies():
    """Where they are kept: the data folder's cache/files, which no backup holds."""
    return hosting.DATA / 'cache' / 'files'


def copy_of(name, size):
    return copies() / f'{name}.{size}.webp'


def tries_of(name):
    """The file that counts how often a picture was begun and not finished (made)."""
    return copies() / f'{name}.tries'


def given_up(name):
    """Whether a picture is not opened any more: it was no picture, or the server went down twice while opening it."""
    try:
        return os.path.getsize(tries_of(name)) > 1
    except OSError:
        return False


def pictured(f):
    """Whether a file is shown as a picture: by its ending, not too large to open, and not one that could not be."""
    return kind(f) == 'picture' and f.size <= MOST_PICTURE and not given_up(f.file.name)


def made(f, size):
    """The copy of a picture, at one of the SIZES, as bytes: as it was kept, or made now and kept; None where it cannot be.
    One is made at a time, out of everybody's way (a request waiting here holds no turn: web.aside).

    What opens a picture is a library written in C, which a file made for it could bring down, and the whole server with
    it; and the next page that shows the file would do it again. So each try is counted, on the disk, before it begins, and
    the count goes once it has ended well. A picture whose count stands at two is never opened again (given_up)."""
    name, at = f.file.name, copy_of(f.file.name, size)
    with _making:
        try:
            return at.read_bytes()              # (made while this one waited)
        except OSError:
            pass
        if not pictured(f):
            return None
        copies().mkdir(parents=True, exist_ok=True)
        tries = tries_of(name)
        with open(tries, 'ab') as count:
            count.write(b'.')
        try:
            with opened(f) as file:
                if os.path.getsize(f.file.path) > MOST_PICTURE:             # (as large as it is, not as large as a map file said it was)
                    raise ValidationError(pictures.TOO_LARGE)
                data = pictures.standard(file, SIZES[size], 'white' if size == 'thumb' else '')            # (a small one lies over its file's mark: none of that shows through it)
        except ValidationError:
            tries.write_bytes(b'..')
            return None
        except OSError:                         # (the file is not there: nothing is wrong with the picture)
            tries.unlink(missing_ok=True)
            return None
        tries.unlink(missing_ok=True)
        part = at.with_name(at.name + '.part')
        try:
            part.write_bytes(data)
            os.replace(part, at)
        except OSError:                         # (no room to keep it, though there was to count the try: shown all the same, and made again the next time)
            part.unlink(missing_ok=True)
        return data


def picture(request, f, size, guarded=False):
    """A picture's copy, sent (links.given, which has asked everything that is asked of a download). The browser keeps it
    for a day, as it keeps people's photos for longer: the file never changes under the mark the page asks for it with.
    guarded: no copy of this one stays behind in the browser (links.guarded)."""
    mark = f'"{f.sha256[:16]}-{size}"'
    if constant_time_compare(request.headers.get('If-None-Match', '').removeprefix('W/'), mark):
        response = HttpResponseNotModified()
    else:
        try:
            data = copy_of(f.file.name, size).read_bytes()
        except OSError:
            if not _room.acquire(blocking=False):
                response = HttpResponse('Busy.\n', status=503, content_type='text/plain')
                response['Retry-After'], response['Cache-Control'] = '5', 'no-store'
                return response
            try:
                with web.aside(request.META):
                    data = made(f, size)
            except OSError as e:                # (the folder cannot be written, and so a try cannot be counted: none is made. Said where the admins look, and each file's mark stands in its picture's place)
                _unmade('copies', log.warning, 'The copy of a picture could not be made: %s', e)
                data = None
            finally:
                _room.release()
        if data is None:
            raise Http404
        response = HttpResponse(b'' if request.method == 'HEAD' else data, content_type='image/webp')
        response['Content-Length'] = str(len(data))
    response['ETag'] = mark
    response['X-Content-Type-Options'], response['Content-Security-Policy'] = 'nosniff', "sandbox; default-src 'none'"
    response['Cross-Origin-Resource-Policy'] = 'same-origin'
    response['Cache-Control'] = 'private, no-store' if guarded else 'private, max-age=86400'
    return response


def measured(f):
    """A picture's width and height, as it is shown (a phone's photo, the way up it was taken), read from its beginning
    without opening it; None where they cannot be."""
    try:
        with opened(f) as file:
            return pictures.measured(file)
    except OSError:
        return None


def forget(name):
    """The copies of a file that is gone go with it (downloads._let_go)."""
    for left in (*(copy_of(name, size) for size in SIZES), tries_of(name)):
        left.unlink(missing_ok=True)


UNUSED = 30 * 24 * 3600         # seconds


def sweep():
    """Once a day (config/cli.py): the copies of files that are gone, and those made so long ago that they may not have been
    looked at since (UNUSED: one still looked at is made again)."""
    from .models import Download
    try:
        there = list(copies().iterdir())
    except OSError:
        return
    names, now = set(Download.objects.values_list('file', flat=True)), time.time()
    for left in there:
        name, _, rest = left.name.rpartition('.webp')[0].rpartition('.') if left.name.endswith('.webp') else left.name.rpartition('.')
        try:
            if name not in names or rest != 'tries' and now - left.stat().st_mtime > UNUSED:
                left.unlink(missing_ok=True)
        except OSError:
            pass
