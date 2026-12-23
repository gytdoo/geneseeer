"""Files kept to be downloaded (models.Download): taking one in, handing one out, and letting one go.

A file is taken in as it was uploaded, kept under a name no other file has (models.kept_as), with its size and
its SHA-256, which is shown beside it so that a download can be checked against what its maker publishes. It is
listed by its own name, the one it was uploaded with, numbered if another in the same folder has it ("Bell schedule
(2).pdf"), and renamed in place (keeping its ending). Who may have the files of each place, and change them, is
said here (sees, manages); it is handed out only to whoever its link lets in (links.py: a login that may have it, or
anyone, where its access is public or has a password), at its own address (paths.py): opened by the browser, where it is
something a browser opens by itself (previews.OPENS), and downloaded where it is not. When its row goes (deleted, or with its device), the file goes too, once the change has
gone through, unless something still records it (a building replaced from a map file brings its devices' files
back: see mapfile).
"""
import hashlib
import os
import re
import shutil
import weakref
from pathlib import PurePosixPath

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Sum
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render
from django.template.defaultfilters import filesizeformat
from django.utils.http import content_disposition_header, http_date, parse_http_date_safe

from config import web

from . import access, icons, paths, people, pictures, previews, security
from .models import NUMBERED, RESERVED, SLASHES, Building, Device, Download, Folder, Person, Place, Product, Tag, fitted, same, split_name, unsaid


def general():
    """The general files: tied to nothing."""
    return Download.objects.filter(Place('general').files())


def gear_files(see):
    """As a filter: the files for a model, and the devices' own as far as a login sees the devices (see: the
    buildings it is shown, access.visible_to; a role shown only some device types is given a model's files only
    where a device of the model is one it sees: model_seen). Only for the roles given device and model files."""
    models = Q(device=None, person=None, building=None, account=None, product__isnull=False)
    if getattr(see, 'types', None) is not None:
        models &= Exists(Device.objects.filter(access.gear(see), product=OuterRef('product')))
    return models | access.gear(see, 'device__')


def of_gear(see):
    return Download.objects.filter(gear_files(see))


def model_seen(see, product):
    """Whether a login's files of a model are for it to have (product: the model's id): always, unless it is shown
    only some device types, and then where a device of the model is one of them."""
    return getattr(see, 'types', None) is None or Device.objects.filter(access.gear(see), product_id=product).exists()


def may_go(user, files):
    """Whether a login may have these files go, a device's or a model's, with what they are of (a device deleted; a model
    deleted, or merged into another): where there are any, it manages the files of devices and models, and is shown
    every one of these. (An admins-only one is not there for it, and would go unseen.)"""
    n = files.count()
    return not n or access.can(user, 'device_files', 'edit') and files.filter(links().sight(user).files_q).count() == n


# ---------- who may have the files of each place, and who may change them ----------
# A place's files (models.Place) are had (listed, opened, downloaded: its folders' and tags' names seen) by:
#     general     the logins given General (Role.downloads)
#     building    its managers and the admins, always; and the logins given General that are shown the
#                 building, once it holds files (to them it is not there until then). Only its managers and the
#                 admins change anything there: "view only" for everyone else.
#     person      that person's own login, while it has My files; the admins (of the people they are shown)
#     account     that account, while it has My files; the admins
#     model       the logins given Devices & models (of a model of a device type they are shown)
#     device      the same, of a device they see
# Whoever may have a place's files may change them only where it manages that kind: General, Devices & models, its
# own (My files), a building it manages; an admin, everyone's own and every building's. An admins-only file, and
# everything in an admins-only folder, is not there for a login but an admin (links.sight), and a building whose
# directory holds no other is to it as one that holds none.

def managed(user):
    """The ids of the buildings whose directories a login manages (models.Building.managers: a person, through their
    email login, or a local account). An admin manages every one's, besides."""
    try:
        return user._managed
    except AttributeError:
        pass
    found = frozenset()
    if access.role(user) is not None and not access.guestlike(user):         # (anyone can be the guest: never a manager)
        own = access.own_person(user)
        found = frozenset(Building.objects.filter(Q(manager_accounts=user.pk) | (Q(managers=own) if own else Q(pk__in=[]))).values_list('pk', flat=True))
    user._managed = found
    return found


def mine(user, place):
    """Whether a place is a login's own files, while it has them (My files)."""
    return place.kind in ('person', 'account') and access.has_my_files(user) and place == access.own_place(user)


