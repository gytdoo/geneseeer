"""Put back one part of a backup, from its page on Settings → Backups, leaving the rest as it stands: one building as
the backup holds it (its map file then), or the models list (the models then that are gone or different now).
Whatever it replaces, a backup of how things stood is taken first (the way back), as Settings → Buildings' Replace
takes one. And a file deleted from Downloads, from the Deleted files list: back where it was (nothing replaced)."""
import gzip
import json
import sqlite3
import uuid
from datetime import timezone
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.utils.dateparse import parse_datetime

from . import backup_contents as contents, backups, mapfile
from .models import Building, Device, Download, Folder, Person, Place, Product, Tag, same


def named_by(data):
    """The pictures and files a map file names (its floors' plans, its rooms', devices' and jacks' photos, its devices'
    files), by where a backup holds them: 'media/…' and 'files/…'. (Whether each is a name a picture or a file can
    have is for backups.put_back to say.)"""
    listed = lambda entry, key: [one for one in entry.get(key) or [] if isinstance(one, dict)] if isinstance(entry.get(key) or [], list) else []
    named = lambda entry, key, under: {f'{under}/{entry[key]}'} if isinstance(entry.get(key), str) and entry[key] else set()
    wanted = set()
    for floor in listed(data, 'floors'):
        wanted |= named(floor, 'underlay', 'media')
        for what in ('rooms', 'devices', 'jacks'):
            for thing in listed(floor, what):
                wanted |= named(thing, 'photo', 'media')
                for told in listed(thing, 'files') if what == 'devices' else []:
                    wanted |= named(told, 'file', 'files')
    return wanted


def part(backup, inside, digest, what):
    """One of a backup's packed parts (a map file, the models list, its contents), as it was written: what it says.
    ValueError, saying so, where it does not read as written (and the backup's page is told, to offer Repair)."""
    try:
        raw = (backup / inside).read_bytes()
    except OSError:
        raw = None
    if raw is None or not digest or contents.sha(raw) != digest:
        if raw is not None and digest:
            backups.note_damaged(backup, inside)
        raise ValueError(f'{what} in this backup is damaged: it does not read as it was written. Repair the backup on its page (or restore all of it).')
    try:
        return json.loads(gzip.decompress(raw))
    except (OSError, ValueError, EOFError):
        raise ValueError(f'{what} in this backup cannot be read. Restore the whole backup instead.') from None


def counterpart(pk, name, same):
    """The building here that a backup's building (its id and name then) is: with the same ids (backups.same_ids), the
    one with its id, whatever it is called now; else the one with its id and its name, or else the one with its name.
    None where it is gone."""
    there = Building.objects.filter(pk=int(pk)).first()
    if same or there is not None and named(there.name) == named(name):
        return there
    return mapfile.named_building(name)


def named(text):
    return same(str(text)).strip()


def model_uids(data):
    """The catalog IDs of the models a map file names (its devices', and what people and rooms hold)."""
    found = set()
    if isinstance(data, dict):
        for key, value in data.items():
            if key == 'model_uid' and isinstance(value, str):
                found.add(value)
            else:
                found |= model_uids(value)
    elif isinstance(data, list):
        for value in data:
            found |= model_uids(value)
    return found


