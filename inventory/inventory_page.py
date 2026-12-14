"""The Inventory page: everything we have and where it is.

One list of the devices on the map, what carts and storage shelves hold and what people carry, with one set of
filters and exports. Its panel is a stack, as the map's is (stack.py): at the front every building's, or one
building's, switched as the map's front is; a type of item (or what is on a switch) is a level down, and a model's
own page a level under that. With Edit on, the roles that edit it change it where it is shown: a model on its card,
a device or a held line in its row of the list, with one Save for the page. Where a device stands is changed on the
map, which a row leads to.
"""
import ipaddress

from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.shortcuts import render
from django.utils import timezone

from . import access, exports, people, stack
from .map_page import change_device
from .models import SIZES, Building, Device, DeviceType, Item, Person, Product, Room, catalog_order, kept_lines, natural, picks
from .models_page import save_models
from .pages import as_a_room, batches, by_text, changed_note, columns, for_part, number, ordered, posted, save_from, shares, some, sorting, still_there, text, words

HELD = 'var(--of-held)'     # the color of things that are held somewhere, not placed on the map (tokens.css)


def asked_building(g):
    """The building the page is narrowed to, by its number: the one opened at the front ("building"), or one a
    level down from a type ("in": the type's own in that building). 0 for none."""
    return number(g, 'building') or number(g, 'in') or 0


def picked(request):
    """The building and the switch named in the filters, if this login may see them (a switch, only where it is
    shown the wiring: what is plugged into it is wiring)."""
    see, g = access.visible_to(request.user), request.GET
    building = Building.objects.filter(pk=asked_building(g), hidden__in=see).first()
    switch = Device.objects.filter(access.gear(see), pk=number(g, 'switch') or 0).first() if access.sees_wiring(request.user) else None
    return building, switch


# The page is made in two passes. Everything that was asked for is counted by the database, and the devices to be
# listed are put in order from the few columns their order goes by (device_keys); only the hundred or so that are
# drawn are then read in full (all of them, for a file, as the columns it has: exports.device_rows). A list of
# thousands costs what its first screen costs.
SHOWN = ('floor__building', 'room', 'type', 'product', 'person', 'holder__type')                                # what a row of the list mentions


def devices(request, switch, anywhere=False):
    """The devices asked for by the page's filters, of those this login may see (anywhere: in every building)."""
    see, g, q = access.visible_to(request.user), request.GET, request.GET.get('q', '')
    qs = Device.objects.filter(access.gear(see))
    if asked_building(g) and not anywhere:
        qs = qs.filter(floor__building_id=asked_building(g))
    if number(g, 'switch') and access.sees_wiring(request.user):         # what lands on it: by a network cable, or (a phone on a phone system) by another cable into a jack that does
        qs = qs.filter(Q(drop__switch_port__switch=switch) | Q(switch_port__switch=switch) | Q(cables__to_jack__switch_port__switch=switch)).distinct() if switch else qs.none()
    user = request.user
    for word in words(as_a_room(q)):           # (each found by what this login is shown of it)
        found = (Q(name__icontains=word) | Q(type__name__icontains=word) | Q(product__name__icontains=word) | Q(product__maker__icontains=word)
                 | Q(room__number__icontains=word) | Q(room__name__icontains=word) | Q(floor__building__name__icontains=word))
        if access.sees_addresses(user):
            found |= Q(ip__icontains=word) | Q(mac__icontains=word)
        if access.sees_details(user):
            found |= Q(serial__icontains=word) | Q(notes__icontains=word) | Q(memory__icontains=word) | Q(storage__icontains=word)
        if access.sees_equipment(user):
            # (Who is based in its room is asked as a question of its own, not by joining the people on: a join for
            # every word typed multiplies the rows the database has to go through, word by word.)
            found |= Exists(Person.objects.filter(rooms=OuterRef('room')).filter(Q(last_name__icontains=word) | Q(first_name__icontains=word)))
            found |= Q(person__in=people.shown_to(user)) & (Q(person__last_name__icontains=word) | Q(person__first_name__icontains=word))
        qs = qs.filter(found)
    return qs


