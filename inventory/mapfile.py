"""Save a whole building to one JSON file and load it back.

The file holds the building, the people based in it (in its rooms, or in none of them) and whoever has a device
there, its floors, rooms, devices and wiring, and the types of room and device. Pictures are not in it (tracing images, photos of rooms, devices and wall jacks): only their names,
and for a tracing image its placement. Nor are the devices' files: only what each is and the name it is kept
under. Loaded on the copy the file came from, the building finds its pictures and files again; carried to
another copy, it arrives without them.
"""
import re
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import SuspiciousOperation, ValidationError
from django.core.files.storage import default_storage
from django.db import DataError, IntegrityError, transaction
from django.db.models import Q
from django.utils.dateparse import parse_datetime

from config import hosting

from . import downloads, geometry, people, pictures, security
from .models import (KEPT_NAME, WEB, Building, Cable, Device, DeviceType, Download, Drop, Floor, Item, Person, Product, Room, RoomType, SwitchPort, kept_files,
                     name_refused, plain, same, settle_stacks)
from .pages import batches

FORMAT = 'geneseeer-map'
VERSION = 2             # (2: a building is hidden or not, where 1 said who it was viewable by: a file of 1 is refused, to be exported again)
ROOM = Room.FIELDS
DEVICE = Device.FIELDS + ['port_count']
PORT = ['name', 'enabled', 'vlan']
JACK = ['label', 'kind', 'x', 'y', 'panel_port', 'live', 'route', 'route_notes', 'notes']
CABLE = ['kind', 'route', 'notes']
FILE = ['filename', 'size', 'sha256', 'notes', 'added_by']        # a device's file, besides the name it is kept under
FLOOR = ['name', 'level', 'underlay_width', 'underlay_x', 'underlay_y']
PICTURES = [(Floor, 'underlay'), (Room, 'photo'), (Device, 'photo'), (Drop, 'photo')]       # the pictures a building has, by where each is recorded
MOST = {'floors': 60, 'rooms': 2000, 'devices': 10000, 'jacks': 10000, 'cables': 24}      # in a building, on one floor of it, on one device: what a file may hold


def _take(obj, fields):
    return {f: getattr(obj, f) for f in fields}


def pictures_of(building):
    """The names of every picture a building has."""
    names = set()
    for model, column in PICTURES:
        of_it = model.objects.filter(**{'building' if model is Floor else 'floor__building': building})
        names.update(of_it.exclude(**{column: ''}).values_list(column, flat=True))
    return names


def shown(name):
    return any(model.objects.filter(**{column: name}).exists() for model, column in PICTURES)


def picture_named(name, folder):
    """The picture a file names, if it can be used: one that is here, in the folder for its kind, and that
    nothing else shows (so that removing this building later removes it and breaks nothing). Otherwise none."""
    usable = (isinstance(name, str) and re.fullmatch(rf'{folder}/[^/\\]+', name) and '..' not in name
              and default_storage.exists(name) and not shown(name))
    return name if usable else ''


def file_named(name):
    """The file a map file names for a device, if it can be used: one that is here, by a name such as files are kept
    under (models.KEPT_NAME), a file and not a link to one, and that no other row records (so that deleting this
    building later deletes it and nothing else). Otherwise none."""
    if not (isinstance(name, str) and KEPT_NAME.fullmatch(name)):
        return ''
    kept = Path(kept_files().path(name))
    usable = kept.is_file() and not kept.is_symlink()
    return name if usable and not Download.objects.filter(file=name).exists() else ''


def model_of(product):
    """A model as a file names it: by its name, and beside it its uid and key, by which a copy reading the file finds it
    again however it has been renamed since (models.Product.found); and its manufacturer, name and kind apart, which a
    copy that does not have the model gives the one it adds (as_the_file_has_it)."""
    return {'model_uid': str(product.uid), 'model_key': product.key, 'model_maker': product.maker, 'model_name': product.name, 'model_kind': product.kind} if product else {}


def as_the_file_has_it(product, told):
    """A model a load has just added (models.Product.named), given the manufacturer, name and kind the file has for it,
    where they are that model's (the letters and digits of its whole name): made out of a whole name alone, a
    manufacturer the catalog here does not know stays part of the name, and the kind is the type of the device."""
    maker, name, kind = (' '.join(told[key].split()) if isinstance(told.get(key), str) else None for key in ('model_maker', 'model_name', 'model_kind'))
    if maker is None or not name or len(maker) > 40 or len(name) > 100 or plain(f'{maker} {name}') != product.key:
        return
    product.maker, product.name, product.kind = maker, name, product.kind if kind is None else kind[:40]
    product.save()


def held(owner):
    return [{'name': i.label, 'quantity': i.quantity, 'memory': i.memory, 'storage': i.storage, 'notes': i.notes, **model_of(i.product)} for i in owner.items.all()]


