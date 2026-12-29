"""The map page, and the JSON it talks to: floors, rooms, devices, wall jacks and switch ports, their photos, and the
catalog the model boxes pick from (picker.js).

Who may see what is decided in access.py; how things are plugged in, in wiring.py; the plumbing shared by every
endpoint, in api.py.
"""
import heapq
from collections import Counter

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.http import Http404, HttpResponseNotModified, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from PIL import Image

from config import VERSION

from . import access, appearance, autoroute, cables, downloads, geometry, icons, logins, people, pictures, security, stack
from .api import api, body, note_typed
from .models import (CONNECTIONS, SIZES, UNKNOWN_PORT, Building, Cable, Device, DeviceType, Drop, Floor, Item, Person, Product, Room, RoomType, SwitchPort, catalog_order, kept_lines, natural,
                     settle_stacks, stack_up)
from .pages import Stale, check_seen, count, discard, forbidden, number, stamp, words
from .wiring import (drop_if_unused, keeping_unseen, own_cable, plate_mates, reachable, record_panel_port, remove_device, rest_of_plate, save_jack, seen_by, set_cables,
                     set_port_count, set_wiring, wiring_choices)


def seen_floor(request, pk):
    """The floor, or a 404 if this login may not see its building."""
    return get_object_or_404(Floor, pk=pk, building__hidden__in=access.visible_to(request.user))


# ---------- what the map is sent ----------

def room_json(r, shared=None):
    """shared: the addresses no one person can be given (people.shared), from whoever is sending many rooms."""
    return {'id': r.id, 'stamp': stamp(r), 'number': r.number, 'name': r.name, 'kind': r.kind,
            'occupants': [people.as_json(p, shared) for p in r.people.all()],
            'points': r.points, 'measured': r.measured, 'open': r.open, 'notes': r.notes, 'label': r.label, 'photo': r.photo.url if r.photo else ''}


def rooms_told(rooms, user, met=None):
    """Rooms as this login is sent them, from wherever they are sent (a floor, a room just drawn): what
    access.ROOM allows it and, of the people based in them, their names; their job titles where it may open People;
    their photos too; their email addresses and phone numbers where it is shown those. met: what access.entitled gave for the
    login, from whoever sends many. The guest (or a login with its preset) not given People is told nobody's name: who
    works in which room is People's to show, to whoever is the guest."""
    titled, email, phone = access.can(user, 'people'), access.has(user, 'people_email'), access.has(user, 'people_phone')
    nameless = access.guestlike(user) and not titled
    photos = titled                 # (a person's photo goes with People itself)
    shared = people.shared(people.domain()) if email else ()         # (asked once; who is not sent addresses needs none)
    told = [access.sent(room_json(r, shared), user, access.ROOM, met) for r in rooms]
    if not access.everything(user):
        for r in told:
            if nameless:
                r['occupants'] = []
                continue
            for o in r['occupants']:
                o.update(note=o['note'] if titled else '', email=o['email'] if email else '', phone=o['phone'] if phone else '', photo=o['photo'] if photos else '')
    return told


def contents_json(owner):
    return [{'id': i.pk, 'name': i.label, 'model_id': i.product_id, 'quantity': i.quantity, 'memory': i.memory, 'storage': i.storage, 'notes': i.notes, 'picture': i.product.picture_url if i.product else ''}
            for i in owner.items.select_related('product')]


def device_json(d):
    return {'id': d.id, 'stamp': stamp(d), 'name': d.name, 'type': d.type_id, 'x': d.x, 'y': d.y, 'ip': d.ip or '',
            'subnet': d.subnet, 'gateway': d.gateway or '', 'port_count': d.port_count,
            'connection': d.connection, 'dhcp': d.dhcp,
            'mac': d.mac, 'model': d.model, 'model_id': d.product_id, 'picture': d.product.picture_url if d.product else '', 'memory': d.memory, 'storage': d.storage, 'serial': d.serial, 'notes': d.notes,
            'room': d.room_id, 'route': d.route, 'route_notes': d.route_notes, 'person': d.person_id,
            'aim': d.aim, 'spread': d.spread, 'reach': d.reach, 'photo': d.photo.url if d.photo else '',
            'traced': d.traced, 'holder': d.holder_id, 'slot': d.slot, 'units': d.units, 'place': d.place}


def port_json(p):
    return {'switch': p.switch.name, 'switch_id': p.switch_id, 'switch_floor': p.switch.floor_id, 'port': p.name,
            'unknown': p.name == UNKNOWN_PORT,
            'enabled': p.enabled, 'vlan': p.vlan}


def wiring_json(d):
    """Where a device lands: jack -> panel -> switch port."""
    drop = d.drop
    uplink = d.uplink()
    return {
        # A cable with no jack is filed under the device's own name; that is not a label to show.
        'jack': drop.label if drop and (drop.x is not None or drop.label != d.name) else '',
        'jack_id': drop.id if drop and drop.x is not None else None,
        'jack_floor': drop.floor_id if drop else None,
        'jack_state': drop.state if drop else '',
        'panel': drop.panel.name if drop and drop.panel else '',
        'panel_id': drop.panel_id if drop else None,
        'panel_port': drop.panel_port if drop else '',
        'uplink': port_json(uplink) if uplink else None,
    }


def cable_json(c):
    return {'id': c.id, 'kind': c.kind, 'device': c.device_id, 'to_device': c.to_device_id, 'to_jack': c.to_jack_id, 'route': c.route}


def cables_json(d):
    """What is plugged into a device besides its place on the network, read from either end: the cables recorded on
    it (with where each leads: a device, or a wall jack and what that jack runs to), the cables recorded on other
    devices that run to it, and the wall jacks that run straight to it."""
    out, runs = [], []
    for c in d.cables.select_related('to_device', 'to_jack__panel', 'to_jack__switch_port__switch'):
        jack = c.to_jack
        out.append({'id': c.id, 'kind': c.kind, 'notes': c.notes, 'drawn': bool(c.route), 'to_device': c.to_device_id, 'to_jack': c.to_jack_id,
                    'name': jack.label if jack else c.to_device.name, 'floor': c.far.floor_id,
                    'via': {'panel': jack.panel.name if jack.panel_id else '', 'panel_id': jack.panel_id, 'panel_floor': jack.panel.floor_id if jack.panel_id else None,
                            'panel_port': jack.panel_port, 'state': jack.state, 'uplink': port_json(jack.switch_port) if jack.switch_port_id else None} if jack else None})
    into = [{'id': c.id, 'kind': c.kind, 'device': c.device_id, 'name': c.device.name, 'floor': c.device.floor_id} for c in d.cables_in.select_related('device')]
    if d.type.role != 'panel':          # (a panel's are in its table of ports)
        runs = [{'jack_id': j.id, 'label': j.label, 'kind': j.kind, 'port': j.panel_port, 'floor': j.floor_id} for j in d.panel_drops.exclude(x=None)]
    return out, into, runs


def panel_ports_json(d):
    """If the device is a patch panel: what lands on each of its ports."""
    if d.type.role != 'panel':
        return []
    landed = list(d.panel_drops.select_related('switch_port__switch').prefetch_related('devices', 'cables__device'))
    runs = {j.panel_port: j for j in landed if j.panel_port}
    names = [str(n) for n in range(1, d.port_count + 1)]
    names += sorted((n for n in runs if n not in names), key=natural)
    rows = []
    for name, j in [(name, runs.get(name)) for name in names] + [('', j) for j in landed if not j.panel_port]:      # (those with no port recorded come last, a row each)
        rows.append({
            'port': name, 'jack': j.label if j and j.x is not None else '',         # (a run with no jack is filed under its device's name: not a label to show)
            'jack_id': j.id if j and j.x is not None else None, 'jack_floor': j.floor_id if j else None, 'state': j.state if j else 'unknown',
            'devices': [{'id': c.id, 'name': c.name, 'floor': c.floor_id, 'by': c.by} for c in j.plugged_in()] if j else [],
            'uplink': port_json(j.switch_port) if j and j.switch_port else None})
    return rows


def switch_ports_json(d, see):
    """If the device is a switch: what is on each of its ports, and the wall jacks wired to them (their ids, for
    feeds_jacks: a port's row names its jacks). see: the buildings the reader is shown (access.visible_to); a jack in
    one it is not shown is not named."""
    rows, wired = [], []
    for p in sorted(d.ports.prefetch_related('direct_devices', 'drops__devices', 'drops__cables__device', 'drops__floor__building'), key=lambda p: natural(p.name)):
        jacks = [j for j in p.drops.all() if j.x is not None and j.floor.building.hidden in see]       # the ones on the map, which have labels of their own
        wired += [j.id for j in jacks]
        rows.append({'id': p.id, 'port': p.name, 'unknown': p.name == UNKNOWN_PORT, 'enabled': p.enabled, 'vlan': p.vlan,
                     'devices': [{'id': c.id, 'name': c.name, 'ip': c.ip or '', 'floor': c.floor_id, 'by': c.by} for c in p.connected_devices()],
                     'jacks': [j.label for j in jacks]})
    return rows, wired