def held_lines(request, building, anywhere=False):
    """What carts hold, people carry and storage keeps, of what the page's filters ask for: the lines themselves,
    before who may see what holds them. building: the one asked for, if this login may see it (see picked);
    anywhere: in every building."""
    g, q, user = request.GET, request.GET.get('q', ''), request.user
    qs = Item.objects.filter(Q(person__isnull=True) | Q(person__in=people.shown_to(user)))         # (what someone it is not shown carries is, to it, not there)
    if asked_building(g) and not anywhere:           # held there, or carried by someone based there
        qs = qs.filter(Q(device__floor__building=building) | Q(person__building=building)) if building else qs.none()
    for word in words(q):
        found = (Q(name__icontains=word) | Q(product__name__icontains=word) | Q(product__maker__icontains=word) | Q(product__kind__icontains=word)
                 | Q(product__notes__icontains=word) | Q(device__name__icontains=word) | Q(device__floor__building__name__icontains=word))
        if access.sees_details(user):
            found |= Q(notes__icontains=word) | Q(memory__icontains=word) | Q(storage__icontains=word)
        if access.sees_equipment(user):
            found |= Q(person__in=people.shown_to(user)) & (Q(person__last_name__icontains=word) | Q(person__first_name__icontains=word))
        qs = qs.filter(found)
    return qs


def held(request, building):
    """Those lines in full, as (item, its building if it has one, where in words, sort of place): what is held in
    something the reader may not see is left out. What the lines mention is read once each, however many lines
    mention it (a cart holds dozens of lines, and one model is carried by hundreds of people), and outlines and
    routes, which no list shows, are not read at all."""
    see, lines = access.visible_to(request.user), held_lines(request, building)
    models = {p.pk: p for p in Product.objects.filter(pk__in=lines.values('product_id')).defer('links')}
    holders = {d.pk: d for d in Device.objects.filter(pk__in=lines.values('device_id')).select_related('type', 'room', 'floor__building').defer('route', 'links', 'room__points')}
    carriers = {p.pk: p for p in Person.objects.filter(pk__in=lines.values('person_id')).select_related('building')}
    named = (set(carriers) if people.sees_everyone(request.user) else set(people.shown_to(request.user).values_list('pk', flat=True))) if access.sees_equipment(request.user) else set()     # (who, to whom)
    out = []
    for i in lines:
        # (What the lines mention was read a moment before the lines were. A line saved in that moment may mention
        # something that is not among them: that one is left to be read by itself, when it is asked for.)
        if i.product_id in models:
            i.product = models[i.product_id]
        if i.device_id:
            if i.device_id in holders:
                i.device = holders[i.device_id]
            d = i.device
            if not access.sees_gear(see, d):
                continue
            out.append((i, d.floor.building, f'in {d.name}' + (f', {d.room.label}' if d.room else ''), 'store' if d.type.role == 'storage' else 'cart'))
        elif i.person_id:
            if i.person_id in carriers:
                i.person = carriers[i.person_id]
            out.append((i, people.building_of(i.person, see), f'with {i.person.name}' if i.person_id in named else 'with a person', 'person'))
    return out


def held_counted(request, building):
    """The same lines, only counted, as the cards want them: a row for each kind, model and sort of place, with how many."""
    see, lines = access.visible_to(request.user), held_lines(request, building).order_by()
    kept = lines.filter(access.gear(see, 'device__'), device__isnull=False).values_list('product__kind', 'product_id', 'device__type__role').annotate(n=Sum('quantity'))
    carried = lines.filter(device__isnull=True, person__isnull=False).values_list('product__kind', 'product_id').annotate(n=Sum('quantity'))
    return ([{'place': 'store' if role == 'storage' else 'cart', 'n': n, 'kind': kind or 'Other items', 'icon': 'box', 'model_id': model} for kind, model, role, n in kept]
            + [{'place': 'person', 'n': n, 'kind': kind or 'Other items', 'icon': 'box', 'model_id': model} for kind, model, n in carried])


def kind_by_building(request, switch, kind, where):
    """How much of a type each building has, as the page narrowed to that building would count it: {building id:
    how many}. Devices of that type there, what carts and storage there hold of it, and what the people based
    there carry of it."""
    see, n = access.visible_to(request.user), {}
    add = lambda pairs: [n.__setitem__(b, n.get(b, 0) + k) for b, k in pairs if b]
    if where in ('', 'map'):
        add(devices(request, switch, anywhere=True).filter(type__name=kind).order_by().values_list('floor__building_id').annotate(k=Count('pk', distinct=True)))
    lines = held_lines(request, None, anywhere=True).order_by()
    lines = lines.filter(Q(product=None) | Q(product__kind='')) if kind == 'Other items' else lines.filter(product__kind=kind)
    if where in ('', 'cart', 'store'):
        kept = lines.filter(access.gear(see, 'device__'), device__isnull=False)
        kept = kept.filter(device__type__role='storage') if where == 'store' else kept.exclude(device__type__role='storage') if where == 'cart' else kept
        add(kept.values_list('device__floor__building_id').annotate(k=Sum('quantity')))
    if where in ('', 'person'):
        add(lines.filter(device__isnull=True, person__isnull=False).values_list('person__building_id').annotate(k=Sum('quantity')))
    return n


