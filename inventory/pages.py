"""What the form pages share: reading a posted field, turning people away, and the one-Save protocol.

A page that can be changed has one form and one Save (the one in the bar at the top). The save is all or nothing; the page's
script asks for JSON so that a refusal can be shown without losing what was typed, and a plain form post gets a
redirect and a message instead.
"""
import hashlib
import json
import re
from contextlib import contextmanager
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import OperationalError, transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from config import hosting

from . import access, icons, pictures, security
from .models import natural


LIMIT = 1_000_000          # no number in this app is anywhere near this: feet, counts, ids of a few rows


def _number(kind, most=LIMIT):
    def read(text):
        value = kind(text)
        if value != value or abs(value) > most:
            raise ValueError('a number is out of range')
        return value
    return read


def _not_a_number(name):
    raise ValueError(f'{name} is not a number')


def decoder(most=LIMIT):
    """What reads JSON from outside as read_json does, for what reads it a piece at a time (catalog.entries)."""
    return json.JSONDecoder(parse_float=_number(float, most), parse_int=_number(int, most), parse_constant=_not_a_number)


def read_json(raw, most=LIMIT):
    """JSON from outside, with only ordinary numbers let in: no Infinity, no NaN, nothing astronomically large.
    most: the largest, where something larger is ordinary (a map file names its devices' files with their sizes,
    in bytes)."""
    try:
        return json.loads(raw, parse_float=_number(float, most), parse_int=_number(int, most), parse_constant=_not_a_number)
    except RecursionError:
        raise ValueError('nested too deeply')


def text(request, key):
    """A posted field, trimmed, with runs of spaces made one."""
    return ' '.join(request.POST.get(key, '').split())


def number(g, key):
    """A whole number picked in a page's address (?building=3), or None: anything else there is ignored."""
    return int(g[key]) if g.get(key, '').isascii() and g.get(key, '').isdigit() and len(g[key]) < 10 else None


def posted(request, letter):
    """The rows of a list that a save sent anything of: the 12 of p12-role and p12-email, for letter 'p'. A page's
    script sends only the rows that were changed, and of those only the boxes that were (ui.js)."""
    return {int(found.group(1)) for found in (re.match(rf'{letter}([0-9]{{1,9}})-', key) for key in [*request.POST, *request.FILES]) if found}      # (a picture alone counts)


def seen(*what):
    """A short mark of how something stands. A page that shows the whole of one thing (a person, a model, the
    server's settings) sends every box of it with each Save, changed or not, so a page left open would put back
    what someone else has changed since. It is drawn with this mark of how the thing stood, and sends it back.
    The mark is keyed with this copy's secret: it covers what the reader may not be shown (a person's phone
    number, to one not shown them), and an unkeyed one could be matched against guesses of it."""
    return hashlib.blake2s(repr(what).encode(), digest_size=8, key=settings.SECRET_KEY.encode()[:32]).hexdigest()


def as_seen(request, name, stands):
    """Refuses a save from a page drawn before the thing was changed from somewhere else: the mark it sends back
    (see seen) is no longer the mark of how the thing stands. A save that sends no mark (a row of a list, which
    sends only what was changed on it) is let through."""
    if name in request.POST and request.POST[name] != stands:
        raise ValidationError('Someone else changed this while you had the page open. Reload the page to see their version, then make your change again.')


def still_there(sent, found, one):
    """Refuses a save that names something which is no longer there (deleted from another tab, or by someone
    else, since the page was drawn): answering "Saved" to a change that went nowhere would not be true."""
    if set(sent) - {thing.pk for thing in found}:
        raise ValidationError(f'{one} you changed was deleted after this page was opened. Reload the page, then make your other changes again.')


def count(n, one):
    """'1 room', '3 rooms', '1,883 rooms': a number with the word for what it counts."""
    return f'{n:,} {one}{"" if n == 1 else "s"}'