def device_detail_json(d, editing=True, see=(False, True), user=None):
    """Everything the device's panel shows. Who is sent which part of it is in access.DEVICE, and access.hide_unseen
    goes through these same shapes to take out gear a login may not see: a change here wants a look there. see: the
    buildings the reader is shown (access.visible_to; every one, the hidden ones too, unless said), for what of it
    stands in a building of its own; user: the reader, whose its files are as their access shows them to it (none
    without one)."""
    data = device_json(d)
    if d.holder_id and not access.sees_gear(see, d.holder):          # (in something the reader is not shown: as if in nothing)
        data['holder'] = data['slot'] = data['place'] = None
    data['person_name'] = d.person.name if d.person_id else ''
    data['wiring'] = wiring_json(d)
    # What it could be wired to, and the subnet masks and gateways already used in this building as suggestions:
    # only needed by the form, so only worked out when it is being edited.
    used = Device.objects.filter(floor__building_id=d.floor.building_id) if editing else Device.objects.none()
    if editing:
        on = d.uplink()
        patched = Drop.objects.filter(panel=d).exclude(switch_port=None).values_list('switch_port__switch_id', flat=True) if d.type.role == 'panel' else []
        data['choices'] = wiring_choices(d.floor.building_id, exclude=d.pk, sites=d.type.role == 'switch', now={on.switch_id if on else None, *patched})
    else:
        data['choices'] = {}
    data['known'] = {
        'subnets': sorted(set(used.exclude(subnet='').values_list('subnet', flat=True))),
        'gateways': sorted(set(used.exclude(gateway=None).values_list('gateway', flat=True))),
    }
    data['contents'] = contents_json(d)
    data['links'], data['pages'] = d.its_links(), d.pages()            # where its own pages are, as said and as addresses to open
    data['cables'], data['cables_in'], data['runs_here'] = cables_json(d)
    data['panel_ports'] = panel_ports_json(d)
    data['ports'], wired = switch_ports_json(d, see)
    # Every device and jack whose cable lands on this one, so the map can light up their cables. (A device that
    # lands here by another kind of cable, a phone on a phone system, is reached through its jack: its own
    # network cable goes somewhere else.)
    data['feeds'] = sorted({c['id'] for p in data['ports'] for c in p['devices'] if c['by'] == 'network'}
                           | {c['id'] for j in data['panel_ports'] for c in j['devices'] if c['by'] == 'network'})
    data['feeds_jacks'] = sorted(set(wired)
                                 | {j['jack_id'] for j in data['panel_ports'] if j['jack_id']} | {j['jack_id'] for j in data['runs_here']})
    # Its files: its own, and those for every device of its model (for the roles given device and model files: access),
    # as their access shows them to the reader (links.sight: an admins-only one, to an admin alone).
    data.update(downloads.for_panel(d, user) if user is not None else {'files': [], 'model_files': []})
    return data


def jack_json(j):
    sp = j.switch_port
    return {'id': j.id, 'stamp': stamp(j), 'label': j.label, 'kind': j.kind, 'x': j.x, 'y': j.y, 'room': j.room_id, 'notes': j.notes,
            'photo': j.photo.url if j.photo else '',
            'panel': j.panel_id, 'panel_port': j.panel_port,
            'switch': sp.switch_id if sp else None, 'port': sp.name if sp else '',
            'enabled': sp.enabled if sp else None, 'vlan': sp.vlan if sp else '',
            'state': j.state, 'route': j.route, 'route_notes': j.route_notes}


def jack_detail_json(j, editing=True):
    data = jack_json(j)
    data['panel_name'] = j.panel.name if j.panel else ''
    data['panel_floor'] = j.panel.floor_id if j.panel else None
    data['uplink'] = port_json(j.switch_port) if j.switch_port else None
    data['devices'] = [{'id': d.id, 'name': d.name, 'ip': d.ip or '', 'floor': d.floor_id, 'by': d.by} for d in j.plugged_in()]
    data['choices'] = wiring_choices(j.floor.building_id, now=[j.switch_port.switch_id] if j.switch_port_id else ()) if editing else {}       # only the form needs them
    return data


# ---------- pages ----------

@login_required
def map_view(request):
    user = request.user
    if not access.can(user, 'map'):         # a role without the map starts where it may go, if anywhere
        found = access.home(user)
        return redirect(found['url']) if found else forbidden(request, 'map')
    # Each floor is a map. A building with one floor goes by its own name; only one with several names its floors.
    several = Building.with_several_floors()
    floors = [{'id': f.id, 'building': f.building.name, 'building_id': f.building_id, 'name': f.name if f.building_id in several else ''}
              for f in sorted(Floor.objects.select_related('building').filter(building__hidden__in=access.visible_to(user)), key=lambda f: (natural(f.building.name), f.building_id, f.level))]          # (the buildings by name, as every list has them)
    mine = access.role(user)
    # The floor the map opens on, as map.js picks it, sent with the page: the map is drawn, its panel filled and its view
    # set before anything is painted, never an empty panel first, nor a view that moves once seen. The one asked for;
    # else the building asked for, on the floor last looked at there (the cookie "mapfloors", which the map keeps: a
    # floor's number for each building with several) or its first; else the last floor looked at (the cookie
    # "mapfloor"); else the first building, likewise.
    asked, kept = request.GET, {int(n) for n in access.cookie(request, 'mapfloors').split('.') if n.isascii() and n.isdigit() and len(n) < 10}

    def opens_on(building):
        """A building's floor the map opens on: the one last looked at there, else its first."""
        its = [f['id'] for f in floors if f['building_id'] == building]
        return next((pk for pk in its if pk in kept), its[0] if its else None)

    building = number(asked, 'building')
    wanted = next((f['id'] for f in floors if str(f['id']) == asked.get('floor', '')), None) or (building and opens_on(building)) \
        or next((f['id'] for f in floors if str(f['id']) == access.cookie(request, 'mapfloor')), None) or (floors and opens_on(floors[0]['building_id'])) or None
    opens = {'id': wanted, 'floor': floor_json(Floor.objects.select_related('building').get(pk=wanted), user)} if wanted else None
    return render(request, 'inventory/map.html', {
        'config': {
            'floors': floors, 'opens': opens,
            # What this login is shown and may do (the server decides what it is sent; these only tidy the page):
            'admin': access.is_admin(user), 'editor': access.can(user, 'map', 'edit'), 'addresses': access.sees_addresses(user),
            'details': access.sees_details(user), 'wiring': access.sees_wiring(user), 'equipment': access.sees_equipment(user),
            'seesPeople': access.can(user, 'people'), 'seesInventory': access.can(user, 'inventory'),
            'deviceFiles': mine.device_files, 'fileRoom': downloads.room(user),
            'kinds': [[t.key, t.name, t.color, t.role] for t in RoomType.known().values()],          # the room types, as Settings has them
            'connections': CONNECTIONS, 'sizes': SIZES,
            'alike': DeviceType.ALIKE,                      # the type a model's kind is placed as, where no type has its name
            'icons': icons.ICONS,
            'cables': appearance.cable_kinds(),             # the kinds of cable, each with its color: [key, label, color, dashes, building wiring]
            'view': Device.VIEW,                            # a camera's view: what it starts as and may be set to
            'stack': {'fold': stack.FOLD, 'find': stack.FIND},          # when the panel's stack folds a level, and gives a long one a box to find in
        },
    })


# ---------- JSON API used by the map ----------

def listed_people(user):
    """Everyone this login is shown, as a floor's editor picks them: {id, name}, and for two or more of one name, a
    label that tells them apart, so that neither is taken for the other: their role, else their address (to a login
    shown addresses), and where even that is the same, a number. Someone based in a building this login is not shown
    is marked elsewhere: it may not move them, so the map does not offer them for a room (people.placeable); a device
    may still be theirs."""
    see = access.visible_to(user)
    shown = sorted(people.shown_to(user).only('id', 'first_name', 'last_name', 'role', 'email').annotate(based_hidden=F('building__hidden')), key=lambda p: (natural(p.last_name), natural(p.first_name), p.pk))
    named = Counter(p.name.lower() for p in shown)
    addresses = access.has(user, 'people_email')
    labels = {p.pk: f'{p.name} ({p.role or (p.email if addresses else "") or "no title"})' for p in shown if named[p.name.lower()] > 1}
    alike, counted = Counter(label.lower() for label in labels.values()), Counter()
    for pk, label in labels.items():
        if alike[label.lower()] > 1:
            counted[label.lower()] += 1
            labels[pk] = f'{label[:-1]}, {counted[label.lower()]})'
    return [{'id': p.id, 'name': p.name, **({'label': labels[p.pk]} if p.pk in labels else {}), **({'elsewhere': True} if p.based_hidden is not None and p.based_hidden not in see else {})}
            for p in shown]