def building(backup, pk):
    """Put one building back as a backup holds it: its floors, rooms, devices and wiring, in place of those of the
    building it was (the same one, whatever it is called now: under that name, as Replace keeps its files, managers
    and Hidden); or on the map again, under the name it had (and its id, where the backup's ids are this data's),
    where it is gone. Nothing else changes: someone based in another building now stays there. The pictures and device
    files its map file names that are no longer here are brought back from the backup first, each as it was recorded,
    the files with who their links let in; and the models its devices used that are gone, as they were. Returns (the
    building, the backup taken first). ValueError, saying why, and nothing changed (but that backup, where it got that
    far)."""
    said = backups.told(backup)
    maps = said.get('maps') or {}
    pk = str(pk)
    if not (pk.isascii() and pk.isdigit()) or pk not in maps:
        raise ValueError('That building is not in this backup.')
    data = part(backup, f'maps/{pk}.json.gz', maps[pk][1], f'The map file of {maps[pk][0]}')
    if not isinstance(data, dict):
        raise ValueError(f'The map file of {maps[pk][0]} in this backup cannot be read. Restore the whole backup instead.')
    try:
        mapfile.check_format(data)
    except ValueError:
        raise ValueError(f'This backup holds {maps[pk][0]} as a map file of an older version, which Put back cannot read. Restore the whole backup instead.') from None
    called = data['building'].get('name') if isinstance(data.get('building'), dict) else None
    if not isinstance(called, str) or not called.strip():
        raise ValueError(f'The map file of {maps[pk][0]} in this backup cannot be read. Restore the whole backup instead.')
    ids = backups.same_ids(backup, said)
    now = counterpart(pk, called, ids)
    if now is not None:
        data = {**data, 'building': {**data['building'], 'name': now.name}}
    elif (other := mapfile.named_building(called)) is not None:
        raise ValueError(f'Another building is named "{other.name}" now. Rename it first, then put this one back.')
    if not ids:                                 # (its ids may name other things here: people and types are found by their names)
        data = {**data, 'copy': None}
    needs = part(backup, 'contents.json.gz', said.get('contents'), 'What it holds (its contents)').get('needs')
    digests = {inside: entry[1] for inside, entry in needs.items() if isinstance(entry, list) and len(entry) == 2} if isinstance(needs, dict) else {}
    wanted = {u for u in model_uids(data) if _uid(u)} - {str(u) for u in Product.objects.values_list('uid', flat=True)}
    entries = {}
    if wanted:                                  # (models its devices used that are gone: made again as they were)
        listed = part(backup, 'models.json.gz', said.get('models'), 'The models list')
        entries = {u: e for u, e in _entries(listed).items() if u in wanted}
    had = set(Download.objects.filter(device__floor__building=now).values_list('file', flat=True)) if now is not None else set()
    safety = _first('before-replace', now.name if now is not None else called)          # the way back: how things stand, the building with them
    brought = []
    try:
        backups.put_back(backup, only=named_by(data) | {f'media/{_picture(e)}' for e in entries.values() if _picture(e)}, placed=brought, digests=digests)
        left = []
        with transaction.atomic():
            made = _made_again(entries, left)
            free = ids and now is None and not Building.objects.filter(pk=int(pk)).exists()
            done = mapfile.load_building(data, replace=now is not None, pk=int(pk) if free else None, move_people=False)
            _links_as_then(backup, done, had)
    except (DatabaseError, OSError) as e:
        for path in brought:
            path.unlink(missing_ok=True)
        raise ValueError(f'It could not be put back ({type(e).__name__}: {str(e)[:200]}). Nothing was changed but the backup taken first.') from e
    except BaseException:
        for path in brought:                    # (brought back for it alone, and nothing names them now)
            path.unlink(missing_ok=True)
        raise
    if made:
        done.left_out.append(f'{len(made)} model{" its devices used was" if len(made) == 1 else "s its devices used were"} gone: '
                             f'added again to the models list as {"it was" if len(made) == 1 else "they were"}.')
    done.left_out += [f'{one.rstrip(".")}.' for one in left]
    return done, safety


def _uid(text):
    try:
        return str(uuid.UUID(str(text))) == str(text)
    except ValueError:
        return False


def _links_as_then(backup, building, had):
    """The files of a building's devices that a Put back brought back (not here before it: had), each with who its link
    let in then, as the backup's database has it (a load gives one it brings the default)."""
    brought = list(Download.objects.filter(device__floor__building=building).exclude(file__in=had).values_list('pk', 'file'))
    if not brought:
        return
    try:
        data = sqlite3.connect(f'{(backup / "db.sqlite3").resolve().as_uri()}?mode=ro', uri=True)
        try:
            then = {row[0]: row[1:] for row in data.execute('select file, access, inside, password from inventory_download where file in (%s)'
                                                             % ','.join('?' * len(brought)), [name for _, name in brought])}
        finally:
            data.close()
    except sqlite3.Error:
        return
    for pk, name in brought:
        if name in then:
            access, inside, password = then[name]
            Download.objects.filter(pk=pk).update(access=access or '', inside=None if inside is None else bool(inside), password=password or '')