def said_of(person):
    """A person as a file says them."""
    return {'id': person.pk, 'name': person.name, 'first': person.first_name, 'last': person.last_name, 'note': person.role, 'email': person.email,
            'phone': person.phone, 'notes': person.notes, 'carries': held(person)}


def dump_building(building):
    def port_of(thing):
        """A switch port as the file names it: by its id when the switch is in this building (the file holds it),
        by building, switch and port when it is in another (a link between two sites)."""
        port = thing.switch_port
        if port is None or port.switch.floor.building_id == building.pk:
            return {'switch_port': port.pk if port else None}
        return {'switch_port': None, 'uplink': {'building': port.switch.floor.building.name, 'switch': port.switch.name, 'port': port.name,
                                                'ip': port.switch.ip, 'mac': port.switch.mac}}          # (two switches may go by one name)

    floors = []
    for floor in building.floors.all():
        entry = _take(floor, FLOOR)
        entry['underlay'] = floor.underlay.name
        entry['rooms'] = [
            {'id': r.id, **_take(r, ROOM), 'photo': r.photo.name,
             'occupants': [said_of(o) for o in r.people.all()]}
            for r in floor.rooms.prefetch_related('people__items__product').order_by('id')]
        entry['devices'] = [
            {'id': d.id, 'type': d.type.name, **_take(d, DEVICE), **model_of(d.product),
             'room': d.room_id, 'jack': d.drop_id, **port_of(d), 'photo': d.photo.name, 'holder': d.holder_id, 'place': d.place,
             'person': d.person.name if d.person_id else '', 'person_id': d.person_id,
             'contents': held(d),
             'files': [{**_take(f, FILE), 'file': f.file.name, 'added': f.added.isoformat() if f.added else '', 'uploader': f.uploader.username if f.uploader else ''}
                       for f in d.downloads.all()],
             'cables': [{**_take(c, CABLE), 'to_device': c.to_device_id, 'to_jack': c.to_jack_id} for c in d.cables.all()]}
            for d in floor.devices.select_related('type', 'product', 'person', 'switch_port__switch__floor__building')
            .prefetch_related('items__product', 'cables', 'downloads__uploader').order_by('id')]
        entry['ports'] = [
            {'id': p.id, 'switch': p.switch_id, **_take(p, PORT)}
            for p in SwitchPort.objects.filter(switch__floor=floor).order_by('id')]
        entry['jacks'] = [
            {'id': j.id, **_take(j, JACK), 'room': j.room_id, 'panel': j.panel_id, **port_of(j), 'photo': j.photo.name}
            for j in floor.drops.select_related('switch_port__switch__floor__building').order_by('id')]
        floors.append(entry)
    # Everyone the building mentions, each said once in full: the people based in it ('based': in its rooms, or in
    # none of them), and those who only have a device there. (A room's occupants say the same of themselves too;
    # a device names its person, and whoever reads the file must know who that is before meeting the device.)
    everyone = Person.objects.filter(Q(building=building) | Q(rooms__floor__building=building) | Q(devices__floor__building=building)).distinct().prefetch_related('items__product')
    return {
        'format': FORMAT, 'version': VERSION, 'copy': hosting.installation(),          # (which copy made it: there, its ids are those of what it names)
        'building': {'name': building.name, 'notes': building.notes, 'hidden': building.hidden},
        'people': [{**said_of(p), **({'based': True} if p.building_id == building.pk else {})} for p in everyone],
        'device_types': [{'id': t.pk, **_take(t, ['name', 'color', 'icon', 'default_connection', 'role', 'web'])} for t in DeviceType.objects.all()],
        'room_types': [_take(t, ['key', 'name', 'color', 'role']) for t in RoomType.objects.all()],
        'floors': floors,
    }


def check_format(data):
    if not isinstance(data, dict) or data.get('format') != FORMAT:
        raise ValueError('This is not a Geneseeer map file.')
    version = data.get('version')
    if isinstance(version, int) and not isinstance(version, bool) and version < VERSION:
        raise ValueError('This map file was made by an older version of Geneseeer: export the building again, from an up-to-date one.')
    if version != VERSION:
        raise ValueError(f'This file is format version {version}. This version of Geneseeer reads version {VERSION}.')


def named_building(name):
    """The building a map file's name means here: the one of exactly that name, else the only one that goes by it as
    names are told apart (models.Building.called: capitalized otherwise, or only looking alike; a file never makes a
    second "Northgate" beside "NORTHGATE"); None if there is neither."""
    exact = Building.objects.filter(name=name).first()
    if exact is not None:
        return exact
    key = same(name) if isinstance(name, str) else None
    others = [pk for pk, called in Building.objects.values_list('pk', 'name') if same(called) == key][:2]
    return Building.objects.get(pk=others[0]) if len(others) == 1 else None


