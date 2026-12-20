"""Downloads: the files kept here, to be downloaded, each in its place (models.Place), at its address (paths.py).

The page is drawn for its address: a place and a folder of it, or a level of the collections that is no one place.
Its panel is a stack, as the map's is (stack.py). At its top are the collections this login has, the one open full
size where it stands among them (a login is shown no sign of one it does not have):

    My files            its own files, while it has them (an email login's are its person's, a local account's its own)
    General             the general files, in their folders
    Buildings           the buildings' directories, each a level down (the login's own first); for a login shown one
                        alone, that one's: Buildings is that building
    Devices & models    a model's files, for each of its devices (a driver, its firmware), and each device's own (a
                        switch's configuration, which can hold passwords): a model, then its devices; the devices
                        with no model under No model. A device's go with the device: a login has only those it sees.
    Users               everyone's own files, people's and local accounts' (for the admins): the buildings people are
                        based in, then the people, then the accounts

What is open is the heading, with the others at its level about it, and what is a level down listed under the stack:
a collection's models, devices, buildings, people, accounts. Folders go with the files: the stage lists the folders of
what is open before its files, in the same list, and a folder opened is the heading alone, the folders over it lines
above it. Under the stack, the tags carried in what is open, by a file or a folder in it or in any folder under it:
one chosen lists every file and folder there that carries it, however deep, each saying where it is (as a Mac's Finder
lists a tag's: what carries it, and nothing for what it holds). A file opened (its name pressed) is the deepest level: its own name and what is
known of it in the panel, the other files of its folder listed under it, and what is in it on the stage (previews.py).
A tag chosen and a file opened are of the address they are chosen at (?tag=, ?file=): the live list (form[data-live],
ui.js) holds only what is not a place (the search, the order, how many rows, the tag, the file, and in Users the
building whose people are listed); a choice that leads to another place is a link to its address, swapped in place the
same way.

A file has one name, its own, which it is downloaded as (models.Download). With Edit on, the list is changed where it
stands, with one Save for the page, as every list is: names (the ending stays), the folder each is in, tags, notes,
who its link lets in, the trash icon; and so is a file opened. Add files and Add folder, for what is open, need no Edit. A device's own are added here once the device is open, or in its
panel on the map; a model's here, on the model's page or from the panel of one of its devices; a person's here or on
their page. Who may have and change which is downloads.sees and manages; a place a login may not have is, to it, not
there at all (its address is not found).
"""
from collections import Counter
from urllib.parse import unquote, urlencode, urlsplit

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.http import Http404, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.encoding import escape_uri_path
from django.views.decorators.http import require_http_methods

from . import access, downloads, icons, links, logins, paths, people, previews, security, stack
from .api import api
from .models import DEPTH, TAG_COLORS, TINTS, Account, Building, Device, Download, Folder, Person, Place, Product, Tag, kept_lines, named, natural, picks, reserved, same, split_name, where_in
from .pages import Refused, by_text, changed_note, columns, count, forbidden, number, ordered, posted, save_from, seen, some, sorting, still_there, text, words

COLLECTIONS = {'mine': ('My files', 'user'), 'general': ('General', 'download'), 'buildings': ('Buildings', 'building'), 'device': ('Devices & models', 'computer'),
               'people': ('Users', 'people')}
PATHS = {'general': paths.ROOT, 'buildings': f'{paths.ROOT}buildings/', 'device': f'{paths.ROOT}models/', 'people': f'{paths.ROOT}people/'}       # (each collection's own address; My files is the login's own place)
UNDER = {'Tags': 'filter', 'Models': 'box', 'Devices': COLLECTIONS['device'][1], 'People': 'people', 'Accounts': 'user'}          # (what is listed a level down, behind a button on a phone, and that button's mark: a funnel where it filters what is open, else the mark of the places it leads to: buildings, where none is named here)


class Unmodeled:
    """What Devices & models lists the devices that have no model yet under (No model), as it lists the others
    under theirs: no one model, so no page of its own and nothing to add files to."""
    pk = 'none'
    label = paths.NO_MODEL
    kind = ''
    picture_url = ''


NO_MODEL = Unmodeled()


# A list is put in order on its files read light, as thousands are: only the page's rows are read whole (Light).
LIGHT = ('pk', 'filename', 'size', 'added', 'device_id', 'device__name', 'person__first_name', 'person__last_name', 'account__username', 'product__maker',
         'product__name', 'building__name')


class Light:
    """A file as a list is put in order by, and as the panel lists the others of its folder: its name, size and when
    it was added, and what it is for (whose: a device's, a person's, a model's name); thumb, its small picture, of those
    the panel draws (Page.pictured)."""
    __slots__ = ('pk', 'filename', 'size', 'added', 'device_id', 'whose', 'thumb')

    def __init__(self, row):
        self.pk, self.filename, self.size, self.added, self.device_id, device, first, last, account, maker, model, building = row
        self.whose = device or ' '.join(filter(None, [first, last])) or account or ' '.join(filter(None, [maker, model])) or building or ''
        self.thumb = ''

    @property
    def ending(self):
        return split_name(self.filename)[1].upper()


# What each list can be sorted by (see pages.ordered), and what its Sort menu calls them. A name with a - in front
# starts with the largest, or the newest. The folders listed before the files are put in the same order among
# themselves: by their names, how much is in them, or when they were made (and by name for what a folder is not for).
SORTS = {'name': lambda f: by_text(f.filename), 'size': lambda f: f.size, 'added': lambda f: f.added, 'for': lambda f: by_text(f.whose, f.filename)}
FOLDER_SORTS = {'name': lambda o: by_text(o.name), 'size': lambda o: o.size, 'added': lambda o: o.added, 'for': lambda o: by_text(o.name)}
PLAIN = [('name', 'Name'), ('-size', 'Size'), ('-added', 'Added')]
MENUS = {'device': [('name', 'Name'), ('for', 'For'), ('-size', 'Size'), ('-added', 'Added')], 'people': [('name', 'Name'), ('for', 'Whose'), ('-size', 'Size'), ('-added', 'Added')],
         'buildings': [('name', 'Name'), ('for', 'For'), ('-size', 'Size'), ('-added', 'Added')]}


def contents(files, folders):
    """What a folder holds, as its own level and the question before deleting it say it: "3 files and 2 folders",
    everything in it however deep (the folder itself not among them); '' for nothing."""
    return ' and '.join(filter(None, [files_said(files) if files else '', count(folders, 'folder') if folders else '']))


def files_said(n):
    return count(n, 'file')


def holds_mark(files, folders):
    """The mark of what a folder holds (pages.seen): every file and every folder under it, itself among them, by
    number. Its Delete sends the mark the page drew, and Save deletes it only while it holds just those: one that
    holds as many but not the same (a file moved out by someone else, and another in) is not deleted."""
    return seen(sorted(files), sorted(folders))


def to(path, g, *keep):
    """The address of another place, with what of this page's address goes along to it (keep: its search, its order; and,
    everywhere, whether it is looked at as cards)."""
    kept = {key: g[key] for key in (*keep, 'view') if g.get(key)}
    return path + ('?' + urlencode(kept) if kept else '')


def go(key, url, name, sub='', n=None, **marked):
    """A choice of the stack that leads to another place: a link to its address, swapped in place (data-go, ui.js)."""
    return {**stack.choice(key, url, name, sub, n, **marked), 'go': True}


def amid(choices, made):
    """The choices at a level with the one made among them (stack.among), as it was made: a heading may carry more
    than its row does (its name to change while editing, its color, where things are dropped)."""
    return [made if c['key'] == made['key'] else c for c in stack.among(choices, made)]


# ---------- what an address opens, for this login ----------

def collection_of(spot, user):
    """Which collection a place or a level is in, for this login: its own place is My files to it."""
    if spot.level:
        return {'buildings': 'buildings', 'models': 'device', 'nomodel': 'device', 'people': 'people'}[spot.level]
    kind = spot.place.kind
    if kind in ('person', 'account'):
        return 'mine' if downloads.mine(user, spot.place) else 'people'
    return {'general': 'general', 'building': 'buildings', 'model': 'device', 'device': 'device'}[kind]


def directories(user):
    """The buildings whose directories a login is shown (downloads.seen), its own first (the one its person is based
    in), then the rest, each by name; and which are its own."""
    found = downloads.seen(user, 'building')
    own = set(Person.objects.filter(pk=access.own_person(user), building__isnull=False).values_list('building', flat=True)) if access.own_person(user) else set()
    return sorted(found, key=lambda b: (b.pk not in own, by_text(b.name))), own


def opened(spot, user):
    """Whether what an address opens is this login's to open: a level that is no one place, or a place, as the
    collection it is in is (Users, which comes and goes, with its people and accounts: downloads.users_wanted)."""
    if not spot.level:
        return collection_of(spot, user) in downloads.collections(user)
    return {'buildings': lambda: bool(directories(user)[0]), 'models': lambda: access.can(user, 'device_files'),
            'nomodel': lambda: access.can(user, 'device_files'), 'people': lambda: 'people' in downloads.collections(user)}[spot.level]()


class Tree:
    """A place's folders, read once (however deep, in two questions), but those not there for the login (hidden: an
    admins-only one and what is in it, links.Sight): those in each folder (and at the top: None), the way up from each,
    and how many of the place's files (files) are in each, in it and every folder under it, and how large they are in
    all (and in it alone: own_size)."""

    def __init__(self, place, files, hidden=frozenset()):
        self.folders = {f.pk: f for f in Folder.objects.filter(place.kept()).exclude(pk__in=hidden).defer('added_by').prefetch_related('tags')} if place.has_folders else {}
        self.kids = {}
        for f in sorted(self.folders.values(), key=lambda f: by_text(f.name)):
            self.kids.setdefault(f.parent_id if f.parent_id in self.folders else None, []).append(f)
        counted = files.order_by().values_list('folder_id').annotate(n=Count('pk'), size=Sum('size'))
        self.own_size = {pk: size or 0 for pk, _, size in counted}
        self.total = self.summed({pk: n for pk, n, _ in counted})
        self.size = self.summed(self.own_size)

    def summed(self, own):
        """{folder: what is counted of it (own: {folder: its own}, None for the top) and of every folder under it}."""
        total, at = {}, [(None, False)]
        while at:                   # (each folder's after every folder in it: a tree of any depth, once over)
            pk, done = at.pop()
            if done:
                total[pk] = own.get(pk, 0) + sum(total[f.pk] for f in self.kids.get(pk, ()))
            else:
                at.append((pk, True))
                at.extend((f.pk, False) for f in self.kids.get(pk, ()))
        return total

    def under(self, pk):
        """The ids of a folder and every folder under it (None: the whole place, its top among them)."""
        if pk is None:
            return {None, *self.folders}
        found, level = {pk}, [pk]
        while level:
            level = [f.pk for at in level for f in self.kids.get(at, ())]
            found |= set(level)
        return found

    def height(self, pk):
        """How many folders deep one goes, itself among them (1 for one with none in it)."""
        n, level = 0, [pk]
        while level and n <= DEPTH:
            n, level = n + 1, [f.pk for at in level for f in self.kids.get(at, ())]
        return n

    def chain(self, folder):
        """The folders from the top down to this one, this one last."""
        found, seen, at = [], set(), folder
        while at is not None and at.pk not in seen:
            seen.add(at.pk)
            found.append(at)
            at = self.folders.get(at.parent_id)
        return found[::-1]

    def said(self, pk):
        """Where a file in this folder is, in words, and what its Folder box holds: "HR / Manuals" (nothing, at the top)."""
        return ' / '.join(f.name for f in self.chain(self.folders[pk])) if pk in self.folders else ''

    def every_said(self):
        """Every folder's place in words, in the order of the tree, for the Folder boxes' suggestions."""
        out, at = [], [(f, '') for f in reversed(self.kids.get(None, []))]
        while at:
            f, over = at.pop()
            said = f'{over} / {f.name}' if over else f.name
            out.append(said)
            at.extend((kid, said) for kid in reversed(self.kids.get(f.pk, [])))
        return out


def in_scope(files, tree, folder, deep):
    """The files of a place in a folder (None: at its top), or (deep) in it and every folder under it."""
    if deep:
        return files if folder is None else files.filter(folder__in=tree.under(folder.pk))
    return files.filter(folder=folder)


def narrowed(files, g):
    """Those of the files with what was searched for, in their names, their notes, their tags, or what they are for
    (a device, a person, an account, a model, a building)."""
    for word in words(g.get('q', '')):
        files = files.filter(Q(filename__icontains=word) | Q(notes__icontains=word) | Q(tags__name__icontains=word)
                             | Q(product__name__icontains=word) | Q(product__maker__icontains=word) | Q(device__name__icontains=word)
                             | Q(person__first_name__icontains=word) | Q(person__last_name__icontains=word) | Q(account__username__icontains=word)
                             | Q(building__name__icontains=word)).distinct()
    return files