def _first(why, note):
    """The backup taken before anything is put back (the way back), its note saying what for where it has none."""
    try:
        safety = backups.take(why)
    except (OSError, sqlite3.Error, DatabaseError) as e:
        raise ValueError(f'How things stand could not be backed up first ({getattr(e, "strerror", None) or e}), so nothing was put back.') from e
    if not backups.marks(safety).get('note'):
        backups.mark(safety, note=note)
    return safety


def _picture(entry):
    """Where a model's picture was kept, as a backup's models list has it: '' for none; None for a name no picture of
    a model is kept under (an uploaded backup's list is anyone's)."""
    kept = entry.get('kept_as') if entry.get('picture') else ''
    if kept == '' or isinstance(kept, str) and kept.startswith('models/') and backups.PICTURE.match(f'media/{kept}'):
        return kept
    return None


def _was(entry, product):
    """What of a model here is not as a backup's models list had it: {field: as it was} (maker, name, kind, notes,
    links, its picture: where it is kept, or '' for none; the uids of what it took)."""
    was = {key: entry[key] for key in ('maker', 'name', 'kind', 'notes') if isinstance(entry.get(key), str)}
    if isinstance(entry.get('links'), list):
        was['links'] = entry['links']
    if _picture(entry) is not None:
        was['picture'] = _picture(entry)
    if isinstance(entry.get('supply_uids'), list):
        was['supplies'] = sorted(str(u) for u in entry['supply_uids'] if isinstance(u, str))
    now = {**{key: getattr(product, key) for key in ('maker', 'name', 'kind', 'notes', 'links')}, 'picture': product.picture.name,
           'supplies': sorted(str(u) for u in product.supplies.values_list('uid', flat=True))}
    return {key: value for key, value in was.items() if value != now[key]}


def models(backup):
    """Put the models list back as a backup holds it: the models then that are gone are made again as they were (by
    their catalog IDs, with their pictures), and those here that are different now are set back as they were (maker,
    name, kind, notes, links, picture); what each takes, once all are here. None is deleted, and one added since stays
    as it is. One that cannot have its name (another has it now) keeps its own, or is not made again, and is said.
    Returns (how many were added again, how many set back, what could not be, the backup taken first: None where
    nothing was different)."""
    said = backups.told(backup)
    if not said.get('models'):
        raise ValueError('This backup holds no models list: it restores only as a whole.')
    entries = _entries(part(backup, 'models.json.gz', said['models'], 'The models list'))
    here = {str(p.uid): p for p in Product.objects.filter(uid__in=list(entries)).prefetch_related('supplies')}
    gone = {u: e for u, e in entries.items() if u not in here}
    different, left = {}, []
    for u in [u for u in entries if u in here]:
        was = _was(entries[u], here[u])
        if was.get('picture') and not (Path(settings.MEDIA_ROOT, was['picture']).is_file() or (backup / 'media' / was['picture']).is_file()):
            del was['picture']                  # (this backup was taken with its pictures left out: the one it has now stays)
            if not was:
                left.append(f'{here[u].label} was not set back: its picture then is not in this backup')
        if was:
            different[u] = was
    if not gone and not different:
        return 0, 0, left, None
    needs = part(backup, 'contents.json.gz', said.get('contents'), 'What it holds (its contents)').get('needs')
    digests = {inside: entry[1] for inside, entry in needs.items() if isinstance(entry, list) and len(entry) == 2} if isinstance(needs, dict) else {}
    safety = _first('before-import', 'Models list')
    pictures = {f'media/{was["picture"]}' for was in different.values() if was.get('picture')} | {f'media/{_picture(e)}' for e in gone.values() if _picture(e)}
    brought = []
    try:
        if pictures:
            backups.put_back(backup, only=pictures, placed=brought, digests=digests)
        with transaction.atomic():              # (all of it, or nothing: each model on its own, one that cannot be is said)
            made = _made_again(gone, left)
            set_back = 0
            for u, was in sorted(different.items(), key=lambda item: here[item[0]].label.casefold()):
                product = here[u]
                try:
                    with transaction.atomic():
                        for key in ('maker', 'name', 'kind', 'notes', 'links'):
                            if key in was:
                                setattr(product, key, was[key])
                        if 'picture' in was and (not was['picture'] or Path(settings.MEDIA_ROOT, was['picture']).is_file()):
                            product.picture.name = was['picture']
                        product.full_clean()
                        product.save()
                        if 'supplies' in was:
                            product.supplies.set(Product.objects.filter(uid__in=was['supplies']).exclude(pk=product.pk))
                    set_back += 1
                except (ValidationError, IntegrityError) as e:
                    told = ' '.join(e.messages) if isinstance(e, ValidationError) else 'it could not be saved'
                    left.append(f'{Product.objects.get(pk=product.pk).label} was not set back: {told}')
    except (DatabaseError, OSError) as e:
        for path in brought:
            path.unlink(missing_ok=True)
        raise ValueError(f'It could not be put back ({type(e).__name__}: {str(e)[:200]}). Nothing was changed but the backup taken first.') from e
    except BaseException:
        for path in brought:
            path.unlink(missing_ok=True)
        raise
    return len(made), set_back, left, safety


