"""The search in the bar at the top: one box over everything this login may see.

What is found is listed in parts, a kind of thing to each (PARTS): rooms, devices, people. The part that answers best
comes first (a room numbered what was typed, before the devices with that number in their names), and in each part what
is called what was typed, then what begins so, what has it in its name, and what was found by something else (rank).

Each result says what it is and where it leads:
    kind, id, floor   what it is. The map page goes there by these, without leaving the page.
    name, type        what it is called, and beside that what it is: a device's type, a person's job title
    mark              its sign, as the panel's rows draw it: a room's color, a face, a model's picture
    by                what it was found by, where that is not its name: its serial number, its model, what it holds
    where, who        where it is, and who is in it (a room: those it was found by first)
    detail            at the end of its line: an address, how many there are, a file's size
    url               where it leads
"""
from functools import reduce
from html import escape
from operator import and_, or_
from urllib.parse import urlencode

from django.db.models import Case, Exists, OuterRef, Q, When
from django.http import JsonResponse
from django.template.defaultfilters import filesizeformat
from django.views.decorators.http import require_http_methods

from . import access, downloads, icons, links, paths
from .api import api
from .models import Building, Device, Drop, Item, Product, Room, RoomType, natural
from .pages import TYPED, as_a_room, count, words
from .people import building_of, shown_to as people_shown

# The parts, in the order of those that answer equally well, and how many of each are listed at the most.
PARTS = {'building': 10, 'room': 20, 'device': 20, 'person': 20, 'model': 20, 'jack': 10, 'file': 20}


def result(kind, thing, name, url, mark, *, type='', by='', where='', who='', detail='', floor=None, also=()):
    """One thing found. also: what else it is called, to be weighed as its name is (a room's number, a last name)."""
    return {'kind': kind, 'id': thing.pk, 'name': name, 'type': type, 'mark': mark, 'by': by, 'where': where, 'who': who,
            'detail': detail, 'floor': floor, 'url': url, 'also': also}


def tile(icon, color=''):
    """An icon on a tile: in the main color, or on a color of its own."""
    tint = f' tinted" style="--tint:{escape(color)}' if color else ''
    return f'<span class="tile-icon{tint}">{icons.svg(icon)}</span>'


def filemark(f, thumb):
    """A file's mark, its small picture in the place of it (thumb), as _filemark.html draws it."""
    return f'<span class="filemark">{f"""<img src="{escape(thumb)}" alt="" loading="lazy">""" if thumb else ""}{escape(f.ending) or icons.svg("file")}</span>'


def place(thing, see=None):
    """Where something is: its building and room, and for a device in a rack, a cart or a shelf, or in a stack (under
    its top: "in Display 101's stack"), that too, where the login (see: what it is shown) may see that as well."""
    holder = getattr(thing, 'holder', None) if getattr(thing, 'holder_id', None) else None
    if holder is not None and see is not None and not access.sees_gear(see, holder):
        holder = None
    return thing.floor.building.name + (f', {thing.room.label}' if thing.room and thing.room.label else '') + (
        (f', in {holder.name}' if holder.holds else f", in {holder.name}'s stack") if holder else '')


def device_result(d, see, *, listed=False, **more):
    """A device found: it opens on the map, or (listed) for a login without the map, in Inventory's list, by its name."""
    url = f'/inventory/?{urlencode({"view": "list", "q": d.name})}' if listed else f'/?floor={d.floor_id}&device={d.id}'
    mark = f'<span class="minidev big{" holder" if d.holds else ""}" style="--tint:{escape(d.type.color)}">{icons.svg(d.type.icon)}</span>'
    return result('device', d, d.name, url, mark, type=d.type.name, where=place(d, see), floor=None if listed else d.floor_id, **more)


def person_result(p, see, **more):
    based = building_of(p, see)
    rooms = [r.label for r in p.rooms.all() if r.floor.building.hidden in see and r.label]
    face = f'<img src="{escape(p.photo.url)}" alt="">' if p.photo else escape(p.initials)
    return result('person', p, p.name, f'/people/{p.id}/', f'<span class="avatar">{face}</span>', type=p.role,
                  where=', '.join(([based.name] if based else []) + rooms), also=(p.first_name, p.last_name), **more)


