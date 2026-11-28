"""The search in the bar at the top: one box over everything this login may see.

Each result says what it is (kind, id), where it leads (url) and where it is (where, the line under its name);
"detail" stands at the end of its line (an address, a role), and "color" is a color from tokens.css or a device
type's own. The map page uses kind, id and floor to go there without leaving the page.

What is found by its name comes first. A device found by something else (its serial number, its model, its MAC
address) says by what, at the head of the line under its name: nothing is listed without showing why.
"""
from urllib.parse import urlencode

from django.db.models import Case, Exists, OuterRef, Q, When
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from . import access, downloads, icons, links, paths
from .api import api
from .models import Building, Device, Drop, Item, Product, Room, natural
from .pages import TYPED, words
from .people import shown_to as people_shown


def result(kind, thing, name, detail, where, url, icon, color, floor=None, **more):
    return {'kind': kind, 'id': thing.pk, 'name': name, 'detail': detail, 'floor': floor, 'where': where, 'url': url,
            'svg': icons.svg(icon), 'color': color, **more}


def place(thing, see=None):
    """Where something is: its building and room, and for a device in a rack, a cart or a shelf, or in a stack (under
    its top: "in Display 101's stack"), that too, where the login (see: what it is shown) may see that as well."""
    holder = getattr(thing, 'holder', None) if getattr(thing, 'holder_id', None) else None
    if holder is not None and see is not None and not access.sees_gear(see, holder):
        holder = None
    return thing.floor.building.name + (f', {thing.room.label}' if thing.room and thing.room.label else '') + (
        (f', in {holder.name}' if holder.holds else f", in {holder.name}'s stack") if holder else '')


def device_result(d, detail, by='', see=None, listed=False):
    """A device found: it opens on the map, or (listed) for a login without the map, in Inventory's list, by its name."""
    url = f'/inventory/?{urlencode({"view": "list", "q": d.name})}' if listed else f'/?floor={d.floor_id}&device={d.id}'
    return result('device', d, d.name, detail, f'{by} · {place(d, see)}' if by else place(d, see), url, d.type.icon, d.type.color, None if listed else d.floor_id)


def named(name, q):
    """Whether what was typed is in the name itself: every word of it (the words it is searched by: pages.words)."""
    name = name.lower()
    return all(word in name for word in words(q.lower()))


def person_result(p, detail, where='People'):
    return result('person', p, p.name, detail, where, f'/people/{p.id}/', 'user', 'var(--main)')


def every_word(q, *fields):
    """Rows where each word typed is found in one of the fields: "big bob" is a first and a last name. (Its first
    words, as the lists are searched: pages.words. Every word of a pasted page, each a condition of its own, would be
    more than the database takes in one question.)"""
    found = Q()
    for word in words(q):
        here = Q()
        for field in fields:
            here |= Q(**{f'{field}__icontains': word})
        found &= here
    return found


def named_first(found, by_name):
    """These, with the ones found by their name before the ones found by something else: each kind is cut to its
    first few, and what is called what was typed must not be among what is cut."""
    return found.order_by(Case(When(by_name, then=0), default=1), *found.model._meta.ordering)


def buildings(q, see):
    """Buildings, by name: where there are dozens of them, typing a few letters of one is the quickest way to it. One
    found is opened as one chosen on the map is, on the floor last looked at there (map_view; on the map, map.js)."""
    found = sorted(Building.objects.filter(every_word(q, 'name'), hidden__in=see).prefetch_related('floors')[:8], key=lambda b: natural(b.name))          # (those found, in every list's order)
    return [result('building', b, b.name, '', 'Building' if len(floors) == 1 else f'Building · {len(floors)} floors',
                   f'/?building={b.pk}', 'building', 'var(--of-building)')
            for b in found for floors in [list(b.floors.all())] if floors]


def devices(q, user, see, listed=False):
    admin = access.sees_addresses(user)         # (by address, for the roles shown addresses)
    fields = ['name'] + (['ip', 'mac'] if admin else []) + (['serial'] if access.sees_details(user) else []) + ['product__name', 'product__maker']
    matching = Q()
    for field in fields:
        matching |= Q(**{f'{field}__icontains': q})
    hits = named_first(Device.objects.select_related('floor__building', 'room', 'type', 'product', 'holder__type', 'holder__floor__building').filter(matching, access.gear(see)), Q(name__icontains=q))[:20]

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
    return [device_result(d, (d.ip or '') if admin else '', by(d), see, listed) for d in hits]          # (what it is in, said only where this login may see that too)


def people(q, user, see):
    """People, by name and job title, and by their email or phone for a login shown those."""
    by = ('first_name', 'last_name', 'role') + (('email',) if access.has(user, 'people_email') else ()) + (('phone',) if access.has(user, 'people_phone') else ())
    found = named_first(people_shown(user).prefetch_related('rooms__floor__building').filter(every_word(q, *by)), every_word(q, 'first_name', 'last_name'))[:10]
    found = sorted(found, key=lambda p: (not named(p.name, q), natural(p.last_name), natural(p.first_name)))          # (those found, in People's own order)
    return [person_result(p, p.role, ', '.join(r.label for r in p.rooms.all() if r.floor.building.hidden in see and r.label) or 'People')
            for p in found]