def which_switch(ports, ip, mac):
    """Of the ports a link names by switch and port (a link between two sites), the one it means: the only one, or
    where two switches go by one name (both unnamed, say, and so called by their model), the one with the addresses
    the file gives; None where it cannot tell."""
    if len(ports) <= 1:
        return ports[0] if ports else None
    alike = [p for p in ports if (p.switch.ip or '', p.switch.mac or '') == (ip or '', mac or '')]
    return alike[0] if len(alike) == 1 else None            # (two with the same addresses, or none: no guess)


def linked_port(up, besides):
    """The switch port a link between sites runs to (up: what the file says of it), found by building, switch and
    port in a building other than this one (besides); None where that building is not here or it cannot be told."""
    there = SwitchPort.objects.filter(switch__floor__building=named_building(up.get('building')), switch__name=up.get('switch'), name=up.get('port'))
    return which_switch(list(there.exclude(switch__floor__building=besides).select_related('switch')[:20]), up.get('ip'), up.get('mac'))


def load_building(data, replace=False, pk=None, move_people=True):
    """Create the building in the file. Raises ValueError with a readable reason on any problem.

    Nothing is changed unless the whole file loads. With replace=True an existing
    building of the same name is deleted first, along with everything in it. What the file asked for that could
    not be done (a cable to a building that is not here) is said, in words, in the building's left_out. The people
    it bases in the building are based in it here, but for those based in another building here, whom only a
    Replace moves (a building new here leaves them where they are, and says so), and not one with move_people=False
    (a building put back from a backup: nothing else changes). pk: the id a building new here is given (one put back
    on the map again: the same one as before; the caller sees that no other has it).
    """
    check_format(data)
    try:
        with pictures.only_if_saved(), transaction.atomic():
            return _load(data, replace, pk, move_people)
    except ValidationError as e:
        raise ValueError('; '.join(e.messages)) from e
    except (KeyError, TypeError, AttributeError, IntegrityError, DataError, ArithmeticError, RecursionError, SuspiciousOperation) as e:
        security.log.warning('A map file could not be loaded', exc_info=True)       # (what exactly was wrong with it: for whoever looks into it, in errors.log)
        raise ValueError('The file is damaged or incomplete, and could not be loaded. Nothing was changed.') from e