PLACES = {'map': 'on the map', 'cart': 'in carts', 'person': 'with people', 'store': 'in storage'}
ORDER = list(PLACES)          # (where two places hold as many, they are said in this order)


def computing():
    """The types and kinds of things that have memory and storage: those that behave as a computer, and what is
    placed as one (a laptop in a cart: DeviceType.ALIKE)."""
    return {*DeviceType.objects.filter(role='computer').values_list('name', flat=True), *DeviceType.ALIKE}


def by_address(text):
    """What places a row by its IP address: addresses in number order, then anything else written there."""
    try:
        return (0, int(ipaddress.ip_address(text)), [])
    except ValueError:
        return (1, 0, by_text(text)) if text else ()


# What the list and the cards can each be sorted by (see pages.ordered), and what the Sort menu calls them.
# A name with a - in front starts with the largest.
LIST_SORTS = {
    'type': lambda r: by_text(r['kind'], r['name'], r['building']), 'name': lambda r: by_text(r['name']), 'qty': lambda r: r['n'],
    'location': lambda r: by_text(r['building'] or r['where'], r['where']), 'person': lambda r: by_text(*r['whose']), 'ip': lambda r: by_address(r['ip'])}
CARD_SORTS = {         # (a card's model as bare columns, c['about']: kind, maker, name)
    'qty': lambda c: c['n'], 'name': lambda c: by_text(c['about'][2] if c['about'] else c['kind']),
    'maker': lambda c: by_text(c['about'][1], c['about'][2]) if c['about'] else ()}
SORT_MENU = [('type', 'Type'), ('name', 'Name'), ('-qty', 'Quantity'), ('maker', 'Manufacturer'), ('location', 'Location'),
             ('person', 'Assigned to'), ('ip', 'IP address')]
NOBODY = ('', '')           # whose a row is, as it is put in order by ('whose': last name, first name, as People lists them): nobody's, or of nobody this login is told of


def listed_by(user, kind):
    """What this login's list may be sorted by: never by what it is not shown (whose a device is, its address), nor by
    type where one is chosen (every row is of it: the list is then by name, unless another order is asked for)."""
    return {key: how for key, how in LIST_SORTS.items() if {'person': access.sees_equipment(user), 'ip': access.sees_addresses(user), 'type': not kind}.get(key, True)}


def unused(g):
    """The models "Unused models" adds to the cards as the page now stands: those of the catalog that the page's
    search and kind ask for, and of which nothing is recorded anywhere. None where the page is narrowed to a
    building, a sort of place or a switch: nothing that is nowhere is in one of those."""
    if any(g.get(key) for key in ('building', 'in', 'where', 'switch')):
        return Product.objects.none()
    found = Product.objects.filter(~Exists(Device.objects.filter(product=OuterRef('pk'))), ~Exists(Item.objects.filter(product=OuterRef('pk'))))
    if g.get('kind'):
        found = found.filter(kind=g['kind'])
    for word in words(g.get('q', '')):
        found = found.filter(Q(maker__icontains=word) | Q(name__icontains=word) | Q(notes__icontains=word) | Q(kind__icontains=word))
    return found