def how_many(things, of='floor'):
    """{floor id: how many of these are on it}, in one query however many floors there are. of: what to count them
    by instead ('floor__building')."""
    return dict(things.order_by().values_list(of).annotate(n=Count('pk')))


def batches(things, size=500):
    """A long list a few hundred at a time. The database takes only so many values in one question (32,766 as it is
    built into the program, 999 in older builds of SQLite), and a list of every device or person to read in full
    is longer than that in a large installation: each is asked about, and what belongs to it fetched, by the batch."""
    things = list(things)
    for at in range(0, len(things), size):
        yield things[at:at + size]


TYPED = 200         # characters: the most of what is typed into a search that is looked for (the database takes only so long a pattern)


def words(q):
    return q[:TYPED].split()[:8]            # a pasted sentence is searched by its first words


def as_a_room(q):
    """What was typed, as a room is looked for, or what is in it: "room 111" and "rm 111" are the room 111."""
    first, _, rest = q.strip().partition(' ')
    return rest.strip() if rest.strip() and first.lower().rstrip('.') in ('room', 'rm') else q


def sorting(g, keys, usual):
    """The order a list is shown in: the one its address asks for (?sort=name, or ?sort=-name for the other way
    round) when this list can be put in that order, and otherwise its usual one."""
    asked = g.get('sort', '')
    return asked if asked.lstrip('-') in keys else usual


def ordered(rows, sort, keys, turned=()):
    """rows in the order sort names. keys: {name: what places a row}, text by way of by_text. A - in front of the
    name turns the order round; rows with nothing to go by come last either way. turned: the names for which
    the other way round is all of it turned over, so that those with nothing come first (who has no phone?)."""
    key = keys[sort.lstrip('-')]
    placed = [(key(row), row) for row in rows]
    blank = lambda at: at in ('', None, [], ())
    filled = [row for at, row in sorted((p for p in placed if not blank(p[0])), key=lambda p: p[0], reverse=sort.startswith('-'))]
    empty = [row for at, row in placed if blank(at)]
    return empty + filled if sort.startswith('-') and sort[1:] in turned else filled + empty


def columns(rows, sort='', **said):
    """Which of a list's columns say something: {name: whether}. A column in which no row drawn says anything is not
    drawn at all (a list of access points has no quantities, and nobody they are assigned to): its room goes to the
    columns that do say something, and a list that had no room for all of them may have room for these. said: for
    each column that may be empty, what one row has in it (while editing, whether it has a box there: an empty box
    is something to fill in). The column the list is in order by is drawn whatever it holds: its heading says how
    the list stands. (Decided here and not by the page: a heading that went as the last row came in would jump.)"""
    by = sort.lstrip('-')
    return {name: name == by or any(has(row) for row in rows) for name, has in said.items()}


def shares(cols, **of):
    """The share of the list that each column has, as its heading says it ({name: class}: th.third and so on, core.css).
    of: the columns in their order, each with its share; cols: which of them are drawn (columns; one it does not name
    always is). The last one drawn has none, and takes the rest: so a column stands where it stood as others are added
    after it, which is what Edit does to a list that gains columns by it."""
    last = [name for name in of if cols.get(name, True)][-1]
    return {name: '' if name == last else share for name, share in of.items()}


STEP = 100          # how many rows of a long list are drawn to begin with, and how many more each "Show more" adds
MOST = 2000         # the most rows of a list that one page draws, whatever its address asks for