def named(name, q):
    """Whether what was typed is in the name itself: every word of it (the words it is searched by: pages.words)."""
    name = name.lower()
    return all(word in name for word in words(q.lower()))


def rank(found, q):
    """How well something answers what was typed, the best first: 0 it is called that, 1 it begins so, 2 its name has
    it, 3 it was found by something else."""
    typed, names = ' '.join(words(q.lower())), [n.lower() for n in (found['name'], *found['also'])]
    return 0 if typed in names else 1 if any(name.startswith(typed) for name in names) else 2 if named(found['name'], q) else 3


def has(word, fields):
    """Rows where this is in one of the fields."""
    return reduce(or_, (Q(**{f'{field}__icontains': word}) for field in fields))


def every_word(q, *fields):
    """Rows where each word typed is found in one of the fields: "big bob" is a first and a last name. (Its first
    words, as the lists are searched: pages.words. Every word of a pasted page, each a condition of its own, would be
    more than the database takes in one question.)"""
    return reduce(and_, (has(word, fields) for word in words(q)), Q())


def best_first(found, q, fields, by_name):
    """These, in the order they answer what was typed (rank, as the database can tell it), then in their own: each part
    is cut to its first few, and what answers best must not be among what is cut. fields: those it is called by."""
    so = lambda how: reduce(or_, (Q(**{f'{field}__{how}': q}) for field in fields))
    return found.order_by(Case(When(so('iexact'), then=0), When(so('istartswith'), then=1), When(by_name, then=2), default=3), *found.model._meta.ordering)


def few(found, kind):
    """The first of these, one more than are listed: there being one says that they were cut (api_search)."""
    return list(found[:PARTS[kind] + 1])


def buildings(q, see):
    """Buildings, by name: where there are dozens of them, typing a few letters of one is the quickest way to it. One
    found is opened as one chosen on the map is, on the floor last looked at there (map_view; on the map, map.js)."""
    found = sorted(few(Building.objects.filter(every_word(q, 'name'), hidden__in=see).prefetch_related('floors'), 'building'), key=lambda b: natural(b.name))          # (those found, in every list's order)
    return [result('building', b, b.name, f'/?building={b.pk}', tile('building'), where=count(len(floors), 'floor') if len(floors) > 1 else '')
            for b in found for floors in [list(b.floors.all())] if floors]


def devices(q, user, see, listed=False):
    """Devices, by name, type or model, and by what else this login is shown of them. ("printer": the first of them, the
    rest a step on, in Inventory. The type stands beside each one's name, so nothing more is said of having found it by that.)"""
    admin = access.sees_addresses(user)         # (by address, for the roles shown addresses)
    fields = ['name'] + (['ip', 'mac'] if admin else []) + (['serial'] if access.sees_details(user) else []) + ['product__name', 'product__maker', 'type__name']
    by_name = every_word(q, 'name')
    hits = few(best_first(Device.objects.select_related('floor__building', 'room', 'type', 'product', 'holder__type', 'holder__floor__building').filter(by_name | has(q, fields[1:]), access.gear(see)), q, ['name'], by_name), 'device')

    def by(d):
        """What a device was found by, when that is not its name (asked in the order the fields are looked in)."""
        low = q.lower()
        if named(d.name, q):
            return ''
        if 'serial' in fields and low in d.serial.lower():
            return f'Serial {d.serial}'
        if 'product__name' in fields and d.product and (low in d.product.name.lower() or low in d.product.maker.lower()):
            return d.product.label
        if 'mac' in fields and low in d.mac.lower():
            return f'MAC {d.mac}'
        return ''
    return [device_result(d, see, listed=listed, by=by(d), detail=(d.ip or '') if admin else '') for d in hits]          # (what it is in, said only where this login may see that too)