def as_told(told, device, hidden, shown):
    """What a login is told of where a device stands and how its cable runs (told: what device_json says of it, as
    access.sent leaves it for the login, or as much of that as its holder and route), with what would lead to what it
    is not shown left blank (hidden: access.hidden_gear's; shown: the ids of the floor's devices it is shown): its
    cable's route and notes, where the cable ends at gear it may not see (the line would end where that stands); and
    what it is in, and where in it, where that is not shown it (it stands on its own, where it is). A floor is sent so
    (floor_json), and a map's Save is judged against the same (theirs): what was sent blank is no change of anyone's."""
    up = device.uplink()
    if (up and up.switch_id in hidden) or (device.drop_id and device.drop.panel_id in hidden):
        told.update(route=[], route_notes='')
    if told.get('holder') not in shown:
        told['holder'] = told['slot'] = told['place'] = None
    return told


def drawn_to(cable, shown, jacks):
    """Whether a device's other cable is drawn for a login (floor_json): both its ends are shown it (shown: the ids of
    the floor's devices it is shown; jacks: of the wall jacks it is sent)."""
    return cable.device_id in shown and (cable.to_device_id in shown or cable.to_jack_id in jacks)


def unsent_routes(floor, user):
    """What on a floor has a route this login is not sent (floor_json): what it is not shown, what it is sent blank
    (as_told, access.hide_jack_ends), a device's other cable not drawn for it (drawn_to), and every route, for a
    login not shown the wiring. {kind: ids}, kind 'devices', 'jacks' or 'cables'. Such a route is not this login's to
    draw, nor is it met as changed by someone else (theirs); and where what it moves pulls on one, its Save fits that
    one on the server, as it is fitted for a login sent it (set_places)."""
    unsent = {'devices': set(), 'jacks': set(), 'cables': set()}
    hidden, wired = access.hidden_gear(user), access.sees_wiring(user)
    if wired and not hidden:
        return unsent
    shown = set(floor.devices.filter(access.types_shown(access.visible_to(user), 'type__')).values_list('pk', flat=True))
    for d in floor.devices.exclude(route=[]).select_related('drop__switch_port', 'switch_port'):
        if not wired or d.pk not in shown or not as_told({'route': d.route}, d, hidden, shown)['route']:
            unsent['devices'].add(d.pk)
    jacks = floor.drops.exclude(x=None)
    for j in jacks.exclude(route=[]).select_related('switch_port'):
        if not wired or not access.hide_jack_ends(jack_json(j), hidden)['route']:
            unsent['jacks'].add(j.pk)
    sent = set(jacks.values_list('pk', flat=True)) if wired else set()
    unsent['cables'] = {c.pk for c in Cable.objects.filter(device__floor=floor).exclude(route=[]) if not wired or not drawn_to(c, shown, sent)}
    return unsent


def floor_json(floor, user):
    """A floor as the map is sent it: its rooms, devices, wall jacks and cables, each with what this login may see
    of it. (Also how the map is told what a change would lead to, before it is saved: see api_try.)"""
    see = access.visible_to(user)
    wired, editor, met = access.sees_wiring(user), access.can(user, 'map', 'edit'), access.entitled(user)
    hidden = access.hidden_gear(user)
    found = list(floor.devices.filter(access.types_shown(see, 'type__')).select_related('drop__switch_port', 'switch_port', 'product'))
    shown = {d.pk for d in found}
    devices = [as_told(access.sent(device_json(d), user, access.DEVICE, met), d, hidden, shown) for d in found]
    # (And the units of a rack that what it is not shown takes: taken, and nothing more said. What it is shown is asked as a
    # question of its own, never named one by one: a floor's every device is more than the database takes in one.)
    taken, sent = {}, floor.devices.filter(access.types_shown(see, 'type__')).values('pk')
    for holder, slot, units in Device.objects.filter(floor=floor, holder_id__in=sent, slot__isnull=False).exclude(pk__in=sent).values_list('holder_id', 'slot', 'units'):
        taken.setdefault(holder, []).append([slot, units or 1])
    for told in devices:
        if told['id'] in taken:
            told['taken'] = taken[told['id']]
    rooms = rooms_told(floor.rooms.prefetch_related('people'), user, met)
    jacks = floor.drops.exclude(x=None).select_related('switch_port') if wired else []
    jacks = [access.sent(access.hide_jack_ends(jack_json(j), hidden), user, access.JACK, met) for j in jacks]
    # A device's other cables, where both ends are shown to this login: for the logins shown how things are wired.
    shown_jacks = {j['id'] for j in jacks}
    drawn = [cable_json(c) for c in Cable.objects.filter(device__floor=floor) if drawn_to(c, shown, shown_jacks)] if wired else []
    return {
        'id': floor.id, 'label': str(floor),
        'underlay': underlay_json(floor),
        'rooms': rooms,
        'people': listed_people(user) if editor else [],          # (for a room's occupants, and the device form's Assigned to)
        'devices': devices,
        'jacks': jacks,
        'cables': drawn,
        'types': [{'id': t.id, 'name': t.name, 'color': t.color, 'icon': t.icon, 'role': t.role, 'web': t.web if editor else '',
                   'connection': t.default_connection if editor else '', 'dhcp': t.starts_dhcp if editor else False}        # (web, connection, dhcp: for the device form)
                  for t in sorted(DeviceType.objects.filter(access.types_shown(see)), key=lambda t: natural(t.name))],       # (as Settings lists them: "iPad Cart" among the i's)
    }


def underlay_json(floor):
    """Where the floor's tracing image lies, in feet: its height as well as its width (by the picture's own
    proportions, its header alone read), so that the map knows the floor's edges before the picture has come."""
    if not floor.underlay:
        return None
    try:
        with floor.underlay.open('rb') as file, Image.open(file, formats=pictures.FORMATS) as picture:
            height = floor.underlay_width * picture.height / picture.width
    except Exception:           # (gone, or not a picture after all: the map measures it as it comes, if it comes)
        height = None
    return {'url': floor.underlay.url, 'width': floor.underlay_width, 'height': height, 'x': floor.underlay_x, 'y': floor.underlay_y}


@api()
@require_http_methods(['GET'])
def api_floor(request, pk):
    return JsonResponse(floor_json(seen_floor(request, pk), request.user))


def cables_to_draw(floor, data):
    """What Auto-route was asked to draw for: one device, one jack (with the jacks on its wall plate that go the
    same way), one of a device's other cables, or everything on the floor that has no route."""
    if data.get('device'):
        return [get_object_or_404(reachable(), pk=data['device'], floor=floor)]
    if data.get('jack'):
        jack = get_object_or_404(Drop.objects.exclude(x=None), pk=data['jack'], floor=floor)
        return [jack, *plate_mates(jack)]
    if data.get('cable'):
        return [get_object_or_404(Cable.objects.select_related('device', 'to_device', 'to_jack'), pk=data['cable'], device__floor=floor)]
    return autoroute.missing(floor)


@api(whole=False)
@require_http_methods(['POST'])
def api_try(request, pk):
    """How the floor would stand after one more change on the map, with nothing saved. The map keeps what is
    changed on it until Save; meanwhile it shows each change as it would come out, and that is worked out here,
    the way a save would work it out, and then taken back. Sent {pending: everything changed and not yet saved,
    as api_changes takes it, then: the change to try}, which is one of:
      {device: id, x, y} or {jack: id, x, y}   it is moved (a jack takes its wall plate along; a stack's top, its
                                                stack; cables follow)
      {device: id, holder: id or None}          it is put in a rack, a cart or a shelf, or dropped on another device
                                                (under it, in its stack: put_in), or taken out
      {device: id, slot, units}                 in a rack: where it stands, and how many units high it is
      {stack: id, order: [id, ...]}             a stack's devices in a new order, top first (reorder)
      {rooms: {id: outline}}                    rooms reshaped (snapped to the grid, refused if they overlap)
      {autoroute: {device or jack or cable: id, or nothing for the whole floor}}   routes drawn automatically
    Answered with {floor: the floor as api_floor sends it, mine: which of its things stand or run other than as they
    are saved, {rooms: [id], devices: ..., jacks: ..., cables: ...}}, and for routes drawn, how many. What is not in
    mine is as it is saved at this moment, whoever saved it: the map takes that as saved, so that what someone else
    has saved since its page was drawn is never sent back as this page's own change."""
    floor = seen_floor(request, pk)
    data = body(request)
    then = data.get('then') or {}

    def look(change, pending=None):
        """What `change` gives with everything pending in place, and nothing of either kept. Where it gives a floor,
        what of it the pending changes and this one come to is said beside it (mine), read while the look holds the
        database: nobody else's save lands between the reading and the answer."""
        with transaction.atomic(), seen_by(access.visible_to(request.user)):
            saved = standing(floor)
            set_places(floor, data.get('pending') or {} if pending is None else pending, request.user)
            out = change()
            if isinstance(out, dict) and 'floor' in out:
                now = standing(floor)
                out['mine'] = {kind: [o['id'] for o in out['floor'][kind] if now[kind].get(o['id']) != saved[kind].get(o['id'])] for kind in saved}
            transaction.set_rollback(True)              # a look ahead: nothing of it is kept
        return out

    def told(**more):
        return {'floor': floor_json(Floor.objects.select_related('building').get(pk=pk), request.user), **more}

    if 'autoroute' in then:
        # Between two looks, so that nobody else's save waits on the working out: what it needs is read in the
        # first, the paths are found with nothing held, and they are written (and taken back) in the second.
        found, did = autoroute.work_out(*look(lambda: autoroute.survey(floor, cables_to_draw(floor, then['autoroute'] or {}))))
        return JsonResponse(look(lambda: (autoroute.keep(found), told(**did))[1]))

    def one_more():
        if then.get('device'):
            change_device(get_object_or_404(WIRED_DEVICES.filter(access.gear(access.visible_to(request.user))), pk=then['device'], floor=floor),
                          {key: then[key] for key in ('x', 'y', 'holder', 'slot', 'units') if key in then}, request.user)
        elif then.get('stack'):
            shown = floor.devices.filter(access.gear(access.visible_to(request.user)))
            reorder(get_object_or_404(shown, pk=then['stack']), then.get('order'), shown)
        elif then.get('jack'):
            jack = get_object_or_404(jacks_seen(request), pk=then['jack'], floor=floor)
            for one in [jack, *rest_of_plate(jack)]:        # a wall plate is dragged whole, or (one of its jacks refused) not at all
                save_jack(one, {'x': then['x'], 'y': then['y']})
        elif then.get('rooms'):
            set_places(floor, {'rooms': then['rooms']}, request.user)
        return told()
    # A login not shown every device on the floor is not sent what it is not shown, so its Save cannot say where
    # those devices went (in a stack, they go where set_places finds the rest of their stack). The floor it is
    # answered with is then the one its Save would bring out: the change, as the map would send it to be saved,
    # worked out again the way Save works it out. Where that puts what it is shown in other places than were sent
    # (a place among hidden devices, numbered again), the map would send those places, which Save can work out
    # otherwise again: it is worked out again from what it brought out until it stays as it is (as a rule at once).
    if (then.get('device') or then.get('stack')) and floor.devices.exclude(access.gear(access.visible_to(request.user))).exists():
        saved, now = told()['floor'], look(one_more)['floor']
        for _ in range(4):
            out = look(told, unsaved(saved, now))
            if not any(unsaved(now, out['floor']).values()):
                break
            now = out['floor']
        return JsonResponse(out)
    return JsonResponse(look(one_more))


