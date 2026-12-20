"""A file's link and who it lets in (its access): one rule for every page that hands out a file, what someone who is not
logged in is given at a file's address, and the mark that says it.

A file's address (paths.py) is its link: pasted in an email, it downloads the file for whoever the file's access lets
in, for as long as the access stays as it is (there is no time limit). An access is one of

    public      anyone with the link
    password    anyone with the link and its password, which everyone is asked for, admins too; a right one holds for
                that file (or folder, and what is in it) in that browser a short while (a signed cookie, GRANT)
    signed      the logins that may see the file in the app (downloads.shown)
    admins      the admins alone

and any of them may be kept in the network: then the file is downloaded only from inside it, by everyone, logged in
or not, admins too (a device's configuration, which can hold passwords, never leaves the building's network). Inside
the network is a private address, a link-local one, or the machine itself (inside), as the app believes the address a
request comes from (behind a proxy, only the word of the one entered on the Server page, and none at all where another
proxy's headers came: config/web.py). An address of a public range is outside, whatever network the machine is on.

A file or a folder has an access of its own, or none (''), and then follows the nearest folder up with one, or else its
collection's default, live; and so with being kept in the network (inside: None follows), each on its own (Rules).
General, Buildings, Devices & models and everyone's own files (My files, and Users) each have their defaults on
Settings → Users & permissions (the hosting file): a copy starts with General and Buildings public, the others signed
in, and none kept in the network. While the hosting file cannot be read, no file is public by default.

An admins-only file is not there at all but for an admin (Sight), as a device's files are not for a login without
Devices & models: not listed, counted, found, nor opened at its address, which answers as for a file that is not
there; and so is an admins-only folder, with everything in it. One kept in the network is listed for everyone it is
for, but from outside the network it is shown as not available there, without its download, and its address says
why. One with a password is there for everyone it is for, with its mark: it is downloaded with the password.

Who gives a file or a folder an access of its own (offered): an admin, any; whoever manages its place
(downloads.manages: a building's managers, a login that manages General or Devices & models, the owner of My files),
public, password or signed in, never admins only (nor its default, where that is admins only), and nothing at all to
one that is admins only. The guest, whom anyone can be, none. In My files the owner shares a file or a folder that
only logins have in one step (share): made public, its link copied by the page.

Someone not logged in is given a file only by its exact address, and only one that is public or has a password (kept
in the network, only from inside it); a folder's address gives them, where the folder is so, a bare page of what it
shares (shared); for anything else under /downloads/ they are sent to the login page, as from any other page, so
that nothing tells them what is there. Which file or folder an address is, is asked of those alone, by the name it
ends in: the same question whatever else is kept, and however it stands. A login that may not see a file in the app is
an outsider to it too (the guest, unless its permissions give it the file): a file or a folder that anyone with its
link may open, it is given so.

The guest and Downloads. Anyone can be the guest, so of the files it is shown what anyone may look through, and never
what is for people signed in (Sight): the folders that are public, by their own say, a folder's over them or their
collection's default, as every folder over them is (Rules.looked_through), and in those, and at the top of a place,
the files that are public or ask a password of their own; from outside the network, none of it that is kept there. A
folder that asks a password, and whatever is in a folder that is not public, are for whoever has their links, as
before. And where guests are let in and have Downloads (browsed), someone not logged in who follows the address of a
page of Downloads that a guest has (a folder's, a collection's; a file's own page is its folder's, with the file's
name) is let in as the guest, as the login page's button lets them in, and has that page as any guest has it
(as_guest): a folder's link is its address. A file's own address downloads it as before, guest access or none.
"""
import hashlib
import ipaddress
import json
import math
import threading
import time
from functools import cached_property, wraps
from urllib.parse import unquote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.http import require_POST

from config import hosting, web

from . import access, downloads, paths, previews, security
from .models import Download, Folder, Place, same
from .pages import AskFirst

GRANT = 10 * 60                 # seconds a right password holds for that file (or folder) in that browser
PLAYS = 4 * 60 * 60             # seconds it holds for a video or a recording opened with it: asked for a part at a time, for as long as it plays
SLOWEST = 60                    # seconds: the longest a password, slowed, makes the next try wait (tried)
HOUR = 60 * 60                  # seconds without a wrong password after which its are counted afresh (tried)
HOLD = 10                       # seconds, at the most, that a try waits for those being checked before it (tried)
FROM_ONE_ADDRESS = 15           # times a login's tries (throttle_tries): what one address may get wrong at files' passwords, all files together, 120 as a copy starts: classes behind one school's router, mistyping at once (tried)
LEAST = 8                       # the fewest characters a file's password has: it stands alone, with no login name before it
SALT = 'geneseeer.file-password'