def admin_over(user, place):
    """Whether a login may have someone's own files as an admin: anyone's it is shown (people.named_to), and every
    local account's."""
    if not access.is_admin(user):
        return False
    named = people.named_to(user)
    return place.kind == 'account' or named is None or place.pk in named


def sees(user, place, holding=False):
    """Whether a login may have a place's files (see above). holding: one of them is in hand, so a building's holds
    files (a directory is shown to a login that may only read it once it does)."""
    if access.role(user) is None:
        return False
    kind = place.kind
    if kind == 'general':
        return access.can(user, 'downloads')
    if kind == 'building':
        if access.is_admin(user) or place.pk in managed(user):
            return True
        return access.can(user, 'downloads') and place.thing.hidden in access.visible_to(user) and (holding or Download.objects.filter(links().sight(user).files_q, building=place.thing).exists())
    if kind in ('person', 'account'):
        return mine(user, place) or admin_over(user, place)
    see = access.visible_to(user)
    if kind == 'model':
        return access.can(user, 'device_files') and model_seen(see, place.pk)
    return access.can(user, 'device_files') and access.sees_gear(see, place.thing)


def seen(user, kind):
    """The things of one kind whose files a login may have (sees: a building, a person, a local account, a model, a
    device), as one question: what an address of that kind is looked up among, so that one hidden from the login is
    not there in the same way, and asking the same of the database, as one that is missing."""
    none = {'building': Building.objects, 'person': Person.objects, 'account': paths.local_accounts(), 'model': Product.objects, 'device': Device.objects}[kind].none()
    if access.role(user) is None:
        return none
    see, admin = access.visible_to(user), access.is_admin(user)
    own = access.own_place(user) if access.has_my_files(user) else None
    if kind == 'building':
        if admin:
            return Building.objects.all()
        shown = Q(pk__in=managed(user))
        if access.can(user, 'downloads'):          # (read by whoever has General and is shown it, once it holds files)
            shown |= Q(hidden__in=see) & Exists(Download.objects.filter(links().sight(user).files_q, building=OuterRef('pk')))
        return Building.objects.filter(shown)
    if kind in ('person', 'account'):
        ones = Q(pk=own.pk) if own is not None and own.kind == kind else Q(pk__in=[])
        everyone = Person.objects if kind == 'person' else paths.local_accounts()
        if admin:
            named = people.named_to(user) if kind == 'person' else None
            return everyone.all() if named is None else everyone.filter(ones | Q(pk__in=named))
        return everyone.filter(ones)
    if not access.can(user, 'device_files'):
        return none
    if kind == 'model':                 # (of the device types it is shown, a model one of whose devices it sees: model_seen)
        return Product.objects.all() if getattr(see, 'types', None) is None else Product.objects.filter(Exists(Device.objects.filter(access.gear(see), product=OuterRef('pk'))))
    return Device.objects.filter(access.gear(see))


def manages(user, place):
    """Whether a login may add files to a place, and change and delete them there (its folders and tags too)."""
    kind = place.kind
    if not sees(user, place, holding=True):
        return False
    if kind == 'general':
        return access.can(user, 'downloads', 'edit')
    if kind == 'building':
        return access.is_admin(user) or place.pk in managed(user)
    if kind in ('person', 'account'):
        return mine(user, place) or admin_over(user, place)
    return access.can(user, 'device_files', 'edit')


def manages_any(user):
    """Whether a login manages files anywhere: what it may send a file of gigabytes to (security.Limits.UPLOADS)."""
    return (access.can(user, 'downloads', 'edit') or access.can(user, 'device_files', 'edit') or access.is_admin(user)
            or access.has_my_files(user) or bool(managed(user)))


def shown(user):
    """Every file a login may have (sees, and its access lets it: links.sight), as one question: what the search looks
    in, and what a save's rows are found among (one it may not have is, to it, not there)."""
    if access.role(user) is None:
        return Download.objects.none()
    see, q = access.visible_to(user), Q(pk__in=[])
    if access.can(user, 'downloads'):
        q |= Place('general').files() | Q(building__hidden__in=see)
    if access.is_admin(user):
        q |= Q(building__isnull=False) | Q(account__isnull=False) | Q(person__in=people.shown_to(user))
    elif managed(user):
        q |= Q(building__in=managed(user))
    if access.can(user, 'device_files'):
        q |= gear_files(see)
    if access.has_my_files(user):
        q |= access.own_place(user).files()
    return Download.objects.filter(q).filter(links().sight(user).files_q)


