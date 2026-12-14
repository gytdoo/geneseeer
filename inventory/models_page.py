"""Models: the catalog of what we have models of, devices and supplies alike.

Each model has a page of its own: its picture, where every one of them is, its guides, its supplies and its files
(for every device of it: a driver, its firmware). The catalog as a whole is shown on the Inventory page, gathered by
kind. The roles given the inventory can look. With Edit on, the roles that edit it change a model where it is shown,
on its page or on its card on Inventory (save_models is what both pages' Save runs), and the roles that manage device
and model files delete its files on its page, with the same Save. Adding needs no Edit: a model from Inventory's Add
button, its files on its page.
"""
from itertools import zip_longest

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import access, catalog, downloads, downloads_page, links, paths, people, security, stack
from .models import Building, Device, DeviceType, Download, Drop, Item, Place, Product, kept_lines, picks, same
from .pages import after, as_seen, asked_by_script, by_text, changed_note, columns, discard, for_part, how_many, number, ordered, posted, save_from, seen, some, sorting, still_there, text


def stands(product):
    """How a model stands, as its own page shows it and its Save would write it (see pages.seen)."""
    return seen(product.maker, product.name, product.kind, product.notes, product.picture.name, product.links, sorted(supply.label for supply in product.supplies.all()))       # (its supplies as the page sends them: by name)


def all_shown(user, product):
    """Whether this login is shown everything recorded with a model: each device of it, each line of it in a cart, on a
    shelf or with someone, and its files (which a login not shown them would take away unseen: downloads.may_go). Deleting a
    model, or merging it into another, changes all of these: a login shown only some of them may do neither, as People
    and the map refuse it what they do not show it."""
    see = access.visible_to(user)
    lines = product.items.all()
    return not (product.devices.exclude(access.gear(see)).exists()
                or lines.filter(device__isnull=False).exclude(access.gear(see, 'device__')).exists()
                or lines.filter(device__isnull=True, person__isnull=False).exclude(person__in=people.shown_to(user)).exists()
                or (product.downloads.exists() and not (downloads.may_go(user, product.downloads) and downloads.model_seen(see, product.pk))))


def follow(devices, was, now):
    """Of these devices, those that go by a model's name (a device with no name of its own is given its model's:
    Device.clean) take the name it goes by now, and so do their cable records with no jack, which are filed under a
    device's name (as when a device is renamed: Device.save); their forms, open on a map, are no longer how they stand.
    Every one of them, whoever renames the model: the name is the model's. Returns how many followed."""
    was, now = was[:100], now[:100]
    if was == now:
        return 0
    named = devices.filter(name=was)
    Drop.objects.filter(pk__in=named.exclude(drop=None).values('drop'), x=None, label=was).update(label=now)
    return named.update(name=now, updated=timezone.now())


def merge(gone, kept):
    """Two models that are one: everything recorded with the one merged away goes to the one kept, which is the model of
    its devices and of its lines from then on, and a device that went by the name of the one merged away goes by the
    kept one's (its cable record with it, as when a device is renamed: Device.save). Its files go along, each numbered
    where the kept one has one of that name, as a second upload is; so do its supplies, the models it is a supply of,
    and its links (one to an address); its kind, notes and picture fill in where the kept one has none. Then it is
    deleted. Returns what moved, in words, for the page and the log."""
    if gone.pk == kept.pk:
        raise ValidationError(f'{gone.label} cannot be merged into itself. Select another model.')
    now = timezone.now()
    follow(gone.devices.all(), gone.label, kept.label)
    devices = gone.devices.update(product=kept, updated=now)          # (their forms, open on a map, are no longer how they stand)
    Device.objects.filter(pk__in=gone.items.exclude(device=None).values('device')).update(updated=now)
    lines = gone.items.update(product=kept)
    files, renamed = list(gone.downloads.filter(device=None, person=None)), []
    for f in files:
        f.product = kept
        name = f.free_name(f.filename)
        if name != f.filename:
            renamed.append(name)
        Download.objects.filter(pk=f.pk).update(product=kept, filename=name, key=same(name))          # (known by its name in its place, as every file is: the next one numbered reads it)
    has = set(kept.supplies.values_list('pk', flat=True)) | {kept.pk}
    supplies = list(gone.supplies.exclude(pk__in=has))
    kept.supplies.add(*supplies)
    fits = list(gone.fits.exclude(pk=kept.pk).exclude(supplies=kept))
    for model in fits:
        model.supplies.add(kept)
    there = {link.get('url') for link in kept.links}
    links = [link for link in gone.links if link.get('url') not in there]
    kept.links = kept.links + links
    filled = [what for what in ('kind', 'notes') if not getattr(kept, what) and getattr(gone, what)]
    for what in filled:
        setattr(kept, what, getattr(gone, what))
    if gone.picture and not kept.picture:
        kept.picture, gone.picture = gone.picture.name, ''            # (the same file, now the kept one's: nothing is written again)
        filled.append('picture')
    discard(gone.picture)
    kept.save()
    gone.delete()
    counted = lambda n, one, many: f'{n:,} {one if n == 1 else many}'
    said = [counted(n, one, many) for n, one, many in ((devices, 'device', 'devices'), (lines, 'line', 'lines'), (len(files), 'file', 'files'), (len(supplies), 'supply', 'supplies'),
                                                  (len(fits), 'model it is a supply of', 'models it is a supply of'), (len(links), 'link', 'links')) if n]
    if renamed:
        said.append('files renamed: ' + ', '.join(renamed))
    if filled:
        said.append('its ' + ' and '.join(filled))
    return ', '.join(said) or 'nothing recorded with it'