def people(q, user, see):
    """People, by name and job title, and by their email or phone for a login shown those."""
    reached = (('email',) if access.has(user, 'people_email') else ()) + (('phone',) if access.has(user, 'people_phone') else ())
    found = few(best_first(people_shown(user).select_related('building').prefetch_related('rooms__floor__building').filter(every_word(q, 'first_name', 'last_name', 'role', *reached)), q,
                           ['last_name', 'first_name'], every_word(q, 'first_name', 'last_name')), 'person')

    def by(p):
        """The email or the phone someone was found by, when it was neither their name nor their title."""
        if named(f'{p.name} {p.role}', q):
            return ''
        return ', '.join(said for said in (getattr(p, field) for field in reached) if any(word in said.lower() for word in words(q.lower())))
    return [person_result(p, see, by=by(p)) for p in sorted(found, key=lambda p: (natural(p.last_name), natural(p.first_name)))]          # (those found, in People's own order)


def models(q, user):
    """Models, the one called what was typed before the rest, then those we have: the catalog has hundreds, and neither is
    to be among what is cut."""
    from .models_page import in_stock
    ours = Exists(Device.objects.filter(product=OuterRef('pk'))) | Exists(Item.objects.filter(product=OuterRef('pk')))
    called = Case(When(name__iexact=q, then=0), default=1)
    found = Product.objects.filter(every_word(q, 'maker', 'name', 'notes')).annotate(ours=ours, called=called).order_by('called', '-ours', 'kind', 'maker', 'name')[:2 * PARTS['model']]
    found = sorted(found, key=lambda m: (m.called, not m.ours, m.order()))[:PARTS['model'] + 1]
    have = in_stock(found, user)
    return [result('model', m, m.label, f'/inventory/models/{m.id}/', f'<img class="thumb" src="{escape(m.picture_url)}" alt="">' if m.picture else tile('box'),
                   type=m.kind, detail=count(have[m.pk], 'item') if have[m.pk] else '', also=(m.name, m.maker)) for m in found]


def held(q, user, see):
    """What carts hold, people carry and storage keeps: "CR1100" (a model's number, in its notes) finds the carts with
    them and who has one."""
    said = Q(name__icontains=q) | Q(product__name__icontains=q) | Q(product__maker__icontains=q) | Q(product__notes__icontains=q)
    if access.sees_details(user):                       # (what a line says of itself is a detail)
        said |= Q(notes__icontains=q)
    items = Item.objects.select_related('product', 'person__building', 'device__floor__building', 'device__room', 'device__type', 'device__holder__type', 'device__holder__floor__building'
                                        ).prefetch_related('person__rooms__floor__building').filter(said)[:30]
    named = access.can(user, 'people') and access.sees_equipment(user)
    shown = set(people_shown(user).filter(pk__in=[i.person_id for i in items if i.person_id]).values_list('pk', flat=True)) if named else set()
    things, holds = {}, {}          # (a cart, or someone, once, with all that was found in it)
    for i in items:
        if i.device and access.sees_gear(see, i.device):
            things[i.device], said = i.device, f'{i.quantity} × {i.label}'
            holds.setdefault(i.device, []).append(said)
        elif i.person_id in shown:
            things[i.person] = i.person
            holds.setdefault(i.person, []).append(i.label)
    return [device_result(x, see, by=f'Holds {", ".join(holds[x])}') if isinstance(x, Device) else person_result(x, see, by=f'Has {", ".join(dict.fromkeys(holds[x]))}') for x in things]


def rooms(q, user, see):
    """Rooms, by number or name, with their building's where that is typed too ("library riverside": of thirty libraries,
    that one), or by who is in them, so "Mercer" finds every room a Mercer is in. (Not by who, nor saying who, for the
    guest not given People: as the map tells it nobody's name, map_page.rooms_told.)"""
    q = as_a_room(q)
    by_name = every_word(q, 'number', 'name')
    found = by_name | every_word(q, 'number', 'name', 'floor__building__name') & reduce(or_, (has(word, ['number', 'name']) for word in words(q)))
    nameless = access.guestlike(user) and not access.can(user, 'people')
    if not nameless:
        found |= every_word(q, 'people__last_name', 'people__first_name')
    found = few(best_first(Room.objects.select_related('floor__building').prefetch_related('people').filter(found, floor__building__hidden__in=see).distinct(), q, ['number', 'name'], by_name), 'room')
    kinds = RoomType.known()
    who = str if access.can(user, 'people') else (lambda p: p.name)          # (job titles, as People and the map have them)

    def told(r):
        everyone = [] if nameless else sorted(r.people.all(), key=lambda p: not named(p.name, q))          # (whom it was found by, first)
        kind = kinds.get(r.kind)
        return result('room', r, r.label or 'Room', f'/?floor={r.floor_id}&room={r.id}', tile('door', kind.color if kind else '#d6d9de'), type=kind.name if kind else '',
                      where=r.floor.building.name, who=', '.join(map(who, everyone)), floor=r.floor_id, also=(r.number, r.name))
    return [told(r) for r in found]