def _entries(listed):
    """A backup's models list by catalog ID: {uid: entry}."""
    entries = {}
    for entry in listed if isinstance(listed, list) else []:
        try:
            entries[str(uuid.UUID(entry['uid']))] = entry
        except (TypeError, KeyError, ValueError, AttributeError):
            continue
    return entries


def _made_again(gone, left):
    """Models of a backup's models list that are gone ({uid: entry}), made again as they were: by their catalog IDs,
    with their pictures (put back from the backup first, where they are not here), then what each took. One that
    cannot be (another has its name now) is said in left. Returns {uid: the model}."""
    called = lambda e: ' '.join(str(e.get(key) or '') for key in ('maker', 'name')).strip()[:160]
    made = {}
    for u, entry in sorted(gone.items(), key=lambda item: called(item[1]).casefold()):
        product = Product(uid=u, links=entry['links'] if isinstance(entry.get('links'), list) else [],
                          **{key: entry[key] for key in ('maker', 'name', 'kind', 'notes') if isinstance(entry.get(key), str)})
        if _picture(entry) and Path(settings.MEDIA_ROOT, _picture(entry)).is_file():
            product.picture.name = _picture(entry)
        try:
            with transaction.atomic():
                product.full_clean()
                product.save()
            made[u] = product
        except (ValidationError, IntegrityError) as e:
            left.append(f'{called(entry)} was not added again: {" ".join(e.messages) if isinstance(e, ValidationError) else "it could not be saved"}')
    for u, product in made.items():                 # (what each took, once all of them are here)
        took = [x for x in gone[u].get('supply_uids') or [] if isinstance(x, str)]
        if took:
            product.supplies.set(Product.objects.filter(uid__in=took).exclude(pk=product.pk))
    return made