class Personal:
    """Everyone's own files as Users lists them (for an admin): the people this login is shown who have files or
    folders kept for them, how many files each has and the buildings each is based in (of those it is shown), and the
    local accounts with files or folders: read in a few questions, light, however many thousands there are. (A login's
    own are My files to it, and not listed here.)"""

    def __init__(self, user, see):
        own = access.own_place(user) if access.has_my_files(user) else Place('general')
        seeing = links.sight(user)          # (an admins-only file or folder is not there for a login but an admin)
        files, folders = Download.objects.filter(seeing.files_q), Folder.objects.exclude(pk__in=seeing.hidden_folders)
        self.counts = dict(files.filter(person__isnull=False).order_by().values_list('person').annotate(n=Count('pk')))
        holders = people.shown_to(user).filter(Exists(files.filter(person=OuterRef('pk'))) | Exists(folders.filter(person=OuterRef('pk')))).exclude(pk=own.pk if own.kind == 'person' else None)
        self.people = list(holders.only('pk', 'first_name', 'last_name', 'role', 'photo'))
        pairs = holders.filter(building__hidden__in=see).values_list('pk', 'building_id')          # (the one building each is based in)
        buildings = Building.objects.in_bulk({b for _, b in pairs})
        self.homes = {p.pk: set() for p in self.people}
        for pk, b in pairs:
            self.homes.setdefault(pk, set()).add(buildings[b])
        self.there = {}
        for p in self.people:
            for b in self.homes[p.pk]:
                self.there.setdefault(b, []).append(p)
        self.account_counts = dict(files.filter(account__isnull=False).order_by().values_list('account').annotate(n=Count('pk')))
        self.accounts = list(paths.local_accounts().filter(Exists(files.filter(account=OuterRef('pk'))) | Exists(folders.filter(account=OuterRef('pk'))))
                             .exclude(pk=own.pk if own.kind == 'account' else None).only('pk', 'username'))
        # (Their folders, for the line of one kept for by folders alone: Users brings them, and lists them.)
        self.folders = {**{f'p{pk}': n for pk, n in folders.filter(person__isnull=False).order_by().values_list('person').annotate(n=Count('pk'))},
                        **{f'a{pk}': n for pk, n in folders.filter(account__isnull=False).order_by().values_list('account').annotate(n=Count('pk'))}}

    def said(self, key, n):
        """What one listed holds, as their line says it: their files ("3 files"), or the folders of one kept for by
        folders alone ("1 folder"). key: p12, a person; a3, a local account."""
        return count(self.folders[key], 'folder') if not n and self.folders.get(key) else files_said(n)

    def homes_of(self, person, see):
        """The building someone is based in (one, or none), as a set: as read, or, for one with no files yet, from them."""
        found = self.homes.get(person.pk)
        return found if found is not None else {person.building} if person.building_id is not None and person.building.hidden in see else set()


# ---------- the panel's stack, for each kind of level ----------