def some(rows, g, whole=False):
    """The start of a long list: as many rows as its address asks for (?rows=300), a hundred to begin with, and
    never more than MOST. A list of thousands is slow for the server to write out and for a browser to draw (15,000
    rows were 3.4 seconds and a page of 20 MB, with one of the server's turns held all the while, for any login that
    asked), and is never read to the end: it is searched, narrowed and sorted instead, and what it draws first is
    what decides how soon the page is there. whole: a list that is read to its end, however long (the preview of a
    file being imported, which an admin alone opens). Returns (the rows to draw, how many there are in all, how
    many "Show more" would draw, or 0 when it would draw no more than these: they are all, or the most a page draws)."""
    limit = max(STEP, number(g, 'rows') or STEP)
    if whole:
        return rows[:limit], len(rows), (limit + STEP if len(rows) > limit else 0)
    limit = min(limit, MOST)
    return rows[:limit], len(rows), (min(limit + STEP, MOST) if len(rows) > limit < MOST else 0)


def by_text(*parts):
    """What places a row by its text, in natural order ("Room 2" before "Room 10"); nothing if the first part is
    empty. Later parts settle ties."""
    return [natural(part) for part in parts] if parts[0] else ()


def asked_by_script(request):
    return request.headers.get('X-Requested-With') == 'fetch'


def forbidden(request, part='', change=False):
    """The page that says a login may not have this: Settings (no part: admins only), a part of the app its role does
    not open, or (change) one it may look at and not change."""
    named = {'map': 'the map', 'inventory': 'Inventory', 'people': 'People', 'downloads': 'Downloads'}
    return render(request, 'inventory/forbidden.html', {'part': named.get(part, ''), 'change': change, 'home': access.home(request.user)}, status=403)


def admins_only(view):
    """A page for admin logins; anyone else is told so."""
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        return view(request, *args, **kwargs) if access.is_admin(request.user) else forbidden(request)
    return wrapper


def for_part(*parts, changes=(), settings=False, own=False):
    """A page of a part of the app (Inventory, People, Downloads): for logins whose permissions open one of these
    parts. Saving anything there takes Edit (for files, Manage) in one of them, or in one of changes: the parts
    whose things are changed on a page of another (a model's files, on its page). settings: a login with Settings
    opens it and saves it too (a person's page: their login and their files). own: a login opens and saves the page
    of its own person (pk), its profile, whatever else it may do. What each may change, of what a save sends, is the
    page's own business."""
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            admitted = (settings and access.is_admin(request.user)) or (own and kwargs.get('pk') is not None and access.own_person(request.user) == kwargs['pk'])
            if not admitted and not any(access.can(request.user, part) for part in parts):
                return forbidden(request, parts[0])
            if request.method == 'POST' and not admitted and not any(access.can(request.user, part, 'edit') for part in (*parts, *changes)):
                return forbidden(request, parts[0], change=True)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


def discard(field):
    """Take a picture off its row. The file itself goes only once the save has gone through, and only if no
    other row still shows it, so a refused save loses nothing."""
    name, storage, model, column = field.name, field.storage, type(field.instance), field.field.name
    if not name:
        return
    field.name = ''

    def remove():
        if not model.objects.filter(**{column: name}).exists():
            storage.delete(name)
    transaction.on_commit(remove, robust=True)


class AskFirst(ValidationError):
    """What a save would do that its page could not know before it was sent (the links it opens: links.ask_first) is
    asked first: the save is refused, saying it, and the page asks it in the dialog its rename warning uses (ui.js) and
    sends the save again with key as "asked", which lets that very change through."""

    def __init__(self, said, key, title='Change links?'):
        super().__init__(said)
        self.key, self.title = key, title


class Refused(ValidationError):
    """A refusal that knows which box of the page's form it is about (box: its name), for the page to mark."""

    def __init__(self, message, box=''):
        super().__init__(message)
        self.box = box


@contextmanager
def box(name):
    """What is refused in here is about this box of the page's form: the page is told so, and marks it (wrong_box)."""
    try:
        yield
    except ValidationError as e:
        e.box = getattr(e, 'box', '') or name
        raise