def by_model(request, rows, colors, sort):
    """The same things as the list, gathered by what they are: a section for each kind, and in it a card for each
    model with how many there are and roughly where. Things with no model recorded share one card per kind, so
    nothing drops out of sight. With "Unused models" asked for, the models we have none of are shown too.
    sort: one of CARD_SORTS. By quantity, the kinds go by how many they hold as well; otherwise by their names.
    (Each card's model is read as the few columns its place in the order goes by: a catalog of tens of thousands is
    put in order without being read whole, and only the cards drawn read their models: cards_drawn.)"""
    g = request.GET
    groups = {}
    for r in rows:
        card = groups.setdefault((r['kind'], r['model_id']), {'kind': r['kind'], 'model_id': r['model_id'], 'n': 0, 'where': {}, 'icon': r['icon']})
        many = r['n']
        card['n'] += many
        card['where'][r['place']] = card['where'].get(r['place'], 0) + many
    about = {}
    for some_of_them in batches(k[1] for k in groups if k[1]):
        about.update((pk, (kind, maker, name)) for pk, kind, maker, name in Product.objects.filter(pk__in=some_of_them).values_list('pk', 'kind', 'maker', 'name'))
    if g.get('show') == 'all':
        for pk, kind, maker, name in unused(g).values_list('pk', 'kind', 'maker', 'name'):
            about[pk] = (kind, maker, name)
            groups[(kind or 'Other items', pk)] = {'kind': kind or 'Other items', 'model_id': pk, 'n': 0, 'where': {}, 'icon': 'computer'}
    sections = {}
    for card in groups.values():
        card['about'] = about.get(card['model_id'])
        card['places'] = ' · '.join(f'{n:,} {PLACES[place]}' for place, n in sorted(card['where'].items(), key=lambda t: (-t[1], ORDER.index(t[0]))))
        sec = sections.setdefault(card['kind'], {'kind': card['kind'], 'n': 0, 'cards': [], 'color': colors.get(card['kind'], HELD)})
        sec['n'] += card['n']
        sec['cards'].append(card)
    for sec in sections.values():
        sec['cards'].sort(key=lambda c: (c['about'] is None, not c['n'], catalog_order(*c['about']) if c['about'] else ()))      # the catalog's order settles ties
        sec['cards'] = ordered(sec['cards'], sort, CARD_SORTS)
    turned = sort.startswith('-')
    if sort.lstrip('-') == 'qty':
        found = sorted(sections.values(), key=lambda sec: (-sec['n'] if turned else sec['n'], natural(sec['kind'])))
    else:
        found = sorted(sections.values(), key=lambda sec: by_text(sec['kind']), reverse=turned and sort == '-name')
    # A model can have a card under more than one kind (some on the map as one type of device, some held in carts).
    # While editing, it is changed on the first of them: one model, one set of boxes.
    met = set()
    for sec in found:
        for card in sec['cards']:
            card['first'] = card['model_id'] not in met
            met.add(card['model_id'])
    return found


def cards_drawn(sections, g):
    """The cards drawn of a long Cards view: as many as its address asks for (pages.some: a hundred to begin with, in
    the order they are listed, sections and all), each with its model read whole for its picture and names. Returns
    (the sections with those cards, how many cards there are in all, how many "Show more" would draw)."""
    cards, count, more = some([(sec, card) for sec in sections for card in sec['cards']], g)
    products = Product.objects.in_bulk([card['model_id'] for _, card in cards if card['model_id']])
    out = {}
    for sec, card in cards:
        card['p'] = products.get(card['model_id'])
        out.setdefault(sec['kind'], {**sec, 'cards': []})['cards'].append(card)
    return list(out.values()), count, more


def device_keys(devices, sort, several, admin, named=None):
    """The first pass over the devices to be listed: for each its number and what the list is sorted by (one of
    LIST_SORTS), read as bare columns and given the names a held line has (item_line), so that one set of rules
    puts devices and held lines in order together. named: whose names the login may be told (people.named_to)."""
    one = {'place': 'map', 'n': 1}
    if sort == 'type':
        return [{'id': pk, 'kind': kind, 'name': name, 'building': building, **one}
                for pk, kind, name, building in devices.values_list('pk', 'type__name', 'name', 'floor__building__name')]
    if sort == 'name':
        return [{'id': pk, 'name': name, **one} for pk, name in devices.values_list('pk', 'name')]
    if sort == 'location':
        return [{'id': pk, 'building': building, 'where': exports.location(Room.label_of(number, room), floor, building_id, several), **one}
                for pk, building, building_id, floor, number, room in devices.values_list('pk', 'floor__building__name', 'floor__building_id', 'floor__name', 'room__number', 'room__name')]
    if sort == 'person':
        return [{'id': pk, 'whose': (last or '', first or '') if named is None or who in named else NOBODY, **one}
                for pk, who, first, last in devices.values_list('pk', 'person_id', 'person__first_name', 'person__last_name')]
    if sort == 'ip':
        return [{'id': pk, 'ip': exports.address(ip, dhcp) if admin else '', **one} for pk, ip, dhcp in devices.values_list('pk', 'ip', 'dhcp')]
    return [{'id': pk, **one} for pk in devices.values_list('pk', flat=True)]       # (by quantity: each device is one)