class Page:
    """A page of Downloads as this login is to have it: what its address opens (spot), which collection that is in,
    and what is open there, as far as the login may have it. editing: Edit is on, here, where it may change things
    (the folders' rows of the list, and the lines over what is open, are then where files and folders are dropped)."""

    def __init__(self, request, spot, known, editing=False):
        self.request, self.user, self.g, self.spot, self.known, self.editing = request, request.user, request.GET.copy(), spot, known, editing
        self.g.pop('show', None)          # (what was asked to be shown of one file is for that one: preview)
        self.see, self.sight = access.visible_to(self.user), links.sight(self.user)          # (an admins-only file or folder is not there for a login but an admin)
        self.views = downloads.collections(self.user)
        self.view = collection_of(spot, self.user)
        self.place, self.folder = spot.place, spot.folder
        # (A place's own files, as far as this login has them: a model's, of the devices it sees, are all of them.)
        self.every = self.files_of_place().filter(self.sight.files_q) if self.place is not None else Download.objects.none()
        self.tree = Tree(self.place, self.every, self.sight.hidden_folders) if self.place is not None and self.place.has_folders else None
        tag = number(self.g, 'tag')
        self.tag = Tag.objects.filter(self.place.kept(), self.sight.tags_q, pk=tag).first() if tag and self.tree is not None else None
        named = self.g.get('file', '')
        self.file = (Download.objects.filter(self.place.files(), self.sight.files_q, folder=self.folder, key=same(named))
                     .select_related('product', 'device', 'person', 'account', 'building').prefetch_related('tags').first() if named and self.place is not None else None)
        self.person_in = (Building.objects.filter(pk=number(self.g, 'building') or 0, hidden__in=self.see).first()
                          if self.view == 'people' and (spot.level == 'people' or (self.place and self.place.kind == 'person')) else None)
        # (A tag chosen at the front of Users or of Buildings: no one tag, but every tag of that name, one in each person's,
        # account's or building's place; by the name as same() knows it, ?tagged=, beside a place's own ?tag=.)
        typed = self.g.get('tagged', '')[:TAGGED] if spot.level in ('people', 'buildings') else ''
        self.tagged, self.tagged_typed = same(typed), typed
        self.cards = self.g.get('view') == 'cards'          # (the folders and files open, as cards with pictures: a list, but for this)
        self.beside = []                  # (of a file open, the one before it and the one after: panel)
        self.cache = {}

    def kept(self, key, made):
        """What one page asks for more than once, worked out once."""
        if key not in self.cache:
            self.cache[key] = made()
        return self.cache[key]

    def mark_of(self, pk):
        """The mark of what a folder holds as the page draws it (holds_mark), sent with its Delete. (The place's files
        are read once for the page, by folder.)"""
        def made():
            held = {}
            for file, folder in self.every.order_by().values_list('pk', 'folder_id'):
                held.setdefault(folder, []).append(file)
            return held
        held, under = self.kept('held', made), self.tree.under(pk)
        return holds_mark([file for at in under for file in held.get(at, ())], under)

    # -- the files --
    def files_of_place(self):
        place = self.place
        if place.kind == 'model':           # (a model's own, and its devices' own of those this login sees: the level lists both)
            return Download.objects.filter(Q(place.files()) | (Q(device__product=place.thing) & access.gear(self.see, 'device__')))
        return Download.objects.filter(place.files())

    def here(self):
        """The files of the folder open (a place's top, for one without folders), of the place's own, read light."""
        return [Light(row) for row in Download.objects.filter(self.place.files(), self.sight.files_q, folder=self.folder).values_list(*LIGHT)]

    def level_files(self):
        """The files the stage lists for what is open: a folder's own (with a tag or a search, every one in it and under
        it that carries the tag, that matches), a model's with its devices', a collection's at its front."""
        deep = bool(self.g.get('q') or self.tag)
        if self.spot.level == 'models':
            files = downloads.of_gear(self.see).filter(self.sight.files_q)
        elif self.spot.level == 'nomodel':
            files = Download.objects.filter(access.gear(self.see, 'device__'), self.sight.files_q, device__isnull=False, device__product=None)
        elif self.spot.level in ('people', 'buildings'):
            files = self.front_files()
            if self.tagged:
                files = files.filter(tags__key=self.tagged).distinct()
        elif self.tree is not None:
            files = in_scope(self.every, self.tree, self.folder, deep)
        else:
            files = self.every
        if self.tag:
            files = files.filter(tags=self.tag)
        return narrowed(files, self.g)

    def front_files(self):
        return front_files(self.user, self.spot.level, self.person_in, self.directories()[0] if self.spot.level == 'buildings' else None)

    def listing(self, files, grouped):
        """The stage's list: its folders (level_folders), then the files in order (read light, however many: Light),
        one list that is paged as one (as many rows as its address asks for: pages.some); the page's files read whole.
        Returns the folders drawn, the files drawn, how many folders and files there are, how many rows Show more draws,
        and the order. grouped: a model's own before its devices' (Devices & models, but at a device)."""
        sort = sorting(self.g, SORTS, 'name')
        light = ordered(ordered([Light(row) for row in files.order_by().values_list(*LIGHT)], 'name', SORTS), sort, SORTS)
        if grouped:
            light = [f for f in light if not f.device_id] + [f for f in light if f.device_id]
        folders = self.level_folders(sort)
        some_of, _, more = some([*folders, *light], self.g)
        drawn = some_of[:len(folders)]
        some_of = some_of[len(drawn):]
        whole = {f.pk: f for f in Download.objects.filter(pk__in=[f.pk for f in some_of])
                 .select_related('product', 'device__type', 'device__floor__building', 'device__room', 'person', 'account', 'building', 'folder').prefetch_related('tags')}
        return drawn, [whole[f.pk] for f in some_of if f.pk in whole], len(folders), len(light), more, sort

    def level_folders(self, sort):
        """The folders the stage lists for what is open, before its files: those in it, each with how many files are
        in it and under it and how large they are. With a tag: every folder in it and under it that carries the tag
        itself, each saying where it is (opened plainly, as a Mac's Finder opens one); one that only holds what carries
        it is not listed: its files are, in the same list. With a search: every folder in it
        and under it whose name, or a tag it carries, has each word searched for, each saying where it is. Each leads to
        its address, the order kept. While editing each is changed in its row: its name, its tags, the folder it is in,
        deleting it (with what is in it, as its own level says first)."""
        tree, at = self.tree, self.folder.pk if self.folder else None
        if tree is None or self.file is not None:
            return []
        typed = [w.casefold() for w in words(self.g.get('q', ''))]
        words_of = lambda o: [o.name.casefold(), *(t.name.casefold() for t in o.tags.all())]
        if typed:
            found = [tree.folders[pk] for pk in tree.under(at) - {at, None} if all(any(w in said for said in words_of(tree.folders[pk])) for w in typed)]
        else:
            found = list(tree.kids.get(at, ()))
        if self.tag:            # (those that carry it, wherever under what is open; with a search too, those of what was found)
            carries = lambda o: any(t.pk == self.tag.pk for t in o.tags.all())
            found = [o for o in (found if typed else (tree.folders[pk] for pk in tree.under(at) - {at, None})) if carries(o)]
        for o in found:
            o.link = paths.folder_path(o, self.known)          # (its address: its link, Copy link's)
            o.url = to(paths.folder_path(o, self.known), self.g, 'sort')
            o.size, o.holds = tree.size.get(o.pk, 0), tree.total.get(o.pk, 0)          # (all that is in it: Sort by size goes by it)
            o.held = files_said(o.holds)
            o.box, o.path = tree.said(o.parent_id), tree.said(o.pk)         # (the folder it is in, as its In box writes it; its own place, which nothing of it goes into)
            if o.box and (typed or self.tag and o.parent_id != at):          # (where it is; with a tag alone, one in what is open needs none said)
                o.held = f'In {o.box} · {o.held}'
            if self.editing:            # (one no deeper than room, so that it, and every folder in it, stays ten deep at most)
                o.room = DEPTH - tree.height(o.pk)
                inner = len(tree.under(o.pk)) - 1
                o.counted = f'{o.holds}:{inner}:{self.mark_of(o.pk)}'           # (what goes with it, said before it is deleted, and the mark of it: one that has changed since is not)
                o.says = f'{o.name} goes with what is in it: {contents(o.holds, inner)}.' if o.holds or inner else ''
        return ordered(ordered(found, 'name', FOLDER_SORTS), sort, FOLDER_SORTS)

    # -- the choices --
    def collections(self):
        """The front: each collection, with how many files it holds. Buildings leads to the buildings, or, for a
        login shown one building's directory alone, to that directory, which it then is: its line names the building."""
        def made():
            dirs = self.directory_choices() if 'buildings' in self.views else []
            one = dirs[0] if len(dirs) == 1 else None
            totals = {v: sum(c['n'] for c in dirs) if v == 'buildings' else total(self.user, v, self.see) for v in self.views}
            own = access.own_place(self.user) if 'mine' in self.views else None
            address = lambda v: paths.of_place(own, self.known) if v == 'mine' else one['path'] if v == 'buildings' and one else PATHS[v]
            said = lambda v: f'{one["name"]} · {files_said(totals[v])}' if v == 'buildings' and one else files_said(totals[v])
            # (A collection is a place to drop what is carried where it is the top of the place open: General, My files,
            # and Buildings where it is the one building.)
            tops = ('mine', 'general', 'buildings') if one else ('mine', 'general')
            return [{**go(f'files:{v}', to(address(v), self.g, 'q', *(('sort',) if v == self.view else ())), COLLECTIONS[v][0], said(v), n=totals[v],
                          icon=COLLECTIONS[v][1]), **self.drop_at('' if v in tops else None, v)} for v in self.views]
        return self.kept('collections', made)

    def drop_at(self, said, view=None):
        """What a choice is a place to drop a file or a folder (dragged, while editing) into, as a line over what is
        open: said, a folder of the place open, as its Folder box writes it ('' for its top); None where nothing can go.
        (A collection is the top of the place open only where it is that place.)"""
        if not self.editing or said is None or self.tree is None or (view is not None and view != self.view):
            return {}
        return {'drops': True, 'drop': said}

    def front(self):
        return next(c for c in self.collections() if c['key'] == f'files:{self.view}')

    def folder_choice(self, f):
        """A folder as the panel has it, the heading or a line over it: opened from the list on the stage, which is no row of the
        stack, it opens out where it stands as it comes, and closes up as it goes (opens_out: stack.js)."""
        return {**go(f'folder:{f.pk}', to(paths.folder_path(f, self.known), self.g, 'q', 'sort'), f.name, files_said(self.tree.total.get(f.pk, 0)),
                     n=self.tree.total.get(f.pk, 0), icon='folder'), 'opens_out': True, **self.drop_at(self.tree.said(f.pk))}

    def tag_choices(self):
        """The tags carried in what is open, by a file or a folder in it or in any folder under it, each with how many
        (each file and each folder once)."""
        def made():
            scope = in_scope(self.every, self.tree, self.folder, deep=True)
            files = dict(Download.tags.through.objects.filter(download__in=scope).order_by().values_list('tag_id').annotate(n=Count('pk')))
            at, folders = self.folder.pk if self.folder else None, {}
            for pk in self.tree.under(at) - {at, None}:
                for t in self.tree.folders[pk].tags.all():
                    folders[t.pk] = folders.get(t.pk, 0) + 1
            tags = sorted(Tag.objects.filter(self.place.kept(), pk__in=[*files, *folders]), key=lambda t: by_text(t.name))
            n = lambda t: files.get(t.pk, 0) + folders.get(t.pk, 0)
            # (A tag chosen is a level of the panel, with a line back up: choosing one, or going back, is a step of the history.)
            return [{**stack.choice(f'tag:{t.pk}', stack.address(self.g, tag=t.pk, file='', rows=''), t.name, contents(files.get(t.pk, 0), folders.get(t.pk, 0)), n=n(t),
                                    set=f'tag={t.pk}', clears='file rows'), 'dot': t.tint, 'step': True} for t in tags]
        return self.kept('tags', made)

    def front_tags(self):
        """The tags the files at a front carry (front_files, files in folders among them; not narrowed by a search, as a
        place's are not), one for each name: the tags of a name in several places are one there. Each with how many
        files carry it, under the name and in the color most of those tags have (the first made, between as many).
        Folders' own tags are left out: the front lists files."""
        def made():
            held, names, colors, seen_tags = {}, {}, {}, set()
            for file, tag, key, name, color in (Download.tags.through.objects.filter(download__in=self.front_files()).order_by('tag_id')
                                                .values_list('download_id', 'tag_id', 'tag__key', 'tag__name', 'tag__color')):
                held.setdefault(key, set()).add(file)
                if tag not in seen_tags:
                    seen_tags.add(tag)
                    names.setdefault(key, Counter())[name] += 1
                    colors.setdefault(key, Counter())[color] += 1
            said = {key: names[key].most_common(1)[0][0] for key in held}
            return [{**stack.choice(f'tagged:{key}', stack.address(self.g, tagged=key, file='', rows=''), said[key], files_said(len(held[key])), n=len(held[key]),
                                    set=f'tagged={key}', clears='file rows'), 'dot': TINTS.get(colors[key].most_common(1)[0][0], TINTS['gray']), 'step': True}
                    for key in sorted(held, key=lambda key: by_text(said[key]))]
        return self.kept('front tags', made)

    def tagged_name(self):
        """What the tag chosen at a front is called: as its row says it, or, where no file there carries it, as it was asked for."""
        return next((c['name'] for c in self.front_tags() if c['key'] == f'tagged:{self.tagged}'), self.tagged_typed)

    def tagged_holders(self):
        """Whose files at a front carry the tag chosen there, each with how many, and their own tag of that name, which
        opening them chooses: {'p12': (2, 31), 'a3': (1, 40), 'b5': (4, 18)} (a person, an account, a building)."""
        def made():
            of = lambda person, account, building: f'p{person}' if person else f'a{account}' if account else f'b{building}'
            theirs = {of(*held[:3]): held[3] for held in Tag.objects.filter(key=self.tagged).values_list('person', 'account', 'building', 'pk')}
            counted = self.front_files().filter(tags__key=self.tagged).order_by().values_list('person', 'account', 'building').annotate(n=Count('pk', distinct=True))
            return {of(person, account, building): (n, theirs.get(of(person, account, building))) for person, account, building, n in counted}
        return self.kept('tagged holders', made)

    def front_tag_level(self, lines):
        """A tag chosen at a front: a level down from where it was chosen (lines: the way back up, the last of them
        letting go of it), the other tags there about it."""
        tags = self.front_tags()
        heading = next((c for c in tags if c['key'] == f'tagged:{self.tagged}'), None) or {
            **stack.choice(f'tagged:{self.tagged}', '?', self.tagged_typed, files_said(0), n=0, set=f'tagged={self.tagged}', clears='file rows'), 'dot': TINTS['gray']}
        back = {**lines[-1], 'url': stack.address(self.g, tagged='', rows=''), 'set': 'tagged=', 'clears': 'file rows', 'go': False, 'step': True}
        return stack.stack([*lines[:-1], back], amid(tags, heading), heading['key'], find='Find a tag', g=self.g)

    def directories(self):
        return self.kept('directories', lambda: directories(self.user))

    def directory_choices(self):
        """The buildings' directories this login is shown, as choices of one level: its own first."""
        def made():
            found, _ = self.directories()
            counted = dict(Download.objects.filter(self.sight.files_q, building__in=found).order_by().values_list('building').annotate(n=Count('pk')))
            return [self.directory_choice(b, counted.get(b.pk, 0)) for b in found]
        return self.kept('directory choices', made)

    def directory_choice(self, b, n, tag=None):
        """A building's directory as a choice, with how many files it holds; tag: its own tag of the name chosen at the
        front, for one listed under it (n then counts those that carry it), which opening it chooses."""
        url = to(paths.place_path('building', b.pk, self.known), {**self.g.dict(), 'tag': tag or ''}, 'q', 'sort', 'tag')
        return {**go(f'dir:{b.pk}', url, b.name, files_said(n), n=n, icon='building'), 'path': paths.place_path('building', b.pk, self.known),
                **(self.drop_at('') if self.place == Place('building', b) else {})}

    def personal(self):
        return self.kept('personal', lambda: Personal(self.user, self.see))

    def place_top(self):
        """The lines over a place's top, its own choice (the heading when nothing in it is open), and the choices at
        its level."""
        place, front = self.place, self.front()
        if place.kind == 'general' or (place.kind in ('person', 'account') and self.view == 'mine'):
            return [], front, self.collections()
        if place.kind == 'building':
            dirs = self.directory_choices()
            if len(dirs) <= 1:          # (the one building there is to list: Buildings is that building, with no level between them)
                return [], front, self.collections()
            made = next((c for c in dirs if c['key'] == f'dir:{place.pk}'), None) or \
                {**go(f'dir:{place.pk}', to(paths.of_place(place, self.known), self.g, 'q', 'sort'), place.name, files_said(0), n=0, icon='building'), **self.drop_at('')}
            return [front], made, amid(dirs, made)
        index = self.personal()
        if place.kind == 'person':      # (under the building they were come to from, or the one they are based in alone)
            homes = index.homes_of(place.thing, self.see)
            home = self.person_in if self.person_in in homes else next(iter(homes)) if len(homes) == 1 else None
            them = index.there.get(home, []) if home is not None else index.people
            choices = sorted((self.person_choice(p, home) for p in them), key=lambda c: by_text(c['name']))
            made = next((c for c in choices if c['key'] == f'person:{place.pk}'), None) or self.person_choice(place.thing, home)
            up = [front] + ([self.grouping_choice(home, line=True)] if home is not None else [])
            return up, {**made, **self.drop_at('')}, amid(choices, made)
        choices = sorted((self.account_choice(a) for a in index.accounts), key=lambda c: by_text(c['name']))
        made = next((c for c in choices if c['key'] == f'account:{place.pk}'), None) or self.account_choice(place.thing)
        return [front], {**made, **self.drop_at('')}, amid(choices, made)

    def person_choice(self, p, home=None, tagged=None):
        """A person in Users, under the building they were come to from (home). tagged: (how many of their files carry
        the tag chosen at the front, their own tag of that name), for one listed under it: opened with it chosen."""
        n = self.personal().counts.get(p.pk, 0) if tagged is None else tagged[0]
        g = {**self.g.dict(), 'building': home.pk if home else '', 'tag': tagged[1] if tagged else ''}
        return go(f'person:{p.pk}', to(paths.place_path('person', p.pk, self.known), g, 'q', 'sort', 'building', 'tag'),
                  p.name, ' · '.join(filter(None, [p.role, files_said(n) if tagged else self.personal().said(f'p{p.pk}', n)])), n=n, person=p)

    def account_choice(self, a, tagged=None):
        """A local account in Users (tagged: as a person's)."""
        n = self.personal().account_counts.get(a.pk, 0) if tagged is None else tagged[0]
        g = {**self.g.dict(), 'tag': tagged[1] if tagged else ''}
        return go(f'account:{a.pk}', to(paths.place_path('account', a.pk, self.known), g, 'q', 'sort', 'tag'), a.username,
                  files_said(n) if tagged else self.personal().said(f'a{a.pk}', n), n=n, icon='user')

    def home_of(self, f):
        """Where a file's Whose or For leads, in a list of several things' files: to that thing's own here, at the address
        its choice in the panel has, what is looked at kept as it keeps it (a person's under the building they were come to
        from). Its own page (People, the map, the model's) is a press away from there."""
        held = self.tagged_holders() if self.tagged else {}          # (with a tag chosen at the front, their own of that name)
        if f.person_id:
            return self.person_choice(f.person, self.person_in, held.get(f'p{f.person_id}'))['url']
        if f.account_id:
            return self.account_choice(f.account, held.get(f'a{f.account_id}'))['url']
        if f.building_id and not f.device_id:
            return self.directory_choice(f.building, 0, (held.get(f'b{f.building_id}') or (0, None))[1])['url']
        kind, pk = ('device', f.device_id) if f.device_id else ('model', f.product_id)
        return to(paths.place_path(kind, pk, self.known), self.g, 'q', 'sort')

    def grouping_choice(self, b, line=False):
        """A building in Users: the people based there, a level down."""
        index = self.personal()
        them = index.there.get(b, [])
        n = sum(index.counts.get(p.pk, 0) for p in them)
        return go(f'building:{b.pk}', to(PATHS['people'], {**self.g.dict(), 'building': b.pk}, 'q', 'sort', 'building'), b.name,
                  '' if line else f'{count(len(them), "person") if len(them) == 1 else f"{len(them)} people"} · {files_said(n)}', n=n, icon='building')

    def panel(self):
        """The stack (stack.py), and what is listed under it a level down."""
        g = self.g
        if self.file is not None:
            over, _ = Page.panel(self.without_file())
            line = over['head'] if over['head']['key'] == self.front()['key'] else {**over['head'], 'sub': ''}       # (a collection's line says how many it holds, at every level)
            if not line.get('go'):
                line = {**line, 'url': stack.address(g, file='', rows=''), 'set': 'file=', 'clears': 'rows'}
            rows = [{**stack.choice(f'file:{x.pk}', stack.address(g, file=x.filename, tag='', rows=''), x.filename, set=f'file={x.filename}', clears='tag rows'),
                     'on': x.pk == self.file.pk, 'file': x} for x in ordered(ordered(self.here(), 'name', SORTS), sorting(g, SORTS, 'name'), SORTS)]
            at = next((n for n, r in enumerate(rows) if r['on']), None)
            if at is not None and len(rows) > 1:
                self.beside = [('prev', rows[at - 1] if at else None), ('next', rows[at + 1] if at + 1 < len(rows) else None)]
            made = rows[at] if at is not None else {**stack.choice(f'file:{self.file.pk}', '?', self.file.filename), 'on': True, 'file': self.file}
            beside = stack.rows('Files', rows, find='Find a file', g=g)
            self.pictured([c['file'] for c in beside['rows']])
            return stack.stack(over['up'] + [line], [made], made['key']), [beside] if len(rows) > 1 else []
        if self.view == 'device':
            return self.gear_panel()
        if self.spot.level == 'people':
            return self.people_front()
        if self.spot.level == 'buildings':          # (Buildings' front: the buildings, the login's own first, each a level down; then their files' tags)
            dirs, (found, own) = self.directory_choices(), self.directories()
            if self.tagged:                         # (a tag chosen there: the buildings whose files carry it, each with how many)
                held = self.tagged_holders()
                dirs = [self.directory_choice(b, *held[f'b{b.pk}']) for b in found if f'b{b.pk}' in held]
            mine_first = [c for c in dirs if int(c['key'].split(':')[1]) in own]
            others = 'Other buildings' if mine_first else 'Buildings' if self.tagged else 'All buildings'          # (not Buildings again, under Buildings)
            lists = [r for r in ([stack.rows('Your buildings', mine_first, find='Find a building', g=g)] if mine_first else []) +
                     [stack.rows(others, [c for c in dirs if c not in mine_first], find='Find a building', g=g)] if r['rows']]
            if self.tagged:
                return self.front_tag_level([self.front()]), lists
            tags = self.front_tags()
            return stack.stack([], self.collections(), self.front()['key']), lists + ([stack.rows('Tags', tags, find='Find a tag', g=g)] if tags else [])
        return self.folder_panel()

    def pictured(self, files):
        """The small pictures (links.thumb) of the files the panel lists beside the one open: photos are told apart by
        them, and not by names a camera gave them."""
        few = {x.pk: x for x in files if x.ending.lower() in previews.PICTURES}
        for f in downloads.listed(Download.objects.filter(pk__in=few).select_related('folder', 'building', 'person', 'account', 'device', 'product'), self.known) if few else ():
            few[f.pk].thumb = links.thumb(f, self.sight)

    def without_file(self):
        """The same page without the file open: the level the file is opened from."""
        bare = Page.__new__(Page)
        bare.__dict__.update(self.__dict__)
        bare.file = None
        return bare

    def folder_panel(self):
        """A place with folders: its top, or a folder of it, the heading alone under the lines of the folders over it
        (its own folders are on the stage, with its files); or a tag chosen there."""
        g = self.g
        up, top, about = self.place_top()
        if self.folder is not None:
            chain = self.tree.chain(self.folder)
            lines = up + [top if top['key'] == self.front()['key'] else {**top, 'sub': ''}] + [{**self.folder_choice(f), 'sub': ''} for f in chain[:-1]]
            # (While editing, its name is a box, and its icon is carried onto a folder over it: one no deeper than room,
            # so that it, and every folder in it, stays ten deep at most. path: its own place, which it is not put in.)
            made = {**self.folder_choice(self.folder), 'path': self.tree.said(self.folder.pk),
                    **({'rename': f'o{self.folder.pk}-name', 'carry': f'o{self.folder.pk}-in', 'room': DEPTH - self.tree.height(self.folder.pk)} if self.editing else {})}
            choices = [made]
        else:
            lines, choices, made = up, about, top
        tags = self.tag_choices()
        if self.tag is not None:            # (a tag chosen is a level down from what it was chosen at: the other tags about it)
            line = {k: v for k, v in made.items() if k not in ('rename', 'carry', 'room', 'path')}
            line = line if line['key'] == self.front()['key'] else {**line, 'sub': ''}
            heading = next((c for c in tags if c['key'] == f'tag:{self.tag.pk}'), None) or {**stack.choice(f'tag:{self.tag.pk}', '?', self.tag.name, files_said(0), n=0,
                                                                                                             set=f'tag={self.tag.pk}', clears='file rows'), 'dot': self.tag.tint}
            heading = {**heading, **({'rename': f't{self.tag.pk}-name', 'recolor': f't{self.tag.pk}-color', 'color': self.tag.color} if self.editing else {})}
            return stack.stack(lines + [{**line, 'url': stack.address(g, tag='', rows=''), 'set': 'tag=', 'clears': 'file rows', 'go': False, 'step': True}],
                               amid(tags, heading), heading['key'], find='Find a tag', g=g), []
        rows_down = []
        # (One Tags list at every level, its title standing still as a folder is opened or left: only the tags that are
        # not that level's close up, and those that are open out.)
        if tags:
            rows_down.append(stack.rows('Tags', tags, find='Find a tag', g=g))
        find = 'Find a building' if self.place.kind == 'building' else 'Find a person' if self.place.kind == 'person' else 'Find'
        return stack.stack(lines, choices, made['key'], find=find, g=g), rows_down

    def gear_panel(self):
        """Devices & models: a tree, a model then its devices. Listed at its front: the models with files (their own, or
        their devices'), and No model, for the devices without one that have their own; then, under them, every
        device with its own. A level down from a model (or No model), its devices with their own; a device stands
        under its model, or under No model, however it was come to."""
        front, g, known = self.front(), self.g, self.known
        every = downloads.of_gear(self.see).filter(self.sight.files_q)
        owned = dict(every.exclude(device=None).order_by().values_list('device_id').annotate(n=Count('pk')))
        shared = dict(every.filter(device=None).exclude(product=None).order_by().values_list('product_id').annotate(n=Count('pk')))
        gear = {d.pk: d for d in Device.objects.filter(pk__in=owned).select_related('type', 'room', 'floor__building', 'product')}
        at_device = self.place.thing if self.place is not None and self.place.kind == 'device' else None
        m_at = self.place.thing if self.place is not None and self.place.kind == 'model' else NO_MODEL if self.spot.level == 'nomodel' else None
        if at_device is not None:
            gear.setdefault(at_device.pk, at_device)          # (one with no files yet, come to by its own address)
            m_at = at_device.product or NO_MODEL
        of = lambda m: None if m is NO_MODEL else m.pk              # (the model its devices have, as they say it: none for No model)
        files_of = {}
        for d in gear.values():
            files_of[d.product_id] = files_of.get(d.product_id, 0) + owned.get(d.pk, 0)
        address = lambda m: f'{paths.ROOT}models/{paths.encoded(paths.NO_MODEL)}/' if m is NO_MODEL else paths.place_path('model', m.pk, known)
        model = lambda m: go(f'model:{m.pk}', to(address(m), g, 'q', 'sort'), m.label, ' · '.join(filter(None, [m.kind, files_said(shared.get(of(m), 0) + files_of.get(of(m), 0))])),
                             n=shared.get(of(m), 0) + files_of.get(of(m), 0), icon='box', picture=m.picture_url)
        device = lambda d: go(f'device:{d.pk}', to(paths.place_path('device', d.pk, known), g, 'q', 'sort'), d.name,
                              ' · '.join(filter(None, [d.type.name, d.room.label if d.room else '', d.floor.building.name, files_said(owned.get(d.pk, 0))])),
                              n=owned.get(d.pk, 0), icon=d.type.icon, tint=d.type.color)
        with_files = set(shared) | {d.product_id for d in gear.values() if d.product_id and d.pk in owned}
        models = sorted((model(m) for m in Product.objects.filter(pk__in=with_files)), key=lambda c: by_text(c['name']))
        if any(d.pk in owned and not d.product_id for d in gear.values()):
            models.append(model(NO_MODEL))              # (after the models: the devices that have none yet)
        devices_of = lambda m: sorted((device(d) for d in gear.values() if (d.pk in owned or d == at_device) and d.product_id == of(m)), key=lambda c: by_text(c['name']))
        if at_device is not None:
            made = device(at_device)
            up = {**model(m_at), 'sub': ''}         # (its model, as the line over it)
            return stack.stack([front, up], amid(devices_of(m_at), made), made['key'], find='Find a device', g=g), []
        if m_at is not None:
            made, theirs = model(m_at), devices_of(m_at)
            return stack.stack([front], amid(models, made), made['key'], find='Find a model', g=g), [stack.rows('Devices', theirs, find='Find a device', g=g)] if theirs else []
        everything = sorted((device(d) for d in gear.values() if d.pk in owned), key=lambda c: by_text(c['name']))
        return stack.stack([], self.collections(), front['key']), ([stack.rows('Models', models, find='Find a model', g=g)] if models else []) \
            + ([stack.rows('Devices', everything, find='Find a device', g=g)] if everything else [])

    def people_front(self):
        """Users, at its front: the buildings their people are based in (a district has ten or so, and hundreds
        of staff), then everyone with files, then the local accounts with files of their own, then the tags their files
        carry (front_tags); or one of those buildings, with its people a level down, and the tags of theirs. A tag
        chosen there is a level down from where it was chosen, the other tags about it, with those whose files carry it
        under it, each with how many: opened, their own place opens with their own tag of that name chosen."""
        front, g, index = self.front(), self.g, self.personal()
        buildings = sorted((self.grouping_choice(b) for b in index.there), key=lambda c: by_text(c['name']))
        held = self.tagged_holders() if self.tagged else None
        who = lambda them, kind: [p for p in them if f'{kind}{p.pk}' in held] if held is not None else them
        tagged = lambda kind, pk: held.get(f'{kind}{pk}') if held is not None else None
        tags = [stack.rows('Tags', self.front_tags(), find='Find a tag', g=g)] if self.front_tags() and not self.tagged else []
        if self.person_in is not None:
            here = next((c for c in buildings if c['key'] == f'building:{self.person_in.pk}'), None) or self.grouping_choice(self.person_in)
            them = sorted((self.person_choice(p, self.person_in, tagged('p', p.pk)) for p in who(index.there.get(self.person_in, []), 'p')), key=lambda c: by_text(c['name']))
            people_there = [stack.rows('People', them, find='Find a person', g=g)] if them else []
            if self.tagged:
                return self.front_tag_level([front, {**here, 'sub': ''}]), people_there
            return stack.stack([front], amid(buildings, here), here['key'], find='Find a building', g=g), people_there + tags
        everyone = sorted((self.person_choice(p, None, tagged('p', p.pk)) for p in who(index.people, 'p')), key=lambda c: by_text(c['name']))
        accounts = sorted((self.account_choice(a, tagged('a', a.pk)) for a in who(index.accounts, 'a')), key=lambda c: by_text(c['name']))
        # (Under a tag, no Buildings: what is listed is whose files carry it.)
        lists = [stack.rows(title, rows, find=find, g=g) for title, rows, find in (('Buildings', [] if self.tagged else buildings, 'Find a building'), ('People', everyone, 'Find a person'),
                                                                                 ('Accounts', accounts, 'Find an account')) if rows]
        if self.tagged:
            return self.front_tag_level([front]), lists
        return stack.stack([], self.collections(), front['key']), lists + tags


