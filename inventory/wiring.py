"""How things are plugged in: switch ports, patch panel ports, wall jacks and the cables between them.

A wired device runs either straight to a switch port, or through a cable record (a Drop): a wall jack on the
map, or a bare record of the run from its patch panel port. That is its place on the network. Anything else
plugged into it (a phone line, HDMI to a projector) is a Cable of its own, to another device or to a wall jack of
its kind. These are the rules for making and changing all of those, used by the map's API in map_page.py. The
kinds of cable and the drawing of their paths are in cables.py and autoroute.py.
"""
import contextvars
from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from . import cables
from .models import UNKNOWN_PORT, Cable, Device, Drop, SwitchPort, check_place, kept_lines, natural
from .pages import check_seen

_shown = contextvars.ContextVar('shown', default=None)


@contextmanager
def seen_by(see):
    """While a login makes a change, or is shown what it could wire to: the buildings it is shown (see:
    access.visible_to) and the devices (access.gear), so that nothing it is not shown is offered, named or wired to."""
    from . import access
    kept = _shown.set((access.gear(see), see))
    try:
        yield
    finally:
        _shown.reset(kept)


def reachable():
    """The devices a change may reach: those the login making it is shown (seen_by), or every one."""
    shown = _shown.get()
    return Device.objects.filter(shown[0]) if shown is not None else Device.objects.all()


def in_sight(drop):
    """Whether the login making a change is shown this wall jack (seen_by): one in a building it is not shown is not
    named to it."""
    shown = _shown.get()
    return shown is None or drop.floor.building.hidden in shown[1]


def keeping_unseen(thing, data):
    """What a login's save of a device or a wall jack may change of how it is wired. Where that leads to gear the
    login is not shown (reachable), its form showed that part blank ("a switch", "a patch panel"), and a save of the
    form as it stood would unplug it and clear its path: its wiring, route and route notes then stay as they are,
    unless the save wires it to something the login is shown instead, which is a change of its own."""
    if not any(key in data for key in ('wiring', 'route', 'route_notes')):
        return data
    if isinstance(thing, Device):
        drop, port = thing.drop, thing.switch_port
        ends = [port.switch_id if port else None, drop.panel_id if drop else None, drop.switch_port.switch_id if drop and drop.switch_port_id else None]
    else:
        ends = [thing.panel_id, thing.switch_port.switch_id if thing.switch_port_id else None]
    ends = {end for end in ends if end}
    if not ends or reachable().filter(pk__in=ends).count() == len(ends):
        return data
    w = data.get('wiring') if isinstance(data.get('wiring'), dict) else {}
    if isinstance(thing, Device) and w.get('jack_id'):
        rewired = str(w['jack_id']) != str(thing.drop_id)
    else:
        rewired = bool(w.get('switch') or w.get('panel') or (isinstance(thing, Device) and w.get('jack')))
    return data if rewired else {key: value for key, value in data.items() if key not in ('wiring', 'route', 'route_notes')}


def has_ports(device):
    """True for gear that other things plug into port by port."""
    return device.type.role == 'switch'


def find_port(w, me=None):
    """The switch port named in a wiring form (created if new), or None if none was given."""
    text = lambda key: str(w.get(key) or '').strip()
    if not w.get('switch'):
        if text('port'):
            raise ValidationError('Select the switch for that port.')
        return None
    switch = get_object_or_404(reachable().select_related('type'), pk=w['switch'])      # may be in another building: uplinks cross sites
    if not has_ports(switch):
        raise ValidationError(f'"{switch.name}" is not a switch or router.')
    if me is not None and switch.pk == me.pk:
        raise ValidationError('A device cannot be connected to itself.')
    if w.get('enabled') not in (True, False, None):
        raise ValueError('enabled must be true, false or null')
    name = text('port')
    if not name or name.lower().replace('/', '') in ('na', 'unknown', '?'):
        # On this switch, port not identified yet: every such device shares one placeholder port.
        return SwitchPort.objects.get_or_create(switch=switch, name=UNKNOWN_PORT)[0]
    port = SwitchPort.objects.filter(switch=switch, name=name).first() or SwitchPort(switch=switch, name=name)
    # Whether the port is enabled, and its VLAN, are the port's own: changed only when the form says so, so a form
    # that was open while someone else set them does not put the old ones back.
    was = (port.pk, port.enabled, port.vlan)
    if 'enabled' in w:
        port.enabled = w['enabled']
    if 'vlan' in w:
        port.vlan = text('vlan')
    if was != (port.pk, port.enabled, port.vlan) or port.pk is None:
        port.clean_fields()
        port.save()
    return port