# What an Add form must hold before its button does anything: one of these boxes filled in, and what is said when
# none is. Its button names the form (name="adding"); a floor's names its box too ("floor:b3-newfloor": there is
# one to each building). (Downloads' Add folder says its own: a name can also come to nothing there.)
ADDING = {'model': (('new-name',), 'Type a name for the new model, then press Add model.'),
          'person': (('new-first', 'new-last'), 'Type a name for the new person, then press Add person.'),
          'files': (('new-file',), 'Choose the files to add, then press Add files.'),
          'building': (('newbuilding',), 'Type a name for the new building, then press Add building.'),
          'floor': ((), 'Type a name for the new floor, then press Add floor.'),
          'roomtype': (('newroomtype-name',), 'Type a name for the new room type, then press Add room type.'),
          'type': (('new-name',), 'Type a name for the new device type, then press Add device type.'),
          'account': (('newlogin-username',), 'Type a username for the new account, then press Add account.')}


def nothing_to_add(request):
    """An Add form's button pressed with the form empty is refused, with its words and its box: a save that quietly
    did nothing would leave the form open and nothing said."""
    kind, _, named = request.POST.get('adding', '').partition(':')
    boxes, said = ADDING.get(kind, ((), ''))
    boxes = (named,) if named else boxes
    if boxes and not any(text(request, b) or request.FILES.getlist(b) for b in boxes):
        raise Refused(said, boxes[0])


NO_BOX = ('csrfmiddlewaretoken', 'confirm-password', 'asked', 'adding', 'open')         # (what a save sends that is no box of the page)


def wrong_box(request, said, why):
    """The box of the page's form a refused save is about, where that can be told, for the page to put the keyboard
    in and mark (ui.js): the one the refusal names (Refused, box); or the one box sent whose words it begins by
    quoting ('"Dcok" is not in the catalog.': of several boxes of one name, a person's lines, the page finds the
    one; a name quoted further on only says which thing, and the fault may be in another of its boxes); or, refused
    by the database's own check of a field (full_clean), the one box sent that is called as the field is. (A list
    sends only the boxes that were changed, so it is one of those.) Where it cannot be told, none is named: a box
    wrongly marked would mislead more than none marked. No password's box is looked into."""
    if getattr(why, 'box', ''):
        return why.box
    typed = {key: [' '.join(value.split()) for value in values if value.strip()] for key, values in request.POST.lists()
             if key not in NO_BOX and not key.endswith('seen') and 'password' not in key and any(value.strip() for value in values)}
    quoted = [key for key, values in typed.items() if any(said.startswith(f'"{value}"') for value in values)]
    if len(quoted) == 1:
        return quoted[0]
    fields = getattr(why, 'error_dict', None) or {}
    called = [key for key in typed if any(key.rsplit('-', 1)[-1] in (field, field.split('_')[0]) for field in fields)]
    return called[0] if len(called) == 1 else ''


def save_from(request, save, back, log):
    """Run a page's one Save: everything or nothing, answered as the page's script expects. What a save wants done
    to the request itself once it has gone through (keeping an admin logged in under their new password) it leaves
    in request.once_saved; a refused save does none of it. Where it added something with a page of its own, which a list
    of hundreds does not show at once, it leaves that page in request.leads_to (its address, and the words of the link
    the note of what was saved ends with)."""
    did, ok, why = [], True, None
    request.once_saved = []
    try:
        with pictures.only_if_saved(), transaction.atomic():
            nothing_to_add(request)
            save(request, did)
        for then in request.once_saved:
            then()
        said = ' '.join(['Saved.'] + did) if did else 'No changes to save.'
        if did:
            security.changes.info('%s changed %s: %s', request.user.username, log, ' '.join(getattr(one, 'whole', one) for one in did))          # (whole: permissions.Told)
    except (ValidationError, ValueError) as e:
        ok, why, said = False, e, ' '.join(e.messages) if isinstance(e, ValidationError) else str(e)
        if isinstance(e, security.PasswordNeeded) and asked_by_script(request):
            return JsonResponse({'ok': False, 'password': True, 'message': said})          # (the page asks for it, and sends the save again)
        if isinstance(e, AskFirst) and asked_by_script(request):
            return JsonResponse({'ok': False, 'ask': e.key, 'title': e.title, 'message': said})         # (the page asks it, and sends the save again)
    except OperationalError as e:               # (the database still busy with other saves after waiting its turn: nothing was written)
        if 'locked' not in str(e):
            raise
        ok, said = False, BUSY
    if asked_by_script(request) and not ok:
        at = why is not None and wrong_box(request, said, why)          # (a busy database is about no box)
        return JsonResponse({'ok': False, 'message': said, 'box': at} if at else {'ok': False, 'message': said})
    if ok and did and getattr(request, 'leads_to', None):
        said = format_html('{} <a class="goto" href="{}">{} {}</a>', said, *request.leads_to, mark_safe(f'<span class="ico">{icons.svg("arrow")}</span>'))
    (messages.success if ok else messages.error)(request, said)
    # (A save may move what the page has open, a folder renamed: where the page stands now, request.saved_at.)
    at = getattr(request, 'saved_at', '')
    if asked_by_script(request):
        return JsonResponse({'ok': True, 'at': at} if at else {'ok': True})
    return redirect(at or back)