def models(q):
    ours = Exists(Device.objects.filter(product=OuterRef('pk'))) | Exists(Item.objects.filter(product=OuterRef('pk')))
    found = Product.objects.filter(every_word(q, 'maker', 'name', 'notes')).annotate(ours=ours).order_by('-ours', 'kind', 'maker', 'name')[:40]      # the ones we have, before the cut
    return [result('model', m, m.label, '', f'Model · {m.kind}' if m.kind else 'Model', f'/inventory/models/{m.id}/', 'computer', 'var(--of-device)',
                   picture=m.picture_url)
            for m in sorted(found, key=lambda m: (not m.ours, m.order()))[:8]]


def held(q, user, see):
    """What carts hold, people carry and storage keeps: "CR1100" (a model's number, in its notes) finds the carts with
    them and who has one."""
    said = Q(name__icontains=q) | Q(product__name__icontains=q) | Q(product__maker__icontains=q) | Q(product__notes__icontains=q)
    if access.sees_details(user):                       # (what a line says of itself is a detail)
        said |= Q(notes__icontains=q)
    items = Item.objects.select_related('product', 'person', 'device__floor__building', 'device__room', 'device__type', 'device__holder__type', 'device__holder__floor__building').filter(said)[:30]
    found, named = [], access.can(user, 'people') and access.sees_equipment(user)
    shown = set(people_shown(user).filter(pk__in=[i.person_id for i in items if i.person_id]).values_list('pk', flat=True)) if named else set()
    for i in items:
        d = i.device
        if d and access.sees_gear(see, d):
            found.append(device_result(d, f'holds {i.quantity} × {i.label}', see=see))
        elif i.person_id in shown:
            found.append(person_result(i.person, f'has {i.label}'))
    return found


def rooms(q, user, see):
    """Rooms, by number, name or who is in them, so "Mercer" finds every room a Mercer is in. (Not by who, nor saying
    who, for the guest not given People: as the map tells it nobody's name, map_page.rooms_told.)"""
    by_name = Q(number__iexact=q) | Q(name__icontains=q)
    nameless = access.guestlike(user) and not access.can(user, 'people')
    by_who = Q() if nameless else Q(people__last_name__icontains=q) | Q(people__first_name__icontains=q)
    found = named_first(Room.objects.select_related('floor__building').prefetch_related('people').filter(
        (by_who | by_name) if by_who else by_name, floor__building__hidden__in=see).distinct(), by_name)[:15]
    who = str if access.can(user, 'people') else (lambda p: p.name)          # (job titles, as People and the map have them)
    return [result('room', r, r.label or 'Room', '' if nameless else ', '.join(who(p) for p in r.people.all()), r.floor.building.name,
                   f'/?floor={r.floor_id}&room={r.id}', 'door', 'var(--of-room)', r.floor_id) for r in found]


def files(q, user):
    """Files to download, by name (and by their tags and notes): every one this login may have, in each place (a login
    without device and model files, or without someone's own, is not shown that there are any; nor, but an admin, an
    admins-only one: downloads.shown). Each leads to its own level in Downloads, and says where it is: its folder, or
    what it is for; and, of one kept in the network found from outside it, that it is in the network only."""
    by_name = every_word(q, 'filename')
    hits = named_first(downloads.shown(user).filter(by_name | every_word(q, 'tags__name', 'notes')).distinct()
                       .select_related('device', 'product', 'person', 'building', 'account', 'folder'), by_name)[:8]
    known, seeing = paths.Known(), links.sight(user)
    said = lambda f: ('File · ' + f.folder.name if f.folder_id else f'File · {f.place.name}' if f.tied else 'File') + ('' if seeing.available(f) else ' · In the network only')
    return [result('file', f, f.filename, f.ending, said(f), paths.file_page(f, known), 'file', 'var(--main)') for f in hits]


def jacks(q, see):
    found = Drop.objects.select_related('floor__building', 'room').exclude(x=None).filter(
        label__icontains=q, floor__building__hidden__in=see)[:10]
    return [result('jack', j, f'Jack {j.label}', '', place(j), f'/?floor={j.floor_id}&jack={j.id}', 'jack', 'var(--of-jack)', j.floor_id) for j in found]


@api(part=None)
@require_http_methods(['GET'])
def api_search(request):
    q, user = request.GET.get('q', '').strip()[:TYPED].strip(), request.user          # (as the lists are searched: by the start of what was typed)
    if len(q) < 2:
        return JsonResponse({'results': []})
    see, mapped = access.visible_to(user), access.can(user, 'map')       # (what is on the map, for the roles that have it)
    # (A login with Inventory and no map finds its devices too: each leads to Inventory's list, where it is.)
    results = buildings(q, see) + devices(q, user, see) if mapped else devices(q, user, see, listed=True) if access.can(user, 'inventory') else []
    if access.can(user, 'people'):
        results += people(q, user, see)
    if access.can(user, 'inventory'):
        results += models(q) + [r for r in held(q, user, see) if mapped or r['kind'] != 'device']
    if mapped:
        results += rooms(q, user, see)
    if mapped and access.sees_wiring(user):
        results += jacks(q, see)
    if downloads.opens(user):
        results += files(q, user)
    seen, unique = set(), []
    for r in results:               # someone found by name and by what they carry is listed once; a cart, once for each thing found in it
        key = (r['kind'], r['id'], r['detail'] if r['kind'] == 'device' else '')
        if key not in seen:
            seen.add(key)
            unique.append(r)
    unique.sort(key=lambda r: not named(r['name'], q))          # what is called that, before what was found by something else (each in the order above)
    return JsonResponse({'results': unique})