def standing(floor):
    """Where everything on a floor stands and runs, as it is kept: {kind: {id: what the map keeps of it}} (map.js:
    KEPT), read as bare columns. A look ahead reads it before and after, to say what it changed (api_try)."""
    return {'rooms': dict(floor.rooms.values_list('pk', 'points')),
            'devices': {row[0]: row[1:] for row in floor.devices.values_list('pk', 'x', 'y', 'route', 'aim', 'reach', 'room_id', 'holder_id', 'slot', 'units', 'place')},
            'jacks': {row[0]: row[1:] for row in floor.drops.exclude(x=None).values_list('pk', 'x', 'y', 'route', 'room_id')},
            'cables': dict(Cable.objects.filter(device__floor=floor).values_list('pk', 'route'))}


def unsaved(saved, now):
    """What a map's Save would send, as it sends it: where the floor as the map has it (now) differs from the floor
    as it is saved, in what the map keeps of each thing (map.js: SENT)."""
    out = {}
    for kind, fields in (('rooms', ['points']), ('devices', ['x', 'y', 'route', 'aim', 'reach', 'holder', 'slot', 'units', 'place']),
                         ('jacks', ['x', 'y', 'route']), ('cables', ['route'])):
        was = {o['id']: o for o in saved[kind]}
        out[kind] = {str(o['id']): {f: o[f] for f in fields if o.get(f) != was[o['id']].get(f)} for o in now[kind] if o['id'] in was}
        out[kind] = {key: changed for key, changed in out[kind].items() if changed}
    out['rooms'] = {key: changed['points'] for key, changed in out['rooms'].items()}          # (a room is sent as its outline)
    return out


@api()
@require_http_methods(['POST'])
def api_changes(request, pk):
    """Save from the map: everything changed there and not yet saved, all of it or none. Sent as {rooms: {id:
    outline}, devices: {id: {x, y, route, aim, reach, holder, slot, units, place}}, jacks: {id: {x, y, route}},
    cables: {id: {route}}}, and with them, if the panel had something typed into it, typed: {kind: 'devices',
    'rooms' or 'jacks', id, data: what was changed in its form (change_typed)}. What was typed goes first; where
    things stand and run is then as the map has it, except where the two speak of the same thing: there what was
    typed stands (a size typed for a room that had been dragged, a direction typed for a camera whose handle had
    been dragged), and a cable given another end in the form does not get back the path drawn to its old one.
    With seen, where each thing moved stood as the page last took it as saved, a thing someone else has moved since
    refuses the whole Save (theirs). A move of something deleted meanwhile is passed over, and said."""
    floor = seen_floor(request, pk)
    data = body(request)
    typed = data.get('typed')
    theirs(floor, data, request.user)           # (before anything is written: what this Save itself changes is then still as the page saw it)
    if typed is not None:
        ends = {c.pk: (c.kind, c.to_device_id, c.to_jack_id) for c in Cable.objects.filter(device__floor=floor)}
        change_typed(request, floor, typed)
        sent, key = typed['data'], str(typed.get('id'))
        if typed.get('kind') == 'rooms' and 'points' in sent and isinstance(data.get('rooms'), dict):
            data['rooms'].pop(key, None)
        if typed.get('kind') == 'devices' and isinstance((data.get('devices') or {}).get(key), dict):
            for field in ('aim', 'reach'):
                if field in sent:
                    data['devices'][key].pop(field, None)
        if isinstance(data.get('cables'), dict):
            for cable in Cable.objects.filter(device__floor=floor, pk__in=ends):
                if ends[cable.pk] != (cable.kind, cable.to_device_id, cable.to_jack_id):
                    data['cables'].pop(str(cable.pk), None)
    passed = []
    with seen_by(access.visible_to(request.user)):
        set_places(floor, data, request.user, passed)
    said = [*(getattr(request, 'said', None) or [])]
    if passed:                  # (deleted by someone else since the page drew it: said, rather than answered as saved)
        one = len(passed) == 1
        said.append(f'{"1 thing" if one else f"{len(passed)} things"} you moved {"is" if one else "are"} no longer there: someone else deleted '
                    f'{"it" if one else "them"}, so {"that move was" if one else "those moves were"} not saved.')
    return JsonResponse({'said': said} if said else {})          # (the map fetches its floor again after a Save: the answer is only what is said besides)


# What a map's Save sets of each kind of thing (set_places), as the map sends it: {its name there: the model's own field}.
PLACE = {'rooms': {'points': 'points'}, 'devices': {**{f: f for f in ('x', 'y', 'route', 'aim', 'reach', 'slot', 'units', 'place')}, 'holder': 'holder_id'},
         'jacks': {'x': 'x', 'y': 'y', 'route': 'route'}, 'cables': {'route': 'route'}}


def theirs(floor, data, user):
    """A map's Save says where each thing it moves stood and ran as the page last took it as saved (seen: {rooms:
    {id: {points}}, devices: {id: {x, y, route, aim, reach, holder, slot, units, place}}, jacks: {id: {x, y, route}},
    cables: {id: {route}}}, as the floor was sent it). One that someone else has moved since is theirs: the whole Save
    is refused (Stale), naming it, rather than putting this page's older picture of it over their work; the map then
    shows their version (map.js). Only a move is met: a rename, its notes, a port's state or who is based in a room
    leave where it stands as it was. And only of what this login may write, each as it was sent it: what it is not
    shown is sent it blank (access.sent; and what would lead to gear it is not shown, as_told), met as blank, and a
    Save of its puts none of it back (set_places). A thing the Save says nothing of is let through, as a form that
    sends no "seen" is (pages.check_seen): a script's save, say."""
    seen = data.get('seen')
    if seen is None:
        return
    kinds = ('rooms', 'devices', 'jacks', 'cables')
    if not isinstance(seen, dict) or not all(isinstance(seen.get(kind) or {}, dict) and isinstance(data.get(kind) or {}, dict) for kind in kinds):
        raise ValueError('seen is an object of rooms, devices, jacks and cables, each keyed by id')
    asked = {kind: {int(key): was for key, was in (seen.get(kind) or {}).items() if key in (data.get(kind) or {}) and isinstance(was, dict)} for kind in kinds}
    shown = floor.devices.filter(access.gear(access.visible_to(user)))
    wired = access.sees_wiring(user)                # (no wall jack, and no cable, is moved by a login not shown the wiring: set_places)
    found, names = {}, []
    # Each is met as this login was sent it: what it is in, and where, went to it blank where that is not shown it, and
    # comes back blank (as_told); and a route it was not sent is not its to draw, nor met (unsent_routes).
    hidden = access.hidden_gear(user) if asked['devices'] else set()
    ids = set(shown.values_list('pk', flat=True)) if asked['devices'] else set()
    unsent = unsent_routes(floor, user) if asked['devices'] or asked['jacks'] or asked['cables'] else {}
    told_now = {'devices': lambda d: as_told({field: getattr(d, name) for field, name in PLACE['devices'].items()}, d, hidden, ids)}

    def moved(kind, thing, told=None):
        was = access.writable(dict(asked[kind][thing.pk]), user, told) if told else asked[kind][thing.pk]
        was = {field: said for field, said in was.items() if not (field == 'route' and thing.pk in unsent.get(kind, ()))}
        now = told_now[kind](thing) if kind in told_now else {field: getattr(thing, name) for field, name in PLACE[kind].items()}
        return any(field in PLACE[kind] and was[field] != now[field] for field in was)

    for kind, things, called, told in (('rooms', floor.rooms, lambda r: r.label or 'A room', access.ROOM),
                                       ('devices', shown.select_related('drop__switch_port', 'switch_port'), lambda d: d.name, access.DEVICE),
                                       ('jacks', floor.drops.exclude(x=None).select_related('switch_port') if wired else Drop.objects.none(), lambda j: f'Jack {j.label}', access.JACK)):
        for thing in things.filter(pk__in=asked[kind]) if asked[kind] else ():
            if moved(kind, thing, told):
                found.setdefault(kind, []).append(thing.pk)
                names.append(called(thing))
    for cable in Cable.objects.filter(pk__in=asked['cables'], device__in=shown).select_related('device') if asked['cables'] and wired else ():
        if moved('cables', cable):
            found.setdefault('cables', []).append(cable.pk)
            names.append(f'A cable of {cable.device.name}')
    if found:
        more = f' and {len(names) - 1} more were' if len(names) > 1 else ' was'
        raise Stale(f'"{names[0]}"{more} changed by someone else after you changed {"them" if len(names) > 1 else "it"} on the map, so nothing was saved.', found)