def find_panel(building_id, w, kind='network'):
    """What a run ends on: a patch panel for building wiring, the device it runs to for a jack of any other kind."""
    panel = get_object_or_404(reachable().select_related('type'), pk=w['panel'], floor__building_id=building_id) if w.get('panel') else None
    if panel and kind in cables.TO_PANEL and panel.type.role != 'panel':
        raise ValidationError(f'"{panel.name}" is not a patch panel.')
    if not panel and str(w.get('panel_port') or '').strip():
        raise ValidationError('Select the patch panel for that port.' if kind in cables.TO_PANEL else 'Select the device for that input.')
    return panel


def check_free(port, panel, panel_port, device=None, drop=None):
    """One cable per switch port and per panel port. The "not known yet" port takes any number. The cable being
    saved (drop) does not clash with itself, nor does the record of the device's own cable run, which is about to
    be replaced by what is being saved."""
    mine = [d.pk for d in (drop, own_cable(device) if device else None) if d is not None and d.pk]
    if port and port.name != UNKNOWN_PORT:
        clash = (port.direct_devices.exclude(pk=device.pk if device else None).first()
                 or port.drops.exclude(pk__in=mine).first())
        if clash:
            if not reachable().filter(pk=clash.pk).exists() if isinstance(clash, Device) else not in_sight(clash):
                raise ValidationError(f'{port.switch.name} port {port.name} is already in use.')          # (by something this login is not shown: not named)
            what = clash.name if isinstance(clash, Device) else clash.label
            raise ValidationError(f'{port.switch.name} port {port.name} is already used by "{what}".')
    if panel and panel_port:
        clash = Drop.objects.filter(panel=panel, panel_port=panel_port).exclude(pk__in=mine).first()
        if clash:
            raise ValidationError(f'{panel.name} port {panel_port} is already used by "{clash.label}".' if in_sight(clash) else f'{panel.name} port {panel_port} is already in use.')


def absorb(panel, panel_port, into):
    """A bare record of this panel port is folded into the jack or cable now claiming it; returns the record."""
    if not (panel and panel_port):
        return None
    for rec in Drop.objects.filter(panel=panel, panel_port=panel_port).exclude(pk=into.pk):
        if rec.bare:
            rec.delete()
            return rec
    return None


def patch_drop(drop, building_id, w):
    """Set what a panel port is patched to. It stays wired to the panel either way:
    'off' = left unpatched on purpose, 'on' = patched to a switch, 'unknown' = not checked yet."""
    state = w.get('state') or ('on' if w.get('switch') else 'unknown')
    if state not in ('on', 'off', 'unknown'):
        raise ValueError('state must be on, off or unknown')
    if not drop.to_panel:               # it runs straight to a device: nothing is patched anywhere
        state = 'unknown'
    panel = find_panel(building_id, w, drop.kind)
    panel_port = str(w.get('panel_port') or '').strip()
    was = absorb(panel, panel_port, drop)
    port = find_port(w) if state == 'on' else None
    live = {'on': True, 'off': False, 'unknown': None}[state]
    if was and state == 'unknown':          # nothing said about patching: keep what was recorded for the port
        port, live = was.switch_port, was.live
    check_free(port, panel, panel_port, drop=drop)
    drop.panel, drop.panel_port, drop.switch_port, drop.live = panel, panel_port, port, live
    drop.clean_fields(exclude=['route', 'label'])       # (a jack's label is checked where it is typed: save_jack)
    drop.save()
    # (What is plugged into it shows this run in a form of its own, and saves it whole: that form, open somewhere,
    # is no longer how things stand, and is told so when it is saved rather than putting the old patching back.)
    Device.objects.filter(drop=drop).update(updated=timezone.now())


