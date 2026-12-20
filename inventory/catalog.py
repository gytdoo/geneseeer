"""The catalog as a file: every model with its picture, to carry between copies of Geneseeer or to start a new one.

The models themselves live in the database, with their pictures in the data folder, and are changed there (on
Inventory and on each model's page). Nothing about them is inside the program. A catalog file is how a set of
models travels: a zip holding catalog.json (a list of models: uid, key, maker, name, kind, notes, links, what each
takes, and the name of its picture) and the pictures.

Bringing one in only ever adds. A model that is not here is added, under the uid it has in the file, so that a file
from the same place finds it again by that, however it has been renamed since. One that is already here (by its uid,
else by its name) keeps what it has and gains what it lacks: a picture, notes, links, the supplies it takes. So a file
can be brought in twice, or a newer one on top of an older, and nothing typed here is lost.

It takes the database for a moment only. The file is read and checked, and each picture it brings is made into the
one form pictures are kept in (pictures.py), in a folder of its own under uploads/, before the database is taken:
that is most of the time an import takes (some 10 ms a picture: minutes, for a catalog of thousands), and nobody else's
save waits on it. So is everything it adds worked out, each model a row as the database keeps it (_plan); then those
are written at once (_write: a catalog of 250,000 models in some 4 seconds), and worked out again first, should the
catalog have changed meanwhile. A file is read a piece at a time, and held in about as much memory as its list takes.

What this version saves as a catalog file (save_to), it imports: one that would be larger than an import takes is
not saved.
"""
import codecs
import io
import json
import os
import re
import secrets
import shutil
import tempfile
import time
import uuid
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath

from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import connection, transaction
from django.db.models.constants import OnConflict
from django.utils import timezone
from PIL import Image

from config import hosting

from . import pictures
from .models import Item, KeptIn, Product, kept_lines, plain
from .pages import batches, count, decoder

LIST = 'catalog.json'
MOST_LIST = 512 * 1024 * 1024       # bytes: the most the list may be once unpacked: MOST_MODELS of some 2 KB each, twice what a catalog's take (some 970 bytes a model, links mostly). A file is made to be passed on, so one from elsewhere is not taken on trust past it.
MOST_ENTRY = 1024 * 1024            # bytes: the most one model of it may take (one with 100 links of the longest takes some 60 KB)
MOST_PICTURE = 20 * 1024 * 1024     # bytes: the most one picture may be once unpacked
MOST_MODELS = 250_000               # in one file. What this version saves as a catalog file it imports: one that would be more than these is not saved (save_to)
PIXELS = 16_000_000                 # the most a picture may have: each is kept at 640 pixels, and a file of huge ones would keep the server busy for hours
# What the pictures a file brings may come to in all, in pixels, to be made into the one form: so many, and so many more
# for each picture (an export's are 640 pixels a side at the most: some 400,000 pixels each, so that an export always
# comes in, and a file put together otherwise costs little more). More is refused before any is made.
WORK = (4_000_000_000, 500_000)
MOST_LISTED = 100                   # of a model's links, and of its supplies, taken from a file (the rest are left, and the import says so): more than any has, so that a file of models with thousands each is not held in memory
_SPACE = re.compile(r'[ \t\n\r]*')


class NotOne(ValueError):
    """What makes a file no catalog file."""


def too_large():
    return ValueError(f'The list of models in this catalog file is larger than {MOST_LIST // 2 ** 20} MB once unpacked, which is more than can be imported.')