def _as_it_was(backup, name):
    """What a backup's database says of a file kept under name: {'row': its row, 'chain': the folders it was in, from
    the top, 'tags': [(name, color)], and the names of what it was tied to}; None where it cannot be read."""
    try:
        data = sqlite3.connect(f'{(backup / "db.sqlite3").resolve().as_uri()}?mode=ro', uri=True)
    except sqlite3.Error:
        return None
    try:
        data.row_factory = sqlite3.Row
        row = data.execute('select * from inventory_download where file = ?', (name,)).fetchone()
        if row is None:
            return None
        row = dict(row)
        one = lambda sql, pk: tuple(data.execute(sql, (pk,)).fetchone() or ()) if pk else ()
        chain, at, seen = [], row.get('folder_id'), set()
        while at and at not in seen and len(chain) < 50:            # (the folders it was in, from the top)
            seen.add(at)
            folder = data.execute('select * from inventory_folder where id = ?', (at,)).fetchone()
            if folder is None:
                break
            chain.insert(0, {**dict(folder), 'tags': [tuple(t) for t in data.execute(
                'select t.name, t.color from inventory_tag t join inventory_folder_tags f on f.tag_id = t.id where f.folder_id = ? order by t.name', (at,))]})
            at = folder['parent_id']
        tags = [tuple(t) for t in data.execute('select t.name, t.color from inventory_tag t join inventory_download_tags d on d.tag_id = t.id '
                                               'where d.download_id = ? order by t.name', (row['id'],))]
        return {'row': row, 'chain': chain, 'tags': tags,
                'building': one('select name from inventory_building where id = ?', row.get('building_id')),
                'device': one('select d.name, b.name from inventory_device d left join inventory_floor f on f.id = d.floor_id '
                              'left join inventory_building b on b.id = f.building_id where d.id = ?', row.get('device_id')),
                'product': one('select uid, maker, name from inventory_product where id = ?', row.get('product_id')),
                'person': one('select first_name, last_name from inventory_person where id = ?', row.get('person_id')),
                'account': one('select username from auth_user where id = ?', row.get('account_id')),
                'uploader': one('select username from auth_user where id = ?', row.get('uploader_id'))}
    except sqlite3.Error:
        return None
    finally:
        data.close()


def _tied_to(was, ids):
    """What a deleted file was tied to, as it is here now: {field: thing} ({} for General). By the ids the backup had,
    where they are this data's (ids: backups.same_ids), else by names (as for a device in a building replaced since,
    whose devices are new). ValueError, saying what is gone, where it is no longer here."""
    row, called = was['row'], lambda key: ' '.join(str(x) for x in was[key] if x)
    if row.get('device_id'):
        device = Device.objects.filter(pk=row['device_id']).first() if ids else None
        if device is None and len(was['device']) == 2:          # (a building replaced or put back since: its devices are new, by the same names)
            alike = list(Device.objects.filter(name=was['device'][0], floor__building__name=was['device'][1])[:2])
            device = alike[0] if len(alike) == 1 else None
        if device is None:
            called, building = (*was['device'], '', '')[:2]
            raise ValueError(f'It was a file of the device {called}{f" in {building}" if building else ""}, which is no longer on the map. Put its building back first.')
        return {'device': device}
    if row.get('product_id'):
        product = ((Product.objects.filter(uid=was['product'][0]).first() if was['product'] and _uid(was['product'][0]) else None)
                   or (Product.objects.filter(pk=row['product_id']).first() if ids else None))
        if product is None:
            raise ValueError(f'It was a file of the model {" ".join(str(x) for x in was["product"][1:] if x)}, which is no longer in the models list. Put the models list back first.')
        return {'product': product}
    if row.get('person_id'):
        if ids:
            person = Person.objects.filter(pk=row['person_id']).first()
        else:
            alike = list(Person.objects.filter(first_name=(*was['person'], '')[0], last_name=(*was['person'], '', '')[1])[:2]) if was['person'] else []
            if len(alike) > 1:
                raise ValueError(f'It was a file of {called("person")}, and more than one person here has that name now. Put it back from People instead.')
            person = alike[0] if alike else None
        if person is None:
            raise ValueError(f'It was a file of {called("person")}, who is no longer listed under People.')
        return {'person': person}
    if row.get('account_id'):           # (by its id alone where that is this data's: a login renamed since is the same login)
        account = (User.objects.filter(pk=row['account_id']).first() if ids else
                   User.objects.filter(username=(was['account'] or ('',))[0]).first() if was['account'] else None)
        if account is None:
            raise ValueError(f'It was a file of the login {called("account")}, which is gone.')
        return {'account': account}
    if row.get('building_id'):          # (or one of its name: a building replaced since is a new one)
        building = (counterpart(row['building_id'], was['building'][0], ids) or mapfile.named_building(was['building'][0])) if was['building'] else None
        if building is None:
            raise ValueError(f'It was a file of {called("building")}, which is no longer on the map. Put the building back first.')
        return {'building': building}
    return {}