def device_line(d, admin, sees=access.EVERYTHING, named=None, seen=None):
    """A device on the map, as the list shows it. What it mentions (its room, its building, whose it is, its model)
    goes along whole, so the list can lead to each. admin: whether the login is shown addresses; sees: its
    permissions, for the rest of what it is shown (whose it is, its notes); named: whose names it may be told."""
    told = sees.equipment and d.person_id and (named is None or d.person_id in named)
    return {'color': d.type.color, 'icon': d.type.icon, 'picture': d.product.picture_url if d.product_id else '',
            'specced': bool(d.memory or d.storage or d.type.role == 'computer'),        # (as the map decides which devices show them)
            'name': d.name, 'sub': d.type.name, 'product': d.product if d.product_id else None, 'model_id': d.product_id, 'qty': '',
            'in': d.floor.building, 'room': d.room, 'device': d, 'place': 'map',
            'holder': d.holder if d.holder_id and (seen is None or d.holder.type_id in seen) else None,       # (in a rack, a cart or a shelf, or under a stack's top, where this login may see it)
            'who': d.person.name if told else '', 'whose': (d.person.last_name, d.person.first_name) if told else NOBODY, 'person': d.person if told else None,
            'specs': d.specs if sees.details else '',
            'ip': exports.address(d.ip, d.dhcp) if admin else '', 'page': d.own_page() if admin else '',
            'notes': d.notes if sees.details else ''}


def item_line(i, building, spot, place, sees=access.EVERYTHING):
    """Something held in a cart, carried by a person or kept in storage, likewise: it mentions what holds it."""
    kind = i.product.kind if i.product_id else ''
    return {'color': HELD, 'icon': 'box',
            'picture': i.product.picture_url if i.product_id else '', 'item': i,
            'name': i.label, 'sub': kind, 'product': i.product if i.product_id else None, 'model_id': i.product_id, 'qty': i.quantity, 'n': i.quantity,
            'kind': kind or 'Other items', 'building': building.name if building else '', 'in': building,
            'room': i.device.room if i.device_id else None, 'holder': i.device if i.device_id else None, 'where': spot, 'place': place,
            'who': i.person.name if i.person_id and sees.equipment else '', 'whose': (i.person.last_name, i.person.first_name) if i.person_id and sees.equipment else NOBODY,
            'person': i.person if i.person_id and sees.equipment else None,
            'specs': i.specs if sees.details else '', 'ip': '', 'status': 'In storage' if place == 'store' else '', 'notes': i.notes if sees.details else ''}


def save_devices(request, did):
    """Rows of the list that are devices on the map: name, model, whose it is, memory and storage, address,
    notes. Only what differs from how the device stands is changed, the way the map changes one."""
    changed, sent, see = [], posted(request, 'd'), access.visible_to(request.user)
    devices = list(Device.objects.select_related('product', 'person', 'type', 'floor').filter(access.gear(see), pk__in=sent))
    still_there(sent, devices, 'A device')
    for device in devices:
        p = f'd{device.pk}-'
        now = {'name': device.name, 'model': device.model, 'memory': device.memory, 'storage': device.storage, 'notes': device.notes, 'ip': device.ip or ''}
        now = access.writable(now, request.user, access.DEVICE)         # (what this login may change: what it is shown)
        data = {key: text(request, p + key) for key, value in now.items() if key not in ('model', 'notes') and p + key in request.POST and text(request, p + key) != ' '.join(value.split())}
        if 'notes' in now and p + 'notes' in request.POST and kept_lines(request.POST[p + 'notes']) != kept_lines(device.notes):
            data['notes'] = kept_lines(request.POST[p + 'notes'])
        if 'model' in now and p + 'model' in request.POST:             # (its model: the one picked, by its number, or the name used as typed)
            said, picked = picks(request.POST.getlist(p + 'model'))[0]
            if picked is not None and picked != device.product_id:
                data.update(model_id=picked, model=said)
            elif picked is None and said != device.model:
                data['model'] = said
        who = text(request, p + 'person')
        if access.sees_equipment(request.user) and p + 'person' in request.POST and who != (device.person.name if device.person_id else ''):
            person = people.only(who, people.shown_to(request.user))
            if who and not person:
                raise ValidationError(f'"{who}" is not in People. Select a person from the list, or add them in People first.')
            data['person'] = person.pk if person else None
        if data:
            change_device(device, data, request.user)
            changed.append(device.name)
    if changed:
        did.append(changed_note(changed))


def line_said(item, user):
    """A held line as the save that deleted it names it: how many of what, and what held it (who carried it, to a login
    shown who has what), as Add equipment says what it added."""
    held = item.device.name if item.device_id else item.person.name if item.person_id and access.sees_equipment(user) else ''
    return f'{f"{item.quantity} × " if item.quantity != 1 else ""}{item.label}{f" from {held}" if held else ""}'