def relink(products):
    """After the catalog has gained these models, or they were renamed: tie to each the cart and carried lines that were
    typed under exactly its name before it was listed (as Product.match reads a name: its label, or its name alone where
    no other model has that name). Only an exact name: nobody is looking, and "Chargers" is not whichever one model
    happens to have that word in its name. (The lines with no model are read once, two columns of them; the catalog
    not at all.)"""
    by_key = {p.key: p for p in products}
    if not by_key:
        return
    lines = [(pk, plain(name)) for pk, name in Item.objects.filter(product=None).values_list('pk', 'name')]
    # (Of the names typed that are none of these models' whole names, those that are one's name alone: asked of the
    # catalog for those names only, a few hundred at a time, however many models there are.)
    typed = {name for _, name in lines} - by_key.keys()
    named = {p.name_key: p for p in products if p.name_key in typed}
    alone = {}
    for some in batches(named):
        many = Counter(Product.objects.filter(name_key__in=some).values_list('name_key', flat=True))
        whole = set(Product.objects.filter(key__in=some).values_list('key', flat=True))
        alone.update({name: named[name] for name in some if many[name] == 1 and name not in whole})
    tied = {}
    for pk, name in lines:
        found = by_key.get(name) or alone.get(name)
        if found:
            tied.setdefault(found.pk, []).append(pk)
    for product, pks in tied.items():
        for some in batches(pks):
            Item.objects.filter(pk__in=some).update(product=product)