def record_panel_port(panel, w):
    """Record a panel port on its own, before (or without) knowing which jack it serves."""
    if not isinstance(w, dict):
        raise ValueError('panel_port must be an object')
    name = str(w.get('port') or '').strip()
    if not name:
        raise ValidationError('Enter the panel port.')
    drop = Drop.objects.filter(panel=panel, panel_port=name).first()
    if drop is None:
        label = base = f'{panel.name} port {name}'[:90]
        n = 1
        while Drop.objects.filter(floor=panel.floor, label=label).exists():
            n += 1
            label = f'{base} ({n})'
        drop = Drop(floor=panel.floor, label=label)
    # (Whether the switch port is enabled, and its VLAN, are that port's own: passed on only if they were said.
    # Passed as "nothing said", they would be taken for "set to nothing", and recording a panel port would wipe them.)
    patch_drop(drop, panel.floor.building_id, {
        'state': w.get('state'), 'panel': panel.pk, 'panel_port': name, 'switch': w.get('switch'),
        'port': w.get('switch_port'), **{key: w[key] for key in ('enabled', 'vlan') if key in w}})
    if drop.bare and drop.state == 'unknown':
        drop.delete()               # nothing left worth recording


def set_port_count(device, count):
    """Give a switch or panel its ports, numbered 1..count. Unused switch ports above the count are removed."""
    count = int(count)
    if not 0 <= count <= 96:
        raise ValidationError('Port count must be between 0 and 96.')
    device.port_count = count
    device.save(update_fields=['port_count'])
    if not has_ports(device):
        return
    have = set(device.ports.values_list('name', flat=True))
    SwitchPort.objects.bulk_create(
        SwitchPort(switch=device, name=str(n)) for n in range(1, count + 1) if str(n) not in have)
    for port in device.ports.filter(direct_devices=None, drops=None, vlan='', enabled=None):       # (one with a VLAN or a state recorded stays)
        if port.name.isascii() and port.name.isdigit() and int(port.name) > count:
            port.delete()


def own_cable(device):
    """The record of a device's own cable run, when it has one that is not a wall jack."""
    return device.drop if device.drop_id and device.drop.x is None else None


def set_wiring(device, w):
    """Record what a device is plugged into, from the map's wiring form.

    w = {jack, panel, panel_port, switch, port, enabled, vlan}; anything may be empty.
    With a jack or a panel the chain is device -> jack -> panel port -> switch port;
    with neither, the device is taken to plug straight into the switch port.
    """
    if not isinstance(w, dict):
        raise ValueError('wiring must be an object')
    text = lambda key: str(w.get(key) or '').strip()
    building = device.floor.building_id
    if w.get('jack_id'):        # plugged into a jack on the map: the jack already says where it goes
        device.drop = get_object_or_404(Drop.objects.exclude(x=None), pk=w['jack_id'], floor__building_id=building)
        check_network(device.drop)
        device.switch_port = None       # (its old cable record, if it had one of its own, goes when the device is saved)
        return
    port = find_port(w, me=device)
    panel = find_panel(building, w)
    # Jack labels repeat from room to room (every room has an "A"), so a label typed here means the jack with that
    # label in the device's own room, and a new jack beside the device if the room has none: never one elsewhere.
    label = text('jack') or device.name
    if text('jack'):
        known = Drop.objects.filter(floor=device.floor, room=device.room, label=label).exclude(x=None).first()
        check_network(known)
    else:       # no jack: the device's own cable record, if it has one (kept in step with the device's name)
        known = own_cable(device)
        if known:
            known.label = label
    if text('jack') and known and not panel and not port:
        device.drop, device.switch_port = known, None      # plugging into a jack that is already wired
    elif text('jack') or panel:
        # A cable with no labeled jack (e.g. a ceiling AP) is filed under the device's name
        # and is not shown as a jack on the map.
        drop, created = known or Drop(floor=device.floor, label=label), known is None
        if created:
            drop.room = device.room
            if text('jack'):                # a real jack: put it on the map beside the device, in the room the device is in
                drop.x, drop.y = beside(device)
                drop.room = device.floor.room_at(drop.x, drop.y)
        was = absorb(panel, text('panel_port'), drop)
        if was and not port:                # the panel port was already recorded as patched (or off)
            port, drop.live = was.switch_port, was.live
        check_free(port, panel, text('panel_port'), device=device, drop=drop)
        drop.panel, drop.panel_port, drop.switch_port = panel, text('panel_port'), port
        if port:
            drop.live = True
        drop.clean_fields(exclude=['route'] if text('jack') else ['route', 'label'])       # a label that was typed is checked; one taken from the device's name need not fit
        drop.save()
        device.drop, device.switch_port = drop, None
    else:
        check_free(port, None, '', device=device)
        device.drop, device.switch_port = None, port


