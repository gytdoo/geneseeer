"""What a backup holds, said as it is taken, so that backups can be told apart and compared.

Each backup keeps, beside its database (backups.make):

    maps/ID.json.gz     each building as its map file (mapfile.dump_building), as of then: to download alone, to
                        put back alone, and to say which buildings changed from one backup to the next
    models.json.gz      the models list as of then (what a catalog file lists: catalog.save_to), each with the
                        name its picture is kept under, so that a catalog file can be made of it with the
                        backup's pictures
    contents.json.gz    the pictures and files its database names (needs: each with its size and SHA-256, so
                        that the backup can be verified), and a short digest of each model, person and file (to
                        count what changed)

and says in its backup.json, sealed with the rest: its fingerprint (the data as it stood: equal fingerprints, nothing
a backup holds had changed), its buildings ({id: [name, the map file's SHA-256, what of it changes when the building
does]}), the SHA-256s of the other two files, and what changed since the backup before it. Each file is written the
same way every time (gzip without a date in it), so a building or a models list that did not change is the same file
as the backup before's, and is shared with it (a hard link), as unchanged pictures and files are.

All of it is read from the backup's own database, once that is written (look): everything said of a backup is said of
its database, and the data folder's is held only while it is copied.
"""
import gzip
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from django.core.serializers.json import DjangoJSONEncoder

from config import hosting

SKIPPED = ('django_session',)                   # what changes while the data stays the same: who is logged in (and sqlite_sequence, the counters of ids: not listed)
WITHOUT = {'auth_user': ('last_login',)}        # and when someone last logged in
NOT_THE_DATA = hosting.BACKUP_SETTINGS         # how backups are kept is no change to what they hold


def packed(data):
    """JSON, packed the same way every time: equal data, equal bytes (no date in the gzip header)."""
    return gzip.compress(json.dumps(data, indent=1, cls=DjangoJSONEncoder, sort_keys=False).encode() + b'\n', compresslevel=6, mtime=0)


def unpacked(path):
    """What one of a backup's packed files says; None where it cannot be read (what is in a backup location may be anything)."""
    try:
        with gzip.open(path, 'rb') as f:
            return json.loads(f.read())
    except Exception:
        return None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tables(db):
    """The tables of a database that hold the data, by name: all but SQLite's own (sqlite_sequence) and SKIPPED."""
    return [name for (name,) in db.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite\\_%' escape '\\' order by name")
            if name not in SKIPPED]


def raw(db, table, leave=()):
    """A table's columns to select (but those to leave), each read as SQLite keeps it: a date as its text, a yes as 1.
    (A unary plus makes each an expression, with no declared type: a connection that turns what it reads into Python's
    dates and booleans, as Django's does, reads it as a plain one does. Read through either, the data hashes alike.)"""
    return ', '.join(f'+"{row[1]}"' for row in db.execute(f'pragma table_info("{table}")') if row[1] not in leave)


def fingerprint(db, settings):
    """One SHA-256 for the data as it stands: every table's rows in the order of their ids, but who is logged in and
    when (SKIPPED, WITHOUT), and the settings, the place's and this server's (settings: as hosting has them; how
    backups are kept is left out). db: an open sqlite3 connection. Equal fingerprints: nothing a backup holds has
    changed. (No setting is a secret: a certificate's key is named by where it is kept.)"""
    found = hashlib.sha256()
    for table in tables(db):
        columns = [row[1] for row in db.execute(f'pragma table_info("{table}")') if row[1] not in WITHOUT.get(table, ())]
        found.update(f'\x00{table}\x00{",".join(columns)}\n'.encode())
        for row in db.execute(f'select {raw(db, table, WITHOUT.get(table, ()))} from "{table}" order by rowid'):
            found.update(repr(row).encode() + b'\n')
    found.update(json.dumps({key: value for key, value in settings.items() if key in hosting.PLACE + hosting.MACHINE and key not in NOT_THE_DATA},
                            sort_keys=True, default=str).encode())
    return found.hexdigest()


COVERED = ('inventory_floor', 'inventory_room', 'inventory_device', 'inventory_switchport', 'inventory_drop', 'inventory_cable', 'inventory_item',
           'inventory_person', 'inventory_person_rooms', 'inventory_product', 'inventory_product_supplies', 'inventory_download',
           'inventory_download_tags', 'inventory_catalogversion')         # what the buildings' map files and the digests of models, people and files speak for (changes; the catalog's mark moves on as any model is saved)