def change_typed(request, floor, typed):
    """What was typed into the panel for one thing on the floor, saved as that kind of thing is (change_device,
    change_room, save_jack), of what the login may write."""
    if not isinstance(typed, dict) or not isinstance(typed.get('data'), dict):
        raise ValueError('typed must be {kind, id, data}')
    kind, user = typed.get('kind'), request.user
    see = access.visible_to(user)
    with seen_by(see):
        if kind == 'devices':
            thing = get_object_or_404(WIRED_DEVICES.filter(access.gear(see)), pk=typed.get('id'), floor=floor)
            sent = keeping_unseen(thing, access.writable(typed['data'], user, access.DEVICE))
            change_device(thing, sent, user)
        elif kind == 'rooms':
            thing = get_object_or_404(Room, pk=typed.get('id'), floor=floor)
            sent = access.writable(typed['data'], user, access.ROOM)
            request.said = change_room(thing, sent, user)          # (what the Save says besides: who moved to this building)
        elif kind == 'jacks':
            thing = get_object_or_404(jacks_seen(request), pk=typed.get('id'), floor=floor)
            sent = keeping_unseen(thing, access.writable(typed['data'], user, access.JACK))
            save_jack(thing, sent)
        else:
            raise ValueError('typed.kind must be devices, rooms or jacks')
    said = (user, kind, getattr(thing, 'name', '') or thing.label, sent)
    transaction.on_commit(lambda: note_typed(*said))            # (once the whole Save has gone through: refused later, it changed nothing)


def set_places(floor, data, user, passed=None):
    """Where things on a floor stand and run, set together: {rooms: {id: outline}, devices: {id: {x, y, route, aim,
    reach, holder, slot, units, place}}, jacks: {id: {x, y, route}}, cables: {id: {route}}}. The rooms are judged as
    they will all stand together, not one at a time, so no order of saving has to be found in which none overlaps
    another on the way; and so are the stacks (settle_stacks). Something that is no longer there, or that this login
    is not shown, is passed over (and noted in passed, a list, for a Save to say: (kind, id)), as is what it may not
    write (a route, for one not shown the wiring)."""
    outlines, places, plates, paths = (data.get(key) or {} for key in ('rooms', 'devices', 'jacks', 'cables'))
    if not all(isinstance(group, dict) for group in (outlines, places, plates, paths)):
        raise ValueError('rooms, devices, jacks and cables are each an object keyed by id')
    if not access.sees_wiring(user):
        plates, paths = {}, {}              # (no wall jack, and no cable, is this login's to move)
    passed = [] if passed is None else passed
    shown = floor.devices.filter(access.gear(access.visible_to(user)))
    # A route this login is not sent is not its to draw; what it moves, such routes are fitted to here, after everything
    # stands where it goes, as they are fitted for a login sent them, whose map sends them fitted (unsent_routes).
    unsent, moves = unsent_routes(floor, user) if places or plates or paths else {'devices': (), 'jacks': (), 'cables': ()}, []
    rooms = {room.pk: room for room in floor.rooms.all()}
    reshaped = []
    for key, points in outlines.items():
        room = rooms.get(int(key))
        if room is None:
            passed.append(('rooms', int(key)))
        if room:
            room.points = snap_points(points)
            room.full_clean()
            reshaped.append(room)
    for room in reshaped:
        over = next((other for other in rooms.values() if other.pk != room.pk and geometry.overlap(room.points, other.points)), None)
        if over:
            raise ValidationError(f'"{room}" would overlap "{over}". Rooms can share walls but cannot overlap.')
    for room in reshaped:
        room.save()
    # What holds devices (a rack, a cart, a shelf, a stack's top) goes first, so that what is in it is judged where it
    # now stands; and where devices stand in a rack, and in what order in a stack, is judged once all of them are in
    # place, as rooms are, so that devices can trade places, and stacks be reordered or put together, in one Save.
    found = {d.pk: d for d in shown.select_related('type').filter(pk__in=[int(key) for key in places])}
    saved = {pk: as_saved(d) for pk, d in found.items()}
    holding = set(Device.objects.filter(holder__in=list(found)).values_list('holder_id', flat=True))
    was_in, stood = {pk: d.holder_id for pk, d in found.items()}, {pk: (d.x, d.y) for pk, d in found.items()}
    before = {pk: (holder, place) for pk, holder, place in floor.devices.filter(holder__isnull=False).values_list('pk', 'holder_id', 'place')}
    seen, placed, stacks, ordered = set(shown.values_list('pk', flat=True)), [], set(), set()
    for key, fields in sorted(places.items(), key=lambda item: not (getattr(found.get(int(item[0])), 'holds', False) or int(item[0]) in holding)):
        device = found.get(int(key))
        if device is None:
            passed.append(('devices', int(key)))
        if device and isinstance(fields, dict):
            fields = {name: said for name, said in access.writable(fields, user, access.DEVICE).items() if not (name == 'route' and device.pk in unsent['devices'])}
            was = (device.x, device.y)
            stacks |= {device.pk, device.holder_id}             # (the stacks it was in, and is in now, are judged after)
            put_in(device, fields, shown, state=True)
            apply(device, {name: fields[name] for name in ('x', 'y', 'route', 'aim', 'reach', 'slot', 'units') if name in fields}, Device.FIELDS)
            stacks.add(device.holder_id)
            if 'place' in fields:
                ordered.add(device.pk)
            device.together = device.same_type = True
            # Of its fields, only those this Save says, and what follows from them, are checked one by one; the device is
            # judged whole as always (clean). Those are written, with where it stands (a holder saved before it moves it
            # along, which it then puts right, as a save of every field did) and its stamp, which moves on as any save's
            # does. (Checked and written whole, a Save of a few hundred things asked the database a dozen questions of
            # each: does its floor, its type, its model, its room still exist; is its address someone else's.)
            said = {Device._meta.get_field(PLACE['devices'][name]).name for name in fields if name in PLACE['devices']} | set(changed_from(device, saved[device.pk]))
            device.full_clean(exclude=[f.name for f in Device._meta.fields if f.name not in said])
            said |= set(changed_from(device, saved[device.pk]))          # (and what judging it changed: a place let go of, out of a stack or into a rack or a cart)
            device.holds_nothing = device.pk not in holding           # (nothing to bring along where it goes: what is put under it now comes as itself)
            device.save(update_fields=[*(said | {'x', 'y', 'room'}), 'updated'])
            placed.append(device)
            if (device.x, device.y) != was:
                moves.append((device, was, (device.x, device.y)))
            if (device.x, device.y) != was and device.pk in holding:        # (the cables of what it holds that the map was not shown follow it too)
                for held in device.held.exclude(pk__in=shown):
                    cables.follow_move(floor, held, was, (device.x, device.y))
    # A stack's top taken off it (what it held went under one of them, which stands where the stack stood): what the
    # login is not shown of that stack stays with the stack, as the step had it, and does not go with the top.
    for top in holding & set(found):
        left = [d for d in placed if was_in[d.pk] == top]
        on = [d for d in left if d.holder_id is None]
        if len(on) == 1 and (on[0].x, on[0].y) == stood[top] and all(d.holder_id in (None, on[0].pk) for d in left) and found[top].holder_id != on[0].pk:
            Device.objects.filter(holder_id=top).exclude(pk__in=shown).update(holder_id=on[0].pk)
            stacks.add(top)
    for held, was in settle_stacks(floor, stacks - {None}, ordered, before):
        if held.pk not in seen:
            cables.follow_move(floor, held, was, (held.x, held.y))
    for device in placed:
        device.together = False
        device.check_rack()
    jacks = {j.pk: j for j in floor.drops.exclude(x=None).filter(pk__in=[int(key) for key in plates])}
    for key, fields in plates.items():
        jack = jacks.get(int(key))
        if jack is None:
            passed.append(('jacks', int(key)))
        if jack and isinstance(fields, dict):
            said, was = [name for name in ('x', 'y', 'route') if name in fields and not (name == 'route' and jack.pk in unsent['jacks'])], (jack.x, jack.y)
            for name in said:
                setattr(jack, name, fields[name])
            jack.clean()
            jack.save(update_fields=[*said, 'updated'])           # (what is said of it, and its stamp: nothing else of a jack is changed here)
            if (jack.x, jack.y) != was:
                moves.append((jack, was, (jack.x, jack.y)))
    runs = {c.pk: c for c in Cable.objects.filter(pk__in=[int(key) for key in paths], device__in=shown)}
    for key, fields in paths.items():
        cable = runs.get(int(key))
        if cable is None:
            passed.append(('cables', int(key)))
        if cable and isinstance(fields, dict) and 'route' in fields and cable.pk not in unsent['cables']:
            cable.route = fields['route']
            cable.clean()
            cable.save(update_fields=['route'])
    if moves and any(unsent.values()):
        cables.follow_moves(floor, moves, only=unsent)
    if reshaped or places or plates:
        floor.settle()                      # everything stands in the room it is now in