def save_items(request, did):
    """Rows of the list that are lines held somewhere (in a cart, on a shelf, with a person): how many, which model,
    memory and storage, notes; a line marked for removal, or emptied of its model, goes."""
    known, removed, changed, sent = {}, [], [], posted(request, 'i')
    see = access.visible_to(request.user)               # (a line held in something, or by someone, this login is not shown is, to it, not there)
    items = list(Item.objects.select_related('product').filter(Q(person__in=people.shown_to(request.user)) | access.gear(see, 'device__'), pk__in=sent))
    still_there(sent, items, 'A line')
    for item in items:
        p = f'i{item.pk}-'
        sent = lambda key, as_it_is: text(request, p + key) if p + key in request.POST else as_it_is      # (a row sends only the boxes that were changed)
        detailed = access.sees_details(request.user)            # (its memory, storage and notes: for the logins shown them)
        name, picked = picks(request.POST.getlist(p + 'what'))[0] if p + 'what' in request.POST else (item.label, item.product_id)       # (its model: picked, by its number, or typed)
        row = {'quantity': sent('qty', str(item.quantity)), 'name': name, 'model_id': picked, 'memory': sent('mem', item.memory) if detailed else item.memory,
               'storage': sent('sto', item.storage) if detailed else item.storage,
               'notes': kept_lines(request.POST[p + 'inote']) if detailed and p + 'inote' in request.POST else item.notes}
        if request.POST.get(p + 'remove') or not (row['name'] or row['model_id']):
            removed.append(line_said(item, request.user))
            item.delete()
        elif not item.same_as(row):
            item.put(row, known)
            item.save()
            changed.append(item.label)
        else:
            continue
        if item.device_id:          # (what holds it has been changed: its form on the map, open somewhere, is no longer how it stands)
            Device.objects.filter(pk=item.device_id).update(updated=timezone.now())
    if changed:
        did.append(changed_note(changed))
    if removed:
        did.append(f'Deleted {", ".join(removed[:6])}{f" and {len(removed) - 6} more" if len(removed) > 6 else ""}.')


def save_inventory(request, did):
    """The page's one Save: models (their cards, and Add), then the rows of the list."""
    save_models(request, did)
    save_devices(request, did)
    save_items(request, did)