def _tag(place, kept_in, called, color):
    """The tag of that name in a place, made again as it was where there is none (a tag nothing carries goes)."""
    tag = Tag.objects.filter(place.kept(), key=same(called)).first()
    if tag is None:
        tag = Tag(name=called, color=color, **kept_in)
        tag.full_clean()
        tag.save()
    return tag


def file(name):
    """Put a file deleted from Downloads back where it was, as the newest backup that holds it had it: its name (with
    a number, where another there has it now), its notes and tags, who its link lets in, and what it is tied to; in
    its folder (the same one, wherever it is now), or, gone, in one of the same name in the same place, made again as
    it was where there is none. Returns (the file, the name it had, how many folders were made again). ValueError,
    saying why, and nothing changed."""
    found = backups.gone(backups.folder()).get(name)
    if found is None:
        raise ValueError('That file is no longer kept in the backups.')
    newest = max(found[1], key=lambda b: (backups.taken_at(b), b.name))
    was = _as_it_was(newest, name)
    if was is None:
        raise ValueError('Where it was cannot be read from the backup that holds it.')
    ids = backups.same_ids(newest)
    row, ties = was['row'], _tied_to(was, ids)
    brought = []
    backups.put_back(newest, only={f'files/{name}'}, placed=brought, sums={name: str(row.get('sha256') or '')} if row.get('sha256') else {})
    if not brought:
        raise ValueError('It could not be read from the backup that holds it: Verify the backups, and repair them.')
    made = 0
    try:
        with transaction.atomic():
            f = Download(file=name, size=brought[0].stat().st_size, sha256=row.get('sha256') or '', notes=row.get('notes') or '',
                         added_by=row.get('added_by') or '', access=row.get('access') or '', password=row.get('password') or '',
                         inside=None if row.get('inside') is None else bool(row['inside']),
                         uploader=(User.objects.filter(pk=row['uploader_id']).first() if ids else
                                   User.objects.filter(username=(was['uploader'] or ('',))[0]).first() if was['uploader'] else None) if row.get('uploader_id') else None,
                         **ties)
            place, folder = f.place, None
            kept_in = {f.place.kind: f.place.thing} if f.place.kind in ('building', 'person', 'account') else {}
            if place.has_folders and was['chain']:
                folder = Folder.objects.filter(pk=was['chain'][-1]['id']).first() if ids else None
                if folder is not None and Place.of(folder) != place:
                    folder = None
                if folder is None:
                    for one in was['chain']:
                        there = Folder.objects.filter(place.kept(), parent=folder, key=same(one['name'])).first()
                        if there is None:
                            there = Folder(name=one['name'], parent=folder, added_by=one.get('added_by') or '', access=one.get('access') or '',
                                           inside=None if one.get('inside') is None else bool(one['inside']), password=one.get('password') or '', **kept_in)
                            there.full_clean()
                            there.save()
                            there.tags.set([_tag(place, kept_in, *t) for t in one.get('tags') or []])
                            made += 1
                        folder = there
            f.folder = folder
            f.filename = f.free_name(row.get('filename') or name)
            f.full_clean()
            f.save()
            added = parse_datetime(str(row.get('added') or ''))
            if added is not None:               # (as the database keeps it: in UTC)
                Download.objects.filter(pk=f.pk).update(added=added if added.tzinfo else added.replace(tzinfo=timezone.utc))
            if place.has_folders:
                for called, color in was['tags']:           # (a tag no file carries any longer goes: those that went with it come again)
                    f.tags.add(_tag(place, kept_in, called, color))
    except (ValidationError, IntegrityError, DatabaseError) as e:
        for path in brought:
            path.unlink(missing_ok=True)
        raise ValueError(' '.join(e.messages) if isinstance(e, ValidationError) else 'It could not be saved.') from None
    except BaseException:
        for path in brought:
            path.unlink(missing_ok=True)
        raise
    f.refresh_from_db()
    return f, row.get('filename') or name, made