def save_to(out):
    """Write every model here, with its picture, to an open file as a catalog file: what this version imports, and so
    none it would refuse (ValueError, saying why, where the catalog is more than a file holds: MOST_MODELS, MOST_LIST,
    MOST_ENTRY). The list is written a model at a time as it is read, beside the pictures: in a file on disk until the
    pictures are in (a zip is written a file at a time), then after them."""
    many = Product.objects.count()
    if many > MOST_MODELS:
        raise ValueError(f'This catalog has {many:,} models, more than a catalog file holds ({MOST_MODELS:,}): it cannot be saved as one.')
    with tempfile.TemporaryFile(dir=hosting.uploads()) as listed, zipfile.ZipFile(out, 'w') as z:
        size, ahead = 2, b''
        listed.write(b'[')
        for p in Product.objects.prefetch_related('supplies').iterator(chunk_size=2000):
            supplies = list(p.supplies.all())
            entry = {'uid': str(p.uid), 'key': p.key, 'maker': p.maker, 'name': p.name, 'kind': p.kind, 'notes': p.notes, 'links': p.links,
                     'supplies': [s.label for s in supplies], 'supply_uids': [str(s.uid) for s in supplies]}
            if p.picture:
                try:
                    with p.picture.open('rb') as f:
                        entry['picture'] = PurePosixPath(p.picture.name).name
                        z.writestr(f'pictures/{entry["picture"]}', f.read())           # as it is: a picture does not shrink
                except OSError:
                    entry.pop('picture', None)              # the file has gone: the model travels without it
            text = json.dumps(entry, separators=(',', ':')).encode()           # (as small as it is written)
            if len(text) > MOST_ENTRY:
                raise ValueError(f'{p.label} takes more than {MOST_ENTRY // 2 ** 20} MB in a catalog file (it has {len(p.links):,} link{"" if len(p.links) == 1 else "s"} and '
                                 f'{len(supplies):,} suppl{"y" if len(supplies) == 1 else "ies"}), more than a model of one may: take some of its links off, then save the catalog again.')
            size += len(ahead) + len(text)
            if size > MOST_LIST:
                raise ValueError(f'This catalog comes to more than {MOST_LIST // 2 ** 20:,} MB of models, more than a catalog file holds: it cannot be saved as one.')
            listed.write(ahead + text)
            ahead = b','
        listed.write(b']')
        listed.seek(0)
        info = zipfile.ZipInfo(LIST, date_time=time.localtime()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        with z.open(info, 'w', force_zip64=True) as member:
            shutil.copyfileobj(listed, member, 1 << 20)


def save_list_to(listed, pictures, out):
    """Write a models list as a backup keeps it (backup_contents.models_list: each entry as save_to writes it, with the
    name its picture was kept under, 'kept_as') to an open file as a catalog file, with the pictures in the folder given
    (the backup's media/). A picture it does not have, the model travels without."""
    with zipfile.ZipFile(out, 'w') as z:
        entries = []
        for entry in listed if isinstance(listed, list) else []:
            if not isinstance(entry, dict):
                continue
            entry = dict(entry)
            kept = PurePosixPath(str(entry.pop('kept_as', None) or ''))
            if entry.get('picture'):
                # (a model's picture, by the name it is kept under among the backup's pictures, and nothing else: no other
                # folder, no way out of the backup, no link to something outside it. An uploaded backup's list is anyone's.)
                source = Path(pictures, *kept.parts)
                if (len(kept.parts) == 2 and kept.parts[0] == 'models' and kept.name == entry['picture'] and kept.name not in ('.', '..')
                        and source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(Path(pictures).resolve())):
                    z.write(source, f'pictures/{entry["picture"]}')
                else:
                    entry.pop('picture')
            entries.append(entry)
        info = zipfile.ZipInfo(LIST, date_time=time.localtime()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, json.dumps(entries, separators=(',', ':')))


def bring_in(file, told=None):
    """Add the models in a catalog file (open, or its path) to those here. Returns (how many were new, how many
    already here gained something); told (a list), where it is given, has what more is to be said of it (links and
    supplies left out: _read). ValueError, saying why, and nothing changed, if it is not a catalog file or something
    in it cannot be kept."""
    not_one = ValueError('This is not a catalog file (a .zip containing catalog.json and pictures).')
    try:
        z = zipfile.ZipFile(file)
    except (zipfile.BadZipFile, OSError):
        raise not_one
    with z:
        try:
            sizes = {info.filename: info.file_size for info in z.infolist()}
        except (zipfile.BadZipFile, OSError):
            raise not_one
        if LIST not in sizes:
            raise not_one
        if sizes[LIST] > MOST_LIST:
            raise too_large()
        folder = hosting.uploads() / f'catalog-{secrets.token_hex(8)}'
        try:
            try:
                with z.open(LIST) as listed:
                    wanted = _read(entries(listed), told)
            except (NotOne, UnicodeDecodeError, zipfile.BadZipFile, OSError, EOFError, RecursionError):
                raise not_one
            made = _make_pictures(wanted, z, sizes, folder)           # (before the database is taken: see above)
            placed = {}
            with pictures.only_if_saved():
                plan = _plan(wanted, made, placed)                       # (so are the rows worked out)
                with transaction.atomic():
                    if plan.version != Product.version():                # (the catalog changed meanwhile: worked out again, now that nobody else can change it)
                        plan = _plan(wanted, made, placed)
                    done = _write(plan)
                for name in set(placed.values()) - plan.pictures:       # (put in place for a model that by then had a picture of its own)
                    default_storage.delete(name)
            return done
        except ValidationError as e:
            raise ValueError(f'This catalog file could not be imported. {" ".join(e.messages)}')
        except (zipfile.BadZipFile, OSError):
            raise not_one
        finally:
            shutil.rmtree(folder, ignore_errors=True)


def entries(listed):
    """The models a catalog file lists, one at a time, as its list is read a piece at a time: read whole, a list takes
    some twenty times its size in memory, and a small file can unpack to a large one. Each is an object with a name, of
    at most MOST_ENTRY bytes; NotOne where the list is not one of those, and ValueError, saying so, where it is larger
    than can be imported (however large its file says it is)."""
    decode, parse = codecs.getincrementaldecoder('utf-8-sig')().decode, decoder().raw_decode          # (a mark at its start, as some editors write, is no part of it)
    text, at, read, ended, count = '', 0, 0, False, 0

    def more():
        nonlocal text, at, read, ended
        piece = listed.read(1 << 16)
        read += len(piece)
        if read > MOST_LIST:
            raise too_large()
        text, at, ended = text[at:] + decode(piece, final=not piece), 0, not piece

    def ahead():
        """What comes next that is not a space ('' at the end), read as far as need be."""
        nonlocal at
        while True:
            at = _SPACE.match(text, at).end()
            if at < len(text) or ended:
                return text[at:at + 1]
            more()
    if ahead() != '[':
        raise NotOne
    at += 1
    if ahead() == ']':
        at += 1
    else:
        while True:
            while True:
                try:
                    entry, at = parse(text, at)
                    break
                except json.JSONDecodeError:            # (cut off where the piece read so far ends: read on)
                    if ended or len(text) - at > MOST_ENTRY:
                        raise NotOne
                    more()
                except ValueError:                      # (a number out of all reason: decoder)
                    raise NotOne
            if not isinstance(entry, dict) or not isinstance(entry.get('name'), str):
                raise NotOne
            count += 1
            if count > MOST_MODELS:
                raise ValueError(f'This catalog file lists more than {MOST_MODELS:,} models, the most that can be imported from one file.')
            yield entry
            follows = ahead()
            at += 1
            if follows == ']':
                break
            if follows != ',':
                raise NotOne
            ahead()
    if ahead():                         # (nothing after the list)
        raise NotOne


def _uid(said):
    try:
        return str(uuid.UUID(str(said))) if said else ''
    except ValueError:              # (not a uid: one written by hand)
        return ''


def _whole(value):
    """What a file gives, each text in it as one that can be kept: half of a character pair standing alone (JSON's
    "\\ud800"), which no text can be written with, becomes the character for one that could not be read."""
    if isinstance(value, str):
        return value.encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')
    if isinstance(value, list):
        return [_whole(v) for v in value]
    if isinstance(value, dict):
        return {_whole(k): _whole(v) for k, v in value.items()}
    return value


def _as_text(links):
    """A model's links as the database is given them by an import: JSON, as small as it is written, each letter as it is
    (none larger than the file had it: see _read)."""
    return json.dumps(links, separators=(',', ':'), ensure_ascii=False)


class Entry:
    """A model of a catalog file, as it is taken (_read): each word cut to the length it is kept at, its links as the
    database is given them (_as_text), and the rest as the file gives them. Small: a file may list a quarter of a million,
    and none takes more than the file gave it, so a list of MOST_LIST is held in about as much."""
    __slots__ = ('maker', 'name', 'kind', 'notes', 'links', 'uid', 'key', 'label_key', 'picture', 'supplies', 'supply_uids')

    @property
    def label(self):
        return f'{self.maker} {self.name}'.strip()


def _read(entries, told=None):
    """The file's entries as they are taken (Entry): each name cut to the length it is kept at, its links as they are kept
    (refused, with the file, if one is no web address), its uid if it has one, and its key, by which it is found here
    if not by its uid. An entry whose name has no letter or digit in it is passed over. Of a model's links and of its
    supplies, the first MOST_LISTED are taken; told (a list), where it is given, says of which models more were left."""
    text = lambda entry, key, most: ' '.join(str(entry.get(key) or '').split())[:most]
    listed = lambda entry, key: tuple(x[:200] for x in entry[key][:MOST_LISTED] if isinstance(x, str)) if isinstance(entry.get(key), list) else ()
    longer = lambda entry, key: isinstance(entry.get(key), list) and len(entry[key]) > MOST_LISTED
    out, uids, cut = [], {}, {'links': [], 'supplies': []}
    for entry in entries:
        entry = _whole(entry)
        maker, name = text(entry, 'maker', 40), text(entry, 'name', 100)
        label = f'{maker} {name}'.strip()
        label_key = plain(label)
        if not label_key:
            continue
        uid = _uid(entry.get('uid'))
        if uid and uids.setdefault(uid, (label_key, label))[0] != label_key:          # (an ID is one model's: given to two, which is meant is not known)
            raise ValidationError(f'It gives two models one ID: "{uids[uid][1]}" and "{label}". It is damaged, or was put together by hand: give each model its own ID, or none.')
        key = entry.get('key')
        picture = PurePosixPath(str(entry.get('picture') or '')[:500]).name
        kept = Entry()
        kept.maker, kept.name, kept.kind, kept.notes = maker, name, text(entry, 'kind', 40), kept_lines(entry.get('notes'))[:200].rstrip()          # (on the lines they were typed on)
        kept.links = _as_text(Product.kept_links(entry['links'][:MOST_LISTED] if isinstance(entry.get('links'), list) else []))
        kept.uid, kept.label_key = uid, label_key
        kept.key = label_key if key == label_key else plain(str(key or '')[:300])          # (an export's is its name's, as it is kept: read as it stands)
        kept.picture = f'pictures/{picture}' if picture else ''
        kept.supplies, kept.supply_uids = listed(entry, 'supplies'), tuple(_uid(u) for u in listed(entry, 'supply_uids'))
        if longer(entry, 'links'):
            cut['links'].append(label)
        if longer(entry, 'supplies') or longer(entry, 'supply_uids'):
            cut['supplies'].append(label)
        out.append(kept)
    for what, labels in cut.items():
        if labels and told is not None:
            told.append(f'{count(len(labels), "model")} in the file {"has" if len(labels) == 1 else "have"} more than {MOST_LISTED} {what}: only the first {MOST_LISTED} of each are read from a file '
                        f'({", ".join(labels[:3])}{f" and {len(labels) - 3:,} more" if len(labels) > 3 else ""}).')
    return out


def _finder():
    """Which model here each entry is, if any: by its uid, else by the key it gives, else by its own name's key. The
    catalog is read for it once, two columns of it; the models the import adds are put in as they are worked out (add:
    _New), so that a model the file lists twice is added once."""
    by_uid, by_key = {}, {}
    for pk, uid, key in Product.objects.values_list('pk', 'uid', 'key'):
        by_uid[str(uid)], by_key[key] = pk, pk

    def find(entry):
        return by_uid.get(entry.uid) or by_key.get(entry.key) or by_key.get(entry.label_key)

    def add(new):
        by_uid[new.uid], by_key[new.key] = new, new
    find.add, find.by_uid, find.by_key = add, by_uid, by_key
    return find


def _make_pictures(wanted, z, sizes, folder):
    """The pictures the import will keep, each made into the one form pictures are kept in, and written into folder:
    {an entry's place in wanted: the file there}. Only those wanted are made: a new model's, and one for a model here
    with none; and each picture of the file once, however many models it is given to (each has a copy of its own). A
    picture the file names that it does not have is passed over (the model comes without it, as an export leaves out a
    picture that has gone). Every picture is looked at before any is made: one that is too large, or no picture at all,
    refuses the whole file there and then, saying which model's it is and why, and so do pictures that would come to
    more work in all than a catalog's (WORK)."""
    folder.mkdir(mode=0o700)
    find, pictured = _finder(), set(Product.objects.exclude(picture='').values_list('pk', flat=True))
    given, needed = set(), {}           # needed: each picture of the file that is wanted, and the entries that take it
    for n, entry in enumerate(wanted):
        if not entry.picture or sizes.get(entry.picture) is None:
            continue
        here = find(entry)
        whose = here if here else ('new', entry.label_key)
        if here in pictured or whose in given:
            continue
        given.add(whose)
        needed.setdefault(entry.picture, []).append(n)
    work = 0
    for picture, takers in needed.items():
        label = wanted[takers[0]].label
        if sizes[picture] > MOST_PICTURE:
            raise ValidationError(f'The picture for {label} is larger than {MOST_PICTURE // 2 ** 20} MB.')
        try:
            with z.open(picture) as data, Image.open(data, formats=pictures.FORMATS) as image:          # (its size, from what begins the file)
                pixels = image.width * image.height
        except Image.DecompressionBombError:
            pixels = PIXELS + 1
        except Exception:                   # (not a picture: said as pictures.py says it)
            raise ValidationError(f'The picture for {label}: {pictures.NOT_ONE}')
        if pixels > PIXELS:
            raise ValidationError(f'The picture for {label} has more than {PIXELS // 1_000_000} megapixels. Each is kept at 640 pixels: '
                                  'save smaller copies in the file, then import it again.')
        work += pixels
    if work > WORK[0] + WORK[1] * len(needed):
        raise ValidationError(f'Its {len(needed):,} pictures come to {work // 1_000_000:,} megapixels, more than a catalog\'s. Each is kept at 640 pixels: '
                              'save smaller copies in the file, then import it again.')
    made = {}
    for picture, takers in needed.items():
        first = folder / f'{takers[0]}.webp'
        try:
            first.write_bytes(pictures.standard(io.BytesIO(z.read(picture)), Product._meta.get_field('picture').most))
        except ValidationError as e:
            raise ValidationError(f'The picture for {wanted[takers[0]].label}: {" ".join(e.messages)}')
        made[takers[0]] = first
        for n in takers[1:]:                # (the same picture for another model: a copy, made in no time)
            made[n] = folder / f'{n}.webp'
            try:
                os.link(first, made[n])
            except OSError:
                shutil.copyfile(first, made[n])
    return made


def left_behind(older=24 * 3600):
    """The folders an import that was cut short (the server stopped in the middle of one) left in uploads/, deleted a
    day on, in the daily upkeep (cli.upkeep_forever). Returns how many."""
    gone = 0
    for folder in hosting.uploads().glob('catalog-*'):
        try:
            if folder.is_dir() and not folder.is_symlink() and time.time() - folder.stat().st_mtime > older:
                shutil.rmtree(folder)
                gone += 1
        except OSError:                     # (gone already, or not ours to delete: tried again tomorrow)
            pass
    return gone


def _put_in_place(made, entry):
    """A picture made for an entry, moved to where a model's picture is kept, under a name no other has (KeptIn); a save
    that is refused deletes it again (pictures.only_if_saved)."""
    while True:
        name = KeptIn('models')(None, f'{PurePosixPath(entry.picture).stem}.webp')
        if not default_storage.exists(name):
            break
    path = default_storage.path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        os.replace(made, path)
    except OSError:                         # (uploads/ on another disk than media/: copied across)
        shutil.move(made, path)
    pictures.written(default_storage, name)
    return name


class _New:
    """A model the file adds, as it will be written: what it is given (more of it, where the file lists it twice), and
    its number, once it is (_write)."""
    __slots__ = ('entry', 'uid', 'key', 'name_key', 'notes', 'links', 'picture', 'pk')


class _Plan:
    """What a file adds and gives, worked out (_plan): the rows of the models it adds (new, rows), the changes to those
    here (updates), what each takes (takes), the pictures it puts in place, and the catalog's mark it was worked out at."""
    __slots__ = ('version', 'new', 'rows', 'columns', 'updates', 'takes', 'pictures')


def _plan(wanted, made, placed):
    """What the file adds and what it gives the models here, worked out from the catalog as it stands: the models it
    adds, each a row as the database keeps it, ready to be written; what those here gain (a picture, notes, links: a
    model here keeps what it has, and gains what it lacks); and what each takes. It reads, and changes nothing but
    where the pictures it adds are (placed: by entry, so that one worked out again puts none in place twice). Done
    before the database is taken, it takes seconds for a catalog of a quarter of a million: then the writing only
    (_write), in moments."""
    plan = _Plan()
    plan.version, find, now = Product.version(), _finder(), timezone.now()
    place = lambda n, entry: placed[n] if n in placed else placed.setdefault(n, _put_in_place(made[n], entry))
    plan.new, theirs = [], {}               # theirs: the lines of the file of each model here, by its number
    for n, entry in enumerate(wanted):
        at = find(entry)
        if at is None:
            new = _New()
            new.entry, new.key, new.name_key, new.notes, new.links, new.pk = entry, entry.label_key, plain(entry.name), entry.notes, entry.links, None
            new.uid = entry.uid if entry.uid and entry.uid not in find.by_uid else str(uuid.uuid4())        # (its own uid, which it is found by wherever the file goes)
            new.picture = place(n, entry) if n in made else ''
            find.add(new)
            plan.new.append(new)
        elif isinstance(at, _New):               # (listed again: what this line adds to it)
            links = json.loads(at.links)
            known = {link.get('url') for link in links}
            at.notes = at.notes or entry.notes
            at.links = _as_text(links + [link for link in json.loads(entry.links) if link['url'] not in known])
            if not at.picture and n in made:
                at.picture = place(n, entry)
        else:
            theirs.setdefault(at, []).append(n)
    # What those here gain, a few hundred of them at a time, their links read as the text they are kept as (so that
    # a file of models all here already is not held twice over): a picture, notes, links; each keeps what it has.
    stamp = Product._meta.get_field('updated').get_db_prep_save(now, connection)
    table, q = Product._meta.db_table, connection.ops.quote_name
    plan.updates, plan.pictures = [], set()
    for some in batches(sorted(theirs)):
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT {q("id")}, {q("notes")}, {q("links")}, {q("picture")} FROM {q(table)} WHERE {q("id")} IN ({", ".join(["%s"] * len(some))})', some)
            rows = cursor.fetchall()
        for pk, notes, links, picture in rows:  # (one deleted since the catalog was read is not here: this plan is then worked out again, in turn)
            had, links, before = (notes, picture, links), None, 0
            for n in theirs[pk]:
                entry = wanted[n]
                notes = notes or entry.notes
                if entry.links != '[]':
                    if links is None:
                        links = json.loads(had[2] or '[]')
                        before = len(links)
                    known = {link.get('url') for link in links}
                    links += [link for link in json.loads(entry.links) if link['url'] not in known]
                if not picture and n in made:
                    picture = place(n, entry)
            if (notes, picture) != had[:2] or links is not None and len(links) != before:
                plan.updates.append((notes, _as_text(links) if links is not None else had[2], picture, stamp, pk))
                if picture:
                    plan.pictures.add(picture)
    # Each it adds as the database keeps it: Product's own columns, each made ready by its field as the ORM would (links: _as_text).
    fields = [f for f in Product._meta.concrete_fields if not f.primary_key]
    ready = {f.attname: f for f in fields}
    plan.columns = [f.column for f in fields]
    plan.rows = []
    # (Any other column, one a later version adds, as a save would write it for a model added now: its field's own
    # default, or what the field sets on adding, as auto_now_add does. What Product.save works out itself is worked out
    # above; test_models checks that what this writes is what a save writes.)
    blank = Product()
    rest = {f.attname: f.get_db_prep_save(f.pre_save(blank, True), connection) for f in fields}
    for new in plan.new:
        e = new.entry
        values = {'maker': e.maker, 'name': e.name, 'key': new.key, 'name_key': new.name_key, 'uid': ready['uid'].get_db_prep_save(uuid.UUID(new.uid), connection),
                  'kind': e.kind, 'notes': new.notes, 'picture': new.picture, 'links': new.links, 'added': stamp, 'updated': stamp}
        plan.rows.append([values[f.attname] if f.attname in values else rest[f.attname] for f in fields])
    plan.pictures |= {new.picture for new in plan.new if new.picture}
    # What each takes, once every model in the file is here: by its uid, else by its name.
    plan.takes = []
    for entry in wanted:
        if not entry.supplies:
            continue
        product, named = find(entry), [find.by_uid.get(u) if u else None for u in entry.supply_uids]
        for n, label in enumerate(entry.supplies):
            supply = (named[n] if n < len(named) else None) or find.by_key.get(plain(label))
            if product and supply and supply != product:
                plan.takes.append((product, supply))
    return plan


def _write(plan):
    """What a plan adds and gives, written: the rows it adds, the changes it makes, and what each takes, each a few
    statements of many rows; then the lines of what carts and people hold that were typed under a model's name before
    it was listed are tied to it (relink). In the one transaction an import holds the database in (bring_in)."""
    table, q = Product._meta.db_table, connection.ops.quote_name
    through = Product.supplies.through._meta
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT MAX({q("id")}) FROM {q(table)}')
        before = cursor.fetchone()[0] or 0
        cursor.executemany(f'INSERT INTO {q(table)} ({", ".join(map(q, plan.columns))}) VALUES ({", ".join(["%s"] * len(plan.columns))})', plan.rows)
        cursor.execute(f'SELECT {q("key")}, {q("id")} FROM {q(table)} WHERE {q("id")} > %s', [before])           # (theirs: nobody else writes meanwhile)
        numbered = dict(cursor.fetchall())
        for new in plan.new:
            new.pk = numbered[new.key]
        cursor.executemany(f'UPDATE {q(table)} SET {q("notes")} = %s, {q("links")} = %s, {q("picture")} = %s, {q("updated")} = %s WHERE {q("id")} = %s', plan.updates)
        pk_of = lambda found: found.pk if isinstance(found, _New) else found
        cursor.executemany(f'{connection.ops.insert_statement(on_conflict=OnConflict.IGNORE)} {q(through.db_table)} '
                           f'({q(through.get_field("from_product").column)}, {q(through.get_field("to_product").column)}) VALUES (%s, %s)',
                           sorted({(pk_of(product), pk_of(supply)) for product, supply in plan.takes}))
    relink(plan.new)
    if plan.new or plan.updates:
        Product.changed()
    return len(plan.new), len(plan.updates)