def check_network(jack):
    """A device's place on the network is a network jack: a phone jack or an HDMI plate is for a cable of that kind."""
    if jack and jack.kind != 'network':
        raise ValidationError(f'Jack {jack.label} is {a(cables.NAMES[jack.kind])} jack. Connect to it with {a(cables.NAMES[jack.kind])} cable, under Other cables.')


def a(word):
    """The word with "a" or "an" before it, as it is said: an HDMI cable, a USB cable."""
    return f'{"an" if word[:1].lower() in "aeio" or word.startswith("HDMI") else "a"} {word}'


def beside(device):
    """Where a new jack made for a device goes: next to it, in the room the device is in."""
    spots = [(device.x + dx, device.y + dy) for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2), (0, 0))]
    return next((at for at in spots if device.floor.room_at(*at) == device.room), spots[0])


def set_cables(device, rows):
    """A device's other cables, as its form lists them: [{id, kind, to_device or to_jack or new_jack, notes}].
    One listed with its id stays as it is (its drawn path too, unless it now runs somewhere else); one that is no
    longer listed goes; one with no id is new. new_jack: the label of a wall jack of that kind to make beside
    the device and plug it into. Its cables to gear the login is not shown (reachable) were never in its form:
    they are neither changed nor let go of."""
    if not isinstance(rows, list) or len(rows) > 24:
        raise ValueError('cables must be a list of up to 24')
    have = {c.pk: c for c in device.cables.filter(Q(to_device__isnull=True) | Q(to_device__in=reachable()))}
    listed = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('each cable must be an object')
        cable = have.get(row.get('id')) or Cable(device=device)
        was = (cable.kind, cable.to_device_id, cable.to_jack_id)
        cable.kind, cable.notes = row.get('kind'), kept_lines(row.get('notes'))
        cable.clean_fields(exclude=['device', 'to_device', 'to_jack', 'route'])       # (its kind is one there is, before anything is made for it)
        cable.to_device = cable.to_jack = None
        if isinstance(row.get('new_jack'), str):
            jack = Drop(floor=device.floor, kind=cable.kind)
            x, y = beside(device)
            save_jack(jack, {'label': row['new_jack'], 'x': x, 'y': y})
            cable.to_jack = jack
        elif row.get('to_jack'):
            cable.to_jack = get_object_or_404(Drop.objects.exclude(x=None), pk=row['to_jack'], floor=device.floor)
        elif row.get('to_device'):
            cable.to_device = get_object_or_404(reachable(), pk=row['to_device'], floor=device.floor)
        else:
            raise ValidationError(f'Select what the {cables.NAMES[cable.kind]} cable connects to.')
        now = (cable.kind, cable.to_device_id, cable.to_jack_id)
        if now in listed:
            raise ValidationError(f'The {cables.NAMES[cable.kind]} cable to {getattr(cable.far, "name", "") or "jack " + cable.far.label} is listed twice.')
        if cable.to_device_id and Cable.objects.filter(device=cable.to_device, to_device=device, kind=cable.kind).exists():
            raise ValidationError(f'"{cable.to_device.name}" already lists {a(cables.NAMES[cable.kind])} cable to "{device.name}". It is one cable: change it there.')
        if cable.pk and was != now:
            cable.route = []            # it runs somewhere else now: the path drawn for it led to the old place
        cable.full_clean()
        cable.save()
        listed.add(now)
        have.pop(cable.pk, None)
    for gone in have.values():
        gone.delete()


