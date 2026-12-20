"""The addresses of files and their folders, which are paths:

    /downloads/HR/Staff-Handbook.pdf                    a general file, in a folder HR at the top of General
    /downloads/HR/                                      Downloads, open at that folder
    /downloads/buildings/Lakeview/Forms/Trip.pdf        a building's file
    /downloads/models/HP LaserJet Pro M402n/driver.zip  a model's (for every device of it)
    /downloads/devices/9027/config.txt                  a device's own (by its id: device names repeat)
    /downloads/people/Jane Doe/Videos/lesson.mp4        a person's (My files, to them)
    /downloads/accounts/12/notes.pdf                    a local account's own (by its id: its name is a login's)

A file's bare path downloads it; a folder's ends in a slash and opens Downloads there; a file opened is its folder's
page with ?file=<its name>. Each part is the name itself, URL-encoded, and is looked up ignoring capitalization and
Unicode form (models.same); but each thing has the one address, and asked for at any other (without its slash, in
another capitalization), it is sent on to that one (canonical). The words that lead to the other places are kept
from the top of General (models.RESERVED), and so are the levels they open:

    /downloads/buildings/                               Buildings: the buildings' directories
    /downloads/models/                                  Devices & models
    /downloads/models/No model/                         the devices that have no model, with files of their own
    /downloads/people/                                  Users: everyone's, and every local account's

A device's and a local account's part is its id, always: a device's name repeats, and a local account's is what it
logs in with, which a link pasted in an email is not to tell anyone. A building's, a model's or a person's part is its
name, unless it cannot be one (it holds a slash, another has the same in any capitalization, or it is a number, which
is what an id looks like), then its id:
of two people of one name, each is known by their id, so that an address never comes to mean someone else (one
deleted, the other's name is theirs again). Renamed or moved, a thing's address changes, and nothing is kept at the
old one: an address leads to one thing, and to nothing else (no aliases).

Known reads what addresses are made of, once for a page that writes many of them; resolve reads one back. Who may
have what is found there is not this module's business (downloads.sees).
"""
import unicodedata
from urllib.parse import quote, urlencode

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import Http404

from .models import RESERVED, Building, Device, Download, Folder, Person, Place, Product, name_refused, named, same

ROOT = '/downloads/'
NO_MODEL = 'No model'           # the level of the devices with no model (paths.py's word for it; Devices & models calls it so too)
SAFE = "-._~!$&'()*+,;=:@"      # what a part of a path may hold as it is (RFC 3986): everything else is encoded


def encoded(part):
    return quote(part, safe=SAFE)


def usable(name):
    """Whether a thing's own name can be its part of an address: one a file could have, and not a number, however its
    digits are written (as same() reads them: "７７" in full width would be taken for the thing whose id is 77)."""
    return bool(name) and not name_refused(name) and not same(name).isdigit()


def local_accounts():
    """The logins that are local accounts, and so may have files of their own here: every one but the guest and the
    email logins (whose own files are their people's)."""
    from .access import GUEST
    return get_user_model().objects.exclude(username=GUEST).filter(Q(account__isnull=True) | Q(account__person__isnull=True))