def changed_note(names, one='', many=''):
    """What a save says of the things it changed, for the page and for the log: each by name, the first six of
    them, and how many more. one, many: what kind of thing they are, where the page does not make that plain
    ("room type ", "room types ")."""
    names = list(dict.fromkeys(names))          # (each once, in the order they were changed)
    return f'Changed {one if len(names) == 1 else many}{", ".join(names[:6])}{f" and {len(names) - 6} more" if len(names) > 6 else ""}.'


def save_hosted(changes, did):
    """Part of a page's Save: settings that are kept in the hosting file rather than the database. They are checked
    now, so that a wrong one refuses the whole save (ValueError), and written once the rest has gone through.
    What will change is said in did."""
    before = hosting.load()
    wanted = hosting.clean({**before, **changes})
    changed = [key for key in changes if before[key] != wanted[key]]
    if changed:
        labels = ', '.join(hosting.FIELDS[key][2] for key in changed)
        said = f'Changed: {labels}.' + (' Session length applies after a restart.' if 'session_days' in changed else '')
        did.append(said)

        def write():
            # (The rest of the save has gone through by now and stays: a settings file that cannot be written, for want
            # of room as a rule, is said in place of "Changed", never passed over and never an error page.)
            try:
                hosting.save(changes)
            except OSError as e:
                did[did.index(said)] = f'The settings file could not be written ({e.strerror or e}), so these stay as they were: {labels}.'
                security.log.error('The settings file could not be written (%s): %s were not changed', e.strerror or e, labels)
        transaction.on_commit(write)


def after(request, answer, gone, listing):
    """Where a page about one thing goes after its Save: back to itself, or to the list if the thing was removed."""
    if asked_by_script(request):
        return JsonResponse({'ok': True, 'go': reverse(listing)}) if gone else answer
    return redirect(listing) if gone else redirect(request.path)


BUSY = 'The server was busy with other saves. Save again in a moment.'


class Stale(Exception):
    """Someone else saved this while it was open here. theirs: which things, where a save names several (the map's
    Save: {kind: [id]}), for the page to show their version of."""

    def __init__(self, said, theirs=None):
        super().__init__(said)
        self.theirs = theirs


def stamp(obj):
    return obj.updated.isoformat() if obj.updated else ''


def check_seen(obj, data, what):
    """A form's save says which version of the thing it was looking at ("seen"). If it has been saved by someone
    else since, the save is refused rather than quietly undoing their work. Drags and undo send no "seen"."""
    seen = data.pop('seen', None)
    if seen and obj.pk and seen != stamp(obj):
        raise Stale(f'{what} was changed by someone else while you had it open, so your changes were not saved.')      # (the map says what to do next)