def links():
    from . import links
    return links


def collections(user):
    """The collections of Downloads a login has, in the order its panel offers them: its own files (My files) first,
    where it has them; General, for a login given it; Buildings, for one shown a building's directory (seen: one it
    manages, or one it is shown that holds files); Devices & models; and everyone's own files (Users), for the admins,
    while there is any reason to have it (users_wanted)."""
    found = ['mine'] if access.has_my_files(user) else []
    if access.can(user, 'downloads'):
        found.append('general')
    if shown_a_directory(user):
        found.append('buildings')
    if access.can(user, 'device_files'):
        found.append('device')
    if access.is_admin(user) and users_wanted(user):
        found.append('people')
    return found


def users_wanted(user):
    """Whether Users, the admins' collection of everyone's own files, is offered: while some login has My files on, or
    files or folders are kept for someone (My files switched off keeps a login's files out of its sight, for the admins
    to remove: they stay in reach while there are any). Otherwise it is not there at all, as a collection a login does
    not have is not. Asked once for each login a request has in hand (the bar asks, on every page): anything_for_users
    asks afresh."""
    try:
        return user._users
    except AttributeError:
        pass
    user._users = anything_for_users(user)
    return user._users


def anything_for_users(user=None):
    """Whether Users has anything to hold for this login, or anyone to hold it for: files or folders kept for someone
    (its own left out where they are its My files, as Users leaves them out), or another login with My files on. (Of
    no login: for anyone at all.)"""
    whose = Q(person__isnull=False) | Q(account__isnull=False)
    files = Download.objects.filter(whose)
    folders = Folder.objects.filter(whose)
    if user is not None:            # (an admins-only one is not there for any but an admin: links.sight)
        seeing = links().sight(user)
        files, folders = files.filter(seeing.files_q), folders.exclude(pk__in=seeing.hidden_folders)
    if user is not None and access.has_my_files(user):
        own = access.own_place(user)
        files, folders = files.exclude(own.files()), folders.exclude(own.kept())
    return files.exists() or folders.exists() or anyone_has_my_files(but=user)


def anyone_has_my_files(but=None):
    """Whether any login that can log in has My files on (access.has_my_files, asked of all of them at once), but this
    one: an admin by its own switch; any other by its permissions, its own or a preset's (a local account with none of
    its own has the email logins'); an email login only while email logins are on and it is not parked (logins.py)."""
    from . import logins
    able = get_user_model().objects.filter(is_active=True).exclude(username=access.GUEST).exclude(username__startswith=logins.PARKED)
    if but is not None:
        able = able.exclude(pk=but.pk)
    if not logins.on():
        able = able.filter(Q(account__isnull=True) | Q(account__person__isnull=True))
    by_preset = (Q(account__isnull=True) | Q(account__role__isnull=True)) if access.built_in(access.EMAIL).own_files else Q(pk__in=[])
    return able.filter(Q(is_staff=True, account__own_files=True) | Q(is_staff=False) & (Q(account__role__own_files=True) | by_preset)).exists()


def shown_a_directory(user):
    """Whether a login is shown any building's directory: what gives it Buildings. Asked once for each login a
    request has in hand (the bar asks, on every page)."""
    try:
        return user._directories
    except AttributeError:
        pass
    user._directories = seen(user, 'building').exists()
    return user._directories


def opens(user):
    """Whether a login has Downloads at all (the bar's section)."""
    return bool(collections(user))


def buildings_page(user):
    """Where Buildings opens for a login: its front, where the buildings are listed, or, for a login shown one
    building's directory alone, that directory: Buildings is that building, with no level between them."""
    shown = list(seen(user, 'building').values_list('pk', flat=True)[:2])
    return paths.place_path('building', shown[0], paths.Known()) if len(shown) == 1 else f'{paths.ROOT}buildings/'


def first_page(user):
    """Where Downloads opens for a login: its first collection's address."""
    first = (collections(user) or ['general'])[0]
    return {'mine': lambda: paths.of_place(access.own_place(user), paths.Known()), 'general': lambda: paths.ROOT, 'buildings': lambda: buildings_page(user),
            'device': lambda: f'{paths.ROOT}models/', 'people': lambda: f'{paths.ROOT}people/'}[first]()


def listed(files, known=None, g=None):
    """Files as a page lists them: each knowing its own address (url, where it is downloaded) and its own level in
    Downloads (page, where its name leads; g, from there: as paths.file_page has it)."""
    known = known or paths.Known()
    found = list(files)
    for f in found:
        f.url, f.page = paths.file_path(f, known), paths.file_page(f, known, g)
    return found