def merged_into(request, product, p):
    """The model a model's page says this one is to be merged into (Merge into, picked: picker.js), if it says one."""
    said = picks(request.POST.getlist(p + 'merge'))
    text, pk = said[0] if said else ('', None)
    if pk is None and not text:
        return None
    into = Product.picked(pk) if pk is not None else Product.match(text)
    if into is None:
        raise ValidationError(f'"{text}" is not in the catalog. Select the model to merge {product.label} into.')
    return into


def logged(request, said, *values):
    """A line for the activity log, of what this save did beyond what its page is told (what a login is not shown, a
    merge's whole account): written once the save has gone through, just before its own line (pages.save_from). A
    save refused leaves none."""
    request.once_saved.append(lambda: security.changes.info(said, request.user.username, *values))


def save_models(request, did):
    named = []                  # the models added, or renamed: lines typed under their names before can be tied to them
    changed = []                # the models changed by this save, for the page and the log to say
    sent = posted(request, 'm')
    models = list(Product.objects.filter(pk__in=sent))
    still_there(sent, models, 'A model')
    for product in models:
        # (As it stands by now: one merged into it earlier in this same Save has given it more, which a merge of it in
        # turn takes along. One deleted meanwhile is not there to change.)
        product = Product.objects.filter(pk=product.pk).first()
        if product is None:
            continue
        p = f'm{product.pk}-'
        if p + 'seen' in request.POST:              # (its own page: a card sends no mark, and only what was changed on it)
            as_seen(request, p + 'seen', stands(product))
        into = merged_into(request, product, p)
        if into is not None:                    # (merged, it is deleted: a Delete ticked with it is done by the merge)
            if not all_shown(request.user, product):
                raise ValidationError(f'Your account cannot merge {product.label} into another model: some of what is recorded with it is not shown to your account. Ask an admin.')
            label, moved = product.label, merge(product, into)
            did.append(f'Merged {label} into {into.label}: {moved}.')          # (what moved as it is now: a file added or renamed by this Save renumbered there, say)
            logged(request, '%s merged the model "%s" into "%s": %s', label, into.label, moved)
            request.merged_into = into
            continue
        if request.POST.get(p + 'remove'):
            if not all_shown(request.user, product):            # (its devices would be left without it, and its files would go with it)
                raise ValidationError(f'Your account cannot delete {product.label}: some of what is recorded with it is not shown to your account. Ask an admin.')
            discard(product.picture)
            files = list(product.downloads.values_list('filename', flat=True))
            product.delete()                    # devices of this model stay, without a model; its files go with it (models.Download.product)
            did.append(f'Deleted {product.label}' + (f', and with it its {len(files):,} file{"" if len(files) == 1 else "s"}' if files else '') + '.')          # (those added by this Save too)
            if files:                           # (said in the log, which only admins read: the page tells a role without them nothing of them)
                logged(request, '%s deleted the model "%s", and with it its files: %s', product.label, ', '.join(files))
            continue
        was = [product.maker, product.name, product.kind, product.notes, product.links]
        for field in ('maker', 'name', 'kind', 'notes'):            # a card sends fewer of these than the model's page does
            if p + field in request.POST:
                setattr(product, field, kept_lines(request.POST[p + field]) if field == 'notes' else text(request, p + field))
        if p + 'linkurl' in request.POST:           # a line for each: its name, or none, and its address (a line with no address is none)
            product.links = [{'label': ' '.join(label.split()), 'url': url.strip()}
                             for label, url in zip_longest(request.POST.getlist(p + 'linklabel'), request.POST.getlist(p + 'linkurl'), fillvalue='') if url.strip()]
        if request.POST.get(p + 'nopicture'):
            discard(product.picture)
        elif request.FILES.get(p + 'picture'):
            discard(product.picture)
            product.picture = request.FILES[p + 'picture']
        elif was == [product.maker, product.name, product.kind, product.notes, product.links]:
            was = None                              # nothing about it was changed: it is left alone
        if was:
            product.full_clean()                    # (renamed onto another model's name, it is refused: merge the two instead)
            product.save()
            if was[:2] != [product.maker, product.name]:
                named.append(product)
                old = f'{was[0]} {was[1]}'.strip()
                # (Every device named after it follows it, but only those this login is shown are counted to it: of the
                # rest it is told nothing, not even how many there are.)
                shown = product.devices.filter(access.gear(access.visible_to(request.user)), name=old[:100]).count()
                renamed = follow(product.devices.all(), old, product.label)
                if shown:
                    did.append(f'Renamed {shown:,} device{"" if shown == 1 else "s"} named after {product.label}.')
                if renamed != shown:            # (the log, which admins read, says how many in all)
                    logged(request, '%s renamed the model "%s" to "%s", and with it %s named after it, %s of them not shown to that login',
                           old, product.label, f'{renamed:,} device{"" if renamed == 1 else "s"}', f'{renamed - shown:,}')
                # (What holds lines of it shows them under the name it had, and its form, open on the map, would send
                # them so: that form is no longer how things stand, and is told so when it is saved.)
                Device.objects.filter(pk__in=Item.objects.filter(product=product, device__isnull=False).values('device')).update(updated=timezone.now())
            changed.append(product.label)
        if p + 'supply' in request.POST:
            took = set(product.supplies.values_list('pk', flat=True))
            takes = []
            for label, picked in picks(request.POST.getlist(p + 'supply')):         # (each picked, by its number; one typed, by its very name)
                if not label and picked is None:
                    continue
                supply = Product.picked(picked) if picked is not None else Product.match(label)
                if not supply:
                    raise ValidationError(f'"{label}" is not in the catalog. Add it to the catalog first, then select it here.')
                if supply.pk != product.pk:
                    takes.append(supply)
            product.supplies.set(takes)
            if {supply.pk for supply in takes} != took:
                changed.append(product.label)
    if changed:
        did.append(changed_note(changed))
    if text(request, 'new-name'):
        product = Product(maker=text(request, 'new-maker'), name=text(request, 'new-name'), kind=text(request, 'new-kind'),
                          notes=kept_lines(request.POST.get('new-notes')))
        if request.FILES.get('new-picture'):
            product.picture = request.FILES['new-picture']
        product.full_clean()                        # (one of a name the catalog has is refused: its key is taken)
        product.save()
        did.append(f'Added {product.label}.')
        request.leads_to = reverse('model', args=[product.pk]), 'Open its page'
        named.append(product)
    catalog.relink(named)