def total(user, view, see):
    """How many files a collection holds, for this login (Buildings': its buildings', Page.collections), but those not
    there for it (links.sight)."""
    shown = links.sight(user).files_q
    if view == 'mine':
        return Download.objects.filter(access.own_place(user).files(), shown).count()
    if view == 'general':
        return downloads.general().filter(shown).count()
    if view == 'device':
        return downloads.of_gear(see).filter(shown).count()
    return personal(user).count()


def personal(user):
    """Everyone's own files this login has as an admin: people's (those it is shown) and local accounts'; not its own,
    which are its My files while it has them, as Users' lists leave it out (Personal): not on its front, in its tags, nor
    counted."""
    if not access.is_admin(user):
        return Download.objects.none()
    files = Download.objects.filter(Q(person__in=people.shown_to(user)) | Q(account__isnull=False)).filter(links.sight(user).files_q)
    return files.exclude(access.own_place(user).files()) if access.has_my_files(user) else files


TAGGED = 2000           # the most of ?tagged= read: a tag's name as same() knows it can be several times as long as the name


def front_files(user, level, person_in=None, shown=None):
    """The files the front of Users or of Buildings lists, before a tag chosen there narrows them: everyone's this login
    is shown (with a building chosen, person_in, its people's); every file of the buildings it is shown (shown: those,
    where they are known), flat."""
    if level == 'people':
        files = personal(user)
        return files.filter(person__in=based(person_in)) if person_in else files
    return Download.objects.filter(links.sight(user).files_q, building__in=directories(user)[0] if shown is None else shown)


def based(building):
    """The people based in a building, as Users lists them."""
    return Person.objects.filter(building=building)


# ---------- the page's one Save ----------

def model_named(said):
    """The catalog model files are said to be for; refused if it is not one the catalog has."""
    found = Product.match(said) if said else None
    if not found:
        raise ValidationError(f'"{said}" is not a model in the catalog. Select one from the list.' if said else 'Choose the model the files are for.')
    return found


def person_named(said, user):
    """The person files are said to be for, by their name; refused if nobody this login is shown has it."""
    first, last = Person.split(said)
    found = people.find(first, last, people.shown_to(user)) if said else None
    if not found:
        raise ValidationError(f'Nobody here is called "{said}". Select a name from the list.' if said else 'Choose the person the files are for.')
    return found


def tied_to(request, spot):
    """Where files being added go, by the Add form that sent them and the address it was sent to: (place, folder);
    and their notes. A place's own address adds to it (in the folder open); a collection's front, a model's page and a
    person's, by what the form says (new-for: a model, a person)."""
    user, kind, notes = request.user, request.POST.get('new-for', ''), kept_lines(request.POST.get('new-notes'))
    if spot is not None and spot.place is not None:
        return spot.place, spot.folder, notes
    if kind == 'model':
        if 'new-model' in request.POST:         # (Devices & models' front: the box the model was picked into, its number just after it)
            ((said, pk),) = picks([request.POST.get('new-model', ''), request.POST.get('new-model-id', '')])
            model = Product.picked(pk) if pk is not None else model_named(said)
        else:                                   # (a model's own page: its number)
            model = Product.picked(request.POST.get('new-model-id', ''))
        if not downloads.model_seen(access.visible_to(user), model.pk):
            raise ValidationError(f'Your account cannot add files for {model.label}.')
        return Place('model', model), None, notes
    if kind == 'person' and access.is_admin(user):          # (someone's own: as picked in Whose, else a person by name, or a local account by its username)
        whose = request.POST.get('new-whose', '')
        if whose[:1] in ('p', 'a') and whose[1:].isascii() and whose[1:].isdigit() and len(whose) < 12:
            found = (people.shown_to(user) if whose[0] == 'p' else paths.local_accounts()).filter(pk=whose[1:]).first()
            if found is None:
                raise ValidationError('Whoever the files were for is no longer here. Choose them again.')
            return Place('person' if whose[0] == 'p' else 'account', found), None, notes
        person = people.shown_to(user).filter(pk=number(request.POST, 'new-person-id') or 0).first()
        account = paths.local_accounts().filter(username__iexact=text(request, 'new-person')).first() if person is None and text(request, 'new-person') else None
        if account is not None:
            return Place('account', account), None, notes
        return Place('person', person or person_named(text(request, 'new-person'), user)), None, notes
    raise ValidationError('Open what the files are for, then add them there.')


def still_here(place, folder):
    """Refuses adding to a place or a folder that is no longer there. What an address names is read before the save
    takes its turn to write (downloads_page: paths.resolve): another save, taking its turn first, may have deleted it,
    and what is added would be tied to nothing, which Django says in its own words ("folder instance with id 17 is not
    a valid choice"). Read again here, inside the save, where nothing changes under it."""
    if place.thing is not None and not type(place.thing).objects.filter(pk=place.pk).exists():
        raise ValidationError(f'{place.name} was deleted while you were adding to {"them" if place.kind == "person" else "it"}.')
    if folder is not None and not Folder.objects.filter(pk=folder.pk).exists():
        raise ValidationError(f'The folder {folder.name} was deleted while you were adding to it.')


def folder_typed(said, place, hidden=frozenset()):
    """The folder of a place that a Folder box names, as the page writes one ("HR / Forms"; nothing: its top); one not
    there for the login (hidden: links.Sight) is not there."""
    folder = None
    for part in [p.strip() for p in said.split('/') if p.strip()]:
        folder = Folder.objects.filter(place.kept(), parent=folder, key=same(part)).exclude(pk__in=hidden).first()
        if folder is None:
            raise ValidationError(f'There is no folder "{" / ".join(p.strip() for p in said.split("/") if p.strip())}" {where_in(place, None)}. Choose one from the list.')
    return folder