def wiring_choices(building_id, exclude=None, sites=False, now=()):
    """What something could be wired to: this building's panels and switches, with their unused ports. sites: the
    switches of every other building as well, for the links between sites; those are between network equipment,
    so only a switch or router is offered them (with forty buildings, nobody wants every switch there is in the
    list for a printer). now: the switches it is on already (for a panel, those its ports are patched to), which
    are offered wherever they are."""
    gear = reachable().exclude(pk=exclude)
    panels = list(gear.filter(type__role='panel', floor__building_id=building_id))
    # Anything with switch ports can be plugged into: switches, routers and firewalls. This building's come first.
    within = gear.filter(type__role='switch')
    if not sites:
        within = within.filter(floor__building_id=building_id) | within.filter(pk__in=[pk for pk in now if pk])
    switches = sorted(within.select_related('floor__building'),
                      key=lambda o: (o.floor.building_id != building_id, o.floor.building.name, o.name))
    # (Asked of the database as names and numbers, not as ports and cables one by one: a large building has
    # thousands of each, and this is worked out for every form that opens.)
    free, taken = {}, {}
    for switch, name in SwitchPort.objects.filter(switch__in=switches, direct_devices=None, drops=None).exclude(name=UNKNOWN_PORT).values_list('switch_id', 'name'):
        free.setdefault(switch, []).append(name)
    in_use = Drop.objects.filter(panel__in=panels).filter(Q(x__isnull=False) | Q(devices__isnull=False))        # (a bare record of a port does not take it)
    for panel, port in in_use.values_list('panel_id', 'panel_port').distinct():
        taken.setdefault(panel, set()).add(port)
    return {
        'panels': [[o.id, o.name] for o in panels],
        # (One in another building says which, after its own name: in a box too narrow for both, the name is what is read.)
        'switches': [[o.id, o.name if o.floor.building_id == building_id else f'{o.name} ({o.floor.building.name})']
                     for o in switches],
        'free': {k: sorted(v, key=natural) for k, v in free.items()},
        'free_panel': {o.id: [str(n) for n in range(1, o.port_count + 1) if str(n) not in taken.get(o.id, ())] for o in panels},
    }


def drop_if_unused(drop):
    """A cable record that is not a jack on the map and has nothing left on it is removed, freeing its ports."""
    if drop and drop.pk and drop.x is None and not drop.devices.exists():
        drop.delete()


def remove_device(device):
    """Take a device off the map. Its own cable record goes with it, and so do the records of a patch panel's ports
    that stood alone; jacks that ran to the panel stay, no longer wired to one."""
    own = own_cable(device)
    alone = [record for record in device.panel_drops.all() if record.bare]
    device.delete()
    drop_if_unused(own)
    for record in alone:
        record.delete()


def next_label(jack):
    """A label for a new jack nobody named: the next letter free in its room (A, B, C... as on most wall plates)."""
    taken = set(Drop.objects.filter(floor=jack.floor, room=jack.room).values_list('label', flat=True))
    return next((c for c in 'ABCDEFGHJKLMNPQRSTUVWXYZ' if c not in taken), None) or next(
        f'J{n}' for n in range(1, 10000) if f'J{n}' not in taken)