def rest(db, settings):
    """A short digest of the rest of the data (all but COVERED, and the settings, as fingerprint reads them): each
    table's rows as a set, without their ids, so that rows made anew the same (a building's managers, handed back as
    it is replaced or put back) are no change. Two backups' differ: there are other changes."""
    found = hashlib.sha256()
    for table in tables(db):
        if table in COVERED:
            continue
        leave = ('id', *WITHOUT.get(table, ()))
        columns = [row[1] for row in db.execute(f'pragma table_info("{table}")') if row[1] not in leave]
        found.update(f'\x00{table}\x00{",".join(columns)}\n'.encode())
        if columns:
            for row in sorted(repr(row) for row in db.execute(f'select {raw(db, table, leave)} from "{table}"')):
                found.update(row.encode() + b'\n')
    found.update(json.dumps({key: value for key, value in settings.items() if key in hosting.PLACE + hosting.MACHINE and key not in NOT_THE_DATA},
                            sort_keys=True, default=str).encode())
    return found.hexdigest()[:16]


def digests(db, settings):
    """A short digest of each model, person and file as it stands, with what goes with each (a model's supplies, a
    person's rooms and what they carry, a file's tags): {'models': {key: digest}, 'people': ..., 'files': ..., 'rest':
    the rest's (rest)}. Two backups' compared say how many of each changed (changes). Each is known by what stays the
    same when its building is replaced or it is put back from a backup, which make rows anew: a model by its catalog
    ID, a person by their id, a file by the name it is kept under; and so is what each names: a supply by its catalog
    ID, a room by its building, floor and number, a device by its building and name, a tag by its name. When a row was
    added or last saved is not a change."""
    def grouped(sql):
        found = {}
        for owner, *other in db.execute(sql):
            found.setdefault(owner, []).append(tuple(other))
        return found

    def each(table, key, extra, named=None):
        """{key: digest} of a table's rows (key: the column each is known by; None: its id), each with what goes with
        it (extra, by its id), and the ids it names put as what they are (named: {column: {id: what}})."""
        columns = [row[1] for row in db.execute(f'pragma table_info("{table}")') if row[1] not in ('id', 'added', 'updated')]
        listed = ', '.join(['+id', *(f'+"{c}"' for c in columns)])
        found = {}
        for pk, *row in db.execute(f'select {listed} from "{table}" order by id'):
            told = {c: (named or {}).get(c, {}).get(v, v) for c, v in zip(columns, row)}
            found[str(pk if key is None else told[key])] = sha(repr((sorted(told.items()), sorted(extra.get(pk, ()), key=repr))).encode())[:12]
        return found
    devices = {pk: (building, name) for pk, building, name in db.execute('select d.id, f.building_id, d.name from inventory_device d join inventory_floor f on f.id = d.floor_id')}
    supplies = grouped('select x.from_product_id, s.uid from inventory_product_supplies x join inventory_product s on s.id = x.to_product_id')
    rooms = grouped('select x.person_id, f.building_id, f.level, f.name, r.number, r.name from inventory_person_rooms x '
                    'join inventory_room r on r.id = x.room_id join inventory_floor f on f.id = r.floor_id')
    for person, *carried in db.execute('select i.person_id, i.name, i.quantity, i.memory, i.storage, i.notes, p.uid from inventory_item i '
                                       'left join inventory_product p on p.id = i.product_id where i.person_id is not null'):
        rooms.setdefault(person, []).append(('carries', *carried))
    tags = grouped('select x.download_id, t.name, t.color from inventory_download_tags x join inventory_tag t on t.id = x.tag_id')
    return {'models': each('inventory_product', 'uid', supplies), 'people': each('inventory_person', None, rooms),
            'files': each('inventory_download', 'file', tags, {'device_id': devices}), 'rest': rest(db, settings)}


def look(database, settings, whole=True, unless=None):
    """All that is said of a backup, read from its own database once it is written (database: its path; opened read
    only): its fingerprint, read as any version's data is, and (whole) its digests, buildings, models list and what it
    needs, the last three through this version's own models (reading). None where its fingerprint is unless (the
    newest backup's: nothing has changed since it, and the rest is not read). Raises whatever kept it from being read."""
    data = sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro', uri=True)
    try:
        said = {'fingerprint': fingerprint(data, settings)}
        if said['fingerprint'] == unless:
            return None
        if whole:
            said['digests'] = digests(data, settings)
    finally:
        data.close()
    if whole:
        with reading(database):
            said.update(maps=maps(), models=models_list(), needs=needs())
    return said