def files(q, user):
    """Files to download, by name (and by their tags and notes): every one this login may have, in each place (a login
    without device and model files, or without someone's own, is not shown that there are any; nor, but an admin, an
    admins-only one: downloads.shown). Each leads to its own level in Downloads, and says where it is: its folder, or
    what it is for; and, of one kept in the network found from outside it, that it is in the network only."""
    by_name = every_word(q, 'filename')
    hits = few(best_first(downloads.shown(user).filter(by_name | every_word(q, 'tags__name', 'notes')).distinct()
                          .select_related('device', 'product', 'person', 'building', 'account', 'folder'), q, ['filename'], by_name), 'file')
    known, seeing = paths.Known(), links.sight(user)
    said = lambda f: ' · '.join(filter(None, [f.folder.name if f.folder_id else f.place.name if f.tied else '', '' if seeing.available(f) else 'In the network only']))
    return [result('file', f, f.filename, f.page, filemark(f, links.thumb(f, seeing)), where=said(f), detail=filesizeformat(f.size)) for f in downloads.listed(hits, known)]


def jacks(q, see):
    found = few(Drop.objects.select_related('floor__building', 'room').exclude(x=None).filter(
        label__icontains=q, floor__building__hidden__in=see), 'jack')
    return [result('jack', j, f'Jack {j.label}', f'/?floor={j.floor_id}&jack={j.id}', f'<span class="minidev big jackmini">{icons.svg("jack")}</span>', where=place(j), floor=j.floor_id, also=(j.label,)) for j in found]


@api(part=None)
@require_http_methods(['GET'])
def api_search(request):
    q, user = request.GET.get('q', '').strip()[:TYPED].strip(), request.user          # (as the lists are searched: by the start of what was typed)
    if len(q) < 2:
        return JsonResponse({'results': [], 'more': []})
    see, mapped = access.visible_to(user), access.can(user, 'map')       # (what is on the map, for the roles that have it)
    # (A login with Inventory and no map finds its devices too: each leads to Inventory's list, where it is.)
    found = buildings(q, see) + devices(q, user, see) if mapped else devices(q, user, see, listed=True) if access.can(user, 'inventory') else []
    if access.can(user, 'people'):
        found += people(q, user, see)
    if access.can(user, 'inventory'):
        found += models(q, user) + [r for r in held(q, user, see) if mapped or r['kind'] != 'device']
    if mapped:
        found += rooms(q, user, see)
    if mapped and access.sees_wiring(user):
        found += jacks(q, see)
    if downloads.opens(user):
        found += files(q, user)
    parts = {}          # {kind: {id: what was found}}
    for r in found:          # (someone found by name and by what they carry is listed once, saying both; so is a cart)
        r['rank'] = rank(r, as_a_room(q) if r['kind'] == 'room' else q)
        was = parts.setdefault(r['kind'], {}).setdefault(r['id'], r)
        was['by'] = was['by'] or r['by']
    kinds = list(PARTS)
    ordered = sorted(parts, key=lambda kind: (min(r['rank'] for r in parts[kind].values()), kinds.index(kind)))
    results = [r for kind in ordered for r in sorted(parts[kind].values(), key=lambda r: r['rank'])[:PARTS[kind]]]          # (in each part, those that answer equally well in the order above)
    return JsonResponse({'results': [{key: said for key, said in r.items() if key not in ('also', 'rank')} for r in results],
                         'more': [kind for kind in ordered if len(parts[kind]) > PARTS[kind]]})          # (the parts that were cut)