def plate_mates(jack):
    """The other jacks that share this jack's cable path: building wiring of its kind on its wall plate."""
    if jack.x is None or not jack.to_panel:
        return Drop.objects.none()
    return Drop.objects.filter(floor=jack.floor, x=jack.x, y=jack.y, kind=jack.kind).exclude(pk=jack.pk)


def rest_of_plate(jack):
    """The other jacks on this jack's wall plate, of whatever kind: those at the very same spot. (As they stand
    when asked: before the plate is moved.)"""
    return list(Drop.objects.filter(floor=jack.floor, x=jack.x, y=jack.y).exclude(pk=jack.pk))


def save_jack(jack, data):
    check_seen(jack, data, f'Jack "{jack.label}"')
    was, named, kind = (jack.x, jack.y), (jack.pk, jack.label, jack.room_id), jack.kind
    if 'kind' in data and data['kind'] != jack.kind:
        if data['kind'] not in cables.NAMES:
            raise ValueError('kind must be one of the kinds of cable')
        if jack.pk and (jack.devices.exists() or jack.cables.exists()):
            raise ValidationError(f'Jack {jack.label} has something plugged into it. Unplug that before changing its jack type.')
        ran_to_panel = jack.to_panel
        jack.kind = data['kind']
        if jack.pk and jack.to_panel != ran_to_panel:           # a panel port is no place for an HDMI run to end, nor a projector for a network one
            jack.panel, jack.panel_port, jack.switch_port, jack.live = None, '', None, None
    if 'label' in data:
        jack.label = str(data['label'] or '').strip()
    for f in ('notes', 'route_notes'):
        if f in data:
            setattr(jack, f, kept_lines(data[f]))
    if 'route' in data:
        jack.route = data['route']
    jack.clean()
    if 'x' in data and 'y' in data:
        check_place(data['x'], data['y'])
        jack.x, jack.y = data['x'], data['y']
        jack.room = jack.floor.room_at(jack.x, jack.y)
    if not jack.label and jack.pk is None:
        jack.label = next_label(jack)
    if not jack.label:
        raise ValidationError('A jack label is required.')
    if jack.x is not None and len(jack.label) > 50:         # (what is printed on a jack. The column is longer: a cable with no jack is filed under its device's name)
        raise ValidationError('A jack label can have up to 50 characters.')
    jack.clean_fields(exclude=['route'])
    # Two jacks in a room do not share a label. Asked when this save is what would make them (a new jack, a new
    # label, a move into the room): two that came to share one because their rooms were joined can still be edited.
    if named != (jack.pk, jack.label, jack.room_id) and jack.x is not None and Drop.objects.filter(
            floor=jack.floor, room=jack.room, label=jack.label).exclude(pk=jack.pk).exclude(x=None).exists():
        raise ValidationError(f'A jack labeled "{jack.label}" already exists in this room.')
    # Building wiring of one kind on one wall plate (the same spot) shares a single cable path, whether or not it
    # shares a cable: the network jacks of a plate go one way together, its phone jacks another. A jack that
    # runs straight to a device has a path of its own: two HDMI jacks on a plate may run to two different screens.
    mates = plate_mates(jack)
    if (jack.pk is None or jack.kind != kind) and 'route' not in data and mates:       # new to the plate, or newly of this kind: it goes the way the others go
        jack.route, jack.route_notes = mates[0].route, ('route_notes' in data and jack.route_notes) or mates[0].route_notes
    jack.save()
    if 'route' in data or 'route_notes' in data:
        mates.update(route=jack.route, route_notes=jack.route_notes)
    if 'wiring' in data:
        w = data['wiring']
        if not isinstance(w, dict):
            raise ValueError('wiring must be an object')
        patch_drop(jack, jack.floor.building_id, w)
    if jack.x is not None and was[0] is not None and (jack.x, jack.y) != was:
        cables.follow_move(jack.floor, jack, was, (jack.x, jack.y))