@contextmanager
def reading(database):
    """While inside, every query this thread makes reads the database given (a backup's own: opened read only) in
    place of the data folder's. Other threads go on with the data folder's, and nobody waits for this one: what is
    said of a backup is read at leisure (a building's map file takes a moment where there are thousands of devices)."""
    from django.db import DEFAULT_DB_ALIAS, connections
    real = connections[DEFAULT_DB_ALIAS]
    options = {key: value for key, value in real.settings_dict['OPTIONS'].items() if key != 'transaction_mode'}         # (only read: no turn to take)
    copy = type(real)({**real.settings_dict, 'NAME': f'{Path(database).resolve().as_uri()}?mode=ro', 'OPTIONS': options}, DEFAULT_DB_ALIAS)
    connections[DEFAULT_DB_ALIAS] = copy
    try:
        yield
    finally:
        copy.close()
        connections[DEFAULT_DB_ALIAS] = real


THINGS = ('rooms', 'devices', 'ports', 'jacks')          # what a map file's floors hold, each with its id
NAMING = {'room': 'rooms', 'jack': 'jacks', 'holder': 'devices', 'switch': 'devices', 'panel': 'devices', 'switch_port': 'ports',
          'to_device': 'devices', 'to_jack': 'jacks'}      # how a map file's things name one another: by those ids


def as_drawn(data):
    """What of a building's map file changes when the building does: the building, its people and its floors, each
    room, device, port and jack in them known by where it stands in the file, not by its id (and so each naming of
    one): a building replaced, or put back, is made anew, the same. (A map file holds the device and room types too,
    the same in every building's: a type changed is not a change of every building.)"""
    floors = data.get('floors') if isinstance(data.get('floors'), list) else []
    where = {}
    for at, floor in enumerate(floors):
        for kind in THINGS:
            for n, thing in enumerate(floor.get(kind) or [] if isinstance(floor, dict) else []):
                if isinstance(thing, dict):
                    where[(kind, thing.get('id'))] = f'{kind}/{at}/{n}'

    def drawn(o, kind=None):
        if isinstance(o, dict):
            return {key: where.get((kind, value), value) if key == 'id' and kind
                    else where.get((NAMING[key], value), value) if key in NAMING and isinstance(value, int)
                    else drawn(value, key if key in THINGS else None) for key, value in o.items()}
        if isinstance(o, list):
            return [drawn(value, kind) for value in o]
        return o
    return drawn({key: data.get(key) for key in ('building', 'people', 'floors')})


def maps():
    """Every building as its map file, as of now: {id: (name, packed file, its SHA-256, the SHA-256 of what of it
    changes when the building does: as_drawn)}."""
    from .mapfile import dump_building
    from .models import Building
    found = {}
    for building in Building.objects.order_by('pk'):
        data = dump_building(building)
        own = json.dumps(as_drawn(data), sort_keys=True, cls=DjangoJSONEncoder).encode()
        file = packed(data)
        found[str(building.pk)] = (building.name, file, sha(file), sha(own))
    return found


def models_list():
    """The models list as of now, packed: what a catalog file lists (catalog.save_to), each with the name its picture
    is kept under ('kept_as'), to find it among the backup's pictures."""
    from pathlib import PurePosixPath

    from .models import Product
    listed = []
    for p in Product.objects.prefetch_related('supplies').order_by('pk').iterator(chunk_size=2000):
        supplies = list(p.supplies.all())
        entry = {'uid': str(p.uid), 'key': p.key, 'maker': p.maker, 'name': p.name, 'kind': p.kind, 'notes': p.notes, 'links': p.links,
                 'supplies': [s.label for s in supplies], 'supply_uids': [str(s.uid) for s in supplies]}
        if p.picture:
            entry['picture'], entry['kept_as'] = PurePosixPath(p.picture.name).name, p.picture.name
        listed.append(entry)
    return packed(listed)


_hashed = {}            # a picture's name -> (its size and time, its SHA-256): a picture never changes under its name


def _picture_sha(path):
    try:
        found = os.stat(path)
    except OSError:
        return None
    stood = (found.st_size, found.st_mtime_ns)
    if _hashed.get(path, (None,))[0] != stood:
        digest = hashlib.sha256()
        try:
            with open(path, 'rb') as f:
                while chunk := f.read(1 << 20):
                    digest.update(chunk)
        except OSError:
            return None
        if len(_hashed) > 100_000:
            _hashed.clear()
        _hashed[path] = (stood, digest.hexdigest())
    return found.st_size, _hashed[path][1]