def save_files(request, did):
    """The page's one Save: what was changed of its rows and its open level, each by whoever may manage the files of
    its place (a file's name, which keeps its ending, its notes, its tags, the folder it is in; a folder's name, its
    tags and the folder it is in; a tag's name and color; deleting any of them), then what was added: a folder, files. (Also a
    model's page's and a person's, for their files: there no address is read, spot.)"""
    user, spot, post = request.user, getattr(request, 'spot', None), request.POST
    opened, seeing = where_open(request, spot), links.sight(request.user)
    rules = seeing.rules
    # (What anyone with its link could open before: a move or an access that opens more is asked first, links.ask_first.)
    before = links.openings(links.Rules()) if any(key.endswith(('-in', '-access', '-inside')) for key in post) else None
    new_files, new_folders = set(), set()
    # (One this login may not have is, to it, not there: refused as one deleted meanwhile is, and not named.)
    sent = posted(request, 'f')
    files = list(downloads.shown(user).filter(pk__in=sent).select_related('device__type', 'device__floor__building', 'product', 'person', 'building', 'account', 'folder'))
    still_there(sent, files, 'A file')
    sent = posted(request, 'o')
    folders = [o for o in Folder.objects.filter(pk__in=sent).exclude(pk__in=seeing.hidden_folders).select_related('building', 'person', 'account') if downloads.sees(user, o.place)]
    still_there(sent, folders, 'A folder')
    sent = posted(request, 't')
    tags = [t for t in Tag.objects.filter(seeing.tags_q, pk__in=sent).select_related('building', 'person', 'account') if downloads.sees(user, t.place)]
    still_there(sent, tags, 'A tag')
    for thing, called in [*((f, f.filename) for f in files), *((o, o.name) for o in folders), *((t, t.name) for t in tags)]:
        if not downloads.manages(user, thing.place):
            raise ValidationError(f'Your account cannot change "{called}".')
    # Where each is moved to is read before anything changes: a Folder box names the folders as the page named them.
    for f in files:
        if f'f{f.pk}-in' in post and not f.place.has_folders:
            raise ValidationError(f'"{f.filename}" is a file {f.where}, which has no folders: it can\'t be put in one.')
    goes = {(type(x), x.pk): folder_typed(post[f'{p}{x.pk}-in'], x.place, seeing.hidden_folders) for p, things in (('f', files), ('o', folders)) for x in things if f'{p}{x.pk}-in' in post}
    touched = {x.place for x in [*files, *folders, *tags]}
    if spot is not None and spot.place is not None:
        touched.add(spot.place)
    done = {'moved': [], 'renamed': [], 'changed': [], 'removed': [], 'recolored': [], 'made': [], 'tagged': {}, 'untagged': {}, 'access': []}
    # A folder deleted holds what the page drew in it, judged before anything of this Save is made: its Delete sends the
    # mark of every file and folder that was under it (holds_mark), and one that holds anything else now, by someone
    # else's change, is not deleted, even one that holds as many.
    deleting = [o for o in folders if post.get(f'o{o.pk}-remove')]
    for o in deleting:
        inside = o.under() - seeing.hidden_folders          # (what of it the login has: as the page drew it, Page.mark_of)
        held = list(Download.objects.filter(seeing.files_q, folder__in=inside).values_list('pk', flat=True))
        if post[f'o{o.pk}-remove'].rpartition(':')[2] != holds_mark(held, inside):
            raise ValidationError(f'{o.name} has changed since this page was drawn: it now holds {contents(len(held), len(inside) - 1) or "nothing"}. '
                                  'Look at it again before deleting it.')
    # Then every move, before anything is deleted: what is carried out of a folder deleted in the same Save stays. Each
    # is checked once all are made (Folder.clean, below: nothing in itself, ten deep at most), on the tree as the whole
    # Save leaves it; one refused, nothing of the Save is saved.
    things = {(type(x), x.pk): x for x in [*folders, *files]}
    was_in = {key: x.parent_id if key[0] is Folder else x.folder_id for key, x in things.items()}
    moves = {key: target for key, target in goes.items()             # (a box that says where it is already, or of one deleted, moves nothing)
             if (target.pk if target else None) != was_in[key] and not post.get(f'{"o" if key[0] is Folder else "f"}{key[1]}-remove')}
    for key, target in moves.items():   # (what is kept in the network is not moved out of it from outside: links.let_out)
        x = things[key]
        if rules.of(x)[1] and not (x.inside if x.inside is not None else rules.there(target.pk if target else None, links.collection_of(x))[1]):
            links.let_out(request, x.filename if key[0] is Download else x.name)
    for (kind, pk), target in moves.items():
        field = 'parent_id' if kind is Folder else 'folder_id'
        setattr(things[kind, pk], field, target.pk if target else None)         # (by its number: what is read through it is read as it is now)
        kind.objects.filter(pk=pk).update(**{field: target.pk if target else None})
    # A folder deleted takes what is in it as the moves leave it, and one in another folder deleted goes with that one:
    # one deletion, said with the files and folders that go with it. Nothing is moved into either.
    inside = {o.pk: o.under() for o in deleting}
    gone = set().union(*inside.values())
    for target in moves.values():
        if target is not None and target.pk in gone:
            raise ValidationError(f'{target.name} is deleted in this save, so nothing can be moved into it.')
    for o in [o for o in deleting if not any(o.pk in inside[other.pk] for other in deleting if other is not o)]:
        shown_in = inside[o.pk] - seeing.hidden_folders
        held = contents(Download.objects.filter(seeing.files_q, folder__in=shown_in).count(), len(shown_in) - 1)          # (as the question before Save said it)
        deleted(o, inside[o.pk], seeing, user)
        done['removed'].append(f'the folder {o.name}' + (f' (with {held} in it)' if held else ''))
    # Then each file deleted (one in a folder deleted went with it), before anything is renamed: a name it frees is
    # taken in this Save, whatever the order.
    for f in files:
        if f.folder_id not in gone and post.get(f'f{f.pk}-remove'):
            f.delete()
            done['removed'].append(f.filename)
    folders = [o for o in folders if o.pk is not None and o.pk not in gone]
    files = [f for f in files if f.pk is not None and f.folder_id not in gone]
    # Then every new name, written as every move was, before any is checked: a name freed in this Save (by one deleted,
    # renamed or moved away) is taken in it, and two trade names, whatever their order.
    was_named = {**{(Folder, o.pk): o.name for o in folders}, **{(Download, f.pk): (f.filename, f.notes) for f in files}}
    for o in folders:
        if f'o{o.pk}-name' in post and named(post[f'o{o.pk}-name']) != o.name:
            o.name = named(post[f'o{o.pk}-name'])
            Folder.objects.filter(pk=o.pk).update(name=o.name, key=same(o.name))
    for f in files:
        p = f'f{f.pk}-'
        if p + 'notes' in post and kept_lines(post[p + 'notes']) != kept_lines(f.notes):
            f.notes = kept_lines(post[p + 'notes'])
        if p + 'name' in post:          # (the part before its ending: the ending stays as it is)
            typed, ending = post[p + 'name'].strip(), f.suffix
            if typed != f.stem:
                if not ending and split_name(typed)[1]:
                    raise ValidationError(f'"{f.filename}" has no ending (such as .pdf), so its name cannot be given one.')
                f.filename = named(typed + ending) if typed else ''
                Download.objects.filter(pk=f.pk).update(filename=f.filename, key=same(f.filename))
    # Each that has changed is checked once all are made, on the tree and the names as the whole Save leaves them
    # (Folder.clean, Download.clean: nothing in itself, ten deep at most, one name to a folder), and saved; one refused,
    # nothing of the Save is saved.
    for o in folders:
        was = (was_named[Folder, o.pk], was_in[Folder, o.pk])
        if (o.name, o.parent_id) != was:
            quietly_clean(o, seeing)
            o.save()
            if o.name != was[0]:
                done['renamed'].append(f'the folder {was[0]} to {o.name}')
            if o.parent_id != was[1]:
                done['moved'].append(f'the folder {o.name} to {o.parent.name if o.parent else o.place.name}')
        retag(o, f'o{o.pk}-', f'the folder {o.name}', post, done)
    for f in files:
        p = f'f{f.pk}-'
        was = (*was_named[Download, f.pk], was_in[Download, f.pk])
        if was != (f.filename, f.notes, f.folder_id):
            quietly_clean(f, seeing)
            f.save()
            if f.filename != was[0]:
                done['renamed'].append(f'{was[0]} to {f.filename}')
            if f.notes != was[1]:
                done['changed'].append(f.filename)
            if f.folder_id != was[2]:
                done['moved'].append(f'{f.filename} to {f.folder.name if f.folder else f.place.name}')
        retag(f, p, f.filename, post, done)
    for x in [*folders, *files]:        # (who each one's link lets in, as it was set where it stands: links.take)
        links.take(request, x, done, rules)
    was_tagged = {}                     # (what a tag of the page was called before this Save: tags_named, for what is added in the same one)
    for t in tags:
        if post.get(f't{t.pk}-remove'):
            was_tagged[t.place, same(t.name)] = None
            t.delete()                  # (off every file that carried it: the files stay)
            done['removed'].append(f'the tag {t.name}')
            continue
        was = (t.name, t.color)
        was_tagged[t.place, same(t.name)] = t
        if f't{t.pk}-name' in post:
            t.name = post[f't{t.pk}-name']
        if f't{t.pk}-color' in post:
            t.color = post[f't{t.pk}-color']
        if (' '.join(named(t.name).split()), t.color) != was:
            quietly_clean(t, seeing)
            t.save()
            if t.name != was[0]:
                done['renamed'].append(f'the tag {was[0]} to {t.name}')
            if t.color != was[1]:
                done['recolored'].append(t.name)
    for key, said in (('moved', 'Moved'), ('renamed', 'Renamed')):
        if done[key]:
            did.append(f'{said} {"; ".join(done[key][:6])}{f" and {len(done[key]) - 6} more" if len(done[key]) > 6 else ""}.')
    if done['changed']:
        did.append(changed_note(done['changed'], 'the notes of ', 'the notes of '))
    if done['access']:
        did.append(links.said_of(done['access']))
    if done['recolored']:
        did.append(f'Changed the color of the tag{"s" if len(done["recolored"]) > 1 else ""} {listed_names(done["recolored"])}.')
    if done['made']:
        did.append(f'Made the tag{"s" if len(done["made"]) > 1 else ""} {listed_names(done["made"])}.')
    for tag, names in done['tagged'].items():
        did.append(f'Tagged {listed_names(names)} with {tag}.')
    for tag, names in done['untagged'].items():
        did.append(f'Took the tag {tag} off {listed_names(names)}.')
    removed = done['removed']
    if removed:
        did.append(f'Deleted {", ".join(removed[:6])}{f" and {len(removed) - 6} more" if len(removed) > 6 else ""}.')
    sent = posted(request, 'b')
    if sent:                            # (who manages a building's directory: the admins' to say)
        if not access.is_admin(user):
            raise ValidationError("Only an admin chooses who manages a building's files.")
        for b in Building.objects.filter(pk__in=sent):
            managed_by(request, b, did)
    named_new = named(post.get('new-folder', ''))
    made_tags = []                      # (the tags made for what is added: a name no tag of the place had)
    if post.get('adding') == 'folder' and not named_new:          # (Add folder pressed with no name typed: nothing to make)
        raise Refused('Type a name for the new folder, then press Add folder.', 'new-folder')
    if named_new:                       # (a folder added where the page is open: adding needs no Edit)
        place = spot.place if spot is not None else None
        if place is None or not place.has_folders or not downloads.manages(user, place):
            raise ValidationError('Your account cannot add a folder here.')
        still_here(place, spot.folder)
        made = Folder(name=named_new, parent=spot.folder, added_by=access.called(user)['name'], **place.tie())
        quietly_clean(made, seeing)
        made.save()
        made.tags.add(*tags_named(post.getlist('new-folder-tag'), place, made_tags, was_tagged))          # (the tags typed for it, as a file's are)
        new_folders.add(made.pk)
        did.append(f'Added the folder {made.name}{f" to {spot.folder.name}" if spot.folder else ""}.')
    uploads = request.FILES.getlist('new-file')
    downloads.room_left(request)
    if uploads:
        place, folder, notes = tied_to(request, spot)
        if not downloads.manages(user, place):
            raise ValidationError(f'Your account cannot add files {for_whom(place, folder).strip() or "to General"}.')
        still_here(place, folder)
        downloads.check_room(user, uploads)
        new_tags = tags_named(post.getlist('new-tag'), place, made_tags, was_tagged)
        made = [downloads.take(upload, user, tags=new_tags, folder=folder, notes=notes, **place.tie()) for upload in uploads]
        new_files.update(f.pk for f in made)
        did.append(f'Added {", ".join(f.filename for f in made[:6])}{f" and {len(made) - 6} more" if len(made) > 6 else ""}{for_whom(place, folder, user)}.')
        for f, upload in zip(made, uploads):        # (one already here by that name: this one is numbered, and why is said where this login has that one)
            if f.filename != downloads.called(upload.name) and holders(downloads.called(upload.name), place, folder, seeing, besides=f)[1]:
                did.append(f'"{downloads.called(upload.name)}" was already {f.where}, so the new one is "{f.filename}".')
            elif f.filename != downloads.called(upload.name) and place.kind == 'general' and folder is None and reserved(downloads.called(upload.name)):
                did.append(f'"{downloads.called(upload.name)}" begins the addresses of other places, so the new one is "{f.filename}".')
        touched.add(place)
    if made_tags:
        did.append(f'Made the tag{"s" if len(made_tags) > 1 else ""} {listed_names(made_tags)}.')
    for place in touched:               # (a tag no file and no folder carries any longer goes)
        if place.has_folders:
            unused = Tag.objects.filter(place.kept(), files__isnull=True, folders__isnull=True)
            gone = sorted(unused.values_list('name', flat=True), key=by_text)
            unused.delete()
            if gone:
                did.append(f'The tag{"s" if len(gone) > 1 else ""} {listed_names(gone)} {"are" if len(gone) > 1 else "is"} gone: no file or folder carries '
                           f'{"them" if len(gone) > 1 else "it"} now.')
    if before is not None:
        links.ask_first(request, before, links.Rules(), (new_files, new_folders))
    request.saved_at = now_at(spot, opened)
    # (The last of what was kept for anyone deleted, with nobody's My files on, takes Users away, and this page with it: the
    # page is drawn where Downloads opens.)
    if spot is not None and (spot.level == 'people' or spot.place is not None and collection_of(spot, user) == 'people') and not downloads.anything_for_users(user):
        request.saved_at = downloads.first_page(user)