SAID = {'public': 'Public', 'password': 'Password', 'signed': 'Signed in', 'admins': 'Admins only'}
ICONS = {'public': 'net', 'password': 'lock', 'signed': 'user', 'admins': 'shield'}
OPEN = ('public', 'password')           # what anyone with the link may open: the files an outsider can be given
AWAY = 'Available inside the network only.'          # what is said of one kept in the network, to a login outside it (Sight.available)
# The private ranges, the machine itself (loopback) and the links of one network (link-local): inside the network.
NETWORKS = [ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8', '169.254.0.0/16', '::1/128', 'fc00::/7', 'fe80::/10')]

# The collections, by the keys of their defaults in the hosting file; each kind of place (paths.tie_of) is in one.
COLLECTIONS = {'general': ('access_general', 'inside_general'), 'buildings': ('access_buildings', 'inside_buildings'),
               'device': ('access_gear', 'inside_gear'), 'people': ('access_own', 'inside_own')}
OF_KIND = {'general': 'general', 'building': 'buildings', 'model': 'device', 'device': 'device', 'person': 'people', 'account': 'people'}
COLLECTION_SAID = {'general': 'General', 'buildings': 'Buildings', 'device': 'Devices & models', 'people': "users' own files"}
# Each collection as File access names it (Settings → Users & permissions), and the word about it under its name there.
COLLECTION_ROWS = {'general': ('General', 'Apps, installers, licenses, OS images.'), 'buildings': ('Buildings', "Each building's own: its forms, its schedules."),
                   'device': ('Devices & models', "A model's, for every device of it, and each device's own, such as its configuration."),
                   'people': ("Users' own files", "Everyone's own, in My files.")}


def files_of(collection):
    """As a filter: the files of a collection, by what each is tied to, in the order paths.tie_of reads it."""
    alone = dict(device=None, person=None, account=None)
    return {'general': Q(building=None, product=None, **alone), 'buildings': Q(**alone) & ~Q(building=None),
            'device': ~Q(device=None) | (Q(building=None, **alone) & ~Q(product=None)), 'people': Q(device=None) & (~Q(person=None) | ~Q(account=None))}[collection]


def defaults():
    """Each collection's defaults, {collection: (access, kept in the network)}, as the hosting file has them; while that
    cannot be read (hosting.broken), none public."""
    saved = hosting.load()
    found = {collection: (saved[at], saved[inside]) for collection, (at, inside) in COLLECTIONS.items()}
    return {collection: ('signed' if at == 'public' else at, inside) for collection, (at, inside) in found.items()} if hosting.broken() else found


def collection_of(x):
    """The collection a file or a folder is in."""
    return OF_KIND[paths.tie_of(x)[0]]


def known(at):
    """An access as this version reads it: one it does not know is the admins' alone."""
    return at if at in SAID else 'admins'


class Rules:
    """What decides who each link lets in, read once for a page: each collection's defaults (d), and each folder's own
    say, which every file and folder in it follows where it has none of its own, the nearest folder up first; but an
    admins-only folder closes everything in it, whatever its own say: all of it is admins only, by its link too. That
    takes from everyone but the admins, and never from them: a password in it (its own, or a folder's in it) is asked
    of them all the same, as it would be were the folder open.
    folders: {folder: (access, the folder whose password it is, kept in the network)}, each as the folder stands by its
    own say or the nearest one's up (None where no folder up says it: its collection's then)."""

    def __init__(self, d=None):
        self.d = d or defaults()

    @cached_property
    def rows(self):
        """{folder: (the folder it is in, its own access, its own say of the network, the collection it is in)}, every
        folder, in one question."""
        return {pk: (parent, at, inside, 'people' if person or account else 'buildings' if building else 'general')
                for pk, parent, at, inside, person, account, building in Folder.objects.values_list('pk', 'parent_id', 'access', 'inside', 'person_id', 'account_id', 'building_id')}

    @cached_property
    def folders(self):
        rows, found = self.rows, {}
        for pk in rows:
            chain, at = [], pk
            while at in rows and at not in found and at not in chain:          # (up to one already known, or the top: a folder in itself, made by hand, ends)
                chain.append(at)
                at = rows[at][0]
            above = found.get(at, (None, None, None))
            for x in reversed(chain):
                _, own, inside, _ = rows[x]
                reach = 'admins' if above[0] == 'admins' else known(own) if own else above[0]
                holder = (x if own == 'password' else None) if own else above[1]
                above = found[x] = (reach, holder, inside if inside is not None else above[2])
        return found

    def looked_through(self, here):
        """The folders anyone may look through, as the guest does (Sight): public, by its own say, the nearest folder's
        up with one, or its collection's default, and so is every folder over it; asked from outside the network (here:
        from inside it), none of them kept in it. One that asks a password is not among them, nor is anything in a
        folder that is not: those are opened by their links alone (linked)."""
        rows, found = self.rows, {}
        for pk in rows:
            chain, at = [], pk
            while at in rows and at not in found and at not in chain:
                chain.append(at)
                at = rows[at][0]
            above = at is None or found.get(at, False)           # (the top of a place, or a folder already known; a folder in itself, made by hand, is none)
            for x in reversed(chain):
                reach, _, kept = self.folders[x]
                default = self.d[rows[x][3]]
                above = found[x] = above and (reach or default[0]) == 'public' and (here or not (default[1] if kept is None else kept))
        return frozenset(pk for pk, public in found.items() if public)

    def of(self, x):
        """How a file or a folder stands: (access, kept in the network, whose password it asks: ('file', pk), ('folder',
        pk), or None): by its own say, the folder it is in (a folder's own is among its standing), or its collection's.
        In an admins-only folder: admins only, asking them the password, if any, they would meet were it open."""
        file = isinstance(x, Download)
        folder = x.folder_id if file else x.pk
        above, default = self.folders.get(folder, (None, None, None)) if folder else (None, None, None), self.d[collection_of(x)]
        if not file and x.pk not in self.folders:          # (a folder made since the folders were read: its own say, over the one it is in)
            up = self.folders.get(x.parent_id, (None, None, None)) if x.parent_id else (None, None, None)
            above = ('admins' if up[0] == 'admins' else known(x.access) if x.access else up[0], (x.pk if x.access == 'password' else None) if x.access else up[1],
                     x.inside if x.inside is not None else up[2])
        if file and x.access:
            at, holder = known(x.access), ('file', x.pk) if x.access == 'password' else None
        elif above[0]:
            at, holder = above[0], ('folder', above[1]) if above[1] else None
        else:
            at, holder = default[0], None
        if file and above[0] == 'admins':
            at = 'admins'
        return at, x.inside if file and x.inside is not None else above[2] if above[2] is not None else default[1], holder

    def closed(self, folder):
        """Whether a folder (its id; None: the top of a place) is admins only, by its own say or a folder's over it:
        then so is everything in it, whatever its own say."""
        return bool(folder) and self.folders.get(folder, (None,))[0] == 'admins'

    def asks_there(self, folder):
        """Whether a file with no say of its own in a folder (its id) would be admins only and ask them a password: in
        an admins-only folder, in one with a password there (asks_admins)."""
        above = self.folders.get(folder, (None, None, None)) if folder else (None, None, None)
        return above[0] == 'admins' and above[1] is not None

    def there(self, folder, collection):
        """How a file with no say of its own would stand in a folder (None: at the top of its place): (access, kept)."""
        above = self.folders.get(folder, (None, None, None)) if folder else (None, None, None)
        default = self.d[collection]
        return (above[0] or default[0], above[2] if above[2] is not None else default[1])

    def reach_q(self, at):
        """As a filter: the files whose link lets in what this access does, of their own, by a folder's, or by their
        collection's default."""
        following = Q(pk__in=[])
        for collection, (found, _) in self.d.items():
            if found == at:
                following |= files_of(collection)
        own = Q(access=at) if at != 'admins' else ~Q(access__in=['', *(a for a in SAID if a != 'admins')])
        saying = [pk for pk, (reach, _, _) in self.folders.items() if reach]
        found = own | Q(access='') & (Q(folder__in=[pk for pk in saying if self.folders[pk][0] == at]) | ~Q(folder__in=saying) & following)
        closed = Q(folder__in=[pk for pk in saying if self.folders[pk][0] == 'admins'])         # (in an admins-only folder, whatever its own say)
        return (found | closed) if at == 'admins' else (found & ~closed)

    def open_q(self):
        return self.reach_q('public') | self.reach_q('password')

    def anywhere_q(self):
        """As a filter: the files not kept in the network, by their own say, a folder's, or their collection's."""
        following = Q(pk__in=[])
        for collection, (_, inside) in self.d.items():
            if not inside:
                following |= files_of(collection)
        saying = [pk for pk, (_, _, inside) in self.folders.items() if inside is not None]
        return Q(inside=False) | Q(inside=None) & (Q(folder__in=[pk for pk in saying if not self.folders[pk][2]]) | ~Q(folder__in=saying) & following)


def inside(request):
    """Whether a request comes from inside the network this copy is on: a private address, a link-local one, or the
    machine itself. The address is the one the app believes (security.address); one whose visitor is not known
    (config/web.py: a proxy that did not say whose it is, or a proxy's headers from one not entered) is not inside."""
    if request.META.get('geneseeer.unnamed'):
        return False
    try:
        at = ipaddress.ip_address(security.address(request).split('%')[0])
    except ValueError:
        return False
    at = at.ipv4_mapped or at if at.version == 6 else at
    return any(at.version == net.version and at in net for net in NETWORKS)


class Where:
    """Where each request comes from, said on its login (inside the network or not), and the cookies it brings (the
    passwords given here lately: granted), for what the access rules let it take (sight): a file kept in the network is
    taken only from inside it. A login whose request was not so marked is taken to be outside, with no password given: it can
    then take less."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.user._inside, request.user._brings = inside(request), request.COOKIES
        return self.get_response(request)


class Sight:
    """What the access rules show a login of the files and their folders, and what they let it take, from where it is
    (inside: the network). An admins-only file is not there at all but for an admin, as a device's files are not for a
    login without Devices & models: not listed, counted, found nor opened; and so is an admins-only folder, with
    everything in it. One kept in the network is there for everyone it is for, but from outside the network it cannot
    be taken: it is shown as not available there (available), and its address says why.
    The guest is whoever asks to be one, and is shown what anyone may look through and no more (guest: the guest login
    itself, not an account given its permissions, which someone signed in as): the folders that are public all the way
    up (Rules.looked_through), and the files in those, or at the top of a place, that are public or ask a password of
    their own; from outside the network, none of it that is kept there, which is nothing to anyone outside it."""

    def __init__(self, user, inside, cookies=None, rules=None):
        self.rules, self.admin, self.inside, self.cookies, self.asked = rules or Rules(), access.is_admin(user), inside, cookies or {}, {}
        self.guest = access.is_guest(user)

    def asks(self, x):
        """The file or the folder whose password stands between this browser and what is in a file, not given here lately;
        None where there is none, or it was. (Everyone is asked it, an admin too.)"""
        holder = self.rules.of(x)[2]
        if not holder:
            return None
        if holder not in self.asked:
            kind, pk = holder                   # (its own password, as each file of a list may have: what holds it is at hand, and not looked up once a row)
            over = x if pk == x.pk and isinstance(x, Download if kind == 'file' else Folder) else holding_password(holder)
            self.asked[holder] = None if given_lately(self.cookies, over) else over
        return self.asked[holder]

    @cached_property
    def hidden_folders(self):
        """The folders that are not there for this login: an admins-only one, of its own say or a folder's over it, and
        so every folder in it, whatever its own say (Rules). For the guest: every folder but those anyone may look
        through."""
        if self.admin:
            return frozenset()
        if self.guest:
            return frozenset(self.rules.rows) - self.rules.looked_through(self.inside)
        return frozenset(pk for pk, (at, _, _) in self.rules.folders.items() if at == 'admins')

    @cached_property
    def files_q(self):
        """As a filter: the files that are there for this login, as far as their access goes."""
        if self.admin:
            return Q()
        if self.guest:
            found = self.rules.open_q() & ~Q(folder__in=self.hidden_folders)
            return found if self.inside else found & self.rules.anywhere_q()
        return self.rules.reach_q('public') | self.rules.reach_q('password') | self.rules.reach_q('signed')

    @cached_property
    def tags_q(self):
        """As a filter of tags: those a file or a folder there for this login carries. One carried only by what is not
        there for it is, to it, no tag: not offered while tags are typed, not chosen by its number, not named."""
        if self.admin:
            return Q()
        return Q(Exists(Download.objects.filter(self.files_q, tags=OuterRef('pk')))) | Q(Exists(Folder.objects.filter(tags=OuterRef('pk')).exclude(pk__in=self.hidden_folders)))

    def shows(self, x):
        """Whether a file or a folder in hand is there for this login (as far as its access goes)."""
        if not self.guest:
            return self.admin or self.rules.of(x)[0] != 'admins'
        if isinstance(x, Folder):
            return x.pk in self.rules.rows and x.pk not in self.hidden_folders
        at, kept, _ = self.rules.of(x)
        return at in OPEN and (self.inside or not kept) and x.folder_id not in self.hidden_folders

    def available(self, x):
        """Whether a file or a folder this login is shown can be taken from where it is: one kept in the network, only
        from inside it."""
        return self.inside or not self.rules.of(x)[1]

    def gives(self, x):
        return self.shows(x) and self.available(x)


def sight(user):
    """What the access rules show this login and let it take (Sight), worked out once for its request, from where the
    request comes (Where)."""
    try:
        return user._sight
    except AttributeError:
        pass
    user._sight = Sight(user, getattr(user, '_inside', False), getattr(user, '_brings', None))
    return user._sight


def seen_anew(user):
    """What the rules show a login worked out again: its request has changed who some link lets in."""
    try:
        del user._sight
    except AttributeError:
        pass


# ---------- who may give a file or a folder which access ----------

def called(x):
    return x.filename if isinstance(x, Download) else x.name


def offered(user, x, rules, manages):
    """The accesses this login may give a file or a folder, as its box offers them: [(value, what it is called, whether
    it opens it to anyone with its link)], Default first ('', "Default (Public)": as the folder it is in stands, or its
    collection's default), but to a login that is no admin where that is admins only; None where it may give none.
    manages: whether the login manages its place (downloads.manages, as the page found it)."""
    if not manages:
        return None
    if not access.is_admin(user) and rules.of(x)[0] == 'admins':
        return None
    above = x.folder_id if isinstance(x, Download) else x.parent_id
    default = rules.there(above, collection_of(x))[0]
    if rules.closed(above):         # (in an admins-only folder only a password adds anything, asked of admins; an own say it has kept in the box, to be seen and let go of)
        follows = mark(default, False, rules.asks_there(above))['said']
        return [(at, f'Default ({follows})' if at == '' else SAID[at], False) for at in ['', 'public', 'password', 'signed', 'admins'] if at in ('', 'password', 'admins') or at == x.access]
    every = (['', 'public', 'password', 'signed', 'admins'] if access.is_admin(user)
             else ['public', 'password', 'signed'] if default == 'admins' else ['', 'public', 'password', 'signed'])         # (Default is admins only there: the admins' to give)
    return [(at, f'Default ({SAID[default]})' if at == '' else SAID[at], (at or default) in OPEN) for at in every]


def why_not(user, x, at, rules):
    """Why this login may not give a file or a folder this access, for the page to say."""
    if access.is_admin(user) and rules.closed(x.folder_id if isinstance(x, Download) else x.parent_id):
        return f'"{called(x)}" is in an admins-only folder: everything in it is admins only, whatever its own access.'
    if rules.of(x)[0] == 'admins':
        return f'Only an admin can change who can download "{called(x)}": it is admins only.'
    if at == '':
        return f'Only an admin can make "{called(x)}" follow its default: it is admins only.'
    return f'Only an admin can make "{called(x)}" admins only.'


def take(request, x, done, rules):
    """A file's or a folder's access as its row or its own level sent it: its box (f12-access, a folder's o12-access), a
    password of its own with Password (f12-password), and whether it is kept in the network (f12-inside: its own say,
    whatever its access); what this login may give it (offered: the page checked it manages the place), saved. Default
    lets go of both its own access and its own say of the network, unless that is sent too. A password is kept hashed,
    never written down or said; a new one ends what the last one granted. Said in done['access']."""
    post, p = request.POST, f'{"f" if isinstance(x, Download) else "o"}{x.pk}-'
    if p + 'access' not in post and p + 'inside' not in post and not post.get(p + 'password'):
        return
    at = post.get(p + 'access', x.access)
    typed = post.get(p + 'password', '') if at == 'password' else ''
    # (Default lets go of its own say of the network too, but from outside a thing kept in it, which keeps it there:
    # from outside, nothing is let out of the network, and the box saying so is not offered, _access.html.)
    lets_go = at == '' and at != x.access and (inside(request) or not rules.of(x)[1])
    inside_now = bool(post[p + 'inside']) if p + 'inside' in post else None if lets_go else x.inside
    if (at, inside_now) == (x.access, x.inside) and not typed:
        return                                      # (as it was: a password box left empty keeps the password there is)
    if at not in {value for value, *_ in offered(request.user, x, rules, True) or ()}:
        raise ValidationError(why_not(request.user, x, at, rules) if at in ('', *SAID) else f'Choose who can download "{called(x)}" from the list.')
    if at == 'password' and not typed and not (x.access == 'password' and x.password):
        raise ValidationError(f'Type a password for "{called(x)}", or choose another access.')
    if typed and len(typed) < LEAST:
        raise ValidationError(f'The password for "{called(x)}" is too short: a {word(x)}\'s password needs at least {LEAST} characters.')
    above = x.folder_id if isinstance(x, Download) else x.parent_id
    if rules.of(x)[1] and not (inside_now if inside_now is not None else rules.there(above, collection_of(x))[1]):
        let_out(request, called(x))
    was = (x.access, x.inside)
    x.access, x.inside = at, inside_now
    x.password = make_password(typed) if typed else x.password if at == 'password' else ''
    type(x).objects.filter(pk=x.pk).update(access=x.access, inside=x.inside, password=x.password)
    if isinstance(x, Folder):
        rules.__dict__.pop('folders', None)
        rules.__dict__.pop('rows', None)
    name = called(x) if isinstance(x, Download) else f'the folder {x.name}'
    if at != was[0]:
        done['access'].append(f'{name}: {mark_said(x, rules) if at else f"Default ({mark_said(x, rules)})"}')
    elif inside_now != was[1]:
        done['access'].append(f'{name}: {"in the network only" if inside_now else "from anywhere"}')
    else:
        done['access'].append(f'{name}: a new password')
    seen_anew(request.user)


def let_out(request, name):
    """Refused, from outside the network: what is kept in it is let out of it only from inside, so that nothing kept
    there leaves by a browser outside, whoever is logged in."""
    if not inside(request):
        raise ValidationError(f'"{name}" is in the network only: it can be let out of the network only from inside it. Nothing was changed.')


def said_of(changed):
    """What a save says of the accesses it changed, for the page and for the activity log."""
    return f'Changed who can download {"; ".join(changed[:6])}{f" and {len(changed) - 6} more" if len(changed) > 6 else ""}.'


# ---------- the mark, and what a page says of a file or a folder ----------

def asks_admins(standing):
    """Whether a file or a folder standing so (Rules.of) is admins only and asks them a password all the same: in an
    admins-only folder, with a password of its own or a folder's in it."""
    at, _, holder = standing
    return at == 'admins' and holder is not None


def mark_said(x, rules):
    """What the mark of a file or a folder says: "Public", "Public · in the network", "Signed in · in the network"."""
    standing = rules.of(x)
    return mark(*standing[:2], asks_admins(standing))['said']


def does(at, kept, asks=False):
    """What a link does, said as Copy link says it (asks: asks_admins)."""
    anyone = 'Anyone in the network' if kept else 'Anyone'
    there = ', from inside the network' if kept else ''
    return {'public': f'{anyone} with the link can download it.', 'password': f'{anyone} with the link and its password can download it.',
            'signed': f'People signed in who can see it can download it{there}.', 'admins': f'Only admins can download it{there}{", with its password" if asks else ""}.'}[at]


def mark(at, kept=False, asks=False):
    """The one mark of who a link lets in (_reach.html): an icon and a short word, the open ones in the main color, and
    "· in the network" after one kept there; admins only and asking them a password all the same (asks: asks_admins),
    the lock, and "· password"."""
    return {'said': SAID[at] + (' · password' if asks else '') + (' · in the network' if kept else ''), 'icon': 'lock' if asks else ICONS[at], 'open': at in OPEN,
            'does': does(at, kept, asks)}


# The mark of one kept in the network, where it is listed to a login outside the network: not available there.
AWAY_MARK = {'said': 'In the network only', 'icon': 'ban', 'open': False, 'away': True, 'does': AWAY}


def shares(folder, rules):
    """Whether a folder's own address gives someone not logged in a page of what it shares (shared): where it is made
    public, or given a password, itself or by a folder over it; not where it only follows its collection's default,
    which is for its files, each by its own link."""
    return rules.folders.get(folder.pk, (None,))[0] in OPEN


def opens(at, kept, shared, asks=False, guests=None):
    """What a folder's link does, said as Copy link says it (shared: whether it is a page of what it shares; guests:
    whether someone not logged in is let into it as the guest, and then whether only from inside the network; None:
    not at all, guests_at). Public by its collection's default and no more, where guests are not let in, it is its
    files that are public, each by its own link, and that is said first: the mark over it says Public."""
    if guests is not None:
        return f'{"Anyone in the network" if guests else "Anyone"} with the link can open this folder and download what is public in it.'
    if at in OPEN and not shared:
        return (f'Its files are public by their links{", inside the network" if kept else ""}. '
                f'The folder itself opens for people signed in who can see it{", from inside the network" if kept else ""}.')
    return does(at, kept, asks).replace('download it', 'open it')


def heading_mark(collection):
    """The mark at the heading of a collection's front or of a place's top, where its default is other than signed in
    from anywhere (which needs no mark): its files follow it, unless one has an access of its own."""
    at, kept = Rules().d[collection]
    return mark(at, kept) if (at, kept) != ('signed', False) else None


def followed(x, rules):
    """What a file or a folder with no access of its own follows, said under its mark: a folder's, or its collection's."""
    folder = x.folder_id if isinstance(x, Download) else x.parent_id
    return 'As the folder it is in.' if folder and rules.folders.get(folder, (None,))[0] else f'The default for {COLLECTION_SAID[collection_of(x)]}.'


def described(files, user, editing=False):
    """The files a page shows (those this login is shown: Sight), each with what it says of its link: reach (its access)
    and its mark; marked, the mark a list shows by its name, where it is not what the folder it is in stands for (one
    that follows shows none), or, for one kept in the network listed to a login outside it, that it is not available
    there (AWAY_MARK); available and gives (whether this login can take it from where it is); asks (the file or the folder
    whose password it waits for: Sight.asks), take (the address its Download leads to) and thumb (its picture's, where it is
    one that may be shown); own_reach (an access of its own); default_said, what it follows; reach_choices (what this login may give it, with Edit on, where the page
    lets it change the file: f.boxes) and inside_now; shares (the owner's Share, in My files: one of their own that is
    signed in, which they may make public); and warns (what renaming or moving it does to its link, said before Save:
    one anyone with the link may open)."""
    seeing = sight(user)
    rules = seeing.rules
    for f in files:
        standing = rules.of(f)
        f.reach, kept, _ = standing
        asks = asks_admins(standing)
        f.mark, f.own_reach, f.inside_now = mark(f.reach, kept, asks), f.access in SAID, kept
        f.available = f.gives = seeing.gives(f)
        f.asks = seeing.asks(f)
        f.take, f.thumb = taken(f), thumb(f, seeing)
        f.marked = AWAY_MARK if not f.available else f.mark if (f.reach, kept, asks) != (*rules.there(f.folder_id, collection_of(f)), rules.asks_there(f.folder_id)) else None
        f.default_said = followed(f, rules)
        choices = offered(user, f, rules, True) if paths.tie_of(f)[0] in ('person', 'account') and downloads.mine(user, f.place) else None
        f.shares = f.reach == 'signed' and bool(choices)
        f.reach_choices = offered(user, f, rules, getattr(f, 'boxes', False)) if editing else None
        f.warns = (f'{f.filename} can be downloaded by its link: renamed or moved, it has a new link, and the old one stops working.'
                   if f.reach in OPEN else '')
    return files


def taken(f):
    """Where a file's Download leads: to its address (url), to be saved whatever it is; or, while its password is still to
    be given (asks), to its level in Downloads (page), where that is asked. The link is not marked as a download
    in the page: should a page come in the file's place after all (the login has run out, or the password was given too
    long ago), the browser shows it, where it would save a marked one's under the file's name."""
    return f.page if f.asks else f'{f.url}?as=save'


def thumb(f, seeing):
    """The address of the small picture that stands in the place of a file's mark (_filemark.html; f.url, its own
    address), where it is a picture and may be shown to this login here and now: its password, if it has one, given lately; ''."""
    return f'{f.url}?as=thumb&v={f.sha256[:8]}' if previews.pictured(f) and seeing.gives(f) and not seeing.asks(f) else ''


def described_folders(folders, user, editing=False, manages=False):
    """The folders a page shows, as described says of files: reach and mark, marked (where it is not what the folder it
    is in stands for, nor shares as it does: a folder made public in General, whose files are public by default, is;
    for one kept in the network, to a login outside it, AWAY_MARK), available (one so is listed and not opened),
    own_reach, default_said, reach_choices (with Edit on, where this login manages them), inside_now, shares (in My
    files: one of the owner's own that is signed in)."""
    seeing = sight(user)
    rules = seeing.rules
    guests = guests_at(folders, rules)
    for o in folders:
        standing = rules.of(o)
        o.reach, kept, _ = standing
        asks = asks_admins(standing)
        o.mark = {**mark(o.reach, kept, asks), 'does': opens(o.reach, kept, shares(o, rules), asks, guests.get(o.pk))}         # (a folder is opened: its files are downloaded)
        o.own_reach, o.inside_now = o.access in SAID, kept
        o.available = seeing.available(o)
        above = (*rules.there(o.parent_id, collection_of(o)), o.parent_id is not None and shares(Folder(pk=o.parent_id), rules), rules.asks_there(o.parent_id))
        o.marked = AWAY_MARK if not o.available else o.mark if (o.reach, kept, shares(o, rules), asks) != above else None          # (one made public itself is marked: its page is anyone's)
        o.default_said = followed(o, rules)
        o.reach_choices = offered(user, o, rules, manages) if editing else None
        o.shares = o.reach == 'signed' and paths.tie_of(o)[0] in ('person', 'account') and downloads.mine(user, o.place) and bool(offered(user, o, rules, True))
    return folders


def holding(place, tree, user):
    """{folder: (how many of the files in it, however deep, can be downloaded by their links; how many of the folders in
    it can be opened by theirs)} for a place's folders (tree: downloads_page.Tree, of those this login has): what
    renaming or moving each changes, of what it has (Sight)."""
    seeing = sight(user)
    rules = seeing.rules
    counted = {}
    files = Download.objects.filter(place.files(), rules.open_q()).filter(seeing.files_q).exclude(folder=None).values_list('folder_id', flat=True)
    folders = [o.parent_id for o in tree.folders.values() if rules.folders.get(o.pk, (None,))[0] in OPEN and o.parent_id]
    for n, ats in ((0, files), (1, folders)):
        for folder in ats:
            at, seen = folder, set()
            while at in tree.folders and at not in seen:
                seen.add(at)
                held = counted.setdefault(at, [0, 0])
                held[n] += 1
                at = tree.folders[at].parent_id
    return counted


def folder_warns(folder, held, rules):
    """What renaming or moving a folder does to links, said before Save: its own, where it can be opened by its link
    (shares), and those of what is in it that can be (holding: how many files, how many folders)."""
    files, folders = held or (0, 0)
    own = shares(folder, rules)
    n = own + files + folders
    if not n:
        return ''
    inner = ' and '.join(filter(None, [f'{files} file{"" if files == 1 else "s"}' if files else '', f'{folders} folder{"" if folders == 1 else "s"}' if folders else '']))
    by = f'{"downloaded" if not folders else "opened"} by {"its link" if files + folders == 1 else "their links"}'
    said = ' and '.join(filter(None, ['can be opened by its link' if own else '', f'holds {inner} that can be {by}' if inner else '']))
    return (f'{folder.name} {said}: renamed or moved, {"they have new links" if n > 1 else "it has a new link"}, and the old '
            f'{"ones stop" if n > 1 else "one stops"} working.')


def renames(kind, user):
    """What renaming each building, person or model does to links ({its id: (files, folders)}): the addresses of its
    files and folders begin with its name (paths.py), so those that can be opened by their links get new ones; as far as
    this login has them (Sight). (A device's and a local account's addresses are their ids: renamed, they keep them.)"""
    seeing = sight(user)
    rules = seeing.rules
    field = {'building': 'building', 'person': 'person', 'model': 'product'}[kind]
    files = dict(Download.objects.filter(rules.open_q(), seeing.files_q, OF_PLACE[kind]).order_by().values_list(field).annotate(n=Count('pk')))
    folders = {}
    if kind != 'model':
        shared = [pk for pk in rules.folders if shares(Folder(pk=pk), rules) and pk not in seeing.hidden_folders]
        folders = dict(Folder.objects.filter(pk__in=shared).exclude(**{kind: None}).order_by().values_list(kind).annotate(n=Count('pk')))
    return {pk: (files.get(pk, 0), folders.get(pk, 0)) for pk in {*files, *folders}}


def rename_warns(name, held):
    """What renaming one does to links, said before Save (held: renames' (files, folders) of it)."""
    files, folders = held or (0, 0)
    n = files + folders
    if not n:
        return ''
    inner = ' and '.join(filter(None, [f'{files} file{"" if files == 1 else "s"}' if files else '', f'{folders} folder{"" if folders == 1 else "s"}' if folders else '']))
    by = f'{"downloaded" if not folders else "opened"} by {"its link" if n == 1 else "their links"}'
    return (f'{inner} of {name}\'s can be {by}: renamed, {"they have new links" if n > 1 else "it has a new link"}, and the old '
            f'{"ones stop" if n > 1 else "one stops"} working.')


# ---------- a file's or a folder's address, opened ----------

ORDINARY = login_required(lambda request: HttpResponse())           # (what is given anyone not logged in for what is not theirs: the login page, as for every page)


def by_link(view):
    """Downloads at an address, for everyone (view: the page, for logins): someone not logged in is given a file by
    its link; at the address of a page a guest has, where guests have Downloads, that page, as a guest (as_guest);
    otherwise a folder's page of what it shares, by its link, or sent to log in. A login that may not have what is
    there is given what its link gives anyone, and otherwise what the page answers it."""
    @wraps(view)
    def page(request, rest=''):
        if not request.user.is_authenticated:
            x = linked(request)
            if not isinstance(x, Download):           # (a page of Downloads, if anything: a file's own is its folder's, with the file's name)
                answer = as_guest(request, view, rest)
                if answer is not None:
                    return answer
            return ORDINARY(request) if x is None else given(request, x)
        if not downloads.opens(request.user):            # (no Downloads at all: what a link gives anyone, or the refusal it was given)
            x = linked(request)
            return view(request, rest) if x is None else given(request, x)
        try:
            return view(request, rest)
        except Http404:
            x = linked(request)
            if x is None:
                raise
            return given(request, x)
    return page


def browsed(request=None):
    """The guest login, where someone not logged in is let into Downloads as the guest: while guests are let in, and
    their permissions give them Downloads. None otherwise. request: the one it is asked for, which says where that
    guest is and what it brings, as Where says of every login's, before anything is asked of it."""
    guest = access.guest()
    if guest is None:
        return None
    if request is not None:
        guest._inside, guest._brings = inside(request), request.COOKIES
    return guest if downloads.opens(guest) else None


def as_guest(request, view, rest):
    """What Downloads answers at this address to someone not logged in, where a guest has a page there (by_link); None
    where a guest has none, or guests have no Downloads. They are let in as the guest, as the login page's Continue as
    guest lets them in and counted with those it lets in (security.guest_in), and the page is theirs as any guest's,
    with the rest of what guests have. What a guest has there is asked first, with nothing written and nobody let in
    (stands): an address with nothing for a guest answers as it did before, and says nothing of what is there. Only
    for a page the browser itself goes to (GET, a link followed or an address typed): nothing else brings a session
    about. Not a page's own script asking for its list again (a login that has run out is then sent to the login page,
    which the script says, and is not made the guest without a word), nor a picture or a frame another page asks
    for. (A browser that does not say what it asks for is taken as going to the page.) An address that has brought in
    as many guests as it may is answered as before too, until its pause has passed."""
    from .downloads_page import stands
    if (request.method != 'GET' or request.headers.get('Sec-Fetch-Mode', 'navigate') != 'navigate'
            or request.headers.get('Sec-Fetch-Dest', 'document') != 'document'):
        return None
    guest = browsed(request)
    if guest is None:
        return None
    try:
        elsewhere, spot = stands(request, guest, rest, paths.Known())
    except Http404:
        return None
    if elsewhere:           # (asked for at another address than its one, or Downloads itself where guests have no General: sent on, and let in there)
        return HttpResponseRedirect(elsewhere)
    if spot.file is not None:           # (a file is its link's to give, which did not: linked)
        return None
    if not security.guest_in(request, guest):
        return None
    return view(request, rest)


def guests_at(folders, rules):
    """Of the folders a page shows, those whose address lets someone not logged in into Downloads as the guest
    (as_guest): {folder: whether only from inside the network}. A guest has the folder's place (a building's
    directory, once it holds something for a guest), and may look through the folder (Sight): asked as the guest
    would be answered, from inside the network and from outside it."""
    guest, found = browsed(), {}
    if guest is None or not folders:
        return found
    for here in (True, False):          # (from inside the network, then from anywhere: the wider answer last)
        guest._sight = seeing = Sight(guest, here, rules=rules)
        has = {}
        for o in folders:
            tie = paths.tie_of(o)
            if tie not in has:
                has[tie] = downloads.sees(guest, o.place)
            if has[tie] and o.pk not in seeing.hidden_folders:
                found[o.pk] = here
    return found


# The kinds of place an address can be of, by the word it begins with after /downloads/ (General's: any other), and
# the files and the folders of each, by what each is tied to, in the order paths.tie_of reads it.
SHAPES = {'buildings': 'building', 'people': 'person', 'accounts': 'account', 'models': 'model', 'devices': 'device'}
OF_PLACE = {'general': Q(building=None, product=None, device=None, person=None, account=None), 'building': Q(device=None, person=None, account=None) & ~Q(building=None),
            'person': Q(device=None) & ~Q(person=None), 'account': Q(device=None, person=None) & ~Q(account=None),
            'model': Q(device=None, person=None, account=None, building=None) & ~Q(product=None), 'device': ~Q(device=None)}
FOLDERS_OF = {'general': Q(building=None, person=None, account=None), 'building': ~Q(building=None), 'person': ~Q(person=None), 'account': ~Q(account=None)}


def linked(request):
    """The file whose own address this is, exactly as it was asked for, or the folder whose address it is (with its
    slash), where its link lets this request in at all (public, or with a password; kept in the network, from inside
    it); None for anything else. Asked of those alone, of the kind of place the address is of, by the name it ends in;
    and so that how long the answer takes says nothing of what is kept, a miss does the work a near miss does: where
    none such has the name, the address of the first of its kind is worked out all the same (the folders of its place
    always read, as a file in a folder's are), and set aside."""
    from .downloads_page import asked
    parts = asked(request)
    if len(parts) < 3 or parts[:2] != ['', 'downloads'] or parts[-1] == '' and len(parts) < 4:
        return None
    rules, known, here = Rules(), paths.Known(), inside(request)
    kind = SHAPES.get(same(parts[2]), 'general') if len(parts) > 3 else 'general'
    if parts[-1]:
        opened = rules.open_q() & OF_PLACE[kind] & (Q() if here else rules.anywhere_q())
        key = same(parts[-1])
        first = Download.objects.filter(opened).order_by('pk').values('pk')[:1]
        found = list(Download.objects.filter(opened).filter(Q(key=key) | Q(pk__in=first)).select_related('folder'))
        address = paths.file_path
    else:
        if kind not in FOLDERS_OF:
            return None
        shared = [pk for pk, (at, _, kept) in rules.folders.items() if at in OPEN and (here or not kept)]
        opened = FOLDERS_OF[kind] & Q(pk__in=shared)
        key = same(parts[-2])
        first = Folder.objects.filter(opened).order_by('pk').values('pk')[:1]
        found = list(Folder.objects.filter(opened).filter(Q(key=key) | Q(pk__in=first)))
        address = paths.folder_path
    for x in [x for x in found if x.key == key] or found[:1]:
        if paths.tie_of(x)[0] in Place.FOLDERS:
            known.folders(*paths.tie_of(x))
        there = [unquote(part) for part in address(x, known).split('/')]
        if x.key == key and there == parts:
            return x
    return None


def given(request, x, sees=False):
    """A file asked for at its address, as its access gives it: downloaded, the page that asks its password, or nothing;
    a folder, its page of what it shares (shared). sees: to a login that may see the file in the app; otherwise to an
    outsider to it, for whom linked found it. Kept in the network, it is nothing to anyone outside it."""
    rules, user = Rules(), request.user
    at, kept, holder = rules.of(x)
    if (not sees and (at not in OPEN or isinstance(x, Folder) and not shares(x, rules))) or (sees and not sight(user).shows(x)):
        if user.is_authenticated:
            raise Http404               # (as a file that is not there)
        return ORDINARY(request)
    if kept and not inside(request):            # (to a login that is shown it, why not; to anyone else, nothing)
        if user.is_authenticated and sees:
            return render(request, '404.html', {'away': called(x)}, status=404)
        if user.is_authenticated:
            raise Http404
        return ORDINARY(request)
    shown, known = '' if isinstance(x, Folder) else request.GET.get('as', ''), paths.Known()           # (what is asked of a file, where not simply it: to be saved; on its level; of what its preview is made)
    level = paths.file_page(x, known, request.GET) if sees and shown in ('save', 'page') else None       # (asked on its own level in Downloads, where its password is asked too)
    if holder and request.method == 'POST':          # (a password asked: of everyone it lets in, admins too, in an admins-only folder as well)
        return tried(request, holding_password(holder), level or address(x, known) + ('?as=save' if shown == 'save' else ''), x, level)
    if request.method not in ('GET', 'HEAD'):
        if user.is_authenticated:
            raise Http404
        return ORDINARY(request)
    if holder and not granted(request, holding_password(holder), PLAYS if plays(request, x) else GRANT):
        return HttpResponse(status=403) if shown in previews.SIZES else HttpResponseRedirect(level) if level else asking(request, x)
    if isinstance(x, Folder):
        return shared(request, x, rules)
    how = None if sees else f' ({where_said(x)}) by its link, from {security.address(request)}'
    if shown in previews.SIZES:
        response = previews.picture(request, x, shown, guarded=guarded(x, rules))
        if shown == 'picture' and request.method == 'GET' and response.status_code in (200, 304):           # (shown on its own level, as a picture is looked at; the small one in a list is no more than its mark)
            downloads.note(request, x, 'viewed', how)
        return response
    return downloads.handed_out(request, x, how, viewed=shown == 'view', save=shown == 'save')


def holding_password(holder):
    """The file or the folder whose password is asked ((kind, pk): Rules.of)."""
    kind, pk = holder
    return (Download if kind == 'file' else Folder).objects.get(pk=pk)


def shared(request, folder, rules):
    """A folder opened by its link by someone it lets in so (given): public, or with a password (asked once, and then
    granted with everything in it under that password); kept in the network, from inside it. A bare page: the folder's
    name as a stack of one level, then its folders and its files that its link lets them in too, each folder a page of
    its own, a level down, and each file downloaded at its address; nothing else of the app, no bar, no help. Of what is
    over the folder, only the folder it is in, as a line back up over its heading, and only where that folder's own link
    is a page of what it shares that lets them in too (up): a folder shared by itself says nothing of where it is kept.
    A folder or a file in it that would not let them in is left out, with no count and no sign of it; one with a
    password of its own is listed with its mark, and asks for it."""
    whose = AnonymousUser() if access.is_guest(request.user) else request.user          # (by a link a guest is anyone: it has what the link gives, as lets says, whatever a guest may look through)
    here, known, seeing = inside(request), paths.Known(), Sight(whose, inside(request), request.COOKIES)
    _, _, holder = rules.of(folder)
    lets = lambda x: rules.of(x)[0] in OPEN and (here or not rules.of(x)[1])
    asks = lambda x: rules.of(x)[0] == 'password' and rules.of(x)[2] != holder
    folders = [o for o in Folder.objects.filter(parent=folder).order_by('name') if lets(o)]
    files = [f for f in Download.objects.filter(folder=folder).order_by('filename') if lets(f)]
    for o in folders:
        o.url, o.asks = paths.folder_path(o, known), asks(o)
    for f in files:
        f.url, f.asks = paths.file_path(f, known), asks(f)
        f.thumb = thumb(f, seeing)
    parent = folder.parent if folder.parent_id else None
    up = {'url': paths.folder_path(parent, known), 'name': parent.name} if parent and shares(parent, rules) and lets(parent) else None
    response = render(request, 'registration/folder.html', {'folder': folder, 'up': up, 'folders': folders, 'files': files, 'key_mark': mark('password'),
                                                            'its_page': paths.folder_path(folder, known)})
    response['Cache-Control'] = 'no-store'
    return response


def where_said(x):
    """Where a file or a folder is kept, as the activity log names it: "General / HR", "Lakeview / Forms", "the device
    CORE-1", "every Aruba AP-515", "Jane Doe" (a folder: the place and the folders over it, itself among them)."""
    place = x.place
    if place.kind in ('device', 'model'):
        return f'{"the device" if place.kind == "device" else "every"} {place.name}'
    over = x.chain()[:-1] if isinstance(x, Folder) else x.folder.chain() if x.folder_id else []
    return ' / '.join([place.name, *(o.name for o in over)])


def asking(request, x, error='', level=None):
    """The page that asks a password: the login page's look and nothing else of the app, the name of what was asked for
    (a file, or a folder), one box, and what a right one does. level: it was asked on the file's own level in Downloads, and
    what was wrong with it (error) is said there instead."""
    if level:
        messages.error(request, error, extra_tags='plain')
        return HttpResponseRedirect(level)
    does = 'folder' if isinstance(x, Folder) else 'file' if request.GET.get('as') != 'save' and previews.opened_as(x) else 'download'
    response = render(request, 'registration/file.html', {'name': called(x), 'does': does, 'error': error})
    response['Cache-Control'] = 'no-store'
    return response


def address(x, known):
    return paths.folder_path(x, known) if isinstance(x, Folder) else paths.file_path(x, known)


def plays(request, x):
    """Whether what is asked for is a part of a video or a recording, as a player asks while it plays. (A part of one
    that is being saved is a download's, taken up again.)"""
    return isinstance(x, Download) and 'Range' in request.headers and request.GET.get('as') != 'save' and previews.kind(x) in ('video', 'sound')


def guarded(x, rules=None):
    """Whether nothing of what is in a file may stay behind in a browser that was shown it, its picture and the page it
    was looked at on: it has a password, is for admins only, or is kept in the network, and would be there to be seen
    later by someone who is not given it, or from somewhere it is not given. (The file itself is kept by none: handed_out.)"""
    at, kept, holder = (rules or Rules()).of(x)
    return bool(holder) or kept or at == 'admins'


def word(x):
    return 'file' if isinstance(x, Download) else 'folder'


def grant_cookie(x):
    return access.cookie_name(f'{word(x)}-{x.pk}')


def password_mark(x):
    """The mark of a file's or a folder's password as it is now, which a grant holds: a new password ends every grant of the last."""
    return hashlib.sha256(x.password.encode()).hexdigest()[:24]


def granted(request, x, within=GRANT):
    """Whether this browser was given a file, or a folder with what is in it under its password, a short while ago
    (within: seconds), with its password as it is now."""
    return given_lately(request.COOKIES, x, within)


def given_lately(cookies, x, within=GRANT):
    try:
        said = signing.loads(cookies.get(grant_cookie(x), ''), salt=SALT, max_age=within)
    except signing.BadSignature:
        return False
    return isinstance(said, dict) and said.get(word(x)) == x.pk and constant_time_compare(str(said.get('with', '')), password_mark(x))


# How each password stands (tried), a file's or a folder's, kept in memory, apart from the counts that anyone can add
# to, so that none is let go of to make room for them: a restart starts afresh. And how many tries at it are being
# checked. Looked at and changed in one step, under _slowing, on which a try waits for those being checked before it.
_slowed, _checking, _slowing = {}, {}, threading.Condition()      # (file or folder, its id, its password's mark) -> (wrong ones, when the last came, whether said); -> how many


def slowed(key, now):
    """How a file's password stands: how many wrong ones it has had, when the last of them came, and whether the activity
    log has said that it is slowed. Nothing within the last hour starts it afresh."""
    held = _slowed.get(key)
    return held if held and now - held[1] < HOUR else (0, 0.0, False)


def tried(request, f, back, asked, level=None):
    """A file's password, or a folder's, sent from the page of what was asked for (asked: a file, or a folder, that
    follows it; back: its address, which a right one leads back to), or from the file's own level in Downloads (level,
    which a wrong one leads back to). Counted for the address, all files and folders
    together, as wrong logins are for all names together but three times as generously (FROM_ONE_ADDRESS), for the
    address itself and, four times as generously again, for an IPv6 address's /64 (security.from_where), as each try is
    let through to be checked: one machine working through many files' passwords is held there, and while it has had
    its tries the password is not even looked at. One file's wrong passwords shut no address out of that file: a class
    given the wrong one, behind one address, is let in with the right one as anyone else is (the slowing below is the
    limit on guessing at one file).

    And slowed for the file, for everyone together, admins and the guest as much as anyone: once it has had as many
    wrong passwords within an hour as a login may (throttle_tries), each further try waits until a while has passed
    since the last wrong one, 2 seconds, then twice as long with each wrong one more, SLOWEST at the most. Within it
    the password is not looked at, the page says how long is left, and the try is given back to the address. So
    guessing from however many networks is slow, and mistakes shut nobody out: the right password is let in within a
    minute of the last wrong one. (Someone sending a wrong one about once a minute on purpose keeps everyone waiting
    for as long as they go on, about two hours at a time from one address, until its allowance is spent: an admin can
    then make the file Signed in, or give it a new password.) Tries that come together are checked as they come, as
    many at once as are left before it is slowed (one, once it is), the rest waiting (HOLD at the most) for those
    before them: only a wrong one counts, and only a wrong one makes anyone wait longer. That wait and the check
    itself are out of the request's turn (web.aside): the check is the processor's work, done outside Python, so a
    class checked together holds up nobody else's pages. The count ends an hour after the last wrong one, or with a
    new password; the activity log says when a file's is slowed, once.

    Right, the file (or the folder, with everything in it under its password) is granted to this browser for a short
    while and the browser sent back, where it is downloaded (or the folder's page drawn); wrong, the page says so, and
    the activity log too (never what was typed)."""
    limits = hosting.load()
    tries, minutes = limits['throttle_tries'], limits['throttle_minutes']
    pause, here = minutes * 60, security.address(request)
    slow, refused, at, counted = (word(f), f.pk, password_mark(f)), '', time.time(), []
    typed, right = request.POST.get('password', ''), False
    with web.aside(request.META):
        with _slowing:
            until = time.monotonic() + HOLD
            while True:
                at = time.time()
                wrong, last, _ = slowed(slow, at)
                wait = min(2 ** min(wrong - tries + 1, 6), SLOWEST) if wrong >= tries else 0
                if at - last < wait:
                    left = math.ceil(wait - (at - last))
                    refused = f'Too many wrong passwords for this {word(f)}: try again in {left} second{"" if left == 1 else "s"}.'
                    break
                if _checking.get(slow, 0) < (1 if wait else tries - wrong):
                    break
                if until - time.monotonic() <= 0:
                    refused = 'Other tries at this password are being checked: try again in a moment.'
                    break
                _slowing.wait(until - time.monotonic())             # (until one before it is checked: a right one makes way)
            if not refused:
                # Counted for the address as it is let through, before it is looked at, and settled as soon as it has
                # been, before its place goes to the next: only those being checked are counted for the address at
                # once, never a whole class waiting for its place among them, nor for its turn to go on.
                counted, within = security.tried_from(request, 'file-address', tries * FROM_ONE_ADDRESS, pause)
                if not within:
                    refused = f'Too many failed attempts. Wait {minutes} minute{"" if minutes == 1 else "s"} and try again.'
                else:
                    _checking[slow] = _checking.get(slow, 0) + 1
                    if len(_slowed) > 1000:                         # (those an hour quiet let go of)
                        for old in [old for old, held in _slowed.items() if at - held[1] >= HOUR and old not in _checking]:
                            del _slowed[old]
        if not refused:
            try:
                right = bool(typed and f.password and check_password(typed, f.password))
            finally:
                for key in counted:                 # (given back what was no wrong one; for a wrong one, the pause runs from it)
                    if right:
                        security.give_back(key)
                    else:
                        security.by_address.touch(key, pause)
                starts = checked(slow, at, right, tries)
    if refused:
        return asking(request, asked, refused, level)
    if not right:
        security.by_anyone('wrong file password', security.logins.warning, 'Wrong password for the %s "%s" (%s) from %s', word(f), called(f), where_said(f), here)
        if starts:                                  # (said once, as it begins, and always: they are few)
            security.logins.warning('Slowed tries at the password of the %s "%s" (%s) after %s wrong ones within an hour: '
                                    'each now waits up to a minute after the last wrong one', word(f), called(f), where_said(f), tries)
        return asking(request, asked, 'Incorrect password.', level)
    response = HttpResponseRedirect(back)
    response.status_code = 303                      # (asked for again, plainly: the download, which the browser may take up again)
    response.set_cookie(grant_cookie(f), signing.dumps({word(f): f.pk, 'with': password_mark(f)}, salt=SALT), max_age=PLAYS, path=paths.ROOT,
                        secure=request.is_secure(), httponly=True, samesite='Lax')
    return response


def checked(slow, at, right, tries):
    """A try at a file's password checked (tried), that came at a moment: its place made over to the next, and if it was
    wrong, counted. Whether that one makes the password slowed, as it begins."""
    with _slowing:
        if _checking.get(slow, 0) > 1:
            _checking[slow] -= 1
        else:
            _checking.pop(slow, None)
        starts = False
        if not right:
            wrong, last, said = slowed(slow, time.time())
            starts = wrong + 1 >= tries and not said
            _slowed[slow] = (wrong + 1, max(last, at), said or starts)
        _slowing.notify_all()
    return starts


@login_required
@require_POST
def share(request, pk, folder=False):
    """Share, in My files: one of the owner's own files, or folders, that only logins have made public at once, as its
    row's or its level's button says. The page copied its link as the button was pressed; what is sent back is what to
    say of it, and the page drawn again says it too, as a Save's does. Another's, or one that is not this login's to
    share, is not there."""
    user, seeing = request.user, sight(request.user)
    if folder:
        x = Folder.objects.filter(pk=pk).select_related('person', 'account').first()
        x = x if x is not None and downloads.sees(user, x.place) and x.pk not in seeing.hidden_folders else None
    else:
        x = downloads.shown(user).filter(pk=pk).select_related('person', 'account', 'folder').first()
    rules = seeing.rules
    if x is None or not (paths.tie_of(x)[0] in ('person', 'account') and downloads.mine(user, x.place)) or rules.of(x)[0] != 'signed' or not offered(user, x, rules, True):
        return JsonResponse({'ok': False, 'message': f'That {"folder" if folder else "file"} is not yours to share, or is no longer here.'}, status=404)
    with transaction.atomic():
        type(x).objects.filter(pk=x.pk).update(access='public', password='')
    x.access, x.password = 'public', ''
    seen_anew(user)
    said = does('public', Rules().of(x)[1]).replace(' it.', ' everything in it that follows it.') if folder else does('public', Rules().of(x)[1])
    security.changes.info('%s shared "%s" (%s): %s', user.username, called(x), where_said(x), said)
    messages.success(request, f'Shared {called(x)}. {said}')
    return JsonResponse({'ok': True, 'said': f'Link copied. {said}'})


# ---------- what a save opens, asked first ----------

def openings(rules):
    """What anyone with its link can open, as these rules stand: ({file: whether only from inside the network}, {folder:
    the same}), a folder where it gives its page (shares)."""
    files = dict.fromkeys(Download.objects.filter(rules.open_q()).values_list('pk', flat=True), True)
    files.update(dict.fromkeys(Download.objects.filter(rules.open_q(), rules.anywhere_q()).values_list('pk', flat=True), False))
    shared = [pk for pk, (at, _, _) in rules.folders.items() if at in OPEN]
    return files, {o.pk: rules.of(o)[1] for o in Folder.objects.filter(pk__in=shared)}


def opened_by(before, after, made=((), ())):
    """What a change opens by their links that was not open (before, after: openings): ([files], [folders]) now open from
    anywhere, shut before or open inside the network only; and ([files], [folders]) now open inside the network only,
    shut before. What it added (made: file ids, folder ids) is not counted: added where links open, that is its say."""
    out, inner = ([], []), ([], [])
    for n, (was, now) in enumerate(zip(before, after)):
        for pk, kept in sorted(now.items()):
            if pk in made[n]:
                continue
            if not kept and was.get(pk, True):
                out[n].append(pk)
            elif kept and pk not in was:
                inner[n].append(pk)
    return out, inner


def opened_said(out, inner, rules):
    """What a change opens, as Save asks it first: "This makes 3 files and 1 folder open to anyone with their links."
    What asks for a password by the rules it leaves is said for itself: "... with its link and password." """
    asking = (set(Download.objects.filter(rules.reach_q('password')).values_list('pk', flat=True)),
              {pk for pk, (at, _, _) in rules.folders.items() if at == 'password'})
    said = []
    for opened, who in ((out, 'anyone'), (inner, 'anyone in the network')):
        for asks in (False, True):
            files, folders = ([pk for pk in pks if (pk in locked) == asks] for pks, locked in zip(opened, asking))
            n = len(files) + len(folders)
            if n:
                things = ' and '.join(filter(None, [f'{len(files)} file{"" if len(files) == 1 else "s"}' if files else '',
                                                   f'{len(folders)} folder{"" if len(folders) == 1 else "s"}' if folders else '']))
                by = ('its link and password' if asks else 'its link') if n == 1 else ('their links and passwords' if asks else 'their links')
                said.append(f'{things} open to {who} with {by}')
    return f'This makes {", and ".join(said)}.'


def ask_first(request, before, rules, made=((), ())):
    """A change that opens by their links what was not open, or lets out of the network what was open only in it
    (opened_by: the openings before it, and those by the rules it leaves), is asked first: refused, saying so (AskFirst),
    unless the save was sent again once that very change was asked ("asked": the key of what it opens)."""
    out, inner = opened_by(before, openings(rules), made)
    if not any([*out, *inner]):
        return
    key = asked_key(request, out, inner)
    if not constant_time_compare(str(request.POST.get('asked', '')), key):
        raise AskFirst(opened_said(out, inner, rules), key)


def asked_key(request, out, inner):
    """The key of what a save was asked first (ask_first): the server's own secret over the login, the save as it was
    sent (all of it but its form token and what it is sent again with: this key, an admin's password) and what it
    opens. So it lets through only that very save, by that login, sent again once asked: no key is worked out
    beforehand, and none asked of one save lets through another that opens the same."""
    sent = sorted((k, v) for k, values in request.POST.lists() if k not in ('csrfmiddlewaretoken', 'asked', 'confirm-password') for v in values)
    files = sorted((k, f.name, f.size) for k, given in request.FILES.lists() for f in given)
    said = json.dumps([request.user.pk, request.path, sent, files, out, inner])
    return salted_hmac('geneseeer.links.asked', said, algorithm='sha256').hexdigest()[:32]


# ---------- each collection's defaults (Settings → Users & permissions) ----------

def settings_rows(request):
    """Each collection's defaults, as Settings → Users & permissions shows them: [{key, inside_key, label, name, about,
    value, inside, mark, choices, follow, own}]: how many of its files follow its default access, and how many have one
    of their own or a folder's. Counted in one question. And where this request comes from, for the note on the
    network."""
    saved, rules = hosting.load(), Rules()
    saying = [pk for pk, (at, _, _) in rules.folders.items() if at]
    follows = Q(access='') & ~Q(folder__in=saying)
    counted = Download.objects.aggregate(**{f'{c}_follow': Count('pk', filter=files_of(c) & follows) for c in COLLECTIONS},
                                         **{f'{c}_own': Count('pk', filter=files_of(c) & ~follows) for c in COLLECTIONS})
    rows = [{'key': key, 'inside_key': inside_key, 'label': hosting.FIELDS[key][2], 'name': COLLECTION_ROWS[c][0], 'about': COLLECTION_ROWS[c][1],
             'value': saved[key], 'inside': saved[inside_key], 'mark': mark(saved[key], saved[inside_key]),
             'choices': [(at, SAID[at], at in OPEN) for at in hosting.ACCESS_DEFAULTS[key]],
             'follow': counted[f'{c}_follow'], 'own': counted[f'{c}_own']} for c, (key, inside_key) in COLLECTIONS.items()]
    return {'file_access': rows, 'from_here': security.address(request), 'here_inside': inside(request)}


def changed_by(collection, before, after):
    """How many files change who their link lets in when a collection's defaults go from before to after ((access, kept
    in the network)): those that follow what changed, having no say of their own of it, nor a folder's."""
    rules = Rules()
    files = Download.objects.filter(files_of(collection)).filter(Q(access='') | Q(inside=None))

    def state(default, own_at, own_in, folder):
        above = rules.folders.get(folder, (None, None, None)) if folder else (None, None, None)
        return own_at or above[0] or default[0], own_in if own_in is not None else above[2] if above[2] is not None else default[1]
    return sum(n for own_at, own_in, folder, n in files.order_by().values_list('access', 'inside', 'folder').annotate(n=Count('pk'))
               if state(before, own_at, own_in, folder) != state(after, own_at, own_in, folder))


def save_defaults(request, did):
    """The defaults Settings → Users & permissions sent (access_general, inside_general, ...), checked, and written to
    the hosting file once the page's save has gone through. A change says how many files it changes, and takes the
    admin's own password, asked for with that said (security.confirm_it_is_you): who a link lets in is who can get in."""
    saved = hosting.load()
    sent = {}
    for key, inside_key in COLLECTIONS.values():
        if key in request.POST and request.POST[key] != saved[key]:
            sent[key] = request.POST[key]
        if inside_key in request.POST and bool(request.POST[inside_key]) != saved[inside_key]:
            sent[inside_key] = bool(request.POST[inside_key])
    if not sent:
        return
    for key, at in sent.items():
        if key.startswith('access_') and at not in hosting.ACCESS_DEFAULTS[key]:
            raise ValidationError(f'{hosting.FIELDS[key][2]}: choose who can download them from the list.')
        if key.startswith('inside_') and not at:
            let_out(request, hosting.FIELDS[key.replace('inside_', 'access_')][2])
    now = {collection: (sent.get(key, saved[key]), sent.get(inside_key, saved[inside_key])) for collection, (key, inside_key) in COLLECTIONS.items()}
    ask_first(request, openings(Rules()), Rules(now))
    said = []
    for collection, (key, inside_key) in COLLECTIONS.items():
        if key in sent or inside_key in sent:
            before, after = (saved[key], saved[inside_key]), (sent.get(key, saved[key]), sent.get(inside_key, saved[inside_key]))
            n = changed_by(collection, before, after)
            said.append(f'{hosting.FIELDS[key][2]}, {mark(*after)["said"]} ({n} file{"" if n == 1 else "s"} change{"s" if n == 1 else ""})')
    security.confirm_it_is_you(request, f'Enter your password to change who can download files by default: {"; ".join(said)}.', 'Nothing was changed.')
    hosting.clean({**saved, **sent})
    transaction.on_commit(lambda: hosting.save(sent))
    did.append(f'Changed who can download files by default: {"; ".join(said)}.')