def opened_in(request):
    """The building a model's page is narrowed to, if this login may see it: the one it was come to from on
    Inventory, opened at the top there ("building") or a level down from a type ("in"); and whether it was the latter."""
    g = request.GET
    building = Building.objects.filter(pk=number(g, 'building') or number(g, 'in') or 0, hidden__in=access.visible_to(request.user)).first()
    return building, building is not None and not number(g, 'building')


def way_up(request, filed, count):
    """The lines over a model's heading, as Inventory's stack has them: the buildings' inventory (the one building it
    was come to from, if any), then the type its card is under there (with the models of which none are recorded,
    for one of those); or, come to a level down from the type, every building's, the type, then that building."""
    building, by_kind = opened_in(request)
    by_kind = by_kind and bool(filed)
    asked = QueryDict(mutable=True)
    if building and not by_kind:
        asked['building'] = building.pk
    front = reverse('inventory') + (f'?{asked.urlencode()}' if asked else '')
    top = building if building and not by_kind else None
    up = [stack.choice(f'building:{top.pk if top else "all"}', front, top.name if top else 'All buildings', icon='building')]
    if filed:
        if not count:
            asked['show'] = 'all'
        asked['kind'] = filed
        kind = DeviceType.objects.filter(name=filed).first()
        up.append(stack.choice(f'kind:{filed}', f'{reverse("inventory")}?{asked.urlencode()}', filed, icon=kind.icon if kind else 'box', tint=kind.color if kind else 'var(--of-held)'))
    if by_kind:
        asked['in'] = building.pk
        up.append(stack.choice(f'building:{building.pk}', f'{reverse("inventory")}?{asked.urlencode()}', building.name, icon='building'))
    return up