def holders(name, place, folder, seeing, besides=None):
    """Whether a file or a folder in a folder of a place (folder None: its top) has this name, but for besides, as
    models.taken asks the database; and whether the one that has it is there for this login (links.Sight: an admins-only
    one is not)."""
    key = same(name)
    files = Download.objects.filter(place.files(), folder=folder, key=key).exclude(pk=besides.pk if isinstance(besides, Download) else None)
    folders = Folder.objects.filter(place.kept(), parent=folder, key=key).exclude(pk=besides.pk if isinstance(besides, Folder) else None) if place.has_folders else Folder.objects.none()
    return files.exists() or folders.exists(), files.filter(seeing.files_q).exists() or folders.exclude(pk__in=seeing.hidden_folders).exists()


def quietly_clean(x, seeing):
    """x.full_clean() (a file, a folder or a tag), but a name refused because what is not there for this login has it
    (an admins-only file or folder, a tag only they carry: links.Sight) is refused naming nothing of it. Two can't have
    one address, nor a place two tags of one name, so it is refused all the same."""
    try:
        x.full_clean()
    except ValidationError:
        if seeing.admin:
            raise
        if isinstance(x, Tag):
            others = Tag.objects.filter(x.place.kept(), key=same(x.name)).exclude(pk=x.pk)
            hidden = others.exists() and not others.filter(seeing.tags_q).exists()
        else:
            had, seen = holders(*((x.filename, x.place, x.folder) if isinstance(x, Download) else (x.name, x.place, x.parent)), seeing, besides=x)
            hidden = had and not seen
        if hidden:
            raise ValidationError("That name can't be used here: choose another.") from None
        raise


def deleted(folder, under, seeing, user):
    """A folder deleted, with everything in it (under: the ids of it and every folder in it), as far as the login has
    them. What is not there for it (an admins-only file or folder: links.Sight) stays where it is, for the admins: the
    folders it is in stay too, the one deleted made admins only, so that to the login it is gone, as to the admins
    the activity log says."""
    kept = not seeing.admin and (bool(under & seeing.hidden_folders) or
                                 Download.objects.filter(folder__in=under).count() > Download.objects.filter(seeing.files_q, folder__in=under).count())
    if not kept:
        folder.delete()
        return
    Download.objects.filter(seeing.files_q, folder__in=under - seeing.hidden_folders).delete()
    rows = {pk: parent for pk, parent in Folder.objects.filter(pk__in=under).values_list('pk', 'parent_id')}
    held = set(Download.objects.filter(folder__in=under).values_list('folder_id', flat=True)) | (under & seeing.hidden_folders)
    for pk in list(held):               # (and every folder over what is left, up to the one deleted)
        at = rows.get(pk)
        while at is not None and at in rows and at not in held:
            held.add(at)
            at = rows.get(at)
    Folder.objects.filter(pk__in=under - held - {folder.pk}).delete()
    Folder.objects.filter(pk=folder.pk).update(access='admins', password='')
    security.changes.info('%s deleted the folder "%s" (%s): it still holds files only admins see, kept for them, now admins only', user.username,
                          folder.name, links.where_said(folder))


def retag(thing, p, called, post, done):
    """A file's or a folder's tags as its row or its level sent them (p: its boxes' names begin so, "f12-", "o3-"):
    each typed added (a new name makes a tag of its place, in the next color), each whose × was ticked taken off; said
    by its name (called)."""
    added = tags_named(post.getlist(p + 'tag'), thing.place, done['made'])
    taken_off = {int(t) for t in post.getlist(p + 'untag') if t.isascii() and t.isdigit() and len(t) < 10}
    theirs = set(thing.tags.values_list('pk', flat=True))
    adding, removing = [t for t in added if t.pk not in theirs], list(Tag.objects.filter(pk__in=taken_off & theirs))
    if adding or removing:
        thing.tags.add(*adding)
        thing.tags.remove(*removing)
        for t in adding:
            done['tagged'].setdefault(t.name, []).append(called)
        for t in removing:
            done['untagged'].setdefault(t.name, []).append(called)


# Who manages a building's directory, besides the admins: people, each through their email login, and local accounts,
# chosen by an admin (Add a manager). While email logins are on, anyone in People may be one once they have set up their
# account, and it is approved where new accounts wait for approval: a login with no password yet is set up by whoever
# types its address first, and one waiting for approval may be anyone's who did, so neither is handed a
# building's files (logins.claimable refuses one that manages, as it refuses one with Settings). A disabled login may
# be one, and is shown as such. While email logins are off nobody logs in with one, so local accounts alone are added
# (people added before stay, and manage again once they are on). A login with Settings is an admin, and manages every
# building's files already: none is added.

def logins_of(them):
    """{person id: their email login (a User)} of these people, for those who have one (one parked is none: logins.py),
    each with its account at hand (login.account: whether it waits for approval)."""
    return {a.person_id: a.user for a in Account.objects.filter(person__in=them).exclude(user__username__startswith=logins.PARKED).select_related('user')}


def as_found(thing, line, says='', off=False, cannot=False):
    """A person or a local account as a box that finds them lists them (names.js: input[data-finds]), and as their chip
    says them: its key (p12, a3), its name, a line about it, what its chip's title says of how it stands (says), whether
    it is shown as disabled (off), whether it can't be picked (cannot: listed muted, its line saying why), and its mark: a
    photo, initials, or the account icon."""
    if isinstance(thing, Person):
        return {'thing': thing, 'key': f'p{thing.pk}', 'name': thing.name, 'line': line, 'says': says, 'off': off, 'cannot': cannot,
                'photo': thing.photo.url if thing.photo else '', 'initials': thing.initials, 'icon': ''}
    return {'thing': thing, 'key': f'a{thing.pk}', 'name': thing.username, 'line': line, 'says': says, 'off': off, 'cannot': cannot,
            'photo': '', 'initials': '', 'icon': icons.svg('user')}


def as_manager(thing, login=None, on=True):
    """What a building's Managers line, and the box that adds to it, say of a person or a local account (as_found): a
    person's line their job title and what stops them managing (no email login, not set up yet, waiting for approval:
    those can't be picked; a disabled login), which their chip's title says in full; and a disabled login shown as such.
    (A manager who has come to be one of those since, their account denied, say, or their address taken away, is listed
    so, and the title says how to put it right: Reset password is refused for anyone who manages a building's files.)
    login: a person's email login, where they have one; on: whether email logins are."""
    if isinstance(thing, Person):
        if not on:
            stands = ('', f'Email logins are off: {thing.name} manages these files once they are on.')
        elif login is None:
            stands = ('No email login', f'{thing.name} has no email login: take them off, and add them back once they have one and have set up their account.')
        elif not login.has_usable_password():
            stands = ('Not set up yet', f'{thing.name} has not set up their account yet, and cannot while they manage these files: '
                                        'take them off, and add them back once they have.')
        elif login.account.waiting is not None:          # (set up, but not theirs to use until an admin approves it: logins.py)
            stands = ('Waiting for approval', f"{thing.name}'s account is waiting for approval (Settings → Users & permissions): they can manage these files once it is approved.")
        elif not login.is_active:
            stands = ('Disabled', f"{thing.name}'s login is disabled: they manage these files once it is enabled.")
        else:
            stands = ('', '')
        return as_found(thing, ' · '.join(filter(None, [thing.role, stands[0]])), stands[1], on and login is not None and not login.is_active,
                        cannot=on and (login is None or not login.has_usable_password() or login.account.waiting is not None))
    off = not thing.is_active
    return as_found(thing, 'Local account · Disabled' if off else 'Local account', f'{thing.username} is disabled: it manages these files once it is enabled.' if off else '', off)


def managers_of(building, told=True):
    """Who manages a building's directory, as its Managers line lists them (as_manager): its people, by name, then its
    local accounts. told: whether how each stands is said (to an admin; a manager is shown the others' names alone: how
    a login stands is the admins' business)."""
    on, them = logins.on(), list(building.managers.all())
    held = logins_of(them)
    found = [as_manager(p, held.get(p.pk), on) for p in them] + [as_manager(a) for a in building.manager_accounts.order_by('username')]
    return found if told else [{**m, 'says': '', 'off': False} for m in found]


def admins_among(users):
    """Those of these logins that are admins (a login with Settings): they manage every building's files already."""
    return [u for u in users if u is not None and access.is_admin(u)]


def managed_by(request, b, did):
    """Who manages a building's directory, as its Managers line sent it (an admin's Save): those taken off by their ×
    (unmanage), and those added with Add a manager (add: p12, a person; a3, a local account), each by its number; refused,
    with why, for one who may not be one (see above), or is no longer there."""
    p, user, post = f'b{b.pk}-', request.user, request.POST
    keys = lambda name, kind: {int(v[1:]) for v in post.getlist(p + name) if v[:1] == kind and v[1:].isascii() and v[1:].isdigit() and len(v) < 12}
    off = [*b.managers.filter(pk__in=keys('unmanage', 'p')), *b.manager_accounts.filter(pk__in=keys('unmanage', 'a'))]
    b.managers.remove(*[x for x in off if isinstance(x, Person)])
    b.manager_accounts.remove(*[x for x in off if not isinstance(x, Person)])
    asked, wanted = keys('add', 'p'), keys('add', 'a')
    them, accounts = list(people.shown_to(user).filter(pk__in=asked)), list(paths.local_accounts().filter(pk__in=wanted))
    if len(them) < len(asked) or len(accounts) < len(wanted):
        raise ValidationError('Someone added as a manager is no longer here. Look at the page again, then save.')
    if them and not logins.on():
        raise ValidationError(f'Email logins are off, so {listed_names([x.name for x in them])} could not log in to manage these files. '
                              'Add a local account, or turn email logins on in Settings → Users & permissions.')
    held = logins_of(them)
    admins = admins_among([held.get(x.pk) for x in them]) + admins_among(accounts)
    if admins:
        named = [next((x.name for x in them if held.get(x.pk) == u), u.username) for u in admins]
        raise ValidationError(f'{listed_names(named)} {"is an admin" if len(named) == 1 else "are admins"}, and already '
                              f'{"manages" if len(named) == 1 else "manage"} every building\'s files.')
    guests = [u for u in [*(held.get(x.pk) for x in them), *accounts] if u is not None and access.guestlike(u)]
    if guests:                              # (anyone can be the guest: one given its permissions manages no files, downloads.managed)
        named = [next((x.name for x in them if held.get(x.pk) == u), u.username) for u in guests]
        raise ValidationError(f'{listed_names(named)} {"has" if len(named) == 1 else "have"} the Guest permissions, which manage no files: '
                              'give them other permissions first (Settings → Users & permissions).')
    them = [x for x in them if not b.managers.filter(pk=x.pk).exists()]
    accounts = [x for x in accounts if not b.manager_accounts.filter(pk=x.pk).exists()]
    waiting = [x for x in them if held.get(x.pk) is None or not held[x.pk].has_usable_password()]
    if waiting:                             # (see above: Add a manager offers them muted, with why, and takes none of them)
        raise ValidationError(f'{listed_names(names_apart(waiting), each=True)} '
                              + ("hasn't set up their account yet" if len(waiting) == 1 else "haven't set up their accounts yet") + ': add them once they have.')
    unapproved = [x for x in them if held[x.pk].account.waiting is not None]
    if unapproved:                          # (nor those waiting for approval: anyone may have set theirs up)
        raise ValidationError(f'{listed_names(names_apart(unapproved), each=True)} {"is" if len(unapproved) == 1 else "are"} waiting for approval '
                              '(Settings → Users & permissions): add them once approved.')
    b.managers.add(*them)
    b.manager_accounts.add(*accounts)
    added = names_apart([*them, *accounts])
    if added:
        did.append(f'{listed_names(added, each=True)} now {"manages" if len(added) == 1 else "manage"} the files of {b.name}.')
    if off:
        names = names_apart(off)
        did.append(f'{listed_names(names, each=True)} no longer {"manages" if len(names) == 1 else "manage"} the files of {b.name}.')


def names_apart(them):
    """People and local accounts by their names, as a message says them, those of one name told apart by their job
    titles: "Jane Doe (Counselor) and Jane Doe (5th grade)"."""
    names = [x.name if isinstance(x, Person) else x.username for x in them]
    twice = {name for name, n in Counter(names).items() if n > 1}
    return [f'{name} ({x.role})' if name in twice and isinstance(x, Person) and x.role else name for name, x in zip(names, them)]


def listed_names(names, each=False):
    """Names said together, the first six of them and how many more: "a.pdf, b.pdf and c.pdf". A name that comes twice
    is said once, unless each comes for someone else (each: people, who may share a name)."""
    names = list(names) if each else list(dict.fromkeys(names))
    if len(names) > 6:
        return f'{", ".join(names[:6])} and {len(names) - 6} more'
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'


def where_open(request, spot):
    """What the page that sent a save had open (its address, in the "open" box of its stack): the folders down to the
    one open, the file open at its own level, and the rest of its address; None for a page that says nothing of it, or
    of another address than the one it sent the save to."""
    was = request.POST.get('open', '')
    sent = urlsplit(was)
    if spot is None or (spot.place is None and spot.level not in ('people', 'buildings')) or unquote(sent.path) != request.path:
        return None
    query = QueryDict(sent.query, mutable=True)
    if spot.place is None:          # (a front: what is chosen there, a tag of every place, ?tagged=)
        return {'chain': [], 'file': None, 'query': query, 'was': was, 'front': spot.level, 'user': request.user}
    file = Download.objects.filter(spot.place.files(), folder=spot.folder, key=same(query['file'])).first() if query.get('file') else None
    return {'chain': [x.pk for x in spot.folder.chain()] if spot.folder else [], 'file': file.pk if file else None, 'query': query, 'was': was, 'user': request.user}