def _load(data, replace, pk=None, move_people=True):
    name, floors = data['building']['name'], data['floors']
    if not isinstance(name, str):
        raise ValueError('The building in the file has no name.')
    if named_building(name) is None:            # (a name written by hand, kept as one typed is: no spaces round it, one between its words)
        name = ' '.join(name.split())
    if not isinstance(data['building'].get('hidden', False), bool):         # ("yes" or 1, written by hand: read as shown, it would show a building meant to be hidden)
        raise ValueError('In the file, the building\'s "hidden" must be true or false.')
    # A real building is nowhere near these. A file that is, is refused before anything is looked at: checking it
    # would hold up every other save for as long as it took.
    if not isinstance(floors, list) or len(floors) > MOST['floors']:
        raise ValueError(f'The file has more than {MOST["floors"]} floors.')
    for entry in floors:
        for what in ('rooms', 'devices', 'jacks'):
            if len(entry.get(what, [])) > MOST[what]:
                raise ValueError(f'A floor in the file has more than {MOST[what]:,} {what}.')
        if any(len(d.get('cables', [])) > MOST['cables'] for d in entry.get('devices', [])):
            raise ValueError(f'A device in the file has more than {MOST["cables"]} cables.')
    existing = named_building(name)
    if existing and not replace:
        raise ValueError(f'A building named "{name}" already exists. Choose Replace to overwrite it.')
    had, plugged_in = set(), []
    own = {}                        # each device file of a building replaced, by the name it is kept under: what it is called, and its own access, network switch and password
    if existing:
        had = pictures_of(existing)
        own = {f.file.name: (f.filename, f.access, f.inside, f.password) for f in Download.objects.filter(device__floor__building=existing)}
        # What other buildings have plugged into this one's switches (the links between sites) is noted by switch
        # and port, and put back once the building is here again.
        for model, called in ((Device, 'name'), (Drop, 'label')):
            plugged_in += [(model, *row) for row in model.objects.filter(switch_port__switch__floor__building=existing)
                           .exclude(floor__building=existing).values_list('pk', called, 'switch_port__switch__name', 'switch_port__name',
                                                                          'switch_port__switch__ip', 'switch_port__switch__mac')]
        directory = downloads.held_apart(existing)          # (its files are not in the map file: the building in their place keeps them)
        based = list(existing.people.values_list('pk', flat=True))          # (and the people based in it are based in it still, where the file gives them rooms or not)
        kept_pk = existing.pk               # (the building in its place is the same one: its address, and what the backups compare it by)
        existing.delete()
    # The file's own (the copy it was made on is this one) names things by their ids here too: a type renamed in
    # Settings since is still that type, and of several people of one name, the one it means. From another copy, its
    # ids are nothing here: things are known by their names alone.
    ours = data.get('copy') == hosting.installation()
    types = {}                      # the file's name for each type -> the type here
    for t in data.get('device_types', []):
        same = DeviceType.objects.filter(pk=t['id']).first() if ours and isinstance(t.get('id'), int) and not isinstance(t.get('id'), bool) else None
        found = same or DeviceType.objects.filter(name=t['name']).first()
        if found is None:
            # (a role or a picture this version does not have: a device like any other, a plain dot)
            found = DeviceType(name=t['name'], color=t.get('color', '#1f6feb'), icon=t['icon'] if t.get('icon') in dict(DeviceType.ICONS) else 'other',
                               role=t['role'] if t.get('role') in dict(DeviceType.ROLES) else '', web=t['web'] if t.get('web') in dict(WEB) else '',
                               default_connection=t.get('default_connection', 'wired'))
            found.full_clean()
            found.save()
        types[t['name']] = found
    for t in DeviceType.objects.exclude(pk__in=[t.pk for t in types.values()]):
        types.setdefault(t.name, t)
    # The types its rooms are of come with the file: one this copy does not have is added (under another name, if
    # its name is taken here). A room of a type neither has falls to the first there is.
    have = RoomType.known()
    if not isinstance(data.get('room_types', []), list) or len(data.get('room_types', [])) > 200:
        raise ValueError('The file has more than 200 room types.')
    for t in data.get('room_types', []):
        if t['key'] not in have:
            taken = set(RoomType.objects.values_list('name', flat=True))
            called = next(n for n in [t['name']] + [f'{t["name"]} ({i})' for i in range(2, 100)] if n not in taken)
            kind = RoomType(key=t['key'], name=called, color=t.get('color', '#d6d9de'), role=t.get('role', ''))
            kind.full_clean()
            kind.save()
    room_types = RoomType.known()
    # (Replaced, the building keeps who may see it here: its directory, which the file does not hold, is shown to
    # no more logins than it was.)
    hidden = data['building'].get('hidden') is True             # (as the file has it: shown, unless it says hidden)
    building = Building(pk=kept_pk if existing else pk, name=name, notes=data['building'].get('notes', ''), hidden=existing.hidden if existing else hidden)
    building.replacing = existing.name if existing else None             # (put back under the name it had: see Building.clean)
    building.full_clean()
    building.save()
    if existing:
        downloads.handed_back(directory, building)
        for some in batches(based):
            Person.objects.filter(pk__in=some, building=None).update(building=building)
    building.left_out = []          # what the file asked for that could not be done, in words, for whoever loaded it
    if existing and hidden != existing.hidden:
        building.left_out.append(f'It is still {"hidden" if existing.hidden else "shown"} here, as it was; the file has it {"hidden" if hidden else "shown"}. '
                                 'Change that on Settings → Buildings, if it should be.')
    building.untraced = []          # (entry, uplink, what left_out says of it) of each link to another building that is not here (see trace)
    # A building new here (loaded, not replaced) moves nobody based in another building here: whoever the file names
    # may be someone else of that name, and nothing was backed up first. Their places in its rooms are left out, and
    # said (unplaced: who, where they are based, the rooms). A Replace, backed up first, puts the building back as its
    # file has it: someone based in another here moves to it. A building put back from a backup (move_people=False)
    # moves nobody either: another building is no part of it.
    new, unplaced = existing is None, {}
    stay = new or not move_people           # (whether someone based in another building here stays there)
    guessed = set()                 # names several people here share, that the file could not tell apart (said once each)
    made = {}                       # the people this load made, by the file's id for each: one id, one person
    added = []                      # and the names of all it made (a Replace says whom it added to People)
    # Those the file bases in the building, by its ids for them: in a building new here, such a one is not whoever of
    # their name is based in another building here (namesakes: said once each).
    based_there = {p.get('id') for p in data.get('people') or [] if isinstance(p, dict) and p.get('based') is True and isinstance(p.get('id'), int)}
    namesakes = {}
    known, sought = {}, {}          # the models the file names, by key and by what it says of each, as each is found (a building names a few hundred times over)
    unpictured = 0                  # pictures the file names that could not be used

    def picture(name, folder):
        nonlocal unpictured
        found = picture_named(name, folder)
        unpictured += bool(name and not found)
        return found

    def pick(entry, fields):
        return {f: entry[f] for f in fields if f in entry}

    def link(found, key, what):
        if key is None:
            return None
        if key not in found:
            raise ValueError(f'The file refers to a {what} (id {key}) that it does not contain.')
        return found[key]

    def models_of(rows):
        """The models that held lines name (what a cart holds, what someone carries) and this copy does not have are
        added, as a device's is. A line that names none is text, and stays so."""
        for row in rows if isinstance(rows, list) else []:
            if (isinstance(row, dict) and isinstance(row.get('name'), str) and (row.get('model_uid') or row.get('model_key'))
                    and Product.found(row.get('model_uid'), row.get('model_key'), row['name']) is None):
                brought = Product.named(row['name'], str(row.get('model_kind') or '')[:40], known, row.get('model_uid'))
                if getattr(brought, 'typed', False):
                    as_the_file_has_it(brought, row)

    def person(told):
        """Who an entry in the file means: the one already here under that name, left exactly as they are (a file
        does not rewrite people), or someone new made from what the file says of them. On the copy the file was made
        on, the one of its id, renamed since or not, if based in this building or in none. Where several here have the
        name, the one of its id there, else the one with its address, else
        its role; failing those, the first, and the load says so. In a building new here, someone the file bases in it
        is not a namesake based in another building here: they are made, as another person, and the load says so."""
        told = told if isinstance(told, dict) else {'name': told}
        name = ' '.join(str(told.get('name') or '').split())
        mine = told.get('id') if isinstance(told.get('id'), int) and not isinstance(told.get('id'), bool) else None
        if mine is not None and mine in made:
            return made[mine]
        # (One this load made for another of the file's ids is someone else of the same name, not this one.)
        others = {p.pk for key, p in made.items() if key != mine}
        # (On the copy the file was made on, the one of its id is that person, whatever they are called by now: where
        # they are based in this building or in none. Based in another, the name decides, as anywhere: a number may
        # have been issued again since, after a restore to an older database, and one person's rooms and devices are
        # not handed to another by it.)
        its = Person.objects.filter(pk=mine).first() if ours and mine is not None else None
        if its is not None and its.pk not in others and its.building_id in (None, building.pk):
            return its
        same = [p for p in people.named(name)[:20] if p.pk not in others]
        if existing is None and (told.get('based') is True or mine in based_there):          # (a building new here)
            elsewhere = [p for p in same if p.building_id not in (None, building.pk) and not (ours and p.pk == mine)]         # (but for the one of its own id and name: that is them)
            same = [p for p in same if p not in elsewhere]
            if elsewhere and not same and name not in namesakes:
                namesakes[name] = elsewhere[0].building.name
                building.left_out.append(f'{name} was added as another person: someone of that name is based in {namesakes[name]} here.')
        found = same[0] if len(same) == 1 else None
        if len(same) > 1:
            said = lambda key: str(told.get(key) or '').strip().lower()
            found = (next((p for p in same if ours and p.pk == told.get('id')), None) or next((p for p in same if said('email') and p.email.lower() == said('email')), None)
                     or next((p for p in same if said('note') and p.role.lower() == said('note')), None))
            if found is None:
                found = same[0]
                if name not in guessed:
                    guessed.add(name)
                    building.left_out.append(f'{len(same)} people here are called "{name}", and the file does not say which: the first was used. '
                                             'Check who has which rooms and devices.')
        if found or not name:
            return found
        first, last = (told['first'], told['last']) if isinstance(told.get('first'), str) and told.get('last') else Person.split(name)
        email = str(told.get('email') or '')
        if email and people.address_in_use(email):          # (another person's here, or a login's name: whose, is not said)
            building.left_out.append(f'{name} was brought in without their email address: it is already in use here.')
            email = ''
        new = Person(first_name=' '.join(str(first).split())[:60], last_name=' '.join(str(last).split())[:60], role=' '.join(str(told.get('note') or '').split())[:100],
                     email=email, phone=' '.join(str(told.get('phone') or '').split())[:40], notes=str(told.get('notes') or ''))
        new.full_clean()
        new.save()
        added.append(new.name)
        if mine is not None:
            made[mine] = new
        if told.get('carries'):
            models_of(told['carries'])
            Item.fill(new, told['carries'], known)
        return new

    def elsewhere(entry, what):
        """A switch port in another building, found there by building, switch and port. Where that building is not
        on this copy the cable is left untraced, and the load says so."""
        up = entry.get('uplink')
        if not isinstance(up, dict):
            return None
        port = linked_port(up, building)
        if not port:
            said = (f'{what} ran to {up.get("switch")} port {up.get("port")} in {up.get("building")}, which is not on this server: left untraced. '
                    f'Load {up.get("building")} first, then this file again with Replace.')
            building.left_out.append(said)
            building.untraced.append((entry, up, said))
        return port

    # The people first, each from the fullest thing the file says of them: its own list of them, then every room's
    # occupants. A device names its person and no more, and may come before the room that person is based in (a
    # lower floor, or no room at all): met first there, they would be made from the name alone and stay so.
    for told in list(data.get('people') or []) + [o for entry in floors for r in entry.get('rooms', []) if isinstance(r, dict) for o in r.get('occupants', [])]:
        person(told)
    rooms, devices, ports, jacks = {}, {}, {}, {}
    missing = 0                 # devices' files the file names that are not on this copy
    todo = []       # (floor, entry) pairs, so wiring can cross floors
    for entry in floors:
        floor = Floor(building=building, underlay=picture(entry.get('underlay'), 'underlays'), **pick(entry, FLOOR))
        floor.full_clean(exclude=['underlay'])
        floor.save()
        todo.append((floor, entry))
        drawn = []                  # this floor's rooms so far: none may share floor space with another
        for r in entry.get('rooms', []):
            room = Room(floor=floor, photo=picture(r.get('photo'), 'photos'), **pick(r, ROOM))
            room.kind = room.kind if room.kind in room_types else ''
            room.full_clean()
            over = next((other for other in drawn if geometry.overlap(room.points, other.points)), None)
            if over:
                raise ValidationError(f'In the file, "{room}" overlaps "{over}". Rooms can share walls but cannot overlap.')
            room.save()
            drawn.append(room)
            rooms[r['id']] = room
            here = []
            for who in filter(None, map(person, r.get('occupants', []))):          # (each based in this building now, or left out: see new)
                was = who.building if who.building_id not in (None, building.pk) else None
                if was is not None and stay:
                    unplaced.setdefault(who.pk, (who, was, []))[2].append(room.label)
                    continue
                gone = people.move(who, building)
                if was is not None:
                    building.left_out.append(f'{who.name} moved here from {was.name}, as the file places them in its rooms'
                                             + (f': their rooms in {was.name} were let go.' if gone else '.'))
                here.append(who)
            room.people.set(here)
        for d in entry.get('devices', []):
            if d['type'] not in types:
                raise ValueError(f'Device "{d["name"]}" has an unknown type "{d["type"]}".')
            fields = pick(d, DEVICE)
            model = fields.pop('model', '')
            device = Device(floor=floor, type=types[d['type']], room=link(rooms, d.get('room'), 'room'),
                            photo=picture(d.get('photo'), 'photos'), **fields)
            # (its model by its uid, which it has wherever it has travelled, else by its name; one the file names that
            # is not here is added, as one typed would be. Each is looked for once.)
            said = (d.get('model_uid'), d.get('model_key'), model)
            if said not in sought:
                sought[said] = Product.found(*said) if said[0] or said[1] else None
            if sought[said] is None:
                sought[said] = Product.named(model, device.type.name, known, d.get('model_uid'))
                if getattr(sought[said], 'typed', False):           # (just added: as the file has it, not as its whole name reads)
                    as_the_file_has_it(sought[said], d)
            device.product = sought[said]
            device.person = person({'name': d['person'], 'id': d.get('person_id')}) if d.get('person') else None
            device.ip, device.gateway = device.ip or None, device.gateway or None
            device.full_clean()          # catches bad or already-used IP addresses
            device.save()
            devices[d['id']] = device
            models_of(d.get('contents', []))
            Item.fill(device, d.get('contents', []), known)
            for told in d.get('files') or []:          # its files, where they are kept here (the copy the file came from)
                kept = file_named(told.get('file')) if isinstance(told, dict) else ''
                if not kept:
                    missing += 1
                    continue
                f = Download(device=device, file=kept, **{key: told[key] for key in FILE if key in told})
                f.filename = f.free_name(f.filename.strip() if isinstance(f.filename, str) and not name_refused(f.filename.strip()) else downloads.called(f.filename or kept))
                f.full_clean()
                f.save()
                # (when it was added, and by whom, as the file says, where this copy has that login: it counts toward its room)
                try:
                    when = parse_datetime(str(told.get('added') or ''))
                except (ValueError, OverflowError):         # (a date that cannot be: as if none were said)
                    when = None
                who = get_user_model().objects.filter(username=told['uploader']).first() if isinstance(told.get('uploader'), str) and told['uploader'] else None
                # (and who its link lets in, where it had a say of its own: the file does not hold that, and replaced here it is the same file)
                _, at, inside, password = own.get(kept, ('', '', None, ''))
                Download.objects.filter(pk=f.pk).update(uploader=who, access=at, inside=inside, password=password, **({'added': when} if when else {}))
    for who, was, labels in unplaced.values():
        named = [label for label in labels if label]
        where = (f'room {named[0]}' if len(named) == 1 else f'rooms {people.named_some(named)}') if named else 'its rooms'          # (not `rooms`: that is the file's rooms, which its wall jacks are yet to be put in)
        building.left_out.append(f'{who.name} is based in {was.name} here, so was not placed in {where}: move them on the map if this is them.')
    # Those the file bases in the building in none of its rooms are based in it too (its rooms' occupants are, above):
    # someone based in another here moves to it, their rooms there let go, and the load says so; or, loaded as a new
    # building, stays where they are, and that is said.
    for told in data.get('people') or []:
        who = person(told) if isinstance(told, dict) and told.get('based') is True else None
        if who is None or who.building_id == building.pk:
            continue
        was = who.building if who.building_id is not None else None
        if was is not None and stay:
            if who.pk not in unplaced:          # (said once: of the rooms they were not placed in, above)
                building.left_out.append(f'{who.name} is based in {was.name} here, so was not based in {building.name}: change their building in People if this is them.')
            continue
        gone = people.move(who, building)
        if was is not None:
            building.left_out.append(f'{who.name} moved here from {was.name}, as the file bases them in it'
                                     + (f': their rooms in {was.name} were let go.' if gone else '.'))
    for floor, entry in todo:        # what each device is in (a rack, a cart, a shelf, a stack), and where in a rack or in what order in a stack
        held = [d for d in entry.get('devices', []) if d.get('holder') is not None]
        for d in held:
            device = devices[d['id']]
            device.holder, device.slot, device.place = link(devices, d['holder'], 'rack, cart, shelf or stack'), d.get('slot'), d.get('place')
            device.together = True          # (a stack is judged whole, once all of it is in: settle_stacks)
            device.full_clean()
            device.save()
        if held:
            settle_stacks(floor, {devices[d['id']].pk for d in held})
        for d in held:
            devices[d['id']].together = False
            devices[d['id']].check_rack()
    for _, entry in todo:
        for p in entry.get('ports', []):
            port = SwitchPort(switch=link(devices, p['switch'], 'switch'), **pick(p, PORT))
            port.full_clean(validate_unique=False, validate_constraints=False)          # (a name and a VLAN no longer than they are kept)
            port.save()
            ports[p['id']] = port
    for floor, entry in todo:
        for j in entry.get('jacks', []):
            jack = Drop(floor=floor, room=link(rooms, j.get('room'), 'room'),
                        panel=link(devices, j.get('panel'), 'patch panel'),
                        switch_port=link(ports, j.get('switch_port'), 'switch port') or elsewhere(j, f'Jack {j.get("label")}'),
                        photo=picture(j.get('photo'), 'photos'), **pick(j, JACK))
            jack.full_clean(exclude=['floor', 'room', 'panel', 'switch_port'])
            jack.save()
            jacks[j['id']] = jack
            if building.untraced and building.untraced[-1][0] is j:
                building.untraced[-1] = (jack, *building.untraced[-1][1:])
    for _, entry in todo:
        for d in entry.get('devices', []):
            if d.get('jack') is not None or d.get('switch_port') is not None or d.get('uplink'):
                into = link(jacks, d.get('jack'), 'wall jack')
                if into and into.kind != 'network':
                    raise ValueError(f'In the file, "{d.get("name")}" is on the network through jack {into.label}, which is not a network jack.')
                untraced = len(building.untraced)
                Device.objects.filter(pk=devices[d['id']].pk).update(
                    drop=into,
                    switch_port=link(ports, d.get('switch_port'), 'switch port') or elsewhere(d, d.get('name')))
                if len(building.untraced) > untraced:
                    building.untraced[-1] = (devices[d['id']], *building.untraced[-1][1:])
            for c in d.get('cables', []):           # what else is plugged into it: to another device, or to a jack of that kind
                cable = Cable(device=devices[d['id']], to_device=link(devices, c.get('to_device'), 'device'),
                              to_jack=link(jacks, c.get('to_jack'), 'wall jack'), **pick(c, CABLE))
                cable.full_clean()
                cable.save()
    back = {}
    for port in ports.values():
        back.setdefault((port.switch.name, port.name), []).append(port)
    for model, pk, called, switch, port, ip, mac in plugged_in:
        found = which_switch(back.get((switch, port), []), ip, mac)
        if found:
            model.objects.filter(pk=pk).update(switch_port=found)
        else:
            building.left_out.append(f'"{called}", in another building, was plugged into {switch} port {port}, which the file does not have: it is now untraced.')
    if missing:
        building.left_out.append(f'{missing} file{"" if missing == 1 else "s"} kept with its devices {"is" if missing == 1 else "are"} not on this server, and '
                                 f'{"was" if missing == 1 else "were"} left out. A map file names a device\'s files; the files themselves stay where they were uploaded.')
    if unpictured:
        building.left_out.append(f'{unpictured} picture{"" if unpictured == 1 else "s"} the file names (tracing pictures and photos) could not be used, and '
                                 f'{"was" if unpictured == 1 else "were"} left out: not on this server, or already another building\'s. A map file names its pictures; '
                                 'the pictures themselves stay where they were added.')
    if existing:
        # What went with the building as it was, which the file does not name (added since it was made): said, as
        # nothing else tells of it. And whom the load added to People: someone not there any longer, or never.
        kept_now = set(Download.objects.filter(device__floor__building=building).values_list('file', flat=True))
        gone = sorted(called for kept, (called, *_) in own.items() if kept not in kept_now)
        pictures_gone = sum(1 for name in had if not shown(name))
        parts = (([f'{len(gone)} file{"" if len(gone) == 1 else "s"} kept with its devices ({people.named_some(gone)})'] if gone else [])
                 + ([f'{pictures_gone} picture{"" if pictures_gone == 1 else "s"}'] if pictures_gone else []))
        if parts:
            building.left_out.append(f'Deleted with the building as it was, as the file does not name them: {" and ".join(parts)}.')
        if added:
            building.left_out.append(f'Added to People: {people.named_some(added)}.')

    def sweep():                    # pictures the building that was replaced had, which the one in the file does not show
        for name in had:
            if not shown(name):
                default_storage.delete(name)
    transaction.on_commit(sweep, robust=True)
    return building