def needs():
    """The pictures and files the data names, as a backup lists them: {'media/NAME' or 'files/NAME': [size, SHA-256]},
    a file's as recorded when it came (Download.sha256), a picture's as read (once: it never changes under its name).
    One gone from the data folder already is listed with [None, None]: the backup cannot hold it."""
    from django.apps import apps
    from django.conf import settings
    from django.db.models import FileField

    from .backups import PICTURE
    from .models import KEPT_NAME, Download
    found = {}
    for name, size, digest in Download.objects.exclude(file='').values_list('file', 'size', 'sha256'):
        if not KEPT_NAME.fullmatch(name):
            continue                    # (a name no file is kept under, which a backup cannot hold: never read as a path elsewhere)
        path = hosting.DATA / 'files' / name
        if digest and path.is_file():
            found[f'files/{name}'] = [path.stat().st_size, digest.lower()]
        else:
            found[f'files/{name}'] = list(_picture_sha(path) or (None, None))
    pictures = {hosting.load().get('logo') or ''}
    for model in apps.get_app_config('inventory').get_models():
        for field in model._meta.fields:
            if isinstance(field, FileField) and model is not Download:
                pictures.update(model.objects.exclude(**{field.name: ''}).values_list(field.name, flat=True))
    for name in sorted(pictures - {''}):
        if PICTURE.match(f'media/{name}'):          # (as for files)
            found[f'media/{name}'] = list(_picture_sha(os.path.join(settings.MEDIA_ROOT, name)) or (None, None))
    return found


_stands = [None]        # the data as it stands, as last worked out (as_it_stands)


def as_it_stands():
    """What the data as it stands says of itself, as a backup taken now would (look), read in place through this
    thread's own connection: {'fingerprint', 'digests', 'maps': {id: [name, the map file's SHA-256, what of it changes
    when the building does]}}. The maps take a moment on a large copy: they are worked out again only where the
    fingerprint is not the one last seen. (For the Backups page: what has changed since a backup.)"""
    from django.db import connection
    connection.ensure_connection()
    data = connection.connection
    settings = hosting.load()
    found = fingerprint(data, settings)
    last = _stands[0]
    if last is None or last['fingerprint'] != found:
        last = {'fingerprint': found, 'digests': digests(data, settings), 'maps': {pk: [name, digest, own] for pk, (name, _, digest, own) in maps().items()}}
        _stands[0] = last
    return last


_digested = {}          # a contents file's SHA-256 -> the digests in it (it never changes under its SHA-256)


def described(backup, said):
    """What a backup says of itself (said: backups.told), with the digests its contents file holds, as changes compares
    two; None where it says too little to compare (one that does not record what it holds, or whose contents cannot
    be read)."""
    if not isinstance(said.get('maps'), dict) or not said.get('contents'):
        return None
    if said['contents'] not in _digested:
        found = unpacked(backup / 'contents.json.gz')
        digested = found.get('digests') if isinstance(found, dict) else None
        if not isinstance(digested, dict):
            return None
        if len(_digested) > 2000:
            _digested.clear()
        _digested[said['contents']] = digested
    return {**said, 'digests': _digested[said['contents']]}


def changes(before, after):
    """What changed from one backup to a later one, each as backups.make described it (said: its backup.json, and
    'digests' from its contents): {'buildings': names added, changed or gone, 'models': how many, 'people': how many,
    'files': how many, 'other': whether anything else changed}; None where either says too little to tell (one that
    does not record what it holds)."""
    if not before or not after or not all(isinstance(x.get('maps'), dict) and isinstance(x.get('digests'), dict) for x in (before, after)):
        return None
    was, now = before['maps'], after['maps']
    buildings = sorted({now[pk][0] for pk in now if pk not in was or was[pk][2] != now[pk][2]} | {was[pk][0] for pk in was if pk not in now}, key=str.casefold)
    counted = {}
    for kind in ('models', 'people', 'files'):
        a, b = before['digests'].get(kind) or {}, after['digests'].get(kind) or {}
        counted[kind] = sum(1 for pk in set(a) | set(b) if a.get(pk) != b.get(pk))
    some = bool(buildings) or any(counted.values())
    rests = (before['digests'].get('rest'), after['digests'].get('rest'))
    other = rests[0] != rests[1] if all(rests) else before.get('fingerprint') != after.get('fingerprint')
    return {'buildings': buildings, **counted, 'other': not some and other}


def said(change, names=True):
    """A change in a few words: "Northgate", "3 buildings, 2 models", "Other changes"; '' for none (or not known)."""
    if not change:
        return ''
    count = lambda n, one, many: f'{n:,} {one if n == 1 else many}'
    parts = []
    if len(change['buildings']) == 1 and names:
        parts.append(change['buildings'][0])
    elif change['buildings']:
        parts.append(count(len(change['buildings']), 'building', 'buildings'))
    for kind, one in (('models', 'model'), ('files', 'file'), ('people', 'person')):
        if change.get(kind):
            parts.append(count(change[kind], one, 'people' if kind == 'people' else one + 's'))
    if not parts and change.get('other'):
        parts.append('Other changes')
    return ', '.join(parts)