def now_at(spot, opened):
    """Where the page that sent a save stands once it has gone through (see where_open), if that is somewhere else: the
    folder open, renamed or moved, at its new address, or, deleted, the nearest folder over it still there; the file open
    at its own level, renamed or moved, at its new name and in its folder, or, deleted, not open; a tag chosen, deleted,
    not chosen, and at a front, one that no file there carries any longer. '' where the page stands where it stood."""
    if opened is None:
        return ''
    known, query = paths.Known(), opened['query']
    same_as = lambda address: (unquote(urlsplit(address).path), sorted(QueryDict(urlsplit(address).query).lists()))
    if opened.get('front'):         # (a front: a tag chosen there that no file there carries any longer, let go of)
        user, key = opened['user'], same(query.get('tagged', '')[:TAGGED])
        person_in = Building.objects.filter(pk=number(query, 'building') or 0, hidden__in=access.visible_to(user)).first() if opened['front'] == 'people' else None
        if key and not front_files(user, opened['front'], person_in).filter(tags__key=key).exists():
            query.pop('tagged', None)
        now = PATHS[opened['front']] + (f'?{query.urlencode()}' if query else '')
        return now if same_as(now) != same_as(opened['was']) else ''
    alive = set(Folder.objects.filter(pk__in=opened['chain']).values_list('pk', flat=True))
    here = next((pk for pk in reversed(opened['chain']) if pk in alive), None)
    path = paths.folder_path(Folder.objects.get(pk=here), known) if here else paths.of_place(spot.place, known)
    if opened['file']:
        f = Download.objects.filter(pk=opened['file']).first()
        if f is not None:
            path, query['file'] = paths.where(f, known), f.filename
        else:
            query.pop('file', None)
    if query.get('tag') and not Tag.objects.filter(links.sight(opened['user']).tags_q, pk=number(query, 'tag') or 0).exists():
        query.pop('tag', None)          # (deleted, or carried by nothing this login has any longer: links.Sight)
    now = path + (f'?{query.urlencode()}' if query else '')
    return now if same_as(now) != same_as(opened['was']) else ''


def tags_named(names, place, made=None, was=None):
    """The tags of a place called these (each made, in the next color in turn, if the place has none of that name yet;
    its name added to made). With a tag open, what is added there carries it by the name the page had for it: one the
    same Save has given another name is meant all the same, and one it has deleted is not made again (was: {(a place, a
    tag's name there as the page had it): the tag, or None for one deleted})."""
    found = []
    for said in names:
        said = ' '.join(named(str(said)).split())          # (one over 40 characters is refused as it is made: Tag.clean)
        if not said or not place.has_folders:
            continue
        if was and (place, same(said)) in was:
            tag = was[place, same(said)]
            if tag is not None and tag not in found:
                found.append(tag)
            continue
        tag = Tag.objects.filter(place.kept(), key=same(said)).first()
        if tag is None:
            n = Tag.objects.filter(place.kept()).count()
            tag = Tag(name=said, color=TAG_COLORS[n % len(TAG_COLORS)][0], **place.tie())
            tag.full_clean()
            tag.save()
            if made is not None:
                made.append(tag.name)
        if tag not in found:
            found.append(tag)
    return found


def for_whom(place, folder, user=None):
    """What a save says added files are for: ' for every HP LaserJet Pro M402n', ' for CORE-1', ' to HR', ' to My
    files' (a login's own), or nothing."""
    if place.kind == 'model':
        return f' for every {place.name}'
    if place.kind == 'device':
        return f' for {place.name}'
    if folder is not None:
        return f' to {folder.name}'
    if user is not None and downloads.mine(user, place):
        return ' to My files'
    return '' if place.kind == 'general' else f' for {place.name}'


# ---------- what a file shows of itself ----------

def preview(request, f):
    """What a file's own level shows of it on the stage (_preview.html), once its password has been given and where it may be
    taken from here: 'kind', what it is shown as (previews.kind, or why it is not: 'locked', 'covered', 'away', 'gone', ''), with what that
    kind needs, and whether the browser opens it by itself (opens).

    The words in a device's or a model's file are covered until they are asked for (?show=1), and so is any private key: a
    configuration can hold passwords, and its name is pressed for other reasons too, on a screen others may be looking at.
    What is shown here of what is in a file is noted in the downloads log as viewed, as what is asked for at its address is
    (links.given)."""
    if not f.available:
        return {'kind': 'away'}
    if f.asks:
        return {'kind': 'locked', 'asks': links.called(f.asks)}
    kind, opens = previews.kind(f), bool(previews.opened_as(f))
    if not f.file.storage.exists(f.file.name):          # (its row is here and the file is not: a restore without the files, say)
        return {'kind': 'gone'}
    try:
        if kind == 'picture':
            size = previews.measured(f) if previews.pictured(f) else None
            if size:
                least = min(1, previews.SIZES['picture'] / max(size))
                return {'kind': kind, 'opens': opens, 'wide': size[0], 'high': size[1], 'across': max(1, round(size[0] * least)), 'down': max(1, round(size[1] * least))}
        elif kind == 'zip':
            held = previews.entries(f)
            if held:
                downloads.note(request, f, 'viewed')
                return {'kind': kind, 'opens': opens, **held}
        elif kind in ('text', 'sheet'):
            read = previews.text(f, previews.MOST_LINES if kind == 'text' else None)
            if read:
                if (read['secret'] or f.device_id or f.product_id) and request.GET.get('show') != '1':
                    return {**read, 'kind': 'covered', 'opens': opens, 'text': ''}
                downloads.note(request, f, 'viewed')
                rows = previews.sheet(f, read) if kind == 'sheet' else None
                return {'kind': 'sheet', 'opens': opens, **rows} if rows else {'kind': 'text', 'opens': opens, **(previews.text(f, previews.MOST_LINES) if kind == 'sheet' else read)}
        elif kind and (kind != 'pdf' or previews.is_pdf(f)):
            return {'kind': kind, 'opens': opens}
    except OSError:
        return {'kind': 'gone'}
    return {'kind': '', 'opens': False}


# ---------- the page ----------

def stands(request, user, rest, known):
    """What an address of Downloads (rest: what follows /downloads/) is to a login that has Downloads: (where it is sent
    instead, None) for Downloads itself asked by a login without General, which is its first collection, and for a
    thing asked for at another address than its one; or (None, the spot there: paths.resolve). Http404 where there is
    nothing there for it. Asked of the request's own login by the page, and of the guest for someone not logged in
    (links.as_guest), who is so told what a guest would be and no more; nothing is written, and nobody is let in."""
    if not rest and request.method in ('GET', 'HEAD') and 'general' not in downloads.collections(user):       # (Downloads itself, to a login without General: its first collection)
        return downloads.first_page(user), None
    # (A place this login may not have is not there for it, and is found not to be as soon as one that is missing:
    # before any of its folders is looked for. So is a file or a folder that is not there for it, an admins-only one
    # for any but an admin: where the way to it ends, as at a missing one, and before its address is put right, which
    # would tell whoever tries names that there is one. What is there for it is read first, whatever the address.)
    seeing = links.sight(user)
    hidden = seeing.hidden_folders
    spot = paths.resolve(rest, known, may=lambda place, deeper: downloads.sees(user, place), among=lambda kind: downloads.seen(user, kind),
                         there=lambda x: seeing.shows(x) if isinstance(x, Download) else x.pk not in hidden)
    if not opened(spot, user):
        raise Http404
    there = paths.canonical(spot, known)                # (each thing has its one address: asked for at another, it is sent on to it)
    if asked(request) != [unquote(part) for part in there.split('/')]:
        if request.method not in ('GET', 'HEAD'):
            raise Http404
        return there + (f'?{request.META["QUERY_STRING"]}' if request.META.get('QUERY_STRING') else ''), None
    return None, spot