def as_saved(thing):
    """Each of a thing's fields as it is saved: {field: value} (changed_from)."""
    return {f: getattr(thing, f.attname) for f in thing._meta.concrete_fields}


def changed_from(thing, saved):
    """The names of the fields of a thing that are not as saved (as_saved)."""
    return [f.name for f, value in saved.items() if getattr(thing, f.attname) != value]


def put_in(device, data, shown, state=False):
    """What a device is in, as sent ({holder: id, or None to take it out}; shown: the devices the login may see,
    among which the holder must be). Put in a rack, a cart or a shelf, it has no position there until one is sent;
    dropped on any other device, it goes under it, at the bottom of its stack (stack_onto). Taken out with no place
    said, it stands beside where it was held, so that it can be seen and moved; a stack it leaves closes up, and a
    stack's top taken out leaves the next in it on top, where the stack stood. Moved on its own to somewhere its
    holder is not, it is taken out (Move in its panel, or one a login sees standing on its own). state: as a map's
    Save sends it, where everything already is as the steps worked it out (with its place in a stack): it is put
    there, and settle_stacks judges the stacks once all of it is in place. Returns what else moved, with where it
    stood, for the cables that touch it to follow."""
    was = device.holder_id
    if 'holder' not in data:
        holder = device.holder if was else None
        if holder is not None and any(key in data and data[key] != getattr(holder, key) for key in ('x', 'y')):
            if not state and device.stacked:
                leave(device)
            device.holder = device.slot = device.place = None
        elif state and 'place' in data and was:
            device.place = data['place']
        return []
    target = shown.filter(pk=data['holder'], floor=device.floor).first() if data['holder'] else None
    if data['holder'] and target is None:
        raise ValidationError('What it was to be put in is no longer on this floor.')
    if state:               # (Save sends what changed: a place not sent is the place it had, under its new top as under the old)
        device.holder = target
        device.place = data['place'] if 'place' in data else device.place
    elif target is not None and not target.holds:
        return stack_onto(device, target, shown)
    elif not was and target is None:
        if lift(device) and 'x' not in data and 'y' not in data:        # (a stack's top taken off it: beside it)
            device.x = min(device.x + 3, 10000)
        return []
    else:
        if was and device.stacked:
            leave(device)
        device.holder, device.place = target, None
    if device.holder_id != was and 'slot' not in data:
        device.slot = None
    if was and device.holder is None and 'x' not in data and 'y' not in data and not state:
        device.x = min(device.x + 3, 10000)
    return []


# ---------- stacks: devices at one spot, under the one on top (models.Device.place) ----------

def stack_onto(device, target, shown):
    """A device dropped on another that is not a rack, a cart or a shelf: it goes under it, at the bottom of its
    stack (one standing by itself becomes a stack's top), and a stack's top takes its whole stack along, in its
    order. Dropped on a device in a stack, it goes in that stack; on one in a rack, a cart or a shelf, or in a stack
    whose top the login is not shown (shown: the devices it is), it is refused, as a rack, a cart or a shelf
    dropped on any device is, and what the login is not shown is not named, nor what kind of thing it is. Let go
    on the stack it is in, it stays as it was. Returns what else moved with it, with where it stood."""
    if device.holds:
        raise ValidationError(f'{device.type.name} holds devices itself, so it cannot go in a stack.')
    top = target
    if target.holder_id:
        holder, told = target.holder, shown.filter(pk=target.holder_id).exists()
        if not told:            # (it is in something this login is not shown, which is not named, nor what kind of thing it is)
            raise ValidationError(f'Nothing can be stacked on "{target.name}".')
        if holder.holds:
            raise ValidationError(f'"{target.name}" is in "{holder.name}", so nothing can be stacked on it.')
        top = holder
    if device.pk is not None and (device.pk == top.pk or device.holder_id == top.pk):
        return []
    going = device.stack() if device.pk is not None and not device.holder_id else [device]
    if device.pk is not None and device.stacked:
        leave(device)
    moved = stack_up(top.stack() + going, (top.x, top.y, top.room_id))
    device.holder = top
    return [(d, was) for d, was in moved if d.pk != device.pk]


def leave(device):
    """A device in a stack taken out of it: the rest close up, in their order."""
    top = device.holder
    stack_up([d for d in top.stack() if d.pk != device.pk], (top.x, top.y, top.room_id))


def lift(device):
    """A stack's top taken off it: the next in it is the top, standing where the stack stood, and the rest are
    under that one, in their order. Whether it topped a stack."""
    rest = device.stack()[1:] if device.pk is not None else []
    if rest:
        stack_up(rest, (device.x, device.y, device.room_id))
    return bool(rest)


def reorder(top, order, shown):
    """A stack in a new order, as the map sends it: every device of it this login is shown, the top first, each
    once. The first is its top, standing where the stack stood, and the rest are under it in that order. What the
    login is not shown keeps its place among them."""
    if top.holds or top.holder_id or not top.held.exists():
        raise ValidationError(f'"{top.name}" is not the top of a stack.')
    now = top.stack()
    mine = set(shown.filter(pk__in=[d.pk for d in now]).values_list('pk', flat=True))
    if not (isinstance(order, list) and all(isinstance(pk, int) and not isinstance(pk, bool) for pk in order)
            and len(order) == len(mine) and set(order) == mine):
        raise ValidationError('The new order must list each device in the stack once, the top first.')
    by_id, asked = {d.pk: d for d in now}, iter(order)
    stack_up([by_id[next(asked)] if d.pk in mine else d for d in now], (top.x, top.y, top.room_id))


def snap_points(points):
    """Room corners sit on a half-foot grid."""
    try:
        return [[round(x * 2) / 2, round(y * 2) / 2] for x, y in points]
    except (TypeError, ValueError):
        return points          # left for validation to reject


def check_kind(data):
    """A room's type, where one is sent, is one there is. (Deleted in Settings while a map was open elsewhere, say:
    the room is then left as it was, and the map says why, rather than being given some other type.)"""
    if 'kind' in data and data['kind'] not in RoomType.known():
        raise ValidationError('That room type does not exist. It may have been deleted in Settings. Reload the page for the current types.')


def apply(obj, data, fields):
    for f in fields:
        if f in data:
            value = data[f]
            if f == 'points':
                value = snap_points(value)
            if f in ('ip', 'gateway') and value == '':
                value = None
            if f in ('notes', 'route_notes'):
                value = kept_lines(value)
            setattr(obj, f, value)


@api()
@require_http_methods(['POST'])
def api_rooms(request):
    data = access.writable(body(request), request.user, access.ROOM)
    room = Room(floor=seen_floor(request, data.get('floor')))
    check_kind(data)
    apply(room, data, Room.FIELDS)
    room.full_clean()
    room.check_no_overlap()
    room.save()
    said = occupants_set(room, data['occupants'], request.user) if 'occupants' in data else []
    room.floor.settle()                     # devices already standing inside the new outline
    room.refresh_from_db(fields=['updated'])            # (who was put in it has marked it as changed since: models.rooms_follow_their_people)
    return JsonResponse({**rooms_told([room], request.user)[0], **({'said': said} if said else {})}, status=201)


@api()
@require_http_methods(['DELETE'])
def api_room(request, pk):
    room = get_object_or_404(Room, pk=pk, floor__building__hidden__in=access.visible_to(request.user))
    discard(room.photo)
    room.delete()
    room.floor.settle()
    return JsonResponse({'ok': True})