def whereabouts(product, user):
    """Where the ones we have of a model are, of what this login is shown: on the map, in carts and on shelves,
    with people (those it is shown)."""
    see = access.visible_to(user)
    placed = [d for d in product.devices.select_related('type', 'floor__building', 'room') if access.sees_gear(see, d)]
    held = [i for i in product.items.filter(Q(device__isnull=False) | Q(person__in=people.shown_to(user))).select_related('person__building', 'device__type', 'device__room', 'device__floor__building')
            if i.person_id or (i.device_id and access.sees_gear(see, i.device))]
    return placed, held, len(placed) + sum(i.quantity for i in held)


def homes(placed, held, see):
    """How many of a model each building has, as its page narrowed to that building lists them: {building: how
    many}. What someone carries counts in the building they are based in."""
    n = {}
    add = lambda b, k: n.__setitem__(b, n.get(b, 0) + k)
    for d in placed:
        add(d.floor.building, 1)
    for i in held:
        b = i.device.floor.building if i.device_id else people.building_of(i.person, see)
        if b is not None:
            add(b, i.quantity)
    return n


def located(row):
    """Where a row of a model's list stands, as Location puts it in order: its building, its room, and what it is (a
    device on the map, or the one that holds a line). A line someone carries stands in their building, by no name: who
    carries it is shown only to some logins."""
    kind, x = row
    if kind == 'held' and not x.device_id:
        return x.person.building.name if x.person.building_id else '', '', ''
    d = x.device if kind == 'held' else x
    return d.floor.building.name, d.room.label if d.room_id else '', d.name


# What a model's list of where each one is can be sorted by (pages.ordered), and what its Sort menu calls them: a row is
# ('placed', a device on the map) or ('held', a line in a cart, on a shelf or with someone). By Location to begin with.
# (By Name: the devices that have a name of their own, those on the map; a line that is held is known by where it is.)
PLACE_SORTS = {'name': lambda r: by_text(r[1].name) if r[0] == 'placed' else '', 'location': lambda r: by_text(*located(r)), 'qty': lambda r: 1 if r[0] == 'placed' else r[1].quantity,
               'specs': lambda r: by_text(r[1].specs), 'notes': lambda r: by_text(r[1].notes)}
PLACE_MENU = [('name', 'Name'), ('location', 'Location'), ('-qty', 'Quantity'), ('specs', 'Specs'), ('notes', 'Notes')]


def in_stock(products, user):
    """How many we have of each of these, {id: count}, of what this login is shown, without asking about each one in turn."""
    see, ids = access.visible_to(user), [p.pk for p in products]
    have = dict.fromkeys(ids, 0)
    have.update(how_many(Device.objects.filter(access.gear(see), product__in=ids), 'product_id'))
    held = Item.objects.filter(product__in=ids).filter(Q(person__in=people.shown_to(user)) | access.gear(see, 'device__'))
    for pk, quantity in held.values_list('product_id', 'quantity'):
        have[pk] += quantity
    return have


def save_model_page(request, did):
    """A model's page's Save: its files (for a role that manages device and model files: each kind of change is checked
    by downloads_page.save_files), then the model (for one that edits the inventory). The files first: a model this
    Save merges into another takes along the files added and renamed in it, and one it deletes, its files with it."""
    request.FILES                           # (what was sent is read in full first: a file let go of as it came, the disk all but full,
    downloads.room_left(request)            # refuses the whole Save, and the page says why, as Downloads does)
    edits = access.can(request.user, 'inventory', 'edit')
    if posted(request, 'm') and not edits:
        raise ValidationError('Your account cannot change this model, only its files.')
    if posted(request, 'f') or request.FILES.getlist('new-file'):
        downloads_page.save_files(request, did)
    if edits:
        save_models(request, did)