@links.by_link
def downloads_page(request, rest=''):
    """Downloads at an address (rest: what follows /downloads/): a file's bare address downloads it, a folder's (with
    its slash) opens the page there. A login that may not have what is there is told there is nothing there (but for
    a file its link gives anyone: links.by_link, which sends anyone not logged in to log in, as every page does, unless
    a link gives them the file, or lets them in as a guest)."""
    user = request.user
    if not downloads.opens(user):
        return forbidden(request, 'downloads')
    known = paths.Known()
    elsewhere, spot = stands(request, user, rest, known)
    if elsewhere:
        return redirect(elsewhere)
    seeing = links.sight(user)
    if spot.file is not None:           # (what its access gives this login, which may see it: links.given)
        return links.given(request, spot.file, sees=True)
    if spot.folder is not None and not seeing.available(spot.folder) and request.method in ('GET', 'HEAD'):
        return render(request, '404.html', {'away': spot.folder.name}, status=404)          # (kept in the network, asked for from outside it: why not)
    request.spot = spot
    # (Buildings' front lists every building's files: whoever manages any building's changes them there, each in
    # its row where it may: rows.)
    manages = request.manages_files = downloads.manages(user, spot.place) if spot.place is not None else (
        spot.level in ('models', 'nomodel') and access.can(user, 'device_files', 'edit') or spot.level == 'people' and access.is_admin(user)
        or spot.level == 'buildings' and (access.is_admin(user) or bool(downloads.managed(user))))
    if request.method == 'POST':
        if not manages:
            return forbidden(request, 'downloads', change=True)
        return save_from(request, save_files, request.get_full_path(), 'downloads')
    editing = manages and access.editing(request)
    page = Page(request, spot, known, editing=editing)
    g = page.g
    level = ('file' if page.file else 'tag' if page.tag or page.tagged else 'folder' if page.folder else spot.level or spot.place.kind)
    folder_rows, rows, folders_found, found, more, sort = page.listing(page.level_files(), grouped=page.view == 'device' and level != 'device')
    shown = rows + ([page.file] if page.file else [])
    named_to = people.named_to(user)
    if named_to is not None:            # (who added a file is said by name only to a login told of them: an email login is said by its person's)
        unnamed = set(Account.objects.filter(user_id__in={f.uploader_id for f in shown if f.uploader_id}, person__isnull=False)
                      .exclude(person__in=named_to).values_list('user_id', flat=True))
        for f in shown:
            if f.uploader_id in unnamed:
                f.added_by = ''
    downloads.listed(shown, known, g)        # (each its own address, and its own level, where its name leads)
    deep = bool(g.get('q') or page.tag) and page.tree is not None
    whose = folders_said(rows) if spot.level == 'buildings' else {}           # (Buildings' front: every building's files, from any of their folders)
    # (What each file is for: a column of the list while it holds the files of more than one thing. At a model's own
    # level that is where a device of it has a file of its own: the model's are said to be for every one of them by
    # the line over them, the model itself by the heading.)
    of_model, own = page.view == 'device' and level == 'model', any(f.device_id for f in rows)
    for_column = (page.view == 'device' and level != 'device' and (own or not of_model)) or (page.view == 'people' and spot.level == 'people') or spot.level == 'buildings'
    for f in shown:                     # (where each is: under its name when the list is of several folders, a search's; in its Folder box while editing)
        f.folder_box = page.tree.said(f.folder_id) if page.tree is not None and f.folder_id else ''
        f.folder_said = ('' if page.tag and not g.get('q') and f.folder_id == (page.folder.pk if page.folder else None) else f.folder_box) if deep else whose.get(f.folder_id, '')          # (with a tag alone, one in what is open needs no place said)
        # (Each row is changed where it stands while editing, where this login may change it: on Buildings' front, a
        # building it manages; the others are only read, as they are with Edit off.)
        f.boxes = editing and (spot.level != 'buildings' or access.is_admin(user) or f.building_id in downloads.managed(user))
        f.tag_boxes = f.boxes and page.tree is not None            # (tags are changed in their own place, where it is open)
    links.described(shown, user, editing)           # (who each one's link lets in, its mark, and what this login may give it)
    links.described_folders(folder_rows + ([page.folder] if page.folder else []), user, editing, manages)          # (and so of the folders)
    for f in rows if for_column else ():            # (what each is for leads to that thing's own here, as its choice in the panel does)
        f.home = page.home_of(f)
    if page.view == 'device' and level != 'device':
        for n, f in enumerate(rows):
            if n == 0 or bool(f.device_id) != bool(rows[n - 1].device_id):
                # (said in small capitals: no name in them, which would be changed to capitals with them)
                f.group = "Each device's own" if f.device_id else 'For every device of this model' if level == 'model' else 'For every device of a model'
    # The list's columns: what each file is for (and where it is, under it), while the list holds the files of more than one thing. Files
    # carry tags in a place with folders, and are listed with them at the fronts of Buildings and Users, where they are
    # changed at their own building, person or account. Tags and notes are columns where a row drawn has any
    # (pages.columns: while editing, a box for them counts).
    cols = columns([*folder_rows, *rows], tags=lambda x: (page.tree is not None or spot.level in ('buildings', 'people')) and (bool(x.tags.all()) or (editing if isinstance(x, Folder) else x.tag_boxes)),
                   notes=lambda x: not isinstance(x, Folder) and bool(x.boxes or x.notes))
    levels, under = page.panel()
    if level not in ('file', 'tag', 'folder'):          # (a collection's front, or a place's top: its mark, where its files are public by default)
        collection = {'buildings': 'buildings', 'models': 'device', 'nomodel': 'device', 'people': 'people'}.get(spot.level) or links.OF_KIND.get(level, 'people')
        levels['head'] = {**levels['head'], 'reach': links.heading_mark(collection)}
    shared = links.holding(spot.place, page.tree, user) if editing and page.tree is not None else {}         # (renamed or moved, a folder that can be opened by its link, or holds what can be, has new links)
    for o in folder_rows:
        o.warns = links.folder_warns(o, shared.get(o.pk), page.sight.rules) if editing else ''
    here = page.folder.pk if page.folder else None
    if levels['head'].get('drops') and all(f.folder_id == here for f in rows) and all(o.parent_id == here for o in folder_rows):
        # (The heading of what is open takes what is carried onto it only where the list holds something not in it already,
        # a search's from the folders in it: elsewhere what is put down there would stay where it is.)
        levels['head'] = {k: v for k, v in levels['head'].items() if k not in ('drops', 'drop')}
    front_level = spot.level in ('buildings', 'models', 'people') or (spot.place is not None and spot.place.kind == 'general' and not page.folder)
    front = level not in ('file', 'tag', 'folder') and (front_level and not page.person_in or page.view == 'mine')        # (a collection's own front: the page is named for it alone)
    # (Adding is offered for what is open, a tag chosen there or not: what is added under a tag carries it, said in the
    # form. Not at Buildings' front or No model, which hold other places' files, nor with a file open.)
    adds = manages and spot.level not in ('buildings', 'nomodel') and level != 'file' and not (spot.level == 'people' and page.person_in)
    mine = page.view == 'mine'
    folder = page.folder
    managers = {}
    if spot.place is not None and spot.place.kind == 'building' and level == 'building' and (access.is_admin(user) or spot.place.pk in downloads.managed(user)):
        b = spot.place.thing           # (who manages the building's directory: said to the admins and to them; while email logins are off, people are not added)
        managers = {'b': b, 'managers': managers_of(b, told=access.is_admin(user)), 'shows_managers': True, 'logins_on': logins.on()}
    if folder is not None:             # (what the folder's own level says of it, and what goes with it, deleted)
        inside = page.tree.under(folder.pk)
        folder.holds = page.tree.total.get(folder.pk, 0)
        folder.folders_in = len(inside) - 1
        folder.box, folder.path, folder.link = page.tree.said(folder.parent_id) if folder.parent_id else '', page.tree.said(folder.pk), paths.folder_path(folder, known)
        folder.in_said = ' / '.join([spot.place.name, *[f.name for f in page.tree.chain(folder)[:-1]]])
        folder.contents = contents(folder.holds, folder.folders_in)          # (said alike on its level and in the question before deleting it, which is
        folder.counted = f'{folder.holds}:{folder.folders_in}:{page.mark_of(folder.pk)}'          # what is deleted with it, and the mark of it: one that has changed since is not)
        folder.says = f'{folder.name} goes with what is in it: {folder.contents}.' if folder.contents else ''
        folder.warns = links.folder_warns(folder, shared.get(folder.pk), page.sight.rules) if editing else ''
        if folder.warns:            # (its name, changed at its heading, says so too)
            levels['head'] = {**levels['head'], 'warns': folder.warns}
        levels['head'] = {**levels['head'], 'reach': folder.marked}           # (its mark under its name, where it is not as the folder it is in)
    if level != 'file' and not editing:             # (the heading's link: of what is open, a building or a tag chosen there with it; a folder's is the folder's own Copy link)
        kept = {key: g[key] for key in ('building', 'tag', 'tagged') if g.get(key)}
        # (Whose files they are: such a page opens for them and the admins alone, which the button says as it copies.)
        said = ('Only you and the admins can open it.' if page.view == 'mine' else '' if page.view != 'people'
                else 'Only the admins can open it.' if spot.place is None else 'Only they and the admins can open it.')
        levels['head'] = {**levels['head'], 'link_to': escape_uri_path(request.path) + (f'?{urlencode(kept)}' if kept else ''), 'link_folder': level == 'folder', 'link_said': said}
    response = render(request, 'inventory/downloads.html', {
        # (The list: its folders, then its files, paged as one: how many of each there are, and of both, and those drawn.)
        'folder_rows': folder_rows, 'rows': rows, 'folders_found': folders_found, 'found': found, 'listed': folders_found + found, 'drawn': folder_rows + rows,
        'more': more, 'g': g, 'collection': page.view, 'view': 'cards' if page.cards else 'list', 'level': level, 'front': front, 'page': page, 'file': page.file, 'preview': preview(request, page.file) if page.file else None,
        'place': spot.place, 'folder': folder, 'tag': page.tag, 'tagged': {'key': page.tagged, 'name': page.tagged_name()} if page.tagged else None, 'at_device': spot.place.thing if spot.place and spot.place.kind == 'device' else None,
        'at_person': spot.place.thing if spot.place and spot.place.kind == 'person' and not mine else None,
        'at_account': spot.place.thing if spot.place and spot.place.kind == 'account' and not mine and access.is_admin(user) else None,
        # (A building's directory leads to it on the map, for a login shown it there.)
        'on_the_map': spot.place.thing if spot.place and spot.place.kind == 'building' and access.can(user, 'map') and spot.place.thing.hidden in page.see else None,
        'stack': levels, 'under': under, 'under_said': said_together([r['title'] for r in under]), 'under_icon': UNDER.get(under[0]['title'], 'building') if under else '', 'filtered': bool(g.get('q')),
        'for_column': for_column, 'of_model': of_model, 'tags_column': cols['tags'], 'notes_column': cols['notes'], 'in_folders': page.tree is not None,
        'columns': 4 + for_column + cols['tags'] + cols['notes'] + bool(manages),          # (how many the list has: a line across it spans them)
        'sort': sort, 'sorts': MENUS[page.view] if front_level and page.view in MENUS else PLAIN, **downloads.told_room(user),
        'disk': downloads.disk_use() if access.is_admin(user) else None,          # (for an admin: how the disk is used, at a glance)
        'mine': mine,
        # (Add files, for what is open, Edit on or not: adding needs no Edit, which is for changing and deleting. A folder
        # is added where there are folders.)
        'adds': adds, 'adds_for': 'model' if spot.level == 'models' else 'person' if spot.level == 'people' else '',
        'adds_folder': adds and page.tree is not None and (folder is None or len(page.tree.chain(folder)) < DEPTH),          # (not ten deep already)
        'place_tags': sorted(Tag.objects.filter(spot.place.kept(), page.sight.tags_q).values_list('name', flat=True), key=natural) if (adds or editing) and page.tree is not None else [],
        'folder_paths': page.tree.every_said() if editing and page.tree is not None else [], 'tag_colors': [(key, said, TINTS[key]) for key, said in TAG_COLORS],
        'model_page': spot.place.pk if spot.place and spot.place.kind == 'model' and access.can(user, 'inventory') else None, 'sees_person_page': access.can(user, 'people'),
        # (Edit is offered on this list only to a login that may change it: a role that manages another collection is shown this one to look at.)
        'editable': manages, 'editing': editing, 'switched': manages and access.cookie(request, 'switched') == '1', **managers,
    })
    if page.file and links.guarded(page.file, seeing.rules):          # (what it shows of the file stays in the browser no longer than the file does: Back asks for it again, and for its password)
        response['Cache-Control'] = 'private, no-store'
    return response


def asked(request):
    """The parts of the address as it was asked for, each read: as the browser sent it, where the server keeps that
    (an encoded slash, %2F, is then a slash in a part, which no name has), or as Django read it."""
    raw = request.META.get('REQUEST_URI', '')
    if raw.startswith('/'):
        return [unquote(part) for part in raw.split('?', 1)[0].split('/')]
    return request.path.split('/')


def folders_said(rows):
    """{folder: where it is, in words ("Athletics / Football")} for the folders the files listed are in, of whichever
    buildings they are: read in one question, the folders of those buildings."""
    kept = {f.pk: f for f in Folder.objects.filter(building__in={r.building_id for r in rows if r.folder_id}).only('pk', 'name', 'parent')}
    said = {}
    for pk in {r.folder_id for r in rows if r.folder_id}:
        names, at, seen = [], kept.get(pk), set()
        while at is not None and at.pk not in seen:
            seen.add(at.pk)
            names.append(at.name)
            at = kept.get(at.parent_id)
        said[pk] = ' / '.join(reversed(names))
    return said


def said_together(titles):
    """The lists under the stack, named together for the button that opens them on a phone: "Folders and tags"."""
    named = [t if n == 0 else t.lower() for n, t in enumerate(titles)]
    return named[0] if len(named) == 1 else ', '.join(named[:-1]) + ' and ' + named[-1] if named else ''


# ---------- a device's files and its model's, from its panel on the map ----------
# Added and deleted at once, as a photo is: each is a change of its own, and the device's other details, and any
# form open on them, are left as they are. What comes back is what the panel lists (downloads.for_panel).

@api(part='device_files')
@require_http_methods(['POST'])
def api_files(request):
    """Files put on a device (the device as "device", the files as "file"): its own, or with "for" as "model", for
    every device of its model."""
    device = get_object_or_404(Device.objects.filter(access.gear(access.visible_to(request.user))).select_related('product'), pk=number(request.POST, 'device') or 0)
    uploads = request.FILES.getlist('file')
    downloads.room_left(request)
    if not uploads:
        raise ValidationError('Choose a file.')
    every = request.POST.get('for') == 'model'
    if every and not device.product_id:
        raise ValidationError(f'"{device.name}" has no model, so its files can only be its own.')
    downloads.check_room(request.user, uploads)
    made = [downloads.take(upload, request.user, **({'product': device.product} if every else {'device': device})) for upload in uploads]
    security.changes.info('%s added %s %s: %s', request.user.username, count(len(made), 'file'),
                          f'for every {device.product.label}' if every else f'to the device "{device.name}"', ', '.join(f.filename for f in made))
    return JsonResponse(downloads.for_panel(device, request.user), status=201)


@api(part='device_files')
@require_http_methods(['DELETE'])
def api_file(request, pk):
    """A device's own file, or one for every device of a model, deleted from a device's panel (that device as
    "device" in the address: what it now lists is sent back)."""
    see = access.visible_to(request.user)
    f = get_object_or_404(downloads.of_gear(see).filter(links.sight(request.user).files_q).select_related('device', 'product'), pk=pk)          # (an admins-only one is not there for any but an admin)
    f.delete()
    if f.device_id:
        security.changes.info('%s deleted the file "%s" from the device "%s"', request.user.username, f.filename, f.device.name)
    else:
        security.changes.info('%s deleted the file "%s" for every %s', request.user.username, f.filename, f.product.label)
    shown = Device.objects.filter(access.gear(see)).filter(pk=number(request.GET, 'device') or 0).first() or f.device
    return JsonResponse(downloads.for_panel(shown, request.user) if shown else {'files': [], 'model_files': []})


# ---------- people and local accounts, found as a box is typed in (names.js: input[data-finds]) ----------

FOUND = 6               # how many such a box lists at once (under the box, in most windows): the others are found by typing more


def finding(request, them, accounts, told):
    """What a box that finds people and local accounts as it is typed in is sent: those of them (people; None: none) and
    of accounts (local accounts) whose name has every word typed, the ones a word of whose name begins so first, FOUND at
    a time, with how many more there are; each as told says it (told(people, accounts), those to list of each by id, gives
    {key: as_found}). has: those the page holds already (p12, a3), left out. A district has thousands of people: they are
    asked for as the box is typed, never carried by the page."""
    typed = ' '.join(request.GET.get('q', '').split())[:80].casefold()
    words, has = typed.split(), set(request.GET.get('has', '').split(','))
    if not words:
        return JsonResponse({'found': [], 'more': 0})
    named = lambda name: all(w in name.casefold() for w in words)
    found = [(f'{first} {last}'.strip(), (natural(last), natural(first)), 'p', pk) for pk, first, last in them.values_list('pk', 'first_name', 'last_name')] if them is not None else []
    found += [(name, (natural(name),), 'a', pk) for pk, name in accounts.values_list('pk', 'username')]
    found = [f for f in found if f'{f[2]}{f[3]}' not in has and named(f[0])]
    found.sort(key=lambda f: (not any(part.casefold().startswith(words[0]) for part in f[0].split()), f[1]))
    shown = found[:FOUND]
    said = told(Person.objects.in_bulk([pk for _, _, kind, pk in shown if kind == 'p']), get_user_model().objects.in_bulk([pk for _, _, kind, pk in shown if kind == 'a']))
    listed = [said[f'{kind}{pk}'] for _, _, kind, pk in shown]
    photos = access.can(request.user, 'people')                    # (People's photos go with People: access.may_be_sent. Without, initials)
    return JsonResponse({'found': [{k: v if k != 'photo' or photos else '' for k, v in t.items() if k != 'thing'} for t in listed], 'more': len(found) - len(shown)})


@api(reads=access.is_admin)
@require_http_methods(['GET'])
def api_managers(request):
    """Who an admin could add to a building's managers, as Add a manager is typed in (finding): anyone in People while
    email logins are on, and the local accounts; never an admin, nor a login given the Guest preset (anyone can be the guest). Each as its chip will say it (as_manager)."""
    on = logins.on()
    them = people.shown_to(request.user).exclude(Q(login__user__is_staff=True) | Q(login__role__settings=True) | Q(login__role__key=access.GUEST)) if on else None

    def told(persons, accounts):
        held = logins_of(persons.values())
        return {**{f'p{pk}': as_manager(p, held.get(pk), on) for pk, p in persons.items()}, **{f'a{pk}': as_manager(a) for pk, a in accounts.items()}}
    return finding(request, them, paths.local_accounts().exclude(Q(is_staff=True) | Q(account__role__settings=True) | Q(account__role__key=access.GUEST)), told)


@api(reads=access.is_admin)
@require_http_methods(['GET'])
def api_whose(request):
    """Whom files are added for at Users' front, as its Whose box is typed in (finding): anyone in People this admin is
    shown, and any local account; each by their job title, or as a local account."""
    return finding(request, people.shown_to(request.user), paths.local_accounts(), lambda persons, accounts: {
        **{f'p{pk}': as_found(p, p.role) for pk, p in persons.items()}, **{f'a{pk}': as_found(a, 'Local account') for pk, a in accounts.items()}})