class Known:
    """What addresses are made of, each read whole the first time it is needed and then kept for the page: the part
    of every building, model and person (a device's and a local account's are their ids), and the folders of each place."""

    def __init__(self):
        self.tables, self.trees = {}, {}

    def table(self, kind):
        """{id: its part} and {its part, as same() knows it: id} for one kind of thing."""
        if kind in self.tables:
            return self.tables[kind]
        rows = {'building': lambda: Building.objects.values_list('pk', 'name'),
                'person': lambda: ((pk, f'{first} {last}') for pk, first, last in Person.objects.values_list('pk', 'first_name', 'last_name')),
                'model': lambda: ((pk, f'{maker} {name}') for pk, maker, name in Product.objects.values_list('pk', 'maker', 'name'))}[kind]()
        names = {pk: named(name) for pk, name in rows}
        counted = {}
        for name in names.values():
            counted[same(name)] = counted.get(same(name), 0) + 1
        # (Of several of one name, none is known by it: each by its id, which is theirs alone and never another's.)
        parts = {pk: name if usable(name) and counted[same(name)] == 1 and not (kind == 'model' and same(name) == same(NO_MODEL)) else str(pk)
                 for pk, name in names.items()}
        self.tables[kind] = (parts, {same(part): pk for pk, part in parts.items()})
        return self.tables[kind]

    def part(self, kind, pk):
        return str(pk) if kind in ('device', 'account') else self.table(kind)[0].get(pk, str(pk))

    def find(self, kind, part):
        """The id of the thing of this kind whose part of an address this is, or None."""
        if kind in ('device', 'account'):          # (its id as it is written, and no other way: not 0123 for 123; whether there is one, resolve asks)
            return int(part) if part.isascii() and part.isdigit() and len(part) < 10 and part == str(int(part)) else None
        return self.table(kind)[1].get(same(part))

    def folders(self, kind, pk):
        """{id: folder} of every folder of a place (kind and id: its tie), read once."""
        if (kind, pk) not in self.trees:
            found = Folder.objects.filter(building=None, person=None, account=None) if kind == 'general' else Folder.objects.filter(**{f'{kind}_id': pk})
            self.trees[kind, pk] = {f.pk: f for f in found}
        return self.trees[kind, pk]

    def chain(self, folder):
        """The folders from the top of a folder's place down to it, as names (a folder whose parents are not all in
        reach is put at the top: it cannot be so, but an address is never left half made)."""
        tree, names, at, seen = self.folders(*tie_of(folder)), [], folder, set()
        while at is not None and at.pk not in seen:
            seen.add(at.pk)
            names.append(at.name)
            at = tree.get(at.parent_id) if at.parent_id else None
        return names[::-1]


def tie_of(row):
    """(kind, id) of the place of a file, a folder or a tag, from its own fields: nothing it is tied to is read."""
    for kind in ('device', 'person', 'account', 'building'):
        if getattr(row, f'{kind}_id', None):
            return kind, getattr(row, f'{kind}_id')
    return ('model', row.product_id) if getattr(row, 'product_id', None) else ('general', None)


def place_path(kind, pk, known):
    """The address of a place's top (kind and id: its tie)."""
    if kind == 'general':
        return ROOT
    word = {'building': 'buildings', 'person': 'people', 'account': 'accounts', 'model': 'models', 'device': 'devices'}[kind]
    return f'{ROOT}{word}/{encoded(known.part(kind, pk))}/'


def of_place(place, known):
    return place_path(place.kind, place.pk, known)


def folder_path(folder, known):
    """A folder's address: its place's, then each folder down to it, each with its slash."""
    return place_path(*tie_of(folder), known) + ''.join(f'{encoded(name)}/' for name in known.chain(folder))


def where(f, known):
    """The address of the folder a file is in (or of its place's top)."""
    return folder_path(f.folder, known) if f.folder_id and f.folder else place_path(*tie_of(f), known)


def file_path(f, known):
    """A file's own address: downloaded, there."""
    return where(f, known) + encoded(f.filename)


def file_page(f, known, g=None):
    """Where a file is opened in Downloads: its folder's page, with the file's name. g: the address it is opened from there,
    whose order, and its cards, go along (looked_at), so that the files beside it stand as they did."""
    return f'{where(f, known)}?file={quote(f.filename, safe="")}' + (f'&{urlencode(looked_at(g))}' if g and looked_at(g) else '')


def looked_at(g):
    """How what is open in Downloads is looked at, of what its address says: its order, and as cards."""
    return {key: g[key] for key in ('sort', 'view') if g.get(key)}


def level_path(level):
    """The address of a level that is no one place (Spot.level)."""
    return f'{ROOT}models/{encoded(NO_MODEL)}/' if level == 'nomodel' else f'{ROOT}{level}/'


def canonical(spot, known):
    """The one address of what an address names (resolve): a file's, a folder's or a place's (with its slash), a level's."""
    if spot.file is not None:
        return file_path(spot.file, known)
    if spot.level:
        return level_path(spot.level)
    return folder_path(spot.folder, known) if spot.folder is not None else of_place(spot.place, known)