def occupants_set(room, occupants, user):
    """A room's occupants as the map sends them (people.set_room): someone new is made only by a login that may
    change People, of those it is shown; and naming someone may not take an email login that has Settings from
    under them (logins.watching_admins). Someone based in another building moves to this one, their rooms there let
    go: returned as what the map's Save says of it, and each move a line in the activity log, once the Save has gone
    through. Someone based in a building this login is not shown, which it may not move, is not there to it: not
    offered (listed_people), nor found by their id or their name."""
    admins_kept = logins.watching_admins(user)
    see = access.visible_to(user)
    dropped = []
    moves = people.set_room(room, occupants, makes=access.can(user, 'people', 'edit'), among=people.shown_to(user).filter(people.placeable(see)), see=see,
                             unplaceable=people.shown_to(user).exclude(people.placeable(see)), dropped=dropped)
    admins_kept()
    for name, was, now in moves:
        transaction.on_commit(lambda said=(user.username, name, was.name, now.name): security.changes.info('%s moved %s from %s to %s, letting go of their rooms there', *said))
    # Someone taken out of their last room with nothing else recorded of them is deleted with that (a typing slip,
    # as a rule: people.drop_if_forgotten). Said, and logged: it is a person gone from People, whoever entered them.
    for name in dropped:
        transaction.on_commit(lambda said=(user.username, name, room.label or 'a room'): security.changes.info(
            '%s deleted %s from People, by taking them out of "%s": nothing but their name was recorded', *said))
    return people.moved_said(moves) + [f'{name} was deleted from People: nothing but their name was recorded.' for name in dropped]


def change_room(room, data, user):
    """A room changed, by this login: see occupants_set for its occupants. Returns what is said of it besides (who
    moved to the room's building)."""
    check_seen(room, data, f'"{room.label or "This room"}"')
    check_kind(data)
    apply(room, data, Room.FIELDS)
    room.full_clean()
    if 'points' in data:
        room.check_no_overlap()
    room.save()
    said = occupants_set(room, data['occupants'], user) if 'occupants' in data else []
    if 'points' in data:
        room.floor.settle()
    return said


def picked_model(data):
    """What a change says of a device's model, as Device.model takes it: the model picked, by its number (model_id: the
    place tool, a form's model box, a holder's Add a device), refused if it is no longer in the catalog; else the name
    typed (model), taken exactly as it is written."""
    return {**data, 'model': Product.picked(data['model_id'])} if data.get('model_id') not in (None, '') else data


def typed_model(device, user):
    """A model that a name typed for a device has just added to the catalog is said in the log, with whose it was."""
    if getattr(device.product, 'typed', False) and user is not None:          # (once the save has gone through: refused, nothing was added)
        transaction.on_commit(lambda said=(user.username, device.product.label, device.name): security.changes.info('%s added the model "%s", typed for the device "%s"', *said))


@api()
@require_http_methods(['POST'])
def api_devices(request):
    see = access.visible_to(request.user)
    data = picked_model(access.writable(body(request), request.user, access.DEVICE))
    device = Device(floor=seen_floor(request, data.get('floor')),
                    type=get_object_or_404(DeviceType.objects.filter(access.types_shown(see)), pk=data.get('type')))
    apply(device, data, Device.FIELDS)
    put_in(device, data, Device.objects.filter(access.gear(see)))
    if 'connection' not in data:
        device.connection = device.type.default_connection
        if 'dhcp' not in data:
            device.dhcp = device.type.starts_dhcp
    device.full_clean()
    device.say_links()
    device.room = device.floor.room_at(device.x, device.y)
    device.save()
    typed_model(device, request.user)
    if 'port_count' in data:
        set_port_count(device, data['port_count'])
    with seen_by(see):
        told = device_detail_json(device, True, see, request.user)
    return JsonResponse(access.told_of(told, request.user, access.DEVICE), status=201)


def for_the_form(request):
    """Whether the answer will fill an edit form (the map asks with ?edit=1, and every change is answered that way):
    only then is it worth working out what the thing could be wired to."""
    return request.method != 'GET' or (access.can(request.user, 'map', 'edit') and 'edit' in request.GET)


WIRED_DEVICES = Device.objects.select_related('room', 'drop__panel', 'drop__switch_port__switch', 'switch_port__switch')


def change_device(device, data, user=None):
    """data: what the login may write of it (access.writable); user: the login, for what else it is shown: another
    type is one of those, the person it is assigned to someone it is shown, and what a cart's lines say of themselves
    stays as it is for one not shown the details. None: everything (a change the app makes itself)."""
    see = access.visible_to(user) if user is not None else (False, True)          # (every building, the hidden ones too)
    if user is not None:
        data = keeping_unseen(device, data)
    data = picked_model(data)
    check_seen(device, data, f'"{device.name}"')
    was, own = (device.x, device.y), own_cable(device)
    others = put_in(device, data, Device.objects.filter(access.gear(see)))
    apply(device, data, Device.FIELDS)
    if 'type' in data:
        device.type = get_object_or_404(DeviceType.objects.filter(access.types_shown(see)), pk=data['type'])
    if 'person' in data:
        device.person = get_object_or_404(people.shown_to(user) if user is not None else Person.objects, pk=data['person']) if data['person'] else None
    device.full_clean()
    if 'links' in data:
        device.say_links()
    if (device.x, device.y) != was or not device.room_id:       # (which room it stands in is asked when it has moved; Floor.settle sees to rooms that change)
        device.room = device.floor.room_at(device.x, device.y)
    if device.connection != 'wired':        # no cable, so nothing is plugged in anywhere
        device.drop = device.switch_port = None
    elif 'wiring' in data:
        set_wiring(device, data['wiring'])
    device.save()
    typed_model(device, user)
    if device.drop_id != getattr(own, 'pk', None):
        drop_if_unused(own)
    if 'port_count' in data:
        set_port_count(device, data['port_count'])
    if 'contents' in data:
        Item.fill(device, data['contents'] if user is None or access.sees_details(user) else Item.keeping_details(device, data['contents']))
    if 'cables' in data:
        set_cables(device, data['cables'])
    if 'panel_port' in data:
        record_panel_port(device, data['panel_port'])
    if (device.x, device.y) != was:         # cables that touch it, and what it holds, stretch or shrink to follow
        for moved in [device, *device.held.all()]:
            cables.follow_move(device.floor, moved, was, (device.x, device.y))
    for moved, then in others:              # (and what went along with it into a stack)
        cables.follow_move(device.floor, moved, then, (moved.x, moved.y))


def goes_with(device):
    """What is deleted with a device, in words for the activity log: its own files by name, the lines recorded in a
    cart or on a shelf, a switch's ports with what was recorded on them. (Its question on the map says the same
    before it is deleted; the log is where it can be read afterward: only a backup brings any of it back.)"""
    said = []
    files = list(device.downloads.order_by('filename').values_list('filename', flat=True))
    if files:
        said.append(f'its {count(len(files), "file")}: {", ".join(files)}')
    lines = list(device.items.values_list('quantity', flat=True))
    if lines:
        said.append(f'the {count(len(lines), "line")} recorded in it ({count(sum(lines), "thing")} in all)')
    ports = device.ports.count()
    if ports:
        on = Device.objects.filter(Q(switch_port__switch=device) | Q(drop__switch_port__switch=device)).distinct().count()
        runs = Drop.objects.filter(switch_port__switch=device).count()
        used = ' and '.join(count(n, one) for n, one in ((on, 'device'), (runs, 'cable run')) if n)
        said.append(f'its {count(ports, "port")}' + (f' ({used} recorded on them)' if used else ''))
    return '; '.join(said)


@api()
@require_http_methods(['GET', 'PATCH', 'DELETE'])
def api_device(request, pk):
    see = access.visible_to(request.user)
    device = get_object_or_404(WIRED_DEVICES, access.gear(see), pk=pk)
    if request.method == 'DELETE':
        if not downloads.may_go(request.user, device.downloads):        # (its files would go with it)
            raise ValidationError(f'Your account cannot delete "{device.name}": some of what is recorded with it is not shown to your account. Ask an admin.')
        went = goes_with(device)
        discard(device.photo)
        remove_device(device)
        return JsonResponse({'ok': True, **({'went': went} if went else {})})          # (went: for the activity log's line, api.note_change)
    with seen_by(see):
        if request.method == 'PATCH':
            change_device(device, access.writable(body(request), request.user, access.DEVICE), request.user)
            device = WIRED_DEVICES.get(pk=pk)
        told = device_detail_json(device, for_the_form(request), see, request.user)
    return JsonResponse(access.told_of(told, request.user, access.DEVICE))


@api()
@require_http_methods(['POST'])
def api_jacks(request):
    if not access.sees_wiring(request.user):
        return JsonResponse({'error': 'Your account cannot view wall jacks.'}, status=403)
    data = access.writable(body(request), request.user, access.JACK)
    if 'x' not in data or 'y' not in data:
        raise ValidationError('A wall jack needs a place on the map.')
    jack = Drop(floor=seen_floor(request, data.get('floor')))
    with seen_by(access.visible_to(request.user)):
        save_jack(jack, data)
        told = jack_detail_json(jack)
    return JsonResponse(access.told_of(told, request.user, access.JACK), status=201)


def jacks_seen(request):
    """The wall jacks on the map this login is shown: none, unless it is shown the wiring; then those in the
    buildings it sees."""
    if not access.sees_wiring(request.user):
        return Drop.objects.none()
    return Drop.objects.exclude(x=None).filter(floor__building__hidden__in=access.visible_to(request.user))