def for_panel(d, user):
    """A device's files as its panel on the map lists them, as far as their access shows them to the login (links.sight):
    its own, and those for every device of its model; each with its mark, and whether it can be taken from here."""
    known, seeing = paths.Known(), links().sight(user)
    return {'files': [as_json(f, known, seeing) for f in d.downloads.filter(seeing.files_q)],
            'model_files': [as_json(f, known, seeing) for f in Download.objects.filter(Place('model', d.product).files()).filter(seeing.files_q)] if d.product_id else []}


def as_json(f, known, seeing):
    """A file as the map's panel lists it: page, its own level in Downloads (what is in it, and the rest of what is known
    of it); mark, who its link lets in, where that is not as its place's default (links.mark); away, the mark of one
    that cannot be taken from where the reader is (kept in the network: links.AWAY_MARK); take, where its arrow leads
    (links.taken); thumb, its small picture."""
    rules = seeing.rules
    at, kept, _ = rules.of(f)
    collection = links().collection_of(f)
    f.url, f.page, f.available, f.asks = paths.file_path(f, known), paths.file_page(f, known), seeing.available(f), seeing.asks(f)
    return {'id': f.id, 'filename': f.filename, 'icon': icons.of_file(f.filename), 'size_said': filesizeformat(f.size), 'notes': f.notes,
            'page': f.page, 'take': links().taken(f), 'thumb': links().thumb(f, seeing),
            'mark': links().mark(at, kept) if (at, kept) != rules.there(None, collection) else None,
            'away': None if f.available else links().AWAY_MARK}


def held_apart(building):
    """A building's directory, held apart while the building is replaced from a map file, which holds its floors and
    not its files: its files, folders and tags let go of it for the moment of the replacing (inside the one save the
    replacing is: nobody is shown them so), and who manages it. handed_back gives it all to the building that takes
    its place."""
    kept = {'files': list(Download.objects.filter(building=building).values_list('pk', flat=True)),
            'folders': list(Folder.objects.filter(building=building).values_list('pk', flat=True)),
            'tags': list(Tag.objects.filter(building=building).values_list('pk', flat=True)),
            'people': list(building.managers.values_list('pk', flat=True)), 'accounts': list(building.manager_accounts.values_list('pk', flat=True))}
    for model, kind in ((Download, 'files'), (Folder, 'folders'), (Tag, 'tags')):
        model.objects.filter(pk__in=kept[kind]).update(building=None)
    return kept


def handed_back(kept, building):
    for model, kind in ((Download, 'files'), (Folder, 'folders'), (Tag, 'tags')):
        model.objects.filter(pk__in=kept[kind]).update(building=building)
    building.managers.set(kept['people'])
    building.manager_accounts.set(kept['accounts'])


def numbered(name, taken, ending=True):
    """A name not among the taken (as models.same knows them): its own, or numbered as a second upload of one name is,
    "Guide (2).pdf" (a folder's has no ending: "Videos (2)")."""
    stem, end = split_name(name) if ending else (name, '')
    found = fitted(stem, end)
    for n in range(2, NUMBERED + 2):
        if same(found) not in taken:
            return found
        found = fitted(stem, end, n)
    raise ValidationError(f'Too many files or folders there are called "{fitted(stem, end)}". Rename some of them first.')


def move_place(was, now):
    """Everything kept in one place moved into another (two people found to be one): its files and folders to the
    other's top, each numbered where its name is taken there, as an upload is; its tags to the other's, one of the
    same name becoming the other's own, on the files and the folders that carried it."""
    if not (was.has_folders and now.has_folders) or was == now:
        return
    there = {'building': None, 'person': None, 'account': None, **now.tie()}           # (what ties a folder, a tag or a file to the other place)
    theirs = {t.key: t for t in Tag.objects.filter(now.kept())}
    for t in Tag.objects.filter(was.kept()):
        kept = theirs.get(t.key)
        if kept is None:
            Tag.objects.filter(pk=t.pk).update(**there)
        else:
            kept.files.add(*t.files.all())
            kept.folders.add(*t.folders.all())
            t.delete()
    taken = {*Download.objects.filter(now.files(), folder=None).values_list('key', flat=True), *Folder.objects.filter(now.kept(), parent=None).values_list('key', flat=True),
             *(RESERVED if now.kind == 'general' else ())}           # (the names at the other's top: read once, a merge being once)
    for folder in Folder.objects.filter(was.kept(), parent=None):
        name = numbered(folder.name, taken, ending=False)
        taken.add(same(name))
        Folder.objects.filter(pk=folder.pk).update(name=name, key=same(name))
    for f in Download.objects.filter(was.files(), folder=None):
        name = numbered(f.filename, taken)
        taken.add(same(name))
        Download.objects.filter(pk=f.pk).update(filename=name, key=same(name))
    Folder.objects.filter(was.kept()).update(**there)
    Download.objects.filter(was.files()).update(**there)