class Spot:
    """What an address names: a place (Place) and a folder of it, or a level that is no one place ('buildings',
    'models', 'nomodel', 'people': see the top); and a file, for a file's own address. slashed: the address ends
    with its slash (a folder's, or a level's) or does not (a file's; anything else is sent on to the slashed one)."""
    def __init__(self, place=None, folder=None, file=None, level=None, slashed=True):
        self.place, self.folder, self.file, self.level, self.slashed = place, folder, file, level, slashed


def resolve(rest, known, may=None, among=None, there=None):
    """What the address after /downloads/ names (rest: as the browser asked for it, decoded), or Http404 for nothing.
    Who may have it is for the page to say: to a login that may not, it is not there either, and it is found not to be
    as one that is missing is, asking the same of the database: among(kind), the things of a kind the login may have
    (downloads.seen), which the thing an address names is looked for among, in one question whether it is there or
    not; may(place, deeper), General's, before any of its folders is looked for (deeper: the address goes on
    into it); there(a file or a folder found on the way), whether it is there for the login as far as its access
    goes (links.Sight), asked without the database: one that is not ends the way where a missing one would."""
    may = may or (lambda place, deeper: True)
    there = there or (lambda x: True)
    among = among or (lambda kind: {'building': Building.objects, 'person': Person.objects, 'account': local_accounts(), 'model': Product.objects, 'device': Device.objects}[kind].all())
    slashed = rest == '' or rest.endswith('/')
    parts = [unicodedata.normalize('NFC', p) for p in (rest[:-1] if rest.endswith('/') else rest).split('/')] if rest else []
    if any(not p or p in ('.', '..') for p in parts):
        raise Http404
    first = same(parts[0]) if parts else ''
    if first not in RESERVED:
        if not may(Place('general'), bool(parts)):
            raise Http404
        return within(Place('general'), parts, slashed, there)
    word, parts = first, parts[1:]
    if not parts:
        if word in ('accounts', 'devices'):          # (no level of their own: each account and each device is reached from its collection)
            raise Http404
        return Spot(level=word, slashed=slashed)
    if word == 'models' and same(parts[0]) == same(NO_MODEL) and len(parts) == 1:
        return Spot(level='nomodel', slashed=slashed)
    kind = {'buildings': 'building', 'people': 'person', 'accounts': 'account', 'models': 'model', 'devices': 'device'}[word]
    pk = known.find(kind, parts[0])
    found = among(kind)
    if kind == 'device':
        found = found.select_related('type', 'floor__building', 'room', 'product')
    thing = found.filter(pk=pk if pk is not None else 0).first()         # (asked even of a name that is nobody's: hidden and missing alike)
    if thing is None:
        raise Http404
    return within(Place(kind, thing), parts[1:], slashed, there)


def within(place, parts, slashed, there=lambda x: True):
    """What the rest of an address names in a place: its folders, down to the last part, which is a file (unslashed)
    or a folder; a model's and a device's have no folders, only files. One that is not there for the login (there:
    resolve) is as one that is missing: the way ends at it, with the question a missing one is asked and no more."""
    had = lambda x: x if x is not None and there(x) else None
    folder = None
    if not place.has_folders:
        if len(parts) > 1 or (parts and slashed):
            raise Http404
        if parts:
            return Spot(place, file=had(named_file(place, None, parts[0])) or nothing(), slashed=False)
        return Spot(place, slashed=slashed)
    if not parts:
        return Spot(place, slashed=slashed)
    for n, part in enumerate(parts):
        if n == len(parts) - 1 and not slashed:
            found = had(named_file(place, folder, part))
            if found is not None:
                return Spot(place, folder, file=found, slashed=False)
            folder = had(named_folder(place, folder, part)) or nothing()
            return Spot(place, folder, slashed=False)          # (a folder asked for without its slash: sent on to it)
        folder = had(named_folder(place, folder, part)) or nothing()
    return Spot(place, folder, slashed=True)


def nothing():
    raise Http404


def named_file(place, folder, part):
    """The file of a folder whose name this is, in any capitalization and Unicode form: by its key (models.same, one
    to a folder), which an index finds among however many there are."""
    return Download.objects.filter(place.files(), folder=folder, key=same(part)).first()


def named_folder(place, folder, part):
    return Folder.objects.filter(place.kept(), parent=folder, key=same(part)).first()