PHOTOGRAPHED = {'rooms': (Room, 'room'), 'devices': (Device, 'device'), 'jacks': (Drop, 'wall jack')}


@api()
@require_http_methods(['POST', 'DELETE'])
def api_photo(request, what, pk):
    """A photo of the real thing, for reference: put on a room, a device or a wall jack (POST, the file as "photo"),
    or taken off it (DELETE). Kept like every picture, as WebP at a set size. It is a change of its own: the
    thing's other details, and any form open on them, are left as they are."""
    if what not in PHOTOGRAPHED or not access.sees_details(request.user):
        raise Http404
    model, noun = PHOTOGRAPHED[what]
    see = access.visible_to(request.user)
    things = {'rooms': Room.objects.filter(floor__building__hidden__in=see), 'devices': Device.objects.filter(access.gear(see)),
              'jacks': jacks_seen(request)}[what]
    thing = get_object_or_404(things, pk=pk)
    discard(thing.photo)
    if request.method == 'POST':
        if 'photo' not in request.FILES:
            raise ValidationError('Choose a photo.')
        thing.photo = request.FILES['photo']
        thing.clean_fields(exclude=[f.name for f in model._meta.fields if f.name != 'photo'])
    thing.save(update_fields=['photo'])
    security.changes.info('%s %s the %s "%s"', request.user.username, 'added a photo to' if thing.photo else 'removed the photo from', noun,
                          getattr(thing, 'name', '') or thing.label)
    return JsonResponse({'photo': thing.photo.url if thing.photo else ''})


@api()
@require_http_methods(['GET', 'DELETE'])
def api_jack(request, pk):
    if not access.sees_wiring(request.user):
        return JsonResponse({'error': 'Your account cannot view wall jacks.'}, status=403)
    jack = get_object_or_404(jacks_seen(request).select_related('room', 'panel', 'switch_port__switch'), pk=pk)      # (a jack on the map: not the record of a cable run)
    if request.method == 'DELETE':
        discard(jack.photo)
        jack.delete()
        return JsonResponse({'ok': True})
    with seen_by(access.visible_to(request.user)):
        told = jack_detail_json(jack, for_the_form(request))
    return JsonResponse(access.told_of(told, request.user, access.JACK))


@api()
@require_http_methods(['PATCH'])
def api_port(request, pk):
    """A switch port's state, set from a switch's table of ports: enabled, disabled or not known. (For a login shown
    the wiring, of a switch it sees.)"""
    if not access.sees_wiring(request.user):
        raise Http404
    port = get_object_or_404(SwitchPort, pk=pk, switch__in=Device.objects.filter(access.gear(access.visible_to(request.user))))
    enabled = body(request).get('enabled')
    if enabled not in (True, False, None):
        raise ValueError('enabled must be true, false or null')
    port.enabled = enabled
    port.save()
    # What is on the port shows its state in a form of its own (a device plugged straight into it, the jack or the
    # cable run patched to it and what is plugged into that): each is marked as changed, so that such a form, open
    # somewhere, does not put the old state back. The page that set it is told their new stamps (of what it is
    # shown), since it goes on holding them without asking for the floor again.
    now, see = timezone.now(), access.visible_to(request.user)
    on_it, runs = Device.objects.filter(Q(switch_port=port) | Q(drop__switch_port=port)), Drop.objects.filter(switch_port=port)
    marked = ([f'devices{pk}' for pk in on_it.filter(access.gear(see)).values_list('pk', flat=True)]
              + [f'jacks{pk}' for pk in runs.exclude(x=None).filter(floor__building__hidden__in=see).values_list('pk', flat=True)])
    on_it.update(updated=now)
    runs.update(updated=now)
    return JsonResponse({'id': port.id, 'enabled': port.enabled, 'stamps': dict.fromkeys(marked, now.isoformat())})


@api(reads=access.picks_models)
@require_http_methods(['GET'])
def api_model(request, pk):
    """One model, as the place tool keeps it in hand from one day to the next (by its number): what it is called now,
    its kind and its picture. 404 if it is no longer in the catalog."""
    p = get_object_or_404(Product, pk=pk)
    return JsonResponse({'id': p.pk, 'label': p.label, 'maker': p.maker, 'name': p.name, 'kind': p.kind, 'picture': p.picture_url})


# ---------- the model picker's catalog (picker.js) ----------
# Up to this many models, the picker is sent the whole catalog once and searches it where it stands, at once; past
# it, a list of tens of thousands is megabytes to send, and each search is asked of the server instead.
LOCAL = 5_000
PICKED = 150            # the most a search shows: the rest are found by narrowing it


def in_use(user, kept=False):
    """How many of each model a login has recorded, of what it is shown (a hidden building's gear is not counted to a
    login not shown it): {id: how many}, for the models in use only. kept: as worked out for it within the last
    minute, if it was, while it is shown the same (a search asked again at every pause in the typing asks this again
    and again, and a count a moment old is nothing in a picker; one shown less since is counted again)."""
    see = access.visible_to(user)
    key = f'in-use:{user.pk}:{list(see)}:{sorted(see.types) if see.types is not None else ""}'
    if kept and (found := cache.get(key)) is not None:
        return found
    counts = dict(Device.objects.filter(access.gear(see)).exclude(product=None).order_by().values_list('product').annotate(n=Count('pk')))
    held = Item.objects.exclude(product=None).filter(Q(person__in=people.shown_to(user)) | access.gear(see, 'device__'))
    for pk, n in held.order_by().values_list('product').annotate(n=Sum('quantity')):
        counts[pk] = counts.get(pk, 0) + n
    cache.set(key, counts, 60)
    return counts


def model_row(pk, maker, name, kind, notes, picture):
    """A model as the picker is sent it: [number, maker, name, kind, notes, picture's address]."""
    return [pk, maker, name, kind, notes, pictures.address(picture)]


@api(reads=access.picks_models)
@require_http_methods(['GET'])
def api_models(request):
    """The catalog for the model picker, the same for every login that picks models: every model (model_row), in the
    catalog's order, where there are few enough (LOCAL) for the picker to search them where it stands; past that, its
    kinds only. Marked with the catalog's version (Product.version), so a browser keeps it and asks only whether it is
    still good, and is told so in a word (304). What each login has of them comes apart: api_models_in_use. Asked with
    a search (q, kind: kinds, by a comma), the models that answer it instead: see searched."""
    if 'q' in request.GET or 'kind' in request.GET:
        return searched(request)
    version = Product.version()
    tag = f'"{version}-{VERSION}"'            # (and with the program's: what is said of a model may differ from one to the next)
    if tag in [said.strip().removeprefix('W/') for said in request.headers.get('If-None-Match', '').split(',')]:
        answer = HttpResponseNotModified()
    else:
        whole = Product.objects.count() <= LOCAL
        answer = JsonResponse({'version': version, 'whole': whole, 'noshot': icons.svg('computer'),          # (and what stands where a model has no picture, as its card on Inventory has it)
                               **({'models': [model_row(*row) for row in sorted(Product.objects.values_list('pk', 'maker', 'name', 'kind', 'notes', 'picture'),
                                                                                key=lambda row: catalog_order(row[3], row[1], row[2]))]} if whole else {'kinds': Product.kinds()})})
    answer['ETag'], answer['Cache-Control'] = tag, 'private, no-cache'
    return answer


@api(reads=access.picks_models)
@require_http_methods(['GET'])
def api_models_in_use(request):
    """How many of each model this login has recorded (in_use), for the picker to list those first: asked once a page."""
    return JsonResponse({'counts': in_use(request.user)})


def searched(request):
    """A search of the catalog, as the picker asks it where the catalog is too large to send whole (LOCAL): the models
    that have every word typed in their maker, name, kind or notes, and are of one of the kinds asked for (where none
    of those has the words, those of any kind that have them: elsewhere), the ones this login has first, then in the
    catalog's order; PICKED of them at most, and how many there are in all. exact: whether what was typed is a model's
    name, as a save would take it (Product.match), so that the picker does not offer to add one the catalog has."""
    q, kinds = request.GET.get('q', ''), [k for k in request.GET.get('kind', '').split(',') if k][:40]
    found = Product.objects.all()
    for word in words(q):
        found = found.filter(Q(maker__icontains=word) | Q(name__icontains=word) | Q(kind__icontains=word) | Q(notes__icontains=word))
    here = found.filter(kind__in=kinds) if kinds else found
    elsewhere = bool(kinds and words(q) and not here.exists())
    counts = in_use(request.user, kept=True)
    rows = list((found if elsewhere else here).values_list('pk', 'kind', 'maker', 'name'))
    first = heapq.nsmallest(PICKED, rows, key=lambda row: (not counts.get(row[0]), catalog_order(*row[1:])))         # (the rest are not put in order: nobody is shown them)
    shown = Product.objects.in_bulk([row[0] for row in first])
    return JsonResponse({'models': [[*model_row(p.pk, p.maker, p.name, p.kind, p.notes, p.picture.name), counts.get(p.pk, 0)] for p in (shown[row[0]] for row in first if row[0] in shown)],
                         'found': len(rows), 'elsewhere': elsewhere, 'exact': bool(q.strip()) and Product.match(q) is not None})