@for_part('inventory')
@exports.out_of_turn(*exports.KINDS)
def inventory_page(request):
    if request.method == 'POST':
        return save_from(request, save_inventory, 'inventory', 'inventory')
    admin = access.sees_addresses(request.user)          # (what is said of addresses, for the roles shown them)
    see, g, jacks = access.visible_to(request.user), request.GET, access.sees_wiring(request.user)
    building, switch = picked(request)
    where, kind = g.get('where') if g.get('where') in exports.WHERE else '', g.get('kind', '')
    several = Building.with_several_floors()
    view = 'list' if g.get('view') == 'list' or number(g, 'switch') else 'cards'          # what is on a switch reads best as a list
    each = view == 'list' or bool(g.get('export'))            # every device as a row of its own: to list them, or to write them out
    found = devices(request, switch)
    # Counting is the database's work: how many devices there are of each model of each type, and how much is
    # held of each. The panel and the cards are made of these counts alone, so a card for three thousand
    # laptops costs what a card for three does.
    counted = [{'place': 'map', 'n': n, 'kind': name, 'icon': icon, 'model_id': model}
               for name, icon, model, n in found.order_by().values_list('type__name', 'type__icon', 'product_id').annotate(n=Count('pk', distinct=True))]
    sees, named = access.role(request.user), people.named_to(request.user)
    lines = [] if number(g, 'switch') else [item_line(*line, sees) for line in held(request, building)] if each else held_counted(request, building)       # (nothing that is merely held is on a switch)
    # Everything found, before narrowing to one kind or one sort of place: the panel counts from this.
    tally, placed = {}, dict.fromkeys(exports.WHERE, 0)
    for r in counted + lines:
        if not where or r['place'] == where:
            tally[r['kind']] = tally.get(r['kind'], 0) + r['n']
        if not kind or r['kind'] == kind:
            placed[r['place']] = placed.get(r['place'], 0) + r['n']
    asked = lambda r: (not where or r['place'] == where) and (not kind or r['kind'] == kind)
    first = 'name' if kind else 'type'
    shown = [r for r in counted + lines if asked(r)]
    if each:
        # A row for each device that was asked for (narrowed by the database), with the lines held among them, in order.
        these = (found.filter(type__name=kind) if kind else found) if where in ('', 'map') else found.none()
        by = sorting(g, listed_by(request.user, kind), first)
        rows = ordered(device_keys(these, by.lstrip('-'), several, admin, named) + [r for r in lines if asked(r)], by, LIST_SORTS)

    def as_a_file():
        """Every row in full, in the order they are listed, as a file has them."""
        # (What this login is not shown is left blank: addresses, who has what, notes and serial numbers, wiring.)
        blank = [exports.COLUMNS.index(c) for c, shown in (('IP', admin), ('Subnet', admin), ('Gateway', admin), ('MAC', admin), ('Assigned to', sees.equipment),
                                                            ('Memory', sees.details), ('Storage', sees.details), ('Serial', sees.details),
                                                            ('Notes', sees.details), ('Connection', sees.wiring), ('Jack', sees.wiring), ('Switch', sees.wiring),
                                                            ('Port', sees.wiring), ('Other cables', sees.wiring)) if not shown]
        # Only the devices that are listed are read (narrowed to a few, an export is quick), as bare columns, and by the
        # batch: the database takes only so many values in one question.
        who = exports.COLUMNS.index('Assigned to')
        unnamed = lambda person: named is not None and person is not None and person not in named          # (someone it is not shown: not named)
        cells = lambda person, row: [('' if n in blank or (n == who and unnamed(person)) else v) for n, v in enumerate(row)]
        held = lambda r: [('' if n in blank else v) for n, v in enumerate(exports.item_row(r['item'], r['building'], r['where']))]
        out = []
        for some_rows in batches(rows):
            whole = exports.device_rows([r['id'] for r in some_rows if r['place'] == 'map'], see, jacks, several)
            out += [held(r) if r['place'] != 'map' else cells(*whole[r['id']]) for r in some_rows if r['place'] != 'map' or r['id'] in whole]
        return out

    export = exports.answer(g.get('export'), as_a_file, exports.title_for(g, building, switch), who=request.user.username) if access.exports(request.user) else None
    if export:
        return export

    colors, icons = {}, {}
    for name, color, icon in DeviceType.objects.values_list('name', 'color', 'icon'):
        colors[name], icons[name] = color, icon
    for kind_of, placed_as in DeviceType.ALIKE.items():          # (a laptop held in a cart is drawn as the type it would be placed as)
        if kind_of not in icons and placed_as in icons:
            icons[kind_of] = icons[placed_as]
    if view == 'cards' and g.get('show') == 'all':          # the unused models are on the list: their kinds are in Types too, at zero
        for unlisted in set(unused({key: g.get(key, '') for key in ('building', 'in', 'where', 'switch', 'q')}).values_list('kind', flat=True)):
            tally.setdefault(unlisted or 'Other items', 0)
    keys = CARD_SORTS if view == 'cards' else listed_by(request.user, kind)
    sort = sorting(g, keys, '-qty' if view == 'cards' else first)
    sections, count, more = cards_drawn(by_model(request, shown, colors, sort), g) if view == 'cards' else ([], 0, 0)
    listed, count, more = some(rows, g) if view == 'list' else ([], count, more)       # the list draws its first rows, and the cards theirs
    drawn = {d.pk: d for ids in batches(r['id'] for r in listed if r['place'] == 'map')
             for d in Device.objects.select_related(*SHOWN).defer('route', 'room__points').filter(pk__in=ids)}
    seen = getattr(see, 'types', None)          # (the device types this login is shown, if not all: what a device is in is said only if it is one)
    listed = [r if r['place'] != 'map' else device_line(drawn[r['id']], admin, sees, named, seen) for r in listed if r['place'] != 'map' or r['id'] in drawn]
    buildings = sorted(Building.objects.filter(hidden__in=see), key=lambda b: natural(b.name))
    # The list's columns that say something in the rows drawn (pages.columns): a device has no quantity, a line that
    # is held no address. While editing, a box counts: a device's are its person, its address and its notes, a held
    # line's its notes, and a computer's its specs too, held or not (specced).
    editing = access.editing(request)
    if editing and view == 'list':              # (its memory and storage: boxes on what has them, or of which it is not known)
        have = computing() | {'Other items'}
        for r in listed:
            if r.get('item'):                   # (a device's row says so itself: device_line)
                r['specced'] = bool(r['specs'] or r['kind'] in have)
    cols = columns(listed, sort, qty=lambda r: r['qty'] != '', person=lambda r: sees.equipment and (r['person'] or editing and r.get('device')),
                   specs=lambda r: sees.details and (r['specs'] or editing and r['specced']),
                   ip=lambda r: admin and (r['ip'] or editing and r.get('device')), notes=lambda r: sees.details and (r['notes'] or editing))
    # The panel's stack: every building's inventory or one building's at the top (the buildings about it, folded away
    # behind it when there are more than a few), then what is on a switch, then a type, each a level down; the types
    # are listed under the stack until one is opened. A type opened at the top of every building's lists the
    # buildings it is in, a level down from it, each with how much of it is there (the way down then goes through
    # the type first: "in"). Where things are kept (on the map, in carts...) is a filter beside the stack: it
    # narrows whatever is open, and is not a level of its own.
    things = lambda n: f'{n:,} item{"" if n == 1 else "s"}'
    every = sum(r['n'] for r in counted + lines)
    by_kind = bool(kind) and building is not None and not number(g, 'building') and not switch
    scopes = stack.buildings(g, buildings, clears='kind switch rows in')
    front = next(c for c in scopes if c['key'] == f'building:{"all" if by_kind or not building else building.pk}')
    kinds = [stack.choice(f'kind:{k}', stack.address(g, kind=k, rows=''), k, things(n), n=n, set=f'kind={k}', icon=icons.get(k, 'box'), tint=colors.get(k, HELD))
             for k, n in sorted(tally.items(), key=lambda t: natural(t[0]))]          # (by name, as every list of the stack is: a filter changes their counts, never their places)
    on_switch = switch and stack.choice(f'switch:{switch.pk}', stack.address(g, switch=switch.pk, kind='', rows=''), switch.name,
                                        'What is plugged into it' if kind else f'{things(every)} plugged into it', set=f'switch={switch.pk}', clears='kind rows',
                                        icon=switch.type.icon, tint=switch.type.color)
    up = [front] + ([on_switch] if on_switch and kind else [])
    homes, kind_homes = {}, []
    if kind and not switch and (by_kind or building is None):
        homes = kind_by_building(request, switch, kind, where)
        here = lambda b, n: stack.choice(f'building:{b.pk}', stack.address(g, rows='', **{'in': b.pk}), b.name, f'{kind} · {things(n)}', n=n, set=f'in={b.pk}', clears='rows', icon='building')
        kind_homes = sorted((here(b, homes[b.pk]) for b in buildings if homes.get(b.pk)), key=lambda c: by_text(c['name']))
    if by_kind:
        line = stack.choice(f'kind:{kind}', stack.address(g, rows='', **{'in': ''}), kind, set=f'kind={kind}', clears='in rows', icon=icons.get(kind, 'box'), tint=colors.get(kind, HELD))
        made = here(building, homes.get(building.pk, 0))
        levels = stack.stack([front, line], stack.among(kind_homes, made), made['key'], find='Find a building')
    elif kind:
        made = stack.choice(f'kind:{kind}', '?', kind, things(0), n=0, icon=icons.get(kind, 'box'), tint=colors.get(kind, HELD))
        levels = stack.stack(up, stack.among(kinds, made), f'kind:{kind}', find='Find a type')
    elif on_switch:
        levels = stack.stack([front], [on_switch], on_switch['key'])
    else:
        levels = stack.stack([], scopes, front['key'], said=things(every), find='Find a building', fold=stack.folds_buildings(scopes))
    kept = [{**stack.choice('where:', stack.address(g, where=''), 'All locations', n=sum(placed.values()), set='where='), 'on': not where}] + [
        {**stack.choice(f'where:{key}', stack.address(g, where=key), label, n=placed[key], set=f'where={key}'), 'on': where == key, 'none': not placed[key]}
        for key, label in exports.WHERE.items()]
    return render(request, 'inventory/inventory.html', {
        'rows': listed, 'cols': cols, 'shares': shares(cols, name='quarter' if cols['qty'] or cols['specs'] else 'third', location='fifth' if cols['qty'] else 'quarter', specs='tenth', ip='eighth', person='tenth', notes=''), 'found': count, 'more': more, 'total': sum(r['n'] for r in shown), 'g': g, 'where': where, 'kind': kind,
        'places': [{'key': key, 'label': label, 'n': placed[key]} for key, label in exports.WHERE.items()],
        'stack': levels, 'types': stack.rows('Types', kinds, find='Find a type') if kinds and not kind else None, 'by_kind': by_kind, 'building': building,
        'kind_homes': stack.rows('Buildings', kind_homes, find='Find a building') if kind_homes and not by_kind else None,
        'locations': stack.rows('Location', kept) if sum(placed.values()) or where else None,
        'switch': switch, 'buildings': buildings,          # (where there are several, a row names its building with its room)
        'filtered': any(g.get(k) for k in ('q', 'where', 'show')),
        'view': view, 'sections': sections, 'cards': [card for section in sections for card in section['cards']], 'sort': sort, 'listed': count if view == 'cards' else len(listed),
        'sorts': [(key, label) for key, label in SORT_MENU if key.lstrip('-') in keys and (admin or key != 'ip')],
        'catalog': unused(g).count(),
        'product_kinds': Product.kinds() if access.editable(request) else [],       # (offered while a category is typed, in Add, Edit on or not)
        'sizes': SIZES,
    })