def trace(untraced):
    """Links between sites that were left untraced as their buildings loaded, tried again once the others are here
    too (a new copy's map files, loaded one after another: the first cannot know the ones after it). untraced:
    [(device or jack, uplink, what was said of it)], as each loaded building lists them. Returns those still left untraced."""
    left = []
    for thing, up, said in untraced:
        port = linked_port(up, thing.floor.building_id)
        if port:
            type(thing).objects.filter(pk=thing.pk).update(switch_port=port)
        else:
            left.append((thing, up, said))
    return left


def describe(data):
    """What is in a map file, for looking at without loading it: counts, names and a drawing of each floor.
    Raises ValueError with a readable reason when the file cannot be read."""
    check_format(data)
    try:
        color = lambda t: t['color'] if isinstance(t.get('color'), str) and re.fullmatch(r'#[0-9a-fA-F]{6}', t['color']) else '#555555'
        colors = {t['name']: color(t) for t in data.get('device_types', [])}
        fills = {t['key']: (color(t), t.get('role', '')) for t in data.get('room_types', [])} or {key: (t.color, t.role) for key, t in RoomType.known().items()}
        floors, kinds, names = [], {}, set()
        for entry in data['floors']:
            rooms = entry.get('rooms', [])
            points = [p for r in rooms for p in r['points']] or [[0, 0], [10, 10]]
            x0, x1 = min(p[0] for p in points), max(p[0] for p in points)
            y0, y1 = min(p[1] for p in points), max(p[1] for p in points)
            flip = lambda x, y: (round(x - x0, 2), round(y1 - y, 2))           # the map's y grows upward, a drawing's downward
            drawn = []
            for r in sorted(rooms, key=lambda r: fills.get(r.get('kind'), ('', ''))[1] != 'outdoor'):
                pts = [flip(*p) for p in r['points']]
                label = ' – '.join(x for x in (r.get('number', ''), r.get('name', '')) if x)
                drawn.append({'points': ' '.join(f'{x},{y}' for x, y in pts), 'fill': fills.get(r.get('kind'), ('#d6d9de', ''))[0],
                              'label': label, 'short': r.get('number') or '',
                              'cx': round(sum(p[0] for p in pts) / len(pts), 2), 'cy': round(sum(p[1] for p in pts) / len(pts), 2),
                              'who': ', '.join(o['name'] for o in r.get('occupants', []))})
                names.update(o['name'] for o in r.get('occupants', []))
            dots = []
            for d in entry.get('devices', []):
                kinds[d['type']] = kinds.get(d['type'], 0) + 1
                x, y = flip(d['x'], d['y'])
                dots.append({'x': x, 'y': y, 'fill': colors.get(d['type'], '#555555'), 'name': f"{d['name']} ({d['type']})"})
            w, h = max(x1 - x0, 1), max(y1 - y0, 1)
            floors.append({'name': entry.get('name', 'Floor'), 'rooms': drawn, 'devices': dots, 'jacks': len(entry.get('jacks', [])),
                           'box': f'-2 -2 {round(w + 4, 2)} {round(h + 4, 2)}', 'text': round(max(w, h) / 90, 2), 'dot': round(max(w, h) / 160, 2),
                           'size': f'{round(w)} × {round(h)} ft'})
        names.update(p['name'] for p in data.get('people') or [] if isinstance(p, dict) and p.get('based') is True and isinstance(p.get('name'), str))       # (and those based in it in no room)
        return {'name': data['building']['name'], 'notes': data['building'].get('notes', ''), 'floors': floors,
                'rooms': sum(len(f['rooms']) for f in floors), 'devices': sum(len(f['devices']) for f in floors),
                'jacks': sum(f['jacks'] for f in floors), 'people': sorted(names),
                'kinds': [{'name': k, 'n': n, 'color': colors.get(k, '#555555')} for k, n in sorted(kinds.items(), key=lambda t: -t[1])],
                'here': named_building(data['building']['name']) is not None}
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, ArithmeticError, RecursionError) as e:
        raise ValueError(f'The file is corrupted or incomplete ({e!r}).') from e