@for_part('inventory', changes=('device_files',))
def model_page(request, pk):
    """One model: what it is, its picture, where every one of them is, and its files."""
    product = get_object_or_404(Product, pk=pk)
    if request.method == 'POST':
        answer = save_from(request, save_model_page, 'inventory', 'models')
        into = getattr(request, 'merged_into', None)
        if into is not None and not Product.objects.filter(pk=pk).exists():          # (merged: on to the one it was merged into)
            return JsonResponse({'ok': True, 'go': reverse('model', args=[into.pk])}) if asked_by_script(request) else redirect('model', into.pk)
        return after(request, answer, not Product.objects.filter(pk=pk).exists(), 'inventory')
    see = access.visible_to(request.user)
    placed, held, count = whereabouts(product, request.user)
    # The buildings it is in, each with how many are there: the page narrowed to one of them lists those alone, and
    # leads back up the way it was come to (opened_in). Each is chosen in place (form[data-live], ui.js).
    there, (at, by_kind) = homes(placed, held, see), opened_in(request)
    if at is not None:
        placed = [d for d in placed if d.floor.building_id == at.pk]
        held = [i for i in held if (i.device.floor.building_id if i.device_id else i.person.building_id) == at.pk]
    key = 'in' if by_kind else 'building'
    places = ([{**stack.choice('building:all', '?', 'All buildings', n=count, set='building=', clears='in rows', icon='building'), 'on': at is None}]
              + [{**stack.choice(f'building:{b.pk}', f'?{key}={b.pk}', b.name, n=n, set=f'{key}={b.pk}', clears='rows', icon='building'), 'on': b == at}
                 for b, n in sorted(there.items(), key=lambda t: by_text(t[0].name))]) if len(there) > 1 else []
    supplies, fits = list(product.supplies.all()), list(product.fits.all())
    have = in_stock(supplies + fits, request.user)
    # Where its card is on Inventory, for the way back up: the cards go by what a thing is there, which for a device
    # on the map is its type, whatever its model is filed under. Most of them decide (none at all: its category).
    under = {}
    for d in placed:
        under[d.type.name] = under.get(d.type.name, 0) + 1
    for i in held:
        under[product.kind or 'Other items'] = under.get(product.kind or 'Other items', 0) + i.quantity
    user, editing = request.user, access.editing(request)
    theirs = access.can(user, 'device_files') and downloads.model_seen(see, product.pk)          # (its files, for this login)
    if editing and access.can(user, 'inventory', 'edit'):          # (renamed, its files' links change: said before Save)
        product.warns = links.rename_warns(product.label, links.renames('model', user).get(product.pk))
    # (Where each one is, in the order asked for, a hundred rows to begin with: a district's most common model has
    # thousands. What this login is not shown of them, their specs and notes, it does not sort by either.)
    sorts = {key: how for key, how in PLACE_SORTS.items() if access.sees_details(user) or key not in ('specs', 'notes')}
    sort = sorting(request.GET, sorts, 'location')
    rows, found, more = some(ordered([('held', i) for i in held] + [('placed', d) for d in placed], sort, sorts), request.GET)
    # The list's columns that say something in the rows drawn (pages.columns): a device on the map has a name and is
    # one, a line that is held has a quantity and no name of its own.
    details = access.sees_details(user)
    cols = columns(rows, sort, name=lambda r: r[0] == 'placed', qty=lambda r: r[0] == 'held', specs=lambda r: details and r[1].specs, notes=lambda r: details and r[1].notes)
    return render(request, 'inventory/model.html', {
        'p': product, 'seen': stands(product), 'rows': rows, 'cols': cols, 'found': found, 'more': more, 'count': count,
        'several': at is None and Building.objects.filter(hidden__in=see).count() > 1,          # (each row names its building: where there are several, and none is chosen)
        'sort': sort, 'sorts': [(key, label) for key, label in PLACE_MENU if key.lstrip('-') in sorts],
        'at': at, 'here': len(placed) + sum(i.quantity for i in held), 'places': stack.rows('Buildings', places, find='Find a building') if places else None,
        'up': way_up(request, max(under, key=under.get) if under else product.kind, count),
        'supplies': [{'p': x, 'n': have[x.pk]} for x in supplies], 'fits': [{'p': x, 'n': have[x.pk]} for x in fits],
        # Its files, for every device of it (a driver, its firmware), for the roles given device and model files; and
        # which of the page's two parts this login changes while editing: the model, its files, or both.
        # (each as its access shows it to this login: an admins-only one to an admin alone, one kept in the network
        # not taken from outside it: links.described)
        'files': links.described(downloads.listed(Download.objects.filter(Place('model', product).files(), links.sight(user).files_q)), user) if theirs else None,
        'files_home': paths.of_place(Place('model', product), paths.Known()) if theirs else '',
        'edits_model': editing and access.can(user, 'inventory', 'edit'), 'edits_files': editing and theirs and access.can(user, 'device_files', 'edit'),
        'adds_files': theirs and access.can(user, 'device_files', 'edit'),          # (Add files, Edit on or not: Edit is for deleting them)
        'files_for': 'model', **downloads.told_room(user),
        'kinds': Product.kinds() if editing else []})                # (offered while a category is typed)