def called(name):
    """What a file is called when it is downloaded: the name it was uploaded with, without any folder (a browser on
    Windows may send one: what follows its last backslash), and with nothing in it that no name may hold (models.UNSAID:
    let go of), nor anything drawn as a slash (a dash in its place), nor a dot or a space at its end. The rest is its
    own: a dot before it (.gitignore), and a colon ("K:1 list.pdf" is a name, not a drive and what follows it)."""
    name = PurePosixPath(str(name)).name.rsplit('\\', 1)[-1]
    name = ''.join('-' if c in SLASHES else c for c in name if not unsaid(c)).strip().rstrip('. ') or 'file'
    return name[-255:] if len(name) > 255 else name


GB = 1024 ** 3


def held_in(folder, counted=None):
    """How much a folder holds, everything under it (not following links out of it); 0 if it is not there. A file
    with several names (a backup shares every unchanged picture and file with the folder it was kept from, and with
    the backup before it) takes its room once: it is counted where it is met first. counted: the files with several
    names met already, to go on from (it is added to)."""
    counted = set() if counted is None else counted
    total, left = 0, [folder]
    while left:
        try:
            with os.scandir(left.pop()) as found:
                for entry in found:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            left.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            found_out = entry.stat(follow_symlinks=False)
                            if found_out.st_nlink > 1:
                                if (found_out.st_dev, found_out.st_ino) in counted:
                                    continue
                                counted.add((found_out.st_dev, found_out.st_ino))
                            total += found_out.st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


# What a disk bar is made of: what this copy keeps, part by part, in the order the bar draws them, and its color.
DISK_PARTS = [('general', 'General and Buildings', 'var(--main)'), ('device', 'Devices & models', 'var(--of-building)'), ('people', 'Users', 'var(--highlight)'),
              ('backups', 'Backups', 'var(--of-held)'), ('pictures', 'Pictures', 'var(--of-route)'), ('database', 'Database and logs', 'var(--of-device)'),
              ('other', 'Other data', 'var(--of-jack)'), ('system', 'System', 'var(--of-south)')]


def disk_use():
    """How the disk that holds the data folder is used, for an admin's Downloads: what this copy keeps there, part by
    part (its files to download by kind, its backups, its pictures, its database and logs, the rest of its folder),
    everything else on the disk as one part, System (nothing outside the data folder is looked into), and what is
    free. Worked out at most once a minute: the backups are many files."""
    from django.core.cache import cache
    found = cache.get('disk-use')
    if found is not None:
        return found
    from config import hosting
    data = hosting.DATA
    try:
        usage = shutil.disk_usage(data)
    except OSError:
        return None
    sizes = dict.fromkeys(key for key, *_ in DISK_PARTS)
    of = lambda q: Download.objects.filter(q).aggregate(n=Sum('size'))['n'] or 0
    sizes['general'] = of(Q(device=None, product=None, person=None, account=None))         # (the buildings' directories with them: one part, as the folders they are kept in)
    sizes['device'] = of(Q(person=None, account=None, building=None) & (~Q(device=None) | ~Q(product=None)))
    sizes['people'] = of(~Q(person=None) | ~Q(account=None))
    # What the backups take is what they add: the files and pictures they share with the folders they were kept
    # from are counted with those (once each, however many backups have them).
    counted = set()
    held_in(data / 'files', counted)
    sizes['pictures'] = held_in(data / 'media', counted)
    sizes['backups'] = held_in(data / 'backups', counted)
    sizes['database'] = sum(f.stat().st_size for f in data.iterdir() if f.is_file() and (f.name.startswith('db.sqlite3') or f.name.endswith('.log'))) if data.is_dir() else 0
    whole = held_in(data)
    sizes['other'] = max(whole - sum(sizes[key] for key in ('general', 'device', 'people', 'backups', 'pictures', 'database')), 0)
    sizes['system'] = max(usage.used - whole, 0)
    parts = [{'key': key, 'name': name, 'tint': tint, 'size': sizes[key], 'share': round(100 * sizes[key] / usage.total, 2) if usage.total else 0}
             for key, name, tint in DISK_PARTS]
    found = {'parts': parts, 'total': usage.total, 'used': usage.used, 'free': usage.free, 'kept': whole, 'system': sizes['system'],
             'share': round(100 * usage.used / usage.total) if usage.total else 0, 'low': usage.free < GB}
    cache.set('disk-use', found, 60)
    return found


def room(user):
    """What a login may upload, in bytes: {'each': how large one file may be, 'all': how much the files it has added
    may take in all (None: no limit), 'used': how much they take now}. Its permissions say (Role.file_each and
    files_all, in GB); an admin's are the hosting file's (admin_file_each, admin_files_all)."""
    found = access.role(user)
    if found is None:
        return {'each': 0, 'all': 0, 'used': 0}
    used = Download.objects.filter(links().sight(user).files_q, uploader=user).aggregate(n=Sum('size'))['n'] or 0           # (one made admins only is no longer there for it, nor counted)
    whole = None if found.files_all is None else found.files_all * GB
    return {'each': found.file_each * GB, 'all': whole, 'used': used, 'left': None if whole is None else max(whole - used, 0)}


def size_said(n):
    """A size in a message, as the permissions window writes a limit: "5 GB", "2.5 GB", "800 KB" (not "5.0 GB")."""
    return filesizeformat(n).replace('.0\xa0', '\xa0')


def said(room):
    """A login's room in words, for a page: "up to 5 GB a file, 50 GB in all (12.3 MB used)"."""
    each = f'up to {size_said(room["each"])} per file'
    return each if room['all'] is None else f'{each}, {size_said(room["all"])} total ({size_said(room["used"])} used)'


def told_room(user):
    """A login's room, for a page that adds files: {'room', 'room_said'}."""
    left = room(user)
    return {'room': left, 'room_said': said(left)}


def check_room(user, uploads):
    """Refuses files a login may not add: one larger than its largest, or more than its files may take in all."""
    left = room(user)
    for upload in uploads:
        if upload.size > left['each']:
            raise ValidationError(f'"{called(upload.name)}" is {size_said(upload.size)}; your max file size is {size_said(left["each"])}.')
    coming = sum(upload.size for upload in uploads)
    if left['all'] is not None and left['used'] + coming > left['all']:
        free = max(left['all'] - left['used'], 0)
        raise ValidationError(f'These files total {size_said(coming)}, and only {size_said(free)} of your {size_said(left["all"])} storage quota is left. '
                              'Delete files you no longer need, or ask an admin for a larger quota.')


FILLED = ("The server's disk filled up during the upload, so the files were not kept. "
          'Delete files or backups that are no longer needed, then try again.')


def room_left(request):
    """Refuses a save whose files were let go of as they arrived, the disk being all but full (uploads.OnDisk)."""
    if getattr(request, 'out_of_room', False):
        raise ValidationError(FILLED)


def take(upload, user, tags=(), **fields):
    """A file just uploaded, kept and recorded: a new Download (saved), named as it was uploaded (numbered, if a file
    or a folder in the same folder has that name). fields: what else it is (what it is tied to, its folder, its
    notes); tags: those of its place it carries. Inside a save that is refused, the file goes again
    (pictures.only_if_saved). Its SHA-256
    was worked out as it arrived (uploads.Hashed), so that it is not read again here, while the save holds the
    database; one that was not uploaded by a browser is read for it now."""
    if not upload.size:
        raise ValidationError(f'"{called(upload.name)}" is empty.')
    sha256 = getattr(upload, 'sha256', '')
    if not sha256:
        digest = hashlib.sha256()
        for chunk in upload.chunks():
            digest.update(chunk)
        sha256 = digest.hexdigest()
    filename = called(upload.name)
    # (Who added it, as the bar calls them: an email login by its person's name, never by its address.)
    f = Download(size=upload.size, sha256=sha256, added_by=access.called(user)['name'], uploader=user, **fields)
    f.filename = f.free_name(filename)
    f.file.save(filename, upload, save=False)
    pictures.written(f.file.storage, f.file.name)
    f.full_clean()
    f.save()
    if tags:
        f.tags.set(tags)
    return f


class Going:
    """One of the places for a file on its way (web.sending): held until it is let go of, or else with whatever holds it."""

    def __init__(self, gate):
        self.let_go = weakref.finalize(self, gate.release)


class Sent(FileResponse):
    """A file on its way (handed_out), holding its place (Going) until it has gone: closed, as the web server closes
    every answer once it is sent, or its receiver hangs up."""

    def __init__(self, going, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.going = going

    def close(self):
        try:
            super().close()
        finally:
            self.going.let_go()


def busy(request):
    """What a download is answered while as many files are on their way as may be (web.sending): to try again in a
    moment, as a page, and in the headers a download manager reads."""
    response = render(request, 'registration/busy.html', status=503)
    response['Retry-After'], response['Cache-Control'] = '10', 'no-store'
    return response


def note(request, f, did='downloaded', how=None):
    """A line of the downloads log (security.took): who downloaded a file, or viewed it (previews). how: said of one taken by
    its link, in place of what the file is for (links.given)."""
    user, place = request.user, f.place
    who = 'Someone not logged in' if not user.is_authenticated else 'A guest' if access.is_guest(user) else user.username
    if how is None:
        how = (f' (a file of the device "{place.name}")' if place.kind == 'device' else f' (a file of {place.name})' if place.kind in ('person', 'account', 'building') else '')
    security.took(request, f.pk if did == 'downloaded' else (did, f.pk), '%s %s "%s"%s', who, did, f.filename, how)


class Part:
    """So many bytes of an open file, from where it stands: read as a file is (Sent)."""

    def __init__(self, file, left):
        self.file, self.left, self.close = file, left, file.close

    def read(self, most):
        data = self.file.read(min(most, self.left))
        self.left -= len(data)
        return data


PART = re.compile(r'bytes=(\d{0,18})-(\d{0,18})')
PLAYED = 2 * 1024 * 1024        # bytes: what a player that asks for all the rest of a video is given of it at a time


def part_asked(said, size, most=PLAYED):
    """The part of a file a player asks for (said: PART's two numbers), as (its first byte, its last); None where it asks
    for none that there is, False where it asks for nothing that is a part. All the rest of it ("bytes=4000-") is given
    so much at a time (most): a player asks on as it goes, and one that is paused holds nothing here. A part it names both
    ends of is given whole, as some take nothing less (Safari)."""
    first, last = said
    if not first:
        return (max(size - int(last), 0), size - 1) if last and int(last) else None if last else False
    first = int(first)
    if last and int(last) < first:
        return False
    return (first, min(int(last) if last else first + most - 1, size - 1)) if first < size else None


def unchanged(request, mark, added):
    """Whether the copy a client says it has is this file as it is: by its mark (If-None-Match, as a list or "*"), or,
    where it names none, by the time it was added (If-Modified-Since). A file is never changed where it stands: a new
    one in its place is another file, with its own mark and time; and its time need not be later (a file put back from a
    backup keeps the time it was first added): so a time is the file's only where it is that very time."""
    named = request.headers.get('If-None-Match')
    if named is not None:
        return any(one.strip().removeprefix('W/') in (mark, '*') for one in named.split(','))
    since = parse_http_date_safe(request.headers.get('If-Modified-Since', ''))
    return since is not None and int(added.timestamp()) == since


def shut_in(kind):
    """What a file may do once the browser has opened it (a Content-Security-Policy, by its type): be shown, and nothing else.
    A player is a page the browser makes round the file, and may fetch that; shut in a sandbox besides, it could not. A PDF's
    viewer is walled off by the browser itself, and is the one that may stand in a page of the app's (its preview)."""
    if kind == 'application/pdf':
        return "frame-ancestors 'self'"
    if kind.startswith(('video/', 'audio/')):
        return "default-src 'none'; media-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'"
    return "sandbox; default-src 'none'" + ("; img-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'" if kind else '')


def handed_out(request, f, how=None, viewed=False, save=False):
    """The file itself. What a browser opens by itself (previews.OPENS: a PDF, a picture, a video, a recording, plain text) is
    sent as what it is, to be opened; anything else is sent to be saved, and nobody is told what it might be. (A Download
    button saves either: save.) The browser keeps none of it.

    Noted in the downloads log, with who took it (note; how: what it says of a file taken by its link). viewed: it is shown
    on its own level in Downloads, and the log says that.

    Asked only what it is (HEAD, as a download manager asks before it begins), it is answered with the headers a download has
    and nothing of the file, which the web server would send as it is given: and nothing is noted. Only so many files are on
    their way at once (web.sending): past that, the answer is that the server is busy (busy), and nothing is noted.

    Every file has a mark, its SHA-256, and the time it was added. A client that names the copy it has (unchanged) is told
    that it has it (304), with nothing of the file: nothing is noted, and no place is taken. So a computer that checks a
    list every day fetches it only when it is new.

    Any part may be asked for (one range: part_asked), with the mark or the time (If-Range) so that a part of another file
    that was here is never joined to a part of this one: then the whole of this one is sent. A download cut short is
    taken up again where it stopped, and is noted again; it takes a place for files on their way, as a whole one does.
    A player asks for a part as it plays, which is how a video can be begun in the middle: given so much at a time, in
    places of their own; and so does a viewer reading what it shows a part at a time (a PDF, in Firefox), whose parts are
    places of their own too, and noted as one look. A browser says that it is a player that asks only over HTTPS and to
    the computer it is on, and an old one (Safari before 16.4) never does: of a browser that says nothing, that it asks
    for a part of a video tells. What says it is no browser and asks for one is a download taken up again by a tool,
    given all the rest at once (not every tool asks on), and noted."""
    kind = '' if save else previews.opened_as(f)
    viewed = viewed and bool(kind)
    named = 'Mozilla/' in request.headers.get('User-Agent', '')          # (what every browser's name begins with)
    wants = request.headers.get('Sec-Fetch-Dest') or ('video' if 'Range' in request.headers and named else '')
    plays = kind.startswith(('video/', 'audio/')) and (viewed or wants in ('video', 'audio'))
    mark, added = f'"{f.sha256 or f.pk}"', http_date(f.added.timestamp())
    if request.method in ('GET', 'HEAD') and unchanged(request, mark, f.added):
        response = HttpResponse(status=304)
        response['ETag'], response['Last-Modified'], response['Cache-Control'] = mark, added, 'private, no-store'
        del response['Content-Type']            # (nothing is sent to be of a type)
        return response
    asked = PART.fullmatch(request.headers.get('Range', '')) if request.method == 'GET' else None
    if asked and request.headers.get('If-Range', mark) not in (mark, added):         # (it has a part of another file that was here: the whole of this one, then)
        asked = None
    part, going, opened = False, None, None
    try:
        size = f.file.size
        browser = viewed or 'Sec-Fetch-Dest' in request.headers or named
        part = part_asked(asked.groups(), size, PLAYED if plays and browser else size) if asked else False
        if request.method != 'HEAD' and part is not None:
            gate = web.playing if part and (plays or viewed) else web.sending
            if not gate.acquire(blocking=False):
                return busy(request)
            going = Going(gate)
            opened = f.file.open('rb')
    except OSError:                 # (its row is here and the file is not: a restore without the files, say)
        if going:
            going.let_go()
        raise Http404
    if part is None:
        response = HttpResponse(status=416)
        response['Content-Range'] = f'bytes */{size}'
    elif part:
        first, last = part
        opened.seek(first)
        response = Sent(going, Part(opened, last - first + 1), status=206, content_type=kind)
        response['Content-Range'], response['Content-Length'] = f'bytes {first}-{last}/{size}', str(last - first + 1)
        if not plays and not viewed:        # (a download taken up again)
            note(request, f, 'downloaded', how)
        elif viewed and not first:          # (its beginning: the rest of it is asked for as it plays)
            note(request, f, 'viewed', how)
    elif request.method == 'HEAD':
        response = HttpResponse()
        response['Content-Length'] = str(size)
    else:
        note(request, f, 'viewed' if viewed else 'downloaded', how)
        response = Sent(going, opened)
    response['Content-Type'] = f'{kind}; charset={previews.charset(f)}' if kind == 'text/plain' else kind or 'application/octet-stream'
    response['Content-Disposition'] = content_disposition_header(not kind, f.filename) or 'inline'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Security-Policy'] = shut_in(kind)
    if kind == 'application/pdf':
        response['X-Frame-Options'] = 'SAMEORIGIN'
    response['Accept-Ranges'], response['ETag'], response['Last-Modified'] = 'bytes', mark, added
    response['Cache-Control'] = 'private, no-store'
    return response


@receiver(post_delete, sender=Download)
def _let_go(sender, instance, **kwargs):
    """A file whose row is gone goes too, once the change has gone through, unless another row records it by then."""
    name, storage = instance.file.name, instance.file.storage
    if not name:
        return

    def remove():
        if not Download.objects.filter(file=name).exists():
            try:
                storage.delete(name)
                previews.forget(name)           # (and what was shown of it)
            except OSError:
                pass
    transaction.on_commit(remove, robust=True)
