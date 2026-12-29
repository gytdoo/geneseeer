"""Data model.

Coordinates are in feet on a flat plane per floor: x grows to the right,
y grows upward. Room outlines are stored as a list of [x, y] corners.

Wiring is a chain of optional links, so it can be filled in as it is traced:

    Device -> Drop (wall jack + its in-wall run to a panel port)
           -> SwitchPort (what the panel port is patched to)

A device can also point straight at a SwitchPort (gear in the closet, or a
run whose jack/panel has not been traced yet). That chain is its place on the
network. Whatever else is plugged into it (a phone line, HDMI to a projector)
is a Cable of its own, of some kind, to another device or to a wall jack of
that kind.
"""
import ipaddress
import re
import unicodedata
import uuid
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation, ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.validators import FileExtensionValidator, RegexValidator
from django.db import models
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete
from django.dispatch import receiver
from django.utils.crypto import get_random_string
from django.utils.deconstruct import deconstructible
from django.utils.text import get_valid_filename

from config import hosting

from . import cables, geometry, pictures
from .pictures import PictureField, is_one

UNKNOWN_PORT = 'n/a'       # the one port name that means "on this switch, port not identified yet"


_RUNS = re.compile(r'[0-9]+|[^0-9]+')          # (the ten digits only: "²" is a digit to some, and no number)


def folded(text):
    """Text as it is put in order: without its accents (NFKD, the marks left out), a letter of its own as its plain
    ones (PLAIN_LETTERS: ł with the l's) and in one case, so that Écureuil stands with the E's and aardvark before
    Zyzzyva."""
    return ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c)).casefold().translate(PLAIN_LETTERS)


@lru_cache(maxsize=32768)
def natural(text):
    """The one key every list is put in order of names by: port 2 before port 10, capitals with small letters, and an
    accented letter with its own (folded). (Kept once worked out: a list of thousands is put in order by the same few
    thousand names every time it is asked for.)"""
    return tuple((0, int(part), '') if part[0] in '0123456789' else (1, 0, folded(part)) for part in _RUNS.findall(str(text)))


def check_place(x, y):
    """Where something stands on a floor: two ordinary numbers of feet."""
    if not (geometry.is_path([[x, y]]) and geometry.in_reach([[x, y]])):
        raise ValidationError('A map position must be two numbers in feet, within 50,000 feet of the floor\'s origin.')


def check_route(route):
    if not geometry.is_path(route):
        raise ValidationError({'route': 'A cable route is a list of [x, y] points.'})
    if len(route) > geometry.MOST_POINTS or not geometry.in_reach(route):
        raise ValidationError({'route': f'A cable route can have up to {geometry.MOST_POINTS} points, within {geometry.FAR:,} feet of the floor\'s origin.'})


@deconstructible
class KeptIn:
    """Where an uploaded picture is kept: in its folder under media/, under its own name with a few letters added
    that no other has. No two pictures ever share an address, so a picture seen at an address is always that
    picture: browsers can keep it, and a backup can keep each one once."""
    def __init__(self, folder):
        self.folder = folder

    def __call__(self, instance, filename):
        stem, _, ending = get_valid_filename(Path(filename).name).rpartition('.')
        stem = re.sub(r'-[a-z0-9]{7}$', '', stem)           # (a picture that has been here before leaves its old letters behind)
        return f'{self.folder}/{(stem or "picture")[:60]}-{get_random_string(7, "abcdefghijkmnpqrstuvwxyz23456789")}.{ending.lower()}'


def reference_photo():
    """A photo of the real thing, for reference: a room, a device or a wall jack as it looks where it is."""
    return PictureField(upload_to=KeptIn('photos'), blank=True, most=1600, validators=PICTURES)


PICTURES = [FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), is_one]      # what may be uploaded: pictures only; no SVG or HTML


class Building(models.Model):
    name = models.CharField(max_length=100, unique=True)
    notes = models.TextField(blank=True)
    # A hidden building, and everything in it, is shown only to the admins and to the logins whose permissions have
    # Hidden buildings (Role.hidden_buildings): see inventory/access.py.
    hidden = models.BooleanField(default=False, help_text='Shown only to admins and to the logins given Hidden buildings.')
    # Who manages its files (its directory in Downloads, besides the admins): people, each through their email login,
    # and local accounts. Set by an admin on the building's directory.
    managers = models.ManyToManyField('Person', blank=True, related_name='manages', help_text='People who manage its files, through their email logins.')
    manager_accounts = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='manages', help_text='Local accounts that manage its files.')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @staticmethod
    def called(name, besides=None):
        """The building that already goes by this name, as names are told apart (same: in any capitalization, Unicode
        form or way of writing a letter), but for besides (one being renamed); None if there is none. A name that only
        looks like another's ("(Demo）", a full-width parenthesis) is that name: given to a second building, it would
        take the first one's address."""
        rows = Building.objects.exclude(pk=besides.pk) if besides is not None and besides.pk else Building.objects.all()
        key = same(tidy(name))          # (as it reads: one kept with a character that is not drawn is that name still)
        return next((b for b in rows.only('pk', 'name') if same(tidy(b.name)) == key), None)

    @staticmethod
    def taken_said(name, other):
        """Why a building may not be called this: another is (or is called what it would be taken for)."""
        if other.name.casefold() == str(name).casefold():
            return f'A building named "{name}" already exists.'
        return f'A building named "{other.name}" already exists, and "{name}" would be taken for it.'

    def clean(self):
        # (Asked of a name being given: to a building made, or renamed. One that keeps its name, or one put back from its
        # own map file under the name it had (replacing: that name), is not refused for a namesake that stands
        # already.)
        if (self.pk is not None and Building.objects.filter(pk=self.pk, name=self.name).exists()) or getattr(self, 'replacing', None) == self.name:
            return
        typed, self.name = self.name, tidy(self.name)
        if typed and not self.name:     # (nothing of what was typed is drawn)
            raise ValidationError({'name': 'Enter a name for the building.'})
        other = Building.called(self.name, besides=self)
        if other is not None:           # (said of the name: Django's own check of a name already taken says nothing besides)
            raise ValidationError({'name': Building.taken_said(self.name, other)})

    @staticmethod
    def with_several_floors():
        """The ids of buildings with more than one floor: the only ones where a floor's name is worth saying."""
        return set(Building.objects.annotate(n=models.Count('floors')).filter(n__gt=1).values_list('pk', flat=True))


class Floor(models.Model):
    building = models.ForeignKey(Building, on_delete=models.CASCADE, related_name='floors')
    name = models.CharField(max_length=50, default='Ground floor')
    level = models.IntegerField(default=1, help_text='1 = ground floor; used for ordering.')
    underlay = PictureField(
        upload_to=KeptIn('underlays'), blank=True, most=4000,
        validators=PICTURES,
        help_text='Optional image (photo, scan, schematic) shown faintly under the map for tracing.')
    underlay_width = models.FloatField(default=300, help_text='How wide the underlay image is, in feet.')
    underlay_x = models.FloatField(default=0, help_text='Left edge of the underlay, in feet.')
    underlay_y = models.FloatField(default=0, help_text='Bottom edge of the underlay, in feet.')

    class Meta:
        ordering = ['building__name', 'level']
        unique_together = [('building', 'name')]

    def __str__(self):
        """Most buildings have one floor and are simply called by their name; only a building with several says which."""
        return f'{self.building.name} – {self.name}' if self.building.floors.count() > 1 else self.building.name

    def clean(self):
        typed, self.name = self.name, tidy(self.name)
        if typed and not self.name:     # (nothing of what was typed is drawn)
            raise ValidationError({'name': 'Enter a name for the floor.'})
        if self.building_id and Floor.objects.filter(building_id=self.building_id, name=self.name).exclude(pk=self.pk).exists():       # (said of the name, in its own words: Django's check of it then says nothing besides)
            raise ValidationError({'name': f'{self.building.name} already has a floor named "{self.name}".'})

    def room_at(self, x, y, rooms=None):
        """The room whose outline contains the point, if any. (Rooms do not overlap, so there is at most one.)"""
        return next((r for r in (self.rooms.all() if rooms is None else rooms) if r.contains(x, y)), None)

    def settle(self):
        """After a room's outline changes: put each device and wall jack on the floor in the room it now stands
        in. The rooms are read once and only what changed rooms is written. A room's outline is tried only on what
        stands within its bounds (nothing outside them is in it): every outline tried on every device and jack of a large
        floor was most of what each move on the map cost to work out."""
        rooms = [(room, *geometry.bounds(room.points)) for room in self.rooms.all() if room.points]
        for things in (self.devices, self.drops.exclude(x=None)):
            moved = {}
            for pk, x, y, was in things.values_list('pk', 'x', 'y', 'room_id'):
                now = next((room.pk for room, x0, y0, x1, y1 in rooms if x0 <= x <= x1 and y0 <= y <= y1 and room.contains(x, y)), None)
                if now != was:
                    moved.setdefault(now, []).append(pk)
            for room_id, pks in moved.items():
                things.model.objects.filter(pk__in=pks).update(room_id=room_id)


A_COLOR = RegexValidator(r'^#[0-9a-fA-F]{6}$', 'A color looks like #1f6feb.')


class RoomType(models.Model):
    """A kind of room: what it is called, the color it is filled with on the map, and what it is to the map. Most
    are rooms like any other. A hallway is where cables are run along the ceiling, and stands open to the halls
    and entrances it meets (a camera sees from one into the next); an entrance likewise; somewhere outdoors is
    crossed by no cable. The list is each copy's own, changed in Settings: a school's are not a restaurant's.

    A room knows its type by a short key that never changes, so a type can be renamed without touching a room,
    and a map file carried to another copy brings the types its rooms are of."""
    ROLES = [('', 'Room'), ('hallway', 'Hallway'), ('exit', 'Entrance or exit'), ('outdoor', 'Outdoor area')]
    key = models.SlugField(max_length=20, unique=True)
    name = models.CharField(max_length=40, unique=True)
    color = models.CharField(max_length=7, default='#d6d9de', validators=[A_COLOR])
    role = models.CharField('role', max_length=10, choices=ROLES, blank=True, default='')

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.name

    @classmethod
    def known(cls):
        """Every type by its key, in the order they are listed. (One question of the database: whoever wants it
        for many rooms asks once.)"""
        return {t.key: t for t in cls.objects.all()}

    def clean(self):
        typed, self.name = self.name, tidy(self.name)
        if typed and not self.name:     # (nothing of what was typed is drawn)
            raise ValidationError({'name': 'Enter a name for the room type.'})

    def save(self, *args, **kwargs):
        if not self.key:                        # a new one: a key made from its name, with a number if that is taken
            base = re.sub(r'[^a-z0-9]+', '-', self.name.lower()).strip('-')[:16] or 'type'
            taken = set(RoomType.objects.values_list('key', flat=True))
            self.key = next(key for key in [base] + [f'{base}-{n}' for n in range(2, 1000)] if key not in taken)
        super().save(*args, **kwargs)


class Room(models.Model):
    updated = models.DateTimeField(auto_now=True)       # when it was last saved by hand: see pages.check_seen
    FIELDS = ['number', 'name', 'kind', 'points', 'measured', 'open', 'notes']         # what the map's form and a map file set as they stand
    floor = models.ForeignKey(Floor, on_delete=models.CASCADE, related_name='rooms')
    number = models.CharField(max_length=20, blank=True)
    name = models.CharField(max_length=100, blank=True)
    kind = models.CharField(max_length=20, blank=True, default='')      # the key of its RoomType
    points = models.JSONField(default=list, help_text='Outline corners as [[x, y], ...] in feet.')
    measured = models.BooleanField(
        default=False, help_text='Checked once the size on the map is a real measurement, not a guess.')
    # An open area: a kitchen's stations, a dining room, a commons. Where it meets a hallway, an entrance or
    # another open area there is no wall, and a camera sees across; every other side of it is a wall still, so
    # the building's own outline holds. (What a room behaves as otherwise is its type's: RoomType.role.)
    open = models.BooleanField(default=False, help_text='No walls where it meets a hallway, an entrance or another open area.')
    notes = models.TextField(blank=True)
    photo = reference_photo()

    class Meta:
        ordering = ['floor', 'number', 'name']

    def __str__(self):
        return self.label or f'Room #{self.pk}'

    @staticmethod
    def label_of(number, name):
        """What a room is called, from its number and its name: "22 – Lab", or whichever of the two it has."""
        return f'{number} – {name}' if number and name else number or name or ''

    @property
    def label(self):
        return self.label_of(self.number, self.name)

    def clean(self):
        # Its number and its name as they are kept (tidy), their spaces made one and none round them, as a device's name
        # is: a space typed after one on the map would make a name People's room boxes offer, and never have sent back so.
        self.number, self.name = tidy(self.number), tidy(self.name)
        types = RoomType.known()
        if self.kind not in types:                      # a room nobody gave a type, or whose type has gone: the first there is
            self.kind = next(iter(types), '')           # (a type that was asked for and is not there is refused where it is asked: map_page.check_kind)
        pts = self.points
        if not geometry.is_path(pts) or len(pts) < 3:
            raise ValidationError({'points': 'A room outline needs at least three [x, y] corners.'})
        if len(pts) > geometry.MOST_CORNERS:
            raise ValidationError({'points': f'A room outline can have up to {geometry.MOST_CORNERS} corners.'})
        if not geometry.in_reach(pts):
            raise ValidationError({'points': 'A room must be within 50,000 feet of the floor\'s origin.'})
        if self.area() < 0.01 or geometry.crosses_itself(pts):
            raise ValidationError({'points': 'This outline has no area: its corners are in a line or its edges cross.'})

    def contains(self, x, y):
        return geometry.inside(self.points, x, y)

    def check_no_overlap(self):
        for other in self.floor.rooms.exclude(pk=self.pk):
            if geometry.overlap(self.points, other.points):
                raise ValidationError(f'This would overlap "{other}". Rooms can share walls but cannot overlap.')

    def area(self):
        return geometry.area(self.points)


# The letters that are no accented letter, by the plain ones an address is written with (an accent comes off by itself).
PLAIN_LETTERS = str.maketrans({'ł': 'l', 'ø': 'o', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'æ': 'ae', 'œ': 'oe', 'ı': 'i', 'ħ': 'h', 'ŧ': 't', 'ŋ': 'n', 'ĸ': 'k'})


def letters(text):
    """The letters of a name as an email address has them: small and plain. An accent is taken off (José is jose, typed
    as one character or as a letter and its accent alike), a letter of its own is written in plain ones (ł: l, ø: o,
    ß: ss, æ: ae), and what has none is left out (a letter of another script, a digit, a hyphen)."""
    plain = unicodedata.normalize('NFKD', text).casefold().translate(PLAIN_LETTERS)
    return ''.join(c for c in plain if c.isascii() and c.isalpha())


def usual_email(first_name, last_name, domain):
    """bbob@domain for Big Bob: the first letter of the first name, then the whole last name, in plain letters
    (letters); '' where a name or the domain is missing, or a name has no letter an address is written with (one in
    another script): nobody is given a guess."""
    first, last = letters(first_name), letters(last_name)
    return f'{first[0]}{last}@{domain}' if first and last and domain else ''


class Person(models.Model):
    """Someone who works in the building: where they are based, how to reach them, what gear they carry."""
    first_name = models.CharField(max_length=60, blank=True)
    last_name = models.CharField(max_length=60)
    role = models.CharField(max_length=100, blank=True, help_text='What they do, e.g. "5th grade" or "IC".')
    email = models.EmailField(blank=True, help_text='Leave empty to use the usual pattern (first initial, last name).')
    phone = models.CharField(max_length=40, blank=True, help_text='A number or an extension, as it is dialed here.')
    # The one building they are based in (None: no building), and their rooms there, one or more (a classroom and an
    # office): every room of theirs is in it. Based elsewhere, they let go of their rooms here (people.move); a room of
    # another building is never given them (rooms_in_their_building).
    building = models.ForeignKey(Building, null=True, blank=True, on_delete=models.SET_NULL, related_name='people')
    rooms = models.ManyToManyField('Room', related_name='people', blank=True)
    photo = PictureField(upload_to=KeptIn('people'), blank=True, most=480, validators=PICTURES)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['last_name', 'first_name']

    def __str__(self):
        return f'{self.name} ({self.role})' if self.role else self.name

    @property
    def name(self):
        return f'{self.first_name} {self.last_name}'.strip()

    @property
    def initials(self):
        return ((self.first_name[:1] + self.last_name[:1]) or '?').upper()

    def usual_email(self, domain, shared=()):
        """bbob@domain for Big Bob: the first letter of the first name, then the whole last name. With shared
        (people.shared): '' if that is an address two people would both be given, which is offered to neither, unless
        it is theirs to keep (their email login holds it)."""
        usual = usual_email(self.first_name, self.last_name, domain)
        return shared.usual(self.pk, usual) if hasattr(shared, 'usual') else '' if usual in shared else usual

    def address(self, domain, shared=()):
        """Their address: the one typed in for them, or else the usual one for their name, unless that is one of
        the shared (people.shared): an address two people would both be given is not shown as either's."""
        return self.email or self.usual_email(domain, shared)

    def clean(self):
        typed, self.first_name, self.last_name = self.last_name, tidy(self.first_name), tidy(self.last_name)
        if typed and not self.last_name:            # (nothing of what was typed is drawn)
            raise ValidationError({'last_name': 'A last name is required.'})

    @staticmethod
    def split(name):
        """'Bob Bobson' -> ('Bob', 'Bobson'); a single word is a last name."""
        words = tidy(name).split()
        return (words[0], ' '.join(words[1:])) if len(words) > 1 else ('', ' '.join(words))


def size(text):
    """'8gb' and '8' become '8 GB', '1tb' becomes '1 TB': memory and storage read the same however they were typed."""
    text = ' '.join(str(text or '').split())[:20]
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(gb|g|tb|t|mb)?', text, re.I)
    if not m:
        return text
    unit = {'g': 'GB', 'gb': 'GB', 't': 'TB', 'tb': 'TB', 'mb': 'MB'}[(m.group(2) or 'gb').lower()]
    return f'{m.group(1)} {unit}'


def kept_lines(said):
    """Notes as a page's box sent them, as they are kept: on the lines they were typed on, without the spaces that end a line
    or the empty lines before the first and after the last."""
    return '\n'.join(line.rstrip() for line in str(said or '').splitlines()).strip()


# What the memory and storage boxes offer as you type.
SIZES = {'memory': ['4 GB', '8 GB', '16 GB', '18 GB', '24 GB', '32 GB', '64 GB'],
         'storage': ['32 GB', '64 GB', '128 GB', '256 GB', '512 GB', '1 TB', '2 TB']}


def specs(thing):
    """'8 GB · 256 GB': the memory and the storage recorded for something, as every list shows them."""
    return ' · '.join(x for x in (thing.memory, thing.storage) if x)


MAKERS = ['Apple', 'Asus', 'Aruba', 'Newline', 'Clevertouch', 'Acer', 'Samsung', 'Dell', 'HP', 'Lenovo', 'Canon', 'Epson', 'Brother', 'Lexmark', 'Xerox', 'Cisco',
          'Meraki', 'Ubiquiti', 'Ruckus', 'Extreme', 'Netgear', 'Axis', 'Verkada', 'LG', 'Sony', 'Vizio', 'ViewSonic',
          'Promethean', 'SMART', 'BenQ', 'Microsoft', 'Google', 'APC', 'Poly', 'Yealink']


_NOT_PLAIN = re.compile(r'[^\w+]|_')         # (a word's characters are the letters and digits, and _: what isalnum() keeps, and the plus)


def plain(text):
    """Letters and digits only, in one case and one form: how model names are compared ('Asus CR1100CK' = 'ASUS
    cr1100-ck'; a letter written as one character or as a letter and its accent alike). The plus counts: 'RS+' is not
    'RS'. (What c.isalnum() or c == '+' keeps, one character at a time; a catalog of thousands is read in no time.)"""
    return _NOT_PLAIN.sub('', unicodedata.normalize('NFKC', str(text)).casefold())


def picks(said):
    """What model boxes of one name sent: each box's text with the number of the model picked into it, which picker.js
    keeps in the hidden box of the same name just after it (none: text to be taken as typed), as [(text, id or None)].
    (The two go together, as a row of a list sends every box of a name it sends one of. A page from before that sends
    boxes alone is out of date.) A box sent empty is no model, whatever number came with it: what the box showed is
    what is saved."""
    numbers = [pk.strip() for pk in said[1::2]]
    if len(said) % 2 or not all(pk == '' or (pk.isascii() and pk.isdigit() and len(pk) < 10) for pk in numbers):
        raise ValidationError('This page is out of date. Reload it, then make your change again.')
    return [(' '.join(text.split()), int(pk) if pk and text.strip() else None) for text, pk in zip(said[::2], numbers)]


def catalog_order(kind, maker, name):
    """Where a model stands in the catalog's order: by kind, maker and family ("MacBook Air 13-inch" of "MacBook Air
    13-inch (M2, 2022)"), then newest first. Of the bare columns, so that a list of thousands is put in order without
    making a model of each (Product.order)."""
    years = re.findall(r'\b(?:19|20)\d\d\b', name)
    return (natural(kind), natural(maker), natural(name.partition(' (')[0]), -int(years[-1]) if years else -9999, natural(name))


class Product(models.Model):
    """A model of device in the catalog ("Models" on the site): what it is called and what it looks like.

    Devices on the map, the things in a cart and the things a person carries all point here, so a model is
    described and pictured once.

    Each is one thing, and the database keeps it so: its key, the letters and digits of its name with its maker's
    (plain), is unique, so "ASUS Chromebook CR-1" cannot be listed beside "Asus Chromebook CR1" (two such are merged:
    models_page.merge). A page picks a model by its number; a name typed is taken exactly as it is written, by its key,
    or (written without its maker) by the one model of that name. Its uid is its own wherever it goes: catalog files and
    map files carry it, so that a copy reading one finds the model again however it has been renamed since.
    """
    maker = models.CharField(max_length=40, blank=True)
    name = models.CharField(max_length=100)
    key = models.CharField(max_length=300, unique=True, blank=True, editable=False)           # plain(label): set as it is saved
    name_key = models.CharField(max_length=300, db_index=True, blank=True, editable=False)    # plain(name): for a name typed without its maker
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    kind = models.CharField(max_length=40, blank=True, help_text='What sort of thing it is, e.g. Laptop, Chromebook, Printer.')
    notes = models.CharField(max_length=200, blank=True, help_text='Model numbers and other ways to recognize it.')
    picture = PictureField(upload_to=KeptIn('models'), blank=True, most=640, validators=PICTURES, db_index=True)       # (indexed: a picture is served to whoever asks while a model names it)
    links = models.JSONField(default=list, blank=True, help_text='Useful pages about it: [{"label": ..., "url": ...}].')
    supplies = models.ManyToManyField('self', symmetrical=False, related_name='fits', blank=True,
                                      help_text='Its supplies: toner, ink, lamps, chargers. Each is a catalog entry of its own.')
    added = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['kind', 'maker', 'name']

    def __str__(self):
        return self.label

    @property
    def label(self):
        return f'{self.maker} {self.name}'.strip()

    @classmethod
    def kinds(cls):
        """Every kind a model is filed under, in the order of the alphabet."""
        return sorted(set(cls.objects.exclude(kind='').values_list('kind', flat=True)), key=natural)

    @staticmethod
    def version():
        """How the catalog stands, in a few letters: its mark (CatalogVersion), renewed whenever a model is added,
        changed or deleted."""
        return CatalogVersion.objects.filter(pk=1).values_list('mark', flat=True).first() or 'none'

    @staticmethod
    def changed():
        """The catalog has changed: its mark is renewed. (A model saved or deleted renews it by itself, _catalog_changed;
        what changes many at once says so.)"""
        mark = get_random_string(16)
        if not CatalogVersion.objects.filter(pk=1).update(mark=mark):          # (the row is made with the table: migrations/0001_version_1)
            CatalogVersion.objects.get_or_create(pk=1, defaults={'mark': mark})

    def save(self, *args, **kwargs):
        self.key, self.name_key = plain(self.label), plain(self.name)          # (however it came: Add model, a name typed, a file)
        fields = kwargs.get('update_fields')
        if fields is not None:              # (what is saved alone is saved with its keys and its date: the picker's list goes by them)
            kwargs['update_fields'] = {*fields, 'updated', *(('key', 'name_key') if {'maker', 'name'} & set(fields) else ())}
        super().save(*args, **kwargs)

    def clean(self):
        self.maker, self.name = tidy(self.maker), tidy(self.name)
        self.key, self.name_key = plain(self.label), plain(self.name)
        if not self.key:
            raise ValidationError({'name': 'A model\'s name needs a letter or a number in it.'})
        other = Product.objects.filter(key=self.key).exclude(pk=self.pk).first()
        if other:                           # (said of the key, so that the database's own check of it is not said again)
            raise ValidationError({'key': f'There is already a model named {other.label}. Open it, or merge the two.'})
        self.links = Product.kept_links(self.links)

    @staticmethod
    def kept_links(said):
        """A model's links as they are kept, [{'label', 'url'}], from what a page or a file gives: a line with no address
        is none, one that is no web address is refused, and one with no name is called by its site."""
        links = []
        for link in said if isinstance(said, list) else []:
            if not isinstance(link, dict):
                continue
            label, url = str(link.get('label', '')).strip()[:80], str(link.get('url', '')).strip()[:500]
            if not url:
                continue
            if not url.lower().startswith(('https://', 'http://')):
                raise ValidationError(f'"{url}" is not a valid URL. Links must start with https://')
            links.append({'label': label or url.split('/')[2], 'url': url})
        return links

    @property
    def picture_url(self):
        """The address its picture is shown at, everywhere it is ('' without one): cut to the product (pictures.trimmed)."""
        return pictures.address(self.picture.name)

    @property
    def picture_size(self):
        """How wide and how tall its picture is as it is shown, or None: on its own page, which keeps the room for it."""
        return pictures.size(self.picture.name) if self.picture else None

    @property
    def family(self):
        """'MacBook Air 13-inch' of 'MacBook Air 13-inch (M2, 2022)': the part models are grouped by."""
        return self.name.partition(' (')[0]

    @property
    def detail(self):
        return self.name.partition(' (')[2].rstrip(')')

    def order(self):
        """Kind, maker, family, then newest first."""
        return catalog_order(self.kind, self.maker, self.name)

    @staticmethod
    def match(text, known=None):
        """The model a name typed means, exactly as it is written (its letters and digits, in any case: "ASUS
        cr1100-ck" is "Asus CR1100CK"): the one whose label it is, else the one model of that name typed without its
        maker; None if there is neither. Nothing is guessed from part of a name: a save ties what was typed to no model
        it does not name. (Two questions of the database, each of an index. known: what an import has looked up
        already, by key, as it names the same few models again and again.)"""
        want = plain(text)
        if not want:
            return None
        if known is not None and want in known:
            return known[want]
        found = Product.objects.filter(key=want).first()
        if found is None:
            alike = list(Product.objects.filter(name_key=want)[:2])
            found = alike[0] if len(alike) == 1 else None
        if known is not None:
            known[want] = found
        return found

    @staticmethod
    def picked(pk):
        """The model picked by its number (a page's picker, the map's place tool). Refused, saying so, if it is no
        longer in the catalog: deleted, or merged into another, since the page was opened."""
        if isinstance(pk, str) and pk.strip().isascii() and pk.strip().isdigit() and len(pk.strip()) < 10:
            pk = int(pk)
        if not isinstance(pk, int) or isinstance(pk, bool):         # (not a model's number at all: not sent by a page of ours)
            raise ValidationError('Select the model again: what was sent for it is not a model from the catalog.')
        found = Product.objects.filter(pk=pk).first()
        if found is None:
            raise ValidationError('That model is no longer in the catalog: it was deleted or merged into another since this page was opened. Select it again.')
        return found

    @staticmethod
    def found(uid=None, key='', label=''):
        """The model a file names (a catalog file, a map file), if it is here: by its uid, which is its own on every
        copy it has travelled to, however it has been renamed; else by its name, as the file gives its key, then its
        label. None if it is not here."""
        try:
            same = Product.objects.filter(uid=uuid.UUID(str(uid))).first() if uid else None
        except ValueError:                  # (not a uid: one written by hand)
            same = None
        for want in (plain(key), plain(label)) if same is None else ():
            same = Product.objects.filter(key=want).first() if want else None
            if same:
                break
        return same

    @staticmethod
    def named(text, kind='', known=None, uid=None):
        """The catalog model for a name typed, added to the catalog if it is new (it is then marked typed, for the log
        to say who added it, and for what). uid: the one a file gives it, which a model the file brings takes for its own,
        so that it is found by it again wherever the file came from."""
        text = tidy(text)
        if not text:
            return None
        found = Product.match(text, known)
        if found:
            return found
        if not plain(text):
            raise ValidationError(f'"{text[:60]}" is not a model\'s name: a name needs a letter or a number in it.')
        # Whose it is, if the name begins with a maker: one of the well-known ones, or any this catalog already has
        # (the longest that fits: "Cisco Meraki MX68" is Cisco Meraki's, where the catalog has that maker).
        makers = sorted({*MAKERS, *Product.objects.exclude(maker='').values_list('maker', flat=True).distinct()}, key=len, reverse=True)
        maker = next((m for m in makers if text.lower().startswith(m.lower() + ' ')), '')
        name = text[len(maker):].strip()
        if len(name) > Product._meta.get_field('name').max_length:          # (kept whole or not at all: cut, it would be another name than the one looked up)
            raise ValidationError(f'"{text[:50]}…" is too long for a model\'s name: a name has at most 100 characters, besides its manufacturer.')
        made = Product(maker=maker, name=name, kind=kind[:40])
        try:
            made.uid = uuid.UUID(str(uid)) if uid else made.uid
        except ValueError:                  # (not a uid: one written by hand)
            pass
        made.save()
        made.typed = True
        if known is not None:
            known[made.key] = made
        return made


class CatalogVersion(models.Model):
    """How the catalog of models stands: one row, a mark renewed at random whenever a model is added, changed or
    deleted (Product.changed). The model picker keeps the catalog by it (map_page.api_models), and a mark never comes
    back for another catalog: a list a browser kept is never taken for one it is not, whatever the clock says (the
    catalog's dates went back with it), and after a restore too (a count, gone back with the backup, would count up
    again to numbers it had had before, for another catalog)."""
    mark = models.CharField(max_length=32)


@receiver(post_save, sender=Product)
@receiver(post_delete, sender=Product)
def _catalog_changed(sender, **kwargs):
    """A model saved or deleted (one of a list deleted too) renews the catalog's mark."""
    Product.changed()


CONNECTIONS = [('wired', 'Wired'), ('wifi', 'Wi-Fi'), ('none', 'Not networked')]

# ---------- a device's links ----------
# Much of what is on a network can be reached: a printer's settings page, a camera's picture, a switch over SSH, a
# file share. A device's panel lists its links, each one to open where it can be opened, and to copy. A link is said
# in as few words as will do:
#     http, https, ssh, telnet ...    that, at the device's own IP address (AT_ITS_ADDRESS)
#     https:8443  ssh:2222            the same at a port there
#     :8080  :8443/ui                 a web page at a port there, with a path if need be (https for a port that ends in 443)
#     /admin                          a web page at a path there
#     printer.example.org             a web page of its own: 10.0.0.9:9090/ui, https://console.example.org/site
#     ssh://admin@nas.example.org     any other address, as it is: smb://files/share, rtsp://10.0.0.7/live, mailto:it@...
#     anything else                   text, to copy: \\files\share, ssh admin@10.0.0.5 -p 2222
# The first four follow the device's address as it changes. A type of device says what its devices usually have: a
# web page at their address or nothing (DeviceType.web); a device says only what differs (Device.links): another
# place, several, none.
WEB = [('', 'None'), ('http', 'HTTP'), ('https', 'HTTPS')]
LINKS = 6               # the most a device has
AT_ITS_ADDRESS = ('http', 'https', 'ssh', 'sftp', 'telnet', 'ftp', 'smb', 'vnc', 'rdp')
# What a browser hands to a program of the computer's (an SSH client, a file browser, a mail program, a player): those
# links open. Any other address is kept as it is typed, to copy.
OPENED = {*AT_ITS_ADDRESS, 'scp', 'ftps', 'afp', 'nfs', 'rtsp', 'rtsps', 'ldap', 'ldaps', 'webcal', 'irc', 'ircs',
          'mailto', 'tel', 'sms', 'sip', 'sips', 'callto', 'facetime', 'xmpp', 'magnet'}
WITHOUT_SLASHES = ('mailto', 'tel', 'sms', 'sip', 'sips', 'callto', 'facetime', 'xmpp', 'magnet')     # (mailto:it@example.org: no // after the colon)
NEVER = ('javascript', 'vbscript', 'data', 'blob', 'about', 'filesystem', 'view-source')                # what a browser would run, or show as a page made of the link itself
_SCHEME = re.compile(r'([A-Za-z][A-Za-z0-9+.-]+):(.*)', re.S)           # (two letters at least: C:\ is a drive, not a scheme)
_BARE = re.compile(r'(\[[^\]\s]*\]|[^\s\\/:?#\[\]]+)(:[^\s\\/?#]*)?([/?#][^\s\\]*)?')         # a host, a port, a path: an address without its http://


def _scheme(at):
    """The scheme an address begins with, in small letters, and what follows it: ('ssh', '//nas'); ('', at) if none."""
    said = _SCHEME.match(at)
    return (said.group(1).lower(), said.group(2)) if said else ('', at)


def link_to(at, ip):
    """Where a link said as above leads, and how it is opened: (address, how). how: 'web' for a web page (opened in a
    new tab), 'app' for an address a program of the computer's opens (SSH, a share, mail), 'text' for one that is only
    copied. The address is '' for a link at the device's own address while the device has none."""
    host = f'[{ip}]' if ip and ':' in ip else ip or ''
    how = lambda scheme: 'web' if scheme in ('http', 'https') else 'app' if scheme in OPENED else 'text'
    scheme, rest = _scheme(at)
    if at.lower() in AT_ITS_ADDRESS:
        return (f'{at.lower()}://{host}' if host else ''), how(at.lower())
    if scheme in AT_ITS_ADDRESS and re.fullmatch(r'[0-9]+([/?#].*)?', rest, re.S):      # ssh:2222: that, at a port there
        return (f'{scheme}://{host}:{rest}' if host else ''), how(scheme)
    if at[:1] == ':' or at[:1] == '/' and at[1:2] != '/':
        web = 'https' if re.match(r':[0-9]*443(?![0-9])', at) else 'http'
        return (f'{web}://{host}{at}' if host else ''), 'web'
    if scheme and (rest.startswith('//') or scheme in WITHOUT_SLASHES):
        return at, how(scheme)
    if _other_words(at, scheme, rest):
        return at, 'text'
    if _BARE.fullmatch(at):
        try:
            port = str(urlsplit('//' + at).port or '')
        except ValueError:
            port = ''
        return f'{"https" if port.endswith("443") else "http"}://{at}', 'web'
    return at, 'text'


PASSWORD = ' Leave the password out.'
_BAD = ' <>"\'\\^`{}|'                  # what no address has as it is typed


def _other_words(at, scheme, rest):
    """Whether what begins like an address of an unknown kind is words all the same, kept as text: urn:isbn:0-00,
    ms-settings:network (two colons or more, and not an IPv6 address missing its brackets, which is all figures)."""
    return bool(scheme) and scheme not in OPENED and ':' in rest and not re.fullmatch(r'[0-9A-Fa-f:.]+([/?#].*)?', at, re.S)


def _password_in(at):
    """Whether what is typed carries a password: a user:password@ at its start, or after a slash or a space (whatever
    else is wrong with it: a password is never said back). The colon of a scheme is not one: ssh:admin@nas, mailto:"""
    scheme, rest = _scheme(at)
    return re.search(r'(?:^|[\s\\/])[^\s\\/:@]+:[^\s\\/@]*@', rest if scheme in OPENED or scheme in NEVER else at) is not None


def _port_typed(parts):
    """Whether the port of an address, if it has one, is in the figures a browser reads (0-9: not ٢٢, which Python would)."""
    return parts.port is None or parts.netloc.rpartition(':')[2].isascii()


def link_trouble(at):
    """What is wrong with what is typed for a link, as a hint to go with the refusal; None if it can be kept. What looks
    like an address must be one a browser can open, without a password in it; what a browser would run is refused;
    anything else is text."""
    if len(at) > 200:
        return ' A link is at most 200 characters.'
    if any(not c.isprintable() or c.isspace() and c != ' ' for c in at):
        return ''
    scheme, rest = _scheme(at)
    if scheme in NEVER:
        return ' A browser would run it rather than open it.'
    if _password_in(at):
        return PASSWORD
    if at.lower() in AT_ITS_ADDRESS or at[:1] == '/' and at[1:2] != '/':
        return None if not any(c in _BAD for c in at) else ''
    if scheme in AT_ITS_ADDRESS and re.match(r'[0-9]', rest) or at[:1] == ':':          # a port on the device (ssh:2222, :8080), and what follows it
        port = re.fullmatch(r'([0-9]{1,5})([/?#][^ <>"\'\\^`{}|]*)?', rest if scheme else at[1:])
        return None if port and 0 < int(port.group(1)) < 65536 else ''
    if scheme in OPENED and scheme not in WITHOUT_SLASHES and rest and rest[:1] != '/' and not rest[:1].isdigit():     # ssh:admin@nas, http:host: the // left out
        return f' Type it as {scheme}://{rest}.' if len(rest) <= 60 and not any(c in _BAD for c in rest) else ''
    if scheme and (rest.startswith('//') or scheme in WITHOUT_SLASHES) and scheme not in ('http', 'https'):
        if any(c in _BAD.strip() for c in at):
            return ''
        try:
            parts = urlsplit(at)
            parts.port                          # (asking for the port is what finds one that is no number)
        except ValueError:
            return ''
        if parts.password is not None:
            return PASSWORD
        if scheme in OPENED and not (rest if scheme in WITHOUT_SLASHES else parts.hostname) or ' ' in parts.netloc or not _port_typed(parts):
            return ''                           # (ssh://, mailto: with nothing after it; a computer's name with a space in it)
        return None
    if _other_words(at, scheme, rest) or not (scheme in ('http', 'https') or _BARE.fullmatch(at)):
        return None                             # text: kept as it is, to copy
    if any(c in _BAD for c in at):
        return ''
    try:
        parts = urlsplit(link_to(at, '')[0])
        host, _ = parts.hostname or '', parts.port          # (asking for the port is what finds one that is no number)
    except ValueError:
        return ' An IPv6 address goes in brackets: [fe80::1].' if at.count(':') > 1 and '[' not in at else ''
    if '@' in parts.netloc:
        return PASSWORD if parts.password is not None else ''
    if not host or parts.netloc.endswith(':') or parts.port == 0 or not _port_typed(parts):
        return ''
    if host in AT_ITS_ADDRESS:                  # "http:/10.0.0.5", "http:host": a slip, not a computer called http
        return ''
    try:
        if ':' in host or re.fullmatch(r'[0-9.]+', host):       # an address in figures is a real one
            ipaddress.ip_address(host)
        elif not all(re.fullmatch(r'[^\W_][\w-]*', label) for label in host.split('.')):
            return ''
    except ValueError:
        return ' For a port on the device itself, begin with a colon: :8080.' if re.fullmatch(r'[0-9]+', host) else ''
    return None


def tidy_links(lines):
    """A device's links as they are kept, [{'label': ..., 'at': ...}], from what a form or a file gives: a line
    with nothing typed is dropped, and one that is a broken address, or carries a password, is refused."""
    if not isinstance(lines, list):
        raise ValidationError({'links': 'Links are a list of lines, each with an address.'})
    links = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        label, at = ' '.join(str(line.get('label') or '').split())[:40], str(line.get('at') or '').strip()
        if not at:
            continue
        at = at.lower() if at.lower() in AT_ITS_ADDRESS else at
        trouble = link_trouble(at)
        if trouble == PASSWORD:                 # (said without what was typed: the password is not shown back)
            raise ValidationError({'links': f'A link cannot carry a password.{PASSWORD}'})
        if trouble is not None:
            begins = (re.match(r'[A-Za-z][A-Za-z0-9+.-]+:(//)?', at) or [''])[0]
            who, sign, where = at[len(begins):].rpartition('@')
            shown = f'{begins}…@{where}' if sign and ':' in who else at          # (what stands before an @ may hold a password)
            raise ValidationError({'links': f'"{shown[:60]}{"…" if len(shown) > 60 else ""}" is not an address a link can open.{trouble}'})
        links.append({'label': label, 'at': at})
    if len(links) > LINKS:
        raise ValidationError({'links': f'A device has at most {LINKS} links.'})
    return links


class DeviceType(models.Model):
    name = models.CharField(max_length=50, unique=True)
    color = models.CharField(max_length=7, default='#1f6feb', validators=[A_COLOR])
    ICONS = [
        ('wifi', 'Wi-Fi waves'), ('switch', 'Network port'), ('printer', 'Page'), ('camera', 'Camera'),
        ('computer', 'Laptop'), ('phone', 'Phone'), ('panel', 'Patch panel'), ('server', 'Server'), ('recorder', 'Recorder'),
        ('router', 'Router'), ('ups', 'Battery'), ('projector', 'Projector'), ('display', 'Screen'),
        ('speaker', 'Speaker'), ('appletv', 'Streaming box'), ('cart', 'Cart'), ('vape', 'Vape detector'),
        ('keycard', 'Card reader'), ('storage', 'Storage shelf'), ('register', 'Cash register'), ('tablet', 'Tablet'),
        ('sensor', 'Sensor'), ('bell', 'Bell'), ('clock', 'Clock'), ('rack', 'Rack'),
        ('other', 'Plain dot'),
    ]
    icon = models.CharField(max_length=20, choices=ICONS, default='other',
                            help_text='Picture shown on the map marker.')
    default_connection = models.CharField(
        'default connection', max_length=10, choices=CONNECTIONS, default='wired',
        help_text='What a newly placed device of this type starts as; each device can be changed.')
    # What the app does with devices of this type, whatever the type is called or drawn as.
    # (A switch has ports; a panel has ports that jacks run to; a cart or a shelf holds things; a rack holds devices
    # in numbered slots; a camera can show what it sees; a computer has memory and storage.)
    ROLES = [('', 'Device'), ('switch', 'Switch or router'), ('panel', 'Patch panel'), ('rack', 'Rack'), ('cart', 'Cart'),
             ('storage', 'Storage shelf'), ('camera', 'Camera'), ('computer', 'Computer or server')]
    role = models.CharField('role', max_length=10, choices=ROLES, blank=True, default='')
    OFF_NETWORK = ('cart', 'storage', 'panel', 'rack')          # roles whose devices are never on the network (Device.clean)
    # Roles whose devices hold other devices (Device.holder): what is in one stands where it does, and has no marker
    # of its own on the map. A rack holds them in numbered slots, one unit (U) high each, counted from the bottom.
    # (Any other device standing by itself can hold devices too, as a stack's top: Device.place.)
    HOLDERS = ('rack', 'cart', 'storage')
    # The link its devices start with, if any: to a web page at their IP address, over http or https. (See link_to.
    # Each device can say otherwise, and have links of any kind.)
    web = models.CharField('web interface', max_length=5, choices=WEB, blank=True, default='')
    # What a brand-new copy starts with: (name, icon, color, role, default connection). All can be changed in Settings.
    # (None is near the highlight the program comes with, appearance.HIGHLIGHT: no device's disc is drawn in the ring
    # round what is selected. Nor near its main color, appearance.MAIN, but for the teal of switches, carts and key card
    # readers, a little apart from that green. A recorder takes a darker shade of the cameras it records.)
    # (Connections: how most of a type are found in use. What is wired is what needs its cable: network gear, servers,
    # and what is powered over it.)
    USUAL = [
        ('Access Point', 'wifi', '#1f6feb', '', 'wired'), ('Printer', 'printer', '#7c3aed', '', 'wifi'),
        ('Switch', 'switch', '#0f766e', 'switch', 'wired'), ('Router / Firewall', 'router', '#3f6212', 'switch', 'wired'),
        ('Patch Panel', 'panel', '#57606a', 'panel', 'none'), ('Server', 'server', '#475569', 'computer', 'wired'),
        ('UPS', 'ups', '#65a30d', '', 'none'), ('Camera', 'camera', '#a21caf', 'camera', 'wired'),
        ('Recorder (NVR)', 'recorder', '#86198f', 'computer', 'wired'),
        ('Phone', 'phone', '#be185d', '', 'wired'), ('Computer', 'computer', '#334155', 'computer', 'wifi'),
        ('Projector', 'projector', '#0e7490', '', 'none'), ('Display / TV', 'display', '#4338ca', '', 'wifi'),
        ('Apple TV', 'appletv', '#374151', '', 'wifi'), ('Speaker / Intercom', 'speaker', '#9d174d', '', 'wired'),
        ('Wall Clock', 'clock', '#57606a', '', 'wired'),
        ('Cart', 'cart', '#0f766e', 'cart', 'none'),
        ('Storage', 'storage', '#18181b', 'storage', 'none'), ('Rack', 'rack', '#3f4a5a', 'rack', 'none'),
        ('Vape Detector', 'vape', '#be185d', '', 'wired'),
        ('Key Card Reader', 'keycard', '#0f766e', '', 'none'), ('Other', 'other', '#6b7280', '', 'none'),
    ]
    # Those of them that as good as always serve a page. (Over http: what wants https sends a browser on to it,
    # and what has only http could not be reached the other way round.)
    USUAL_WEB = {'Access Point': 'http', 'Printer': 'http', 'Switch': 'http', 'Router / Firewall': 'http', 'UPS': 'http', 'Camera': 'http', 'Recorder (NVR)': 'http'}
    # A model's kind is the type of device it is placed as: the type of that name; where there is none, the one of the
    # name here, and else any that holds computers (a laptop or a Chromebook is a computer, a recorder a server). The
    # map's place tool and Inventory's icons go by it alike.
    ALIKE = {'Laptop': 'Computer', 'Desktop': 'Computer', 'Chromebook': 'Computer', 'Tablet': 'Computer', 'Recorder (NVR)': 'Server'}

    def clean(self):
        typed, self.name = self.name, tidy(self.name)
        if typed and not self.name:     # (nothing of what was typed is drawn)
            raise ValidationError({'name': 'Enter a name for the type.'})
        if self.role in self.OFF_NETWORK:            # (its devices are never on the network: none starts out on it, none serves a page)
            self.default_connection, self.web = 'none', ''
        # A role that holds devices or not, while its devices hold some or are in a stack: they would be held the
        # wrong way (a rack in a stack, or what is in a rack under a plain device as if stacked there).
        if self.pk and (self.role in self.HOLDERS) != (DeviceType.objects.filter(pk=self.pk).values_list('role', flat=True).first() in self.HOLDERS):
            mine = Device.objects.filter(type=self)
            if self.role in self.HOLDERS and (mine.filter(held__isnull=False).exists() or mine.filter(place__isnull=False).exists()):
                raise ValidationError({'role': f'Devices of the type "{self.name}" are in stacks, and a {self.get_role_display().lower()} cannot be: take them out of their stacks first.'})
            if self.role not in self.HOLDERS and mine.filter(held__isnull=False).exists():
                raise ValidationError({'role': f'Devices of the type "{self.name}" hold other devices: take those out first.'})

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @classmethod
    def add_usual(cls):
        """Give a copy with no device types the usual ones; and the presets, made before there were any, those they
        are shown to begin with (Role.TYPES)."""
        cls.objects.bulk_create(cls(name=name, icon=icon, color=color, role=role, default_connection=connection, web=cls.USUAL_WEB.get(name, ''))
                                for name, icon, color, role, connection in cls.USUAL)
        for preset in Role.objects.filter(key__in=Role.TYPES, all_types=False):
            if not preset.types.exists():
                preset.types.set(cls.objects.filter(Role.TYPES[preset.key]))

    @property
    def starts_dhcp(self):
        """Whether a new device of this type starts with its address assigned automatically: on Wi-Fi, unless its type links
        to a page at its address (a printer's), which is then one to be kept."""
        return self.default_connection == 'wifi' and not self.web

    def links(self):
        """What a device of this type has for links until it says otherwise: one to its own address, or none."""
        return [{'label': '', 'at': self.web}] if self.web else []


class Device(models.Model):
    # What the map's form and a map file set as they stand. (How a device is used is where it stands: on the map, in a
    # room, it is there to be used; held in storage, it is a spare. There is no status to keep beside that.)
    FIELDS = ['name', 'x', 'y', 'connection', 'dhcp', 'ip', 'subnet', 'gateway', 'mac', 'model', 'serial', 'memory', 'storage',
              'notes', 'route', 'route_notes', 'aim', 'spread', 'reach', 'links', 'slot', 'units']
    RACK = 42                   # how many units (U) a rack holds when nobody has said
    TALLEST = 60                # the most a rack holds, or one device takes in it
    floor = models.ForeignKey(Floor, on_delete=models.CASCADE, related_name='devices')
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name='devices')
    type = models.ForeignKey(DeviceType, on_delete=models.PROTECT, related_name='devices')
    name = models.CharField(max_length=100, blank=True, help_text='Optional when a model is picked: it is then known by its model.')
    x = models.FloatField()
    y = models.FloatField()
    connection = models.CharField('connection', max_length=10, choices=CONNECTIONS, default='wired')
    dhcp = models.BooleanField(
        'DHCP', default=False, help_text='The address is handed out automatically; any IP recorded is only the last one seen.')
    ip = models.GenericIPAddressField('IP address', null=True, blank=True, unique=True)
    subnet = models.CharField('subnet mask', max_length=15, blank=True, help_text='e.g. 255.255.255.0 (or type /24).')
    gateway = models.GenericIPAddressField(null=True, blank=True)
    mac = models.CharField('MAC address', max_length=17, blank=True)
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL, related_name='devices',
                                verbose_name='model', help_text='Which model it is, from the catalog.')
    serial = models.CharField(max_length=100, blank=True)
    memory = models.CharField(max_length=20, blank=True, help_text='e.g. 8 GB')
    storage = models.CharField(max_length=20, blank=True, help_text='e.g. 256 GB')
    notes = models.TextField(blank=True)
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL, related_name='devices',
                               help_text='Whose it is, for gear a person carries or has on their desk.')
    drop = models.ForeignKey(
        'Drop', on_delete=models.SET_NULL, null=True, blank=True, related_name='devices',
        verbose_name='wall jack', help_text='The wall jack this device plugs into.')
    switch_port = models.ForeignKey(
        'SwitchPort', on_delete=models.SET_NULL, null=True, blank=True, related_name='direct_devices',
        help_text='Only for devices plugged straight into a switch, or when the jack is not traced yet.')
    port_count = models.PositiveSmallIntegerField(
        'number of ports', default=0, help_text='For switches and patch panels: how many ports it has.')
    route = models.JSONField(
        default=list, blank=True,
        help_text='Where the cable runs from this device, as [[x, y], ...] in feet. Drawn on the map.')
    route_notes = models.TextField(
        blank=True, help_text='How the cable gets there, e.g. "above the hall ceiling, down the pipe in the lab wall".')
    # What a camera sees, drawn on the map as a cone from where it stands. No aim, no cone.
    aim = models.FloatField(null=True, blank=True, help_text='Which way it looks: degrees counterclockwise from the +x direction of the floor.')
    # What a view starts as, and what it may be set to: degrees across, feet out. (The map's form is given these too: map_page.map_view.)
    VIEW = {'spread': 60, 'reach': 130, 'narrowest': 10, 'widest': 360, 'nearest': 3, 'farthest': 500}
    spread = models.PositiveSmallIntegerField(default=VIEW['spread'], help_text='How wide its view is, in degrees.')
    reach = models.FloatField(default=VIEW['reach'], help_text='How far its view goes, in feet.')
    # Its links, where they differ from what its type says of every device of the type (see link_to):
    # [{'label': ..., 'at': ...}], an empty list for one that has none, nothing for one that goes by its type.
    links = models.JSONField(null=True, blank=True, default=None)
    # What it is in, if anything: a rack, a cart or a shelf (a device whose type's role holds devices,
    # DeviceType.HOLDERS); or a stack, under the device on top of it, any other device standing by itself, at a place
    # in the stack's order (place: 1 is just under the top). It then stands where that does, moves with it, and has
    # no marker of its own. One level only: what holds devices, or tops a stack, is not itself in anything. Deleted,
    # what a rack, a cart or a shelf held stays where it stood; a stack's top deleted, the next in it is the top.
    holder = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='held', verbose_name='in',
                               help_text='The rack, cart or shelf it is in, or the top of the stack it is in.')
    slot = models.PositiveSmallIntegerField('position', null=True, blank=True,
                                            help_text='In a rack: the lowest unit (U) it takes, counted from the bottom. None: not placed in the rack yet.')
    units = models.PositiveSmallIntegerField('height', null=True, blank=True,
                                             help_text="A rack's: how many units it holds (42 when not said). A device's in a rack: how many it takes (1 when not said).")
    place = models.PositiveSmallIntegerField('place in its stack', null=True, blank=True,
                                             help_text='In a stack: where it is in the order under the top, from 1 (just under it).')
    photo = reference_photo()
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['floor', 'type__name', 'name']

    @property
    def holds(self):
        """Whether it is a rack, a cart or a shelf: what holds devices in it. (Any other device may top a stack.)"""
        return bool(self.type_id) and self.type.role in DeviceType.HOLDERS

    @property
    def stacked(self):
        """Whether it is in a stack: under a device that is not a rack, a cart or a shelf."""
        return bool(self.holder_id) and not self.holder.holds

    def stack(self):
        """The stack it tops, top first: itself, then what is under it in its order (itself alone if nothing is)."""
        return [self] if self.holds else [self, *self.held.select_related('type').order_by('place', 'pk')]

    @property
    def tall(self):
        """How many units it takes in a rack, or (a rack) holds."""
        return self.units or (self.RACK if self.type_id and self.type.role == 'rack' else 1)


    def __str__(self):
        return self.name

    def clean_holding(self):
        """What it is in, and where: in a rack, a cart or a shelf (a slot is a rack's alone, within it, and no two
        devices in a rack take the same unit), or in a stack, at a place under its top; either on its floor, standing
        where that does. One level only: what holds devices is in nothing, nor is a stack's top, and nothing is
        stacked on what is in something. (A map's Save that changes several stacks at once has them judged once all
        is in place, together: settle_stacks.)"""
        if self.units is not None and not 1 <= self.units <= self.TALLEST:
            raise ValidationError({'units': f'A height is 1 to {self.TALLEST} units.'})
        holder = self.holder if self.holder_id else None
        together = getattr(self, 'together', False)
        if holder is None:
            self.slot = self.place = None
        else:
            if holder.pk == self.pk:
                raise ValidationError({'holder': 'A device cannot be put in itself.'})
            if self.holds and holder.holds:
                raise ValidationError({'holder': f'{self.type.name} holds devices itself, so it cannot be put in anything.'})
            if self.holds:              # (a rack, a cart or a shelf is never in a stack: dropped on a device, or given such a type in one)
                if self.pk and Device.objects.filter(pk=self.pk, holder=holder).exists():
                    raise ValidationError({'type': f'"{self.name}" is in a stack, so it cannot be made a {self.type.name}. Take it out of the stack first.'})
                raise ValidationError({'holder': f'{self.type.name} holds devices itself, so it cannot go in a stack.'})
            if holder.floor_id != self.floor_id:
                raise ValidationError({'holder': f'"{holder.name}" is on another floor.'})
            self.x, self.y = holder.x, holder.y
            tops = bool(self.pk) and not together and self.held.exists()
            if holder.holds:
                self.place = None
                if holder.type.role != 'rack':
                    self.slot = None
                if tops:
                    raise ValidationError({'holder': f'"{self.name}" tops a stack, so it cannot go in "{holder.name}".'})
            else:
                self.slot = None
                if not together and holder.holder_id:
                    raise ValidationError({'holder': f'"{holder.name}" is in {"a rack, a cart or a shelf" if holder.holder.holds else "a stack"}, so nothing can be stacked on it.'})
                if tops:
                    raise ValidationError({'holder': f'"{self.name}" tops a stack itself, so it cannot go in another: one stack is never in another.'})
                if self.place is None:          # (at the bottom, where it was not given a place)
                    self.place = (holder.held.exclude(pk=self.pk).aggregate(models.Max('place'))['place__max'] or 0) + 1
        if not getattr(self, 'same_type', False):          # (what these two guard is a change of type, which a map's Save never makes: it says so)
            if self.pk and self.holds and self.held.exclude(place=None).exists():
                raise ValidationError({'type': f'"{self.name}" tops a stack, so it cannot be made a {self.type.name}.'})
            if self.pk and not self.holds and self.held.filter(place=None).exists():
                n = self.held.filter(place=None).count()
                raise ValidationError({'type': f'{self.name} holds {n} device{"s" if n != 1 else ""}: take them out first.'})
        if not together:
            self.check_rack()

    def check_rack(self):
        """Where it stands in a rack, as the rack now stands: within it, and on no unit another device takes; and, a
        rack, no shorter than what is in it. Judged against what is saved, so a map's Save that moves several devices
        in a rack judges them once all are in place (map_page.set_places: together). What else takes a unit is not
        named: it may be a device the login is not shown."""
        if self.slot is not None and self.holder_id:
            holder, tall = self.holder, self.tall
            size = holder.tall
            if not 1 <= self.slot <= size - tall + 1:
                raise ValidationError({'slot': f'{holder.name} has {size} units: {"a device" if tall == 1 else f"a device {tall} units high"} goes in U1 to U{size - tall + 1}.'})
            mine = set(range(self.slot, self.slot + tall))
            for other in Device.objects.filter(holder=holder, slot__isnull=False).exclude(pk=self.pk):
                if mine & set(range(other.slot, other.slot + other.tall)):
                    raise ValidationError({'slot': f'U{max(mine & set(range(other.slot, other.slot + other.tall)))} of {holder.name} is already taken.'})
        if self.pk and self.type_id and self.type.role == 'rack' and self.held.filter(slot__isnull=False).exists():
            top = max(d.slot + d.tall - 1 for d in self.held.filter(slot__isnull=False))
            if top > self.tall:
                raise ValidationError({'units': f'{self.name} holds a device at U{top}: it cannot be shorter than that.'})

    def clean(self):
        check_route(self.route)
        self.clean_holding()
        if self.x is not None and self.y is not None:        # (a missing one has already been reported as missing)
            check_place(self.x, self.y)
        self.memory, self.storage = size(self.memory), size(self.storage)
        # A cart, a storage shelf or a patch panel is never on the network (its type's role says what it is): it keeps
        # no connection, address, page or uplink, whatever its type was set to start with or it was before a retype.
        if self.type_id and self.type.role in DeviceType.OFF_NETWORK:
            self.connection, self.ip, self.dhcp, self.subnet, self.gateway, self.mac = 'none', None, False, '', None, ''
            self.drop, self.switch_port, self.links = None, None, None
        if self.aim is not None:
            view = self.VIEW
            if not (geometry.is_path([[self.aim, self.reach]]) and isinstance(self.spread, int)
                    and view['nearest'] <= self.reach <= view['farthest'] and view['narrowest'] <= self.spread <= view['widest']):
                raise ValidationError({'aim': f'A field of view is {view["narrowest"]} to {view["widest"]} degrees wide and reaches {view["nearest"]} to {view["farthest"]} feet.'})
            self.aim = round(self.aim % 360, 1)
        # A name or a model: one of the two is needed to tell it apart. With no name, it goes by its model.
        self.name = tidy(self.name)
        if not self.name:
            if not self.product_id:
                raise ValidationError({'name': 'Enter a name or select a model. At least one is required.'})
            self.name = self.product.label[:100]
        if self.subnet:         # accept 255.255.255.0, /24 or 24; keep the dotted form
            try:
                self.subnet = str(ipaddress.ip_network(f'0.0.0.0/{self.subnet.strip().lstrip("/")}').netmask)
            except ValueError:
                raise ValidationError({'subnet': 'Enter a subnet mask such as 255.255.255.0 or /24.'})
        if self.links is not None:
            self.links = tidy_links(self.links)

    def say_links(self):
        """Its links have just been said (by its form, by whoever sent a change): said as its type has them, it goes
        by its type again, and follows it from then on. Only then: what was said of it before stands through every
        other change, whatever its type comes to say."""
        if self.links is not None and self.links == self.type.links():
            self.links = None

    def its_links(self):
        """Its links, as they are said: by the device itself, or by its type."""
        return self.links if self.links is not None else self.type.links()

    def pages(self):
        """Where they lead as things stand, as [{'label': ..., 'url': ..., 'how': ...}] (see link_to): one at the
        device's own address waits until an address is known."""
        return [{'label': link['label'], 'url': url, 'how': how} for link in self.its_links() for url, how in [link_to(link['at'], self.ip)] if url]

    def own_page(self):
        """The first web page of them that is at the device's own address ('' if none is): where its address leads, in a list."""
        return next((page['url'] for page in self.pages() if page['how'] == 'web' and self.ip and urlsplit(page['url']).hostname == self.ip), '')

    @property
    def specs(self):
        return specs(self)

    @property
    def model(self):
        return self.product.label if self.product_id else ''

    @model.setter
    def model(self, said):
        """A model picked (a Product: by its number, models.Product.picked) is that model; a name typed is the catalog's
        model of exactly that name, added to the catalog if there is none (Product.named)."""
        if isinstance(said, Product):
            self.product = said
            return
        said = '' if said is None else said
        if self.product_id and ' '.join(str(said).split()) == self.product.label:
            return                              # the same model as before: nothing to look up
        self.product = Product.named(said, self.type.name if self.type_id else '')

    @property
    def traced(self):
        """True once the device is followed to a known switch port, or to a jack known to be off at the panel.
        Devices on Wi-Fi or off the network have no cable to trace."""
        if self.connection != 'wired':
            return True
        port = self.uplink()
        if port:
            return port.name != UNKNOWN_PORT
        return bool(self.drop_id and self.drop.state == 'off' and self.drop.panel_id)

    def save(self, *args, **kwargs):
        # (Some of its fields alone, as a map's Save writes what it changes: what follows a new name or model, and what
        # it holds, only where those are among them. A map's Save also says when it holds nothing: holds_nothing.)
        written = kwargs.get('update_fields')
        if self.pk and (written is None or {'name', 'product'} & set(written)):
            before = Device.objects.filter(pk=self.pk).select_related('product').first()
            # Something going by its model's name keeps doing so when the model is changed.
            if (before and before.product_id and self.product_id and before.product_id != self.product_id
                    and before.name == before.product.label[:100] == self.name):
                self.name = self.product.label[:100]
                if written is not None:
                    kwargs['update_fields'] = {*written, 'name'}
            # A cable with no jack is filed under the device's name, so a rename carries over to it.
            if before and self.drop_id and before.name and before.name != self.name:
                Drop.objects.filter(pk=self.drop_id, x=None, label=before.name).update(label=self.name)
        super().save(*args, **kwargs)
        # What it holds (in it, or stacked under it) stands where it does, in the room it is in.
        if (written is None or {'x', 'y', 'room'} & set(written)) and not getattr(self, 'holds_nothing', False):
            self.held.exclude(x=self.x, y=self.y, room_id=self.room_id).update(x=self.x, y=self.y, room_id=self.room_id)

    def uplink(self):
        """The switch port this device ultimately lands on, or None if unknown."""
        if self.drop_id and self.drop.switch_port_id:
            return self.drop.switch_port
        return self.switch_port


class Item(models.Model):
    """Something kept in a device or carried by a person, with a count: the Chromebooks in a cart, someone's
    MacBook, the spare iMacs on a storage shelf (a shelf is a device on the map, like a cart)."""
    memory = models.CharField(max_length=20, blank=True, help_text='e.g. 8 GB')
    storage = models.CharField(max_length=20, blank=True, help_text='e.g. 256 GB')
    device = models.ForeignKey(Device, null=True, blank=True, on_delete=models.CASCADE, related_name='items')
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL, related_name='items')
    name = models.CharField(max_length=140)
    quantity = models.PositiveIntegerField(default=1)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return (f'{self.quantity} × {self.label}' if self.quantity != 1 or self.device_id else self.label) + (f' ({self.notes})' if self.notes else '')

    @property
    def label(self):
        return self.product.label if self.product_id else self.name

    @property
    def specs(self):
        return specs(self)

    def same_as(self, row):
        picked = row.get('model_id')
        what = str(self.product_id) == str(picked).strip() if picked not in (None, '') else self.label == row.get('name')         # (a number that is no model's is no match: put refuses it, saying so)
        return what and (str(self.quantity), self.memory, self.storage, self.notes) == (
            str(row.get('quantity') or 1), size(row.get('memory')), size(row.get('storage')), row.get('notes') or '')

    @staticmethod
    def posted(post, prefix):
        """The lines of a page's item editor (how many, model, memory, storage, notes) as rows for fill(). A line
        that is there already says which it is ("id"), and one marked for deletion ("gone": its id) is left out. Its
        model is the one picked into its box, by its number, or else the text there taken as typed (picks)."""
        lists = {key: [' '.join(v.split()) for v in post.getlist(f'{prefix}-{key}')] for key in ('qty', 'mem', 'sto', 'id')}
        lists['inote'] = [kept_lines(v) for v in post.getlist(f'{prefix}-inote')]
        at = lambda key, n: lists[key][n] if n < len(lists[key]) else ''
        gone = set(post.getlist(f'{prefix}-gone'))
        rows = [{'id': at('id', n), 'quantity': at('qty', n), 'name': what, 'model_id': pk, 'memory': at('mem', n), 'storage': at('sto', n), 'notes': at('inote', n)}
                for n, (what, pk) in enumerate(picks(post.getlist(f'{prefix}-what'))) if (what or pk) and not (at('id', n) and at('id', n) in gone)]
        # The lines that were there first, in the order they are kept in (whichever way the page's list had been
        # sorted when it was saved); a line just added comes after them, wherever on the page its form stands.
        return sorted(rows, key=lambda row: (not row['id'], int(row['id']) if row['id'].isascii() and row['id'].isdigit() else 0))

    @staticmethod
    def keeping_details(owner, rows):
        """Rows for fill() from a login not shown details: each line's memory, storage and notes as they are, whatever
        was sent, and a new line's empty. Rows that do not say which line each is (a whole list afresh) would let
        those go, and are refused."""
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError('contents must be a list of lines, each with a name')
        if rows and not any('id' in row for row in rows):
            raise ValueError('contents must say which line each row is ("id"; none for a new one)')
        had = {str(i.pk): i for i in owner.items.all()}
        kept = []
        for row in rows:
            line = had.get(str(row.get('id') or ''))
            kept.append({**row, 'memory': line.memory if line else '', 'storage': line.storage if line else '', 'notes': line.notes if line else ''})
        return kept

    @staticmethod
    def fill(owner, rows, known=None):
        """Make what a cart or shelf holds, or a person carries, match rows of {name, model_id, quantity, memory,
        storage, notes}: see put for which model each is. A row with neither a name nor a model is passed over. Rows that
        say which line they are ("id": a person's page, the map's form) change those lines; rows that do not (a map
        file) are the whole list afresh, unless they say what is there already. known: as Product.match has it."""
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError('contents must be a list of lines, each with a name')
        device, person = (owner, None) if isinstance(owner, Device) else (None, owner)
        now = list(owner.items.select_related('product'))
        whole = [r for r in rows if r.get('name') or r.get('model_id') not in (None, '')]
        if any('id' in r for r in rows):
            # From a page that says which line each row is ("id"; none for a new one): a line is changed where it
            # stands and stays the line it was, for whoever else has it listed; one the page no longer has is deleted.
            had, kept = {str(i.pk): i for i in now}, set()
            for row in whole:
                line = had.get(str(row.get('id') or ''))
                if line is None or not line.same_as(row):
                    line = line or Item(device=device, person=person)
                    line.put(row, known)
                    line.save()
                kept.add(line.pk)
            owner.items.exclude(pk__in=kept).delete()
            return
        if len(whole) == len(rows) == len(now) and all(i.same_as(r) for i, r in zip(now, rows)):
            return                              # nothing changed: leave the lines be
        owner.items.all().delete()
        for row in whole:
            line = Item(device=device, person=person)
            line.put(row, known)
            line.save()

    def put(self, row, known=None):
        """Set this line from {name, model_id, quantity, memory, storage, notes}, as its editors send it. Its model is
        the one picked, by its number (model_id: refused if it is no longer in the catalog), or else the catalog's model of
        exactly the name typed, if there is one (Product.match: "Chargers" is no model but one called that); the name
        stays as typed, or picked, for the line to go by should its model be deleted."""
        picked = row.get('model_id')
        if picked not in (None, ''):
            product = Product.picked(picked)
        elif row.get('model_uid') or row.get('model_key'):          # (a map file's: by its uid, which travels, else by its name)
            product = Product.found(row.get('model_uid'), row.get('model_key'), row.get('name') or '')
        else:
            product = None
        name = ' '.join(str(row.get('name') or (product.label if product else '')).split())[:140]
        said = row.get('quantity')
        try:
            self.quantity = 1 if said is None or said == '' else int(said)        # (none said: one; 0 is a count, of none left)
        except (TypeError, ValueError):
            raise ValidationError(f'Enter a quantity for "{name}".')
        if not 0 <= self.quantity <= 100000:
            raise ValidationError(f'Enter a quantity from 0 to 100,000 for "{name}".')
        notes = kept_lines(row.get('notes'))
        if len(notes) > 200:                    # (refused, as too long a name is, rather than cut without a word)
            raise ValidationError(f'The notes on "{name}" are {len(notes)} characters; the maximum is 200.')
        self.product, self.name = product or Product.match(name, known), name
        self.memory, self.storage, self.notes = size(row.get('memory')), size(row.get('storage')), notes


class SwitchPort(models.Model):
    switch = models.ForeignKey(Device, on_delete=models.CASCADE, related_name='ports')
    name = models.CharField(max_length=30, help_text='Port number or name, e.g. 12 or Gi1/0/12.')
    enabled = models.BooleanField(null=True, blank=True, help_text='Unknown until checked.')
    vlan = models.CharField('VLAN', max_length=50, blank=True)

    class Meta:
        ordering = ['switch__name', 'name']
        unique_together = [('switch', 'name')]

    def __str__(self):
        if self.name == UNKNOWN_PORT:
            return f'{self.switch.name}, port unknown'
        return f'{self.switch.name} port {self.name}'

    def connected_devices(self):
        """The devices that land on this port, each marked (by) with the kind of cable that brings it here: its
        network cable, or (a phone on a phone system) another kind, into a jack that is patched to this port."""
        found = list(self.direct_devices.all())
        for device in found:
            device.by = 'network'
        for drop in self.drops.all():
            found.extend(drop.plugged_in())
        return found


class Drop(models.Model):
    """A wall jack and the permanent cable run from it: to a patch panel port for building wiring (network, phone),
    or straight to a device for any other kind (an HDMI plate to its projector)."""
    KINDS = [(key, label) for key, label, *_ in cables.KINDS]
    updated = models.DateTimeField(auto_now=True)
    kind = models.CharField(max_length=12, choices=KINDS, default='network')
    floor = models.ForeignKey(Floor, on_delete=models.CASCADE, related_name='drops')
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name='drops')
    label = models.CharField(max_length=100, help_text='What is printed on the jack, e.g. A or 22-A1. Unique within its room.')      # (a cable with no jack is filed under its device's name: as long as one of those)
    x = models.FloatField(null=True, blank=True, help_text='Where the jack is on the map. Empty = not on the map.')
    y = models.FloatField(null=True, blank=True)
    panel = models.ForeignKey(
        Device, on_delete=models.SET_NULL, null=True, blank=True, related_name='panel_drops',
        help_text='What this run ends on: a patch panel or, for a jack that is not building wiring, the device it runs to.')
    panel_port = models.CharField(max_length=30, blank=True)        # which port there (which input, on a device)
    switch_port = models.ForeignKey(
        SwitchPort, on_delete=models.SET_NULL, null=True, blank=True, related_name='drops',
        help_text='The switch port the panel port is patched to. Empty = not patched or not traced.')
    live = models.BooleanField(
        'patched', null=True, blank=True,
        help_text='Yes = patched to a switch at the panel. No = wired to the panel but left unpatched (off). '
                  'Unknown until checked.')
    route = models.JSONField(default=list, blank=True, help_text='Where the cable runs from the jack, as [[x, y], ...].')
    route_notes = models.TextField(blank=True, help_text='How the cable gets to the panel.')
    notes = models.TextField(blank=True)
    photo = reference_photo()

    def clean(self):
        check_route(self.route)
        if self.x is not None or self.y is not None:        # a jack on the map; a bare cable record has no place
            check_place(self.x, self.y)

    @property
    def bare(self):
        """True for a record of a panel port alone: no jack on the map and nothing plugged in."""
        return self.x is None and not self.devices.all()         # all(), so a prefetch is used when there is one

    @property
    def to_panel(self):
        """True for building wiring, which runs to a panel port and is patched on from there."""
        return self.kind in cables.TO_PANEL

    @property
    def state(self):
        """'on' (patched to a switch), 'off' (wired to the panel, not patched) or 'unknown'. A jack that runs
        straight to a device is on once it is known which."""
        if self.switch_port_id or self.live or (self.panel_id and not self.to_panel):
            return 'on'
        return 'off' if self.live is False else 'unknown'

    def plugged_in(self):
        """The devices plugged into this jack, each marked (by) with the kind of cable it is plugged in by: its
        network cable, or another cable of the jack's kind."""
        found = list(self.devices.all())
        for device in found:
            device.by = 'network'
        for cable in self.cables.all():
            cable.device.by = cable.kind
            found.append(cable.device)
        return found

    class Meta:
        ordering = ['floor', 'label']
        verbose_name = 'wall jack'        # labels repeat from room to room (every room has an "A"), so they are not unique

    def __str__(self):
        return f'Jack {self.label}'


class Cable(models.Model):
    """Something plugged into a device besides its place on the network: an HDMI cable to a projector, a phone
    line to its jack. It runs from the device to another device on the floor, or to a wall jack of its kind."""
    KINDS = [(key, label) for key, label, *_ in cables.KINDS if key != 'network']
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name='cables')
    kind = models.CharField(max_length=12, choices=KINDS)
    to_device = models.ForeignKey(Device, on_delete=models.CASCADE, null=True, blank=True, related_name='cables_in')
    to_jack = models.ForeignKey(Drop, on_delete=models.CASCADE, null=True, blank=True, related_name='cables')
    route = models.JSONField(default=list, blank=True, help_text='Where it runs from the device, as [[x, y], ...]. Empty = not drawn on the map.')
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['device', 'id']

    def __str__(self):
        return f'{self.get_kind_display()} from {self.device} to {self.far}'

    @property
    def far(self):
        """What it runs to."""
        return self.to_device if self.to_device_id else self.to_jack

    def clean(self):
        check_route(self.route)
        far = self.far
        if (self.to_device_id is None) == (self.to_jack_id is None):
            raise ValidationError('A cable runs to one thing: a device or a wall jack.')
        if self.to_device_id == self.device_id:
            raise ValidationError('A device cannot be connected to itself.')
        if far.floor_id != self.device.floor_id:
            raise ValidationError(f'{self.get_kind_display()} cables run between things on the same floor.')
        if self.to_jack_id and (far.x is None or far.kind != self.kind):
            raise ValidationError(f'Jack {far.label} is not {"an" if self.kind in ("hdmi", "audio", "other") else "a"} {self.get_kind_display()} jack.')


# ---------- who may do what ----------

LEVELS = [('', 'None'), ('view', 'View'), ('edit', 'Edit')]
FILE_LEVELS = [('', 'None'), ('view', 'Download'), ('edit', 'Manage')]        # (for files, looking is downloading)


class Role(models.Model):
    """What a login may see and do: its permissions. In each part of the app, nothing, looking, or changing it; whether
    it is shown the hidden buildings, and which device types; what it is shown of them, and of people; and what else
    it may do.

    Two are presets, built in: Email logins (key 'email'), what everyone in People who logs in with their email may
    do unless given more (inventory/logins.py), and Guest ('guest'), the "Continue as guest" button. Any other is one
    account's own (custom: no key), made when its permissions are set one by one. An admin has none: an admin may do
    everything (access.Everything). The presets start as DEFAULTS, and go back to them with Reset to default.

    Nothing is tied to anything else: a login may edit the map without being shown network addresses, say; it then
    changes only what it is shown (access.writable). Files are of three kinds here: the general ones (and, beside them,
    each building's, which its managers manage: downloads.manages); Devices & models, a device's own or every
    device's of one model (a configuration can hold passwords); and a login's own (My files: own_files), which nobody
    but that login and whoever has Settings may have."""
    PARTS = {'map': 'Map', 'inventory': 'Inventory', 'people': 'People', 'downloads': 'General', 'device_files': 'Devices & models'}
    FILES = ('downloads', 'device_files')          # the parts that are files: None, Download or Manage (FILE_LEVELS)
    # What else it is shown, and may do, each on or off (what each is called: permissions.GROUPS).
    FLAGS = ('details', 'wiring', 'addresses', 'people_email', 'people_phone', 'equipment', 'own_files', 'exports', 'settings')
    key = models.CharField(max_length=10, null=True, blank=True, unique=True, editable=False)     # 'email' or 'guest' for a preset
    name = models.CharField(max_length=40, blank=True)           # a preset's: a login's own needs none
    map = models.CharField(max_length=4, choices=LEVELS, blank=True, default='view')
    inventory = models.CharField(max_length=4, choices=LEVELS, blank=True, default='')
    people = models.CharField(max_length=4, choices=LEVELS, blank=True, default='')
    downloads = models.CharField('general files', max_length=4, choices=FILE_LEVELS, blank=True, default='view')
    device_files = models.CharField('device & model files', max_length=4, choices=FILE_LEVELS, blank=True, default='')
    hidden_buildings = models.BooleanField('hidden buildings', default=False, help_text='Shown the buildings set to hidden on Settings → Buildings.')
    all_types = models.BooleanField('every device type', default=True, help_text='Shown every device type, those added later too.')
    types = models.ManyToManyField('DeviceType', blank=True, related_name='roles', help_text='The device types it is shown, unless it is shown every one.')
    details = models.BooleanField(default=False, help_text="Notes of devices, rooms and people; photos of devices and rooms (people's go with People); camera views.")
    wiring = models.BooleanField(default=False, help_text='Wall jacks, cables, patch panels and switch ports.')
    addresses = models.BooleanField(default=False, help_text='Network addresses (IP, subnet, gateway, MAC) and the pages devices serve at them.')
    people_email = models.BooleanField("people's email addresses", default=False)
    people_phone = models.BooleanField("people's phone numbers", default=False)
    equipment = models.BooleanField('who has what', default=False, help_text='The devices assigned to people, and what they carry.')
    own_files = models.BooleanField('my files', default=False, help_text='Files of its own, which it manages: an email login\'s are its person\'s, a local account\'s its own.')
    exports = models.BooleanField(default=False, help_text='Exports lists as Excel, CSV or PDF.')
    file_each = models.PositiveIntegerField('largest file', default=5, help_text='In GB: how large one file it adds may be.')
    files_all = models.PositiveIntegerField('files in all', null=True, blank=True, default=50, help_text='In GB: how much the files it has added may take in all. Empty: no limit.')
    settings = models.BooleanField(default=False, help_text='Settings: everything an admin can do there, and every person\'s files.')

    # What each preset starts as, and goes back to (its device types are matched by name: Role.TYPES).
    DEFAULTS = {
        'email': {'name': 'Email logins', 'map': 'view', 'inventory': '', 'people': 'view', 'downloads': 'view', 'device_files': '', 'hidden_buildings': False,
                  'all_types': False, 'details': False, 'wiring': False, 'addresses': False, 'people_email': True, 'people_phone': False,
                  'equipment': False, 'own_files': False, 'exports': False, 'settings': False, 'file_each': 5, 'files_all': 50},
        'guest': {'name': 'Guest', 'map': 'view', 'inventory': '', 'people': '', 'downloads': '', 'device_files': '', 'hidden_buildings': False,
                  'all_types': False, 'details': False, 'wiring': False, 'addresses': False, 'people_email': False, 'people_phone': False,
                  'equipment': False, 'own_files': False, 'exports': False, 'settings': False, 'file_each': 5, 'files_all': 50},
    }
    TYPES = {'email': models.Q(name__icontains='access point') | models.Q(name__icontains='printer') | models.Q(name__icontains='phone'),
             'guest': models.Q(pk__in=[])}          # the device types a preset is shown to begin with: email logins, to find the way

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name or 'Custom'

    SIZES = ('file_each', 'files_all')          # what its uploads may come to, in GB (an admin's: hosting, admin_file_each and admin_files_all)
    VALUES = ('map', 'inventory', 'people', 'downloads', 'device_files', 'hidden_buildings', 'all_types', *FLAGS, *SIZES)

    def values(self):
        """Its permissions, as the permissions window has them: {field: value}, and 'types', the ids of its device types."""
        return {**{f: getattr(self, f) for f in self.VALUES}, 'types': sorted(self.types.values_list('pk', flat=True)) if self.pk else []}

    def reset(self):
        """A preset as it starts (DEFAULTS), its device types among them. Saved."""
        for f, value in self.DEFAULTS[self.key].items():
            setattr(self, f, value)
        self.save()
        self.types.set(DeviceType.objects.filter(self.TYPES[self.key]))
        return self


class Account(models.Model):
    """Which permissions a login has (role: a preset, or its own), and whose login it is. An admin has no permissions
    here (role: none), as an admin may do everything; nor a row at all, until its own switch is turned on: My files
    (own_files), which an admin has only if it wants them (any other login's are its permissions': Role.own_files). An
    email login is a person's (person): it is made and kept by inventory/logins.py, and goes with them. One set up while
    new accounts wait for approval (Settings → Users & permissions) waits for an admin (waiting: since when, and from
    where), nobody let in by it, with what its person changed as they set it up held beside it (held, held_photo), out
    of People, until an admin approves it (which writes that into People) or denies it (logins.approve, deny). One
    renamed as its person's address changed keeps the address it had (was), which no longer logs in, to be said."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name='account')
    role = models.ForeignKey(Role, null=True, blank=True, on_delete=models.PROTECT, related_name='accounts', help_text="None for an admin's.")
    own_files = models.BooleanField('my files', default=False, help_text="An admin's: whether it has files of its own (My files).")
    person = models.OneToOneField('Person', null=True, blank=True, on_delete=models.CASCADE, related_name='login',
                                  help_text='The person whose email login this is (inventory/logins.py).')
    waiting = models.DateTimeField(null=True, blank=True, help_text='When it was set up, while it waits for an admin to approve it; none once approved, or never asked to wait.')
    waiting_from = models.CharField(max_length=45, blank=True, help_text='The address it was set up from, while it waits.')
    held = models.JSONField(default=dict, blank=True, help_text='What its person changed as they set it up, while it waits: first, last, phone, email.')
    held_photo = PictureField(upload_to=KeptIn('people'), blank=True, most=480, validators=PICTURES, help_text='The photo its person chose as they set it up, while it waits.')
    was = models.CharField(max_length=150, blank=True, help_text='The address it was named by before the one it has now, where it was renamed (logins.sync).')


# ---------- files to download ----------

@deconstructible
class KeptFiles(FileSystemStorage):
    """Where uploaded files are kept: files/ in the data folder, wherever that is when one is asked for. They are
    never served from there as they stand: each is handed out at its own address, to whoever its link lets in
    (links.given, downloads.handed_out)."""
    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        return hosting.DATA / 'files'

    @property
    def location(self):
        return str(Path(self.base_location).resolve())


def kept_files():
    return KeptFiles()


FILE_LETTERS = 'abcdefghijkmnpqrstuvwxyz23456789'
# What kept_as makes a name into, and nothing else: its own name, made safe, a dash and seven letters, perhaps the
# letters the storage adds should that ever be taken, and its ending. A backup, a restore and a map file take in
# a file by such a name only (never ".", "..", or anything with a folder in it).
KEPT_NAME = re.compile(r'[\w.-]+-[a-z2-9]{7}(?:_[A-Za-z0-9]{7})?(?:\.[a-z0-9]{1,16})?')


def kept_as(instance, filename):
    """What an uploaded file is kept as: its own name, made safe, with a few letters added that no other has. No two
    files ever share a name, and a file never changes under one, so a backup keeps each once (like the pictures)."""
    try:
        safe = get_valid_filename(Path(str(filename)).name)
    except SuspiciousFileOperation:
        safe = 'file'
    stem, dot, ending = safe.rpartition('.')
    if not dot:
        stem, ending = ending, ''
    ending = re.sub(r'[^a-z0-9]', '', ending.lower())[:16]
    stem = re.sub(r'-[a-z0-9]{7}$', '', stem)[:80]
    while len(stem.encode()) > 160:         # (and by what it takes on a disk, whose names hold 255 bytes with what is added: 80 letters of another script are 240)
        stem = stem[:-1]
    return f'{stem or "file"}-{get_random_string(7, FILE_LETTERS)}' + (f'.{ending}' if ending else '')


def split_name(name):
    """A file's name as the part that may be renamed and its ending, which may not: ('Bell schedule', 'pdf');
    ('README', '') for one with none. An ending is what follows the last dot, if it is up to ten letters and digits
    with a letter among them (so "Report v1.2" has none, and "photo.7z" has one)."""
    stem, dot, ending = name.rpartition('.')
    return (stem, ending) if dot and stem.strip('.') and len(ending) <= 10 and ending.isascii() and ending.isalnum() and not ending.isdigit() else (name, '')


# What may not stand in a name, besides a slash: line breaks and every other control character, the separators of
# lines and paragraphs, and every character that is not drawn but changes how the writing is shown (Unicode's format
# characters): the marks that turn writing round, which can make "exe.pdf" of a name ending in .exe, and those that
# take no room, which make an "HR" with a zero-width space in it a name other than "HR" that looks the same. Nor
# may anything drawn as a slash stand in one.
UNSAID = ('Cc', 'Cf', 'Cs', 'Zl', 'Zp')
SLASHES = '/\\\u2044\u2215\u2216\u2571\u2572\u29f8\u29f9\ufe68\uff0f\uff3c'


def unsaid(text):
    """Whether a name holds a character no name may (UNSAID)."""
    return any(unicodedata.category(c) in UNSAID for c in str(text))


def tidy(name):
    """A name as it is kept wherever one is typed outside Downloads (a building, a floor, a room, a person, a device, a
    model, a type): its spaces made one and none round it, and without the characters that are not drawn (UNSAID: a
    zero-width space pasted with it, a mark that turns the writing round), which would make it a name other than the
    one it reads as. They are left out rather than refused: nothing that is seen changes, and a name saved or brought
    in with one (a map file from before) is still taken."""
    return ' '.join(''.join(c for c in str(name or '') if c.isspace() or unicodedata.category(c) not in UNSAID).split())


def named(name):
    """A name as it is kept: without the spaces round it, and in one Unicode form (NFC), so that a name typed on one
    computer is the same name typed on another (where an "é" may arrive as an "e" and its accent)."""
    return unicodedata.normalize('NFC', str(name)).strip()


def same(name):
    """What a name is known by in its place, where two names that differ only in capitalization, in Unicode form, or
    in how a letter is written (full width, a ligature) are one: "Guide.pdf", "GUIDE.PDF" and "Ｇuide.pdf"."""
    return unicodedata.normalize('NFKC', unicodedata.normalize('NFKC', str(name)).casefold())


def reserved(name):
    """Whether a name is one of the words that lead to the other places (RESERVED), or would pass for one: with a dot
    or a space after it, which some systems let go of."""
    return same(name).rstrip('. ') in RESERVED


def name_refused(name, what='file'):
    """Why a file or a folder (what) may not be called this, or '' if it may: what its address and the disk it is
    kept on allow (anything but a slash or a backslash, up to 255 bytes, never . or ..), and no line breaks or other
    control characters."""
    if not name.strip():
        return f'A {what} needs a name.'
    if any(c in SLASHES for c in name):
        return f'A {what} name can\'t contain a slash (/ or \\), or anything drawn like one.'
    if unsaid(name):
        return f'A {what} name can\'t contain line breaks, control characters, or characters that are not drawn (such as a zero-width space).'
    if not name.strip('.'):
        return f'A {what} name needs more than dots.'
    if len(name.encode()) > 255:
        return f'"{name[:40]}…" is too long: a {what} name can be up to 255 bytes.'
    return ''


def fitted(stem, ending, number=None):
    """A name made of a stem, a number if it is another of one name ("Guide (2).pdf"), and an ending: the stem cut
    short if the whole would be longer than 255 bytes, and never the number or the ending (a number cut off would
    give back the name it was numbering, and the numbering would go round for ever)."""
    tail = (f' ({number})' if number else '') + (f'.{ending}' if ending else '')
    if len((stem + tail).encode()) <= 255:
        return stem + tail
    while stem and len((stem + tail).encode()) > 255:
        stem = stem[:-1]
    return stem.rstrip() + tail


NUMBERED = 1000         # how far a name is numbered ("Guide (1000).pdf") before it is refused: a guard, far past any real folder


# The words that lead from the top of General to the other places (inventory/paths.py): nothing there may be
# called one of them, in any capitalization.
RESERVED = ('buildings', 'people', 'accounts', 'models', 'devices')
DEPTH = 10              # how many folders deep a file may be: more than any filing needs, and a guard against a folder in itself, made by hand
# A tag's colors, as a Mac's are (each drawn in a token of its own: tokens.css), in the order new tags are given them.
TAG_COLORS = [('red', 'Red'), ('orange', 'Orange'), ('yellow', 'Yellow'), ('green', 'Green'), ('blue', 'Blue'), ('purple', 'Purple'), ('gray', 'Gray')]
TINTS = {'red': 'var(--tag-red)', 'orange': 'var(--tag-orange)', 'yellow': 'var(--tag-yellow)', 'green': 'var(--tag-green)', 'blue': 'var(--tag-blue)',
         'purple': 'var(--tag-purple)', 'gray': 'var(--tag-gray)'}


class Place:
    """Where a file is kept, by what it is tied to (one thing at most):

        general     nothing: apps, installers, licenses, OS images (General)
        building    a building: its forms, its schedules (its directory, beside the general files)
        person      a person: their documents, their videos (My files, to them)
        account     a local account: its own (My files, to it)
        model       a model: for every device of it (a driver, its firmware)
        device      a device: its own (a switch's configuration, which can hold passwords)

    The first four have folders (Folder) and tags (Tag), each place its own; a model's and a device's files are one
    list. thing: what it is tied to (None for the general files). Two are the same place when they are of the same
    thing. Its address, and who may have it, are inventory/paths.py's and inventory/downloads.py's."""
    KINDS = ('general', 'building', 'person', 'account', 'model', 'device')
    FOLDERS = ('general', 'building', 'person', 'account')
    TIES = {'building': 'building', 'person': 'person', 'account': 'account', 'model': 'product', 'device': 'device'}       # (the field of a file that ties it to each)

    def __init__(self, kind, thing=None):
        self.kind, self.thing = kind, thing

    def __eq__(self, other):
        return isinstance(other, Place) and (self.kind, self.pk) == (other.kind, other.pk)

    def __hash__(self):
        return hash((self.kind, self.pk))

    def __repr__(self):
        return f'Place({self.kind!r}, {self.pk})'

    @property
    def pk(self):
        return getattr(self.thing, 'pk', None)

    @property
    def has_folders(self):
        return self.kind in self.FOLDERS

    @property
    def name(self):
        """What it is called: "General", "Lakeview", "Jane Doe", "library-desk", "HP LaserJet Pro M402n", "CORE-1"."""
        return {'general': lambda t: 'General', 'building': lambda t: t.name, 'person': lambda t: t.name, 'account': lambda t: t.username,
                'model': lambda t: t.label, 'device': lambda t: t.name}[self.kind](self.thing)

    def files(self):
        """As a filter of files (Download): those kept here."""
        if self.kind == 'general':
            return models.Q(device=None, product=None, person=None, building=None, account=None)
        if self.kind == 'model':
            return models.Q(device=None, person=None, building=None, account=None, product=self.thing)
        return models.Q(**{self.TIES[self.kind]: self.thing})

    def kept(self):
        """As a filter of folders or tags (of the four places that have them): those of this place."""
        if self.kind == 'general':
            return models.Q(building=None, person=None, account=None)
        return models.Q(**{self.kind: self.thing})

    def tie(self):
        """What a file, a folder or a tag made here is given: {'building': ...}; nothing, for the general files."""
        return {} if self.kind == 'general' else {self.TIES[self.kind]: self.thing}

    @staticmethod
    def of(row):
        """The place of a file, a folder or a tag."""
        for kind in ('device', 'person', 'account', 'building'):
            if getattr(row, f'{kind}_id', None):
                return Place(kind, getattr(row, kind))
        return Place('model', row.product) if getattr(row, 'product_id', None) else Place('general')


def taken(name, place, folder, besides=None):
    """Whether a file or a folder in a folder of a place (folder None: its top) has this name, in any capitalization
    and Unicode form, but for besides (a file or a folder being renamed or moved, whose own name is no obstacle); or,
    at the top of General, it is one of the words that lead to the other places (RESERVED). Asked of the
    database by each one's key, as a folder of thousands is asked."""
    key = same(name)
    if place.kind == 'general' and folder is None and reserved(name):
        return True
    files = Download.objects.filter(place.files(), folder=folder, key=key)
    folders = Folder.objects.filter(place.kept(), parent=folder, key=key) if place.has_folders else Folder.objects.none()
    if isinstance(besides, Download):
        files = files.exclude(pk=besides.pk)
    elif isinstance(besides, Folder):
        folders = folders.exclude(pk=besides.pk)
    return files.exists() or folders.exists()


def name_taken(name, place, folder, besides=None):
    """Why a file or a folder may not be called this here, or '': a word kept for other places' addresses, at the top
    of General, or a name another file or folder has in the same folder."""
    if place.kind == 'general' and folder is None and reserved(name):
        return (f'"{name}" can\'t be a name at the top of General: the addresses of the files of buildings, people, '
                'accounts, models and devices begin with those words. Choose another name, or put it in a folder.')
    if taken(name, place, folder, besides):
        return f'There is already a file or folder named "{name}" {where_in(place, folder)}.'
    return ''


class Folder(models.Model):
    """A folder of files, in a place that has them (the general files, a building's, a person's or a local account's
    own: Place), at its top or in another folder of the same place, up to DEPTH deep. Its name is a part of the address
    of everything in it (inventory/paths.py), so no two in one folder share a name (nor a folder and a file), in any
    capitalization. Deleted, it takes everything in it with it. It carries tags of its place, as a file does.

    It has an access of its own, or none, as a file has (Download.ACCESS), and whether it is for the network alone:
    what every file and folder in it follows where it has none of its own (inventory/links.py, Rules), and what its own
    address gives someone not logged in, a page of what it shares (links.shared)."""
    name = models.CharField(max_length=255)
    key = models.CharField(max_length=1020, editable=False, default='')        # its name as same() knows it: what it is found by in its parent (paths.resolve)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.CASCADE, related_name='folders', help_text='The folder it is in; none at the top of its place.')
    building = models.ForeignKey(Building, null=True, blank=True, on_delete=models.CASCADE, related_name='folders')
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.CASCADE, related_name='folders')
    account = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name='folders')
    added = models.DateTimeField(auto_now_add=True)
    added_by = models.CharField(max_length=150, blank=True)
    tags = models.ManyToManyField('Tag', blank=True, related_name='folders')
    access = models.CharField(max_length=8, choices=[('', 'Default'), ('public', 'Public'), ('password', 'Password'), ('signed', 'Signed in'), ('admins', 'Admins only')],
                              blank=True, default='', help_text="Who its link lets in, and the links of what is in it with none of its own; none: as the folder it is in, or its collection.")
    inside = models.BooleanField(null=True, blank=True, default=None, help_text='Whether it, and what is in it with no say of its own, is for the network alone; none: as its access.')
    password = models.CharField(max_length=128, blank=True, default='', help_text='The hash of its own password, with Password as its access.')

    class Meta:
        ordering = ['name']
        indexes = [models.Index(fields=['parent', 'key'], name='folder_in_parent')]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.key = same(self.name)
        super().save(*args, **kwargs)

    @property
    def place(self):
        return Place.of(self)

    def chain(self):
        """The folders from the top of its place down to this one, this one last."""
        found, at, seen = [], self, set()
        while at is not None and at.pk not in seen:
            seen.add(at.pk)
            found.append(at)
            at = at.parent
        return found[::-1]

    def under(self):
        """The ids of this folder and of every folder in it, however deep."""
        found, level = {self.pk}, {self.pk}
        while level:
            level = set(Folder.objects.filter(parent__in=level).exclude(pk__in=found).values_list('pk', flat=True))
            found |= level
        return found

    def deepest(self):
        """The folder furthest down in it (itself, for one with none in it; of several as deep, the first by name), and
        how many folders deep it goes, itself among them."""
        n, level, last = 0, [self], [self]
        while level and n <= DEPTH:             # (and no further than past the deepest a folder may go: a folder in itself, made by hand, ends)
            n, last = n + 1, level
            level = list(Folder.objects.filter(parent__in=[f.pk for f in level]).order_by('name')) if self.pk else []
        return min(last, key=lambda f: f.name), n

    def clean_fields(self, exclude=None):
        super().clean_fields(exclude={*(exclude or ()), 'name'})          # (its name is judged once, in words of its own: clean, name_refused)

    def clean(self):
        self.name = named(self.name)
        ties = [kind for kind in ('person', 'account', 'building') if getattr(self, f'{kind}_id')]
        for kind in ties[1:]:            # (in one place at most: the first of these it is given)
            setattr(self, kind, None)
        refused = name_refused(self.name, 'folder')
        if refused:
            raise ValidationError(refused)
        if self.parent_id:
            if Place.of(self.parent) != self.place:
                raise ValidationError(f'"{self.name}" cannot be put in a folder of another place.')
            if self.pk and self.parent_id in self.under():
                raise ValidationError(f'"{self.name}" cannot be put in itself, or in a folder inside it.')
        depth = len(self.parent.chain()) if self.parent_id else 0
        deep, height = self.deepest()
        if depth + height > DEPTH:          # (said of the folder that would be too deep: the one put there, or one in it)
            raise ValidationError(f'"{deep.name}"{f" (in {self.name})" if deep is not self else ""} would be {depth + height} folders deep: folders go up to {DEPTH} deep.')
        taken = name_taken(self.name, self.place, self.parent, besides=self)
        if taken:
            raise ValidationError(taken)


def where_in(place, folder):
    """A folder of a place, as a message names it: "in HR", "in General", "in the files of Lakeview"."""
    if folder is not None:
        return f'in {folder.name}'
    return 'in General' if place.kind == 'general' else f'in the files of {place.name}'


class Tag(models.Model):
    """A tag a file or a folder carries, as a Mac's do: a name and one of a few colors (TAG_COLORS), shown as a dot with
    its name. Each carries any number of them; choosing one lists what carries it in what is open, and the folders that
    hold something that does. Each place with folders has tags of its own (a person's are theirs alone, and so is what
    they are called), one to a name in any capitalization; one that no file and no folder carries any longer goes."""
    name = models.CharField(max_length=40)
    key = models.CharField(max_length=160, editable=False, default='', db_index=True)        # its name as same() knows it: one to a place
    color = models.CharField(max_length=6, choices=TAG_COLORS, default='gray')
    building = models.ForeignKey(Building, null=True, blank=True, on_delete=models.CASCADE, related_name='tags')
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.CASCADE, related_name='tags')
    account = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name='tags')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.key = same(self.name)
        super().save(*args, **kwargs)

    @property
    def place(self):
        return Place.of(self)

    @property
    def tint(self):
        return TINTS.get(self.color, TINTS['gray'])

    def clean_fields(self, exclude=None):
        super().clean_fields(exclude={*(exclude or ()), 'name'})          # (its name is judged once, in words of its own: clean)

    def clean(self):
        self.name = ' '.join(named(self.name).split())
        if not self.name:
            raise ValidationError('A tag needs a name.')
        if len(self.name) > 40:         # (refused, not cut: cut, two names alike in their first 40 letters would be one tag, with nothing said)
            raise ValidationError(f'"{self.name[:40]}…" is too long: a tag\'s name can be up to 40 characters.')
        if unsaid(self.name):
            raise ValidationError('A tag\'s name can\'t contain control characters, or characters that are not drawn (such as a zero-width space).')
        if self.color not in TINTS:
            raise ValidationError(f'"{self.color}" is not one of the colors a tag can have.')
        if Tag.objects.filter(self.place.kept(), key=same(self.name)).exclude(pk=self.pk).exists():
            raise ValidationError(f'There is already a tag named "{self.name}" here.')


class Download(models.Model):
    """A file kept here to be downloaded: an app, an installer, a license, an OS image, firmware, a configuration,
    a teacher's videos and documents.

    It is kept in one place, by what it is tied to (one thing at most: Place): nothing (a general file), a building, a
    person, a local account, a model or a device; in the first four, in one of its folders or at its top. Who may
    have which is said by the permissions (inventory/downloads.py: sees, manages): a model's is shown with the model
    and with each of its devices, and a device's only with that device, to whoever sees the device; a person's and
    an account's own are theirs (My files) and the logins with Settings'. Each goes with what it is tied to, and
    with its folder: deleted with the device, the model, the building, the person, the account or the folder.

    It has one name, its own (filename): what it is listed as, downloaded as, and the last part of its address.
    Renamed, it keeps its ending (.pdf); no two in one folder share one, nor a file and a folder, in any
    capitalization. It carries any number of tags of its place.

    Its address is its link, and its access says who the link lets in (ACCESS: inventory/links.py): one of its own, or
    none, and then its folder's (the nearest up with one), or its collection's default (Settings → Users & permissions);
    and so does inside, whether it is for the network alone, for everyone. With a password of its own, the password's
    hash is kept, never the password."""
    ACCESS = [('', 'Default'), ('public', 'Public'), ('password', 'Password'), ('signed', 'Signed in'), ('admins', 'Admins only')]
    file = models.FileField(upload_to=kept_as, storage=kept_files, max_length=200)
    filename = models.CharField('name', max_length=255, help_text='Its name: what it is listed and downloaded as. Renamed, it keeps its ending.')
    key = models.CharField(max_length=1020, editable=False, default='')        # its name as same() knows it: what it is found by in its folder (paths.resolve)
    size = models.BigIntegerField(default=0)
    sha256 = models.CharField('SHA-256', max_length=64, blank=True)
    notes = models.TextField(blank=True)
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.CASCADE, related_name='downloads', verbose_name='model',      # (a model's files go with it, as a device's do: left behind, they would be general files)
                                help_text='The model it is for, if it is for every device of one: it is then shown with that model and each of its devices.')
    device = models.ForeignKey(Device, null=True, blank=True, on_delete=models.CASCADE, related_name='downloads')
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.CASCADE, related_name='downloads',
                               help_text='The person it is kept for, if it is theirs: their documents, their videos.')
    building = models.ForeignKey(Building, null=True, blank=True, on_delete=models.CASCADE, related_name='downloads',
                                 help_text='The building it is kept for, if it is in its directory: its forms, its schedules.')
    account = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name='downloads',
                                help_text='The local account it is kept for, if it is that account\'s own.')
    folder = models.ForeignKey(Folder, null=True, blank=True, on_delete=models.CASCADE, related_name='files', help_text='The folder it is in; none at the top of its place.')
    tags = models.ManyToManyField(Tag, blank=True, related_name='files')
    added = models.DateTimeField(auto_now_add=True)
    added_by = models.CharField(max_length=150, blank=True)
    uploader = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='uploads',
                                 help_text='The login that added it: what it adds counts against how much its files may take in all (downloads.room).')
    updated = models.DateTimeField(auto_now=True)
    access = models.CharField(max_length=8, choices=ACCESS, blank=True, default='', help_text="Who its link lets in; none: its collection's default.")
    inside = models.BooleanField(null=True, blank=True, default=None, help_text="Whether it is for the network alone, for everyone; none: its folder's, or its collection's default.")
    password = models.CharField(max_length=128, blank=True, default='', help_text='The hash of its own password, with Password as its access.')

    class Meta:
        ordering = ['filename']
        indexes = [models.Index(fields=['folder', 'key'], name='file_in_folder')]

    def __str__(self):
        return self.filename

    def save(self, *args, **kwargs):
        self.key = same(self.filename)
        super().save(*args, **kwargs)

    def clean_fields(self, exclude=None):
        super().clean_fields(exclude={*(exclude or ()), 'filename'})          # (its name is judged once, in words of its own: clean, name_refused)

    def clean(self):
        self.filename = named(self.filename)
        ties = [kind for kind in ('device', 'person', 'account', 'building', 'product') if getattr(self, f'{kind}_id')]
        for kind in ties[1:]:            # (tied to one thing at most: a device's own is its device's alone, and so on)
            setattr(self, kind, None)
        place = self.place
        if self.folder_id and (not place.has_folders or Place.of(self.folder) != place):
            raise ValidationError(f'"{self.filename}" cannot be put in a folder of another place.')
        refused = name_refused(self.filename) or name_taken(self.filename, place, self.folder, besides=self)
        if refused:
            raise ValidationError(refused)

    @property
    def place(self):
        return Place.of(self)

    @property
    def where(self):
        """Its place, as a message names it: "in HR", "in General", "for CORE-1", "for every HP M402n"."""
        return (f'for {self.device.name}' if self.device_id else f'for every {self.product.label}' if self.place.kind == 'model'
                else where_in(self.place, self.folder))

    def free_name(self, name):
        """The name a file just added takes: its own, or, if one in its folder has it, with a number, as a browser
        saves a second download of the same name: "Bell schedule (2).pdf"."""
        stem, ending = split_name(named(name))
        place = self.place
        # (What it could meet, numbered, read at once: the files and folders there whose names begin as its own does,
        # its first letters (a long name is cut short to make room for its number, never shorter than these); the
        # number is found among them here, and the database is asked one question, however many there are.)
        start = same(stem[:48])[:-2]
        files = Download.objects.filter(place.files(), folder=self.folder, key__startswith=start).exclude(pk=self.pk).values_list('key', flat=True)
        folders = Folder.objects.filter(place.kept(), parent=self.folder, key__startswith=start).values_list('key', flat=True) if place.has_folders else []
        keys = {*files, *folders}
        top = place.kind == 'general' and self.folder_id is None
        found = fitted(stem, ending)
        for n in range(2, NUMBERED + 2):
            if same(found) not in keys and not (top and reserved(found)):
                return found
            found = fitted(stem, ending, n)
        raise ValidationError(f'Too many files {where_in(place, self.folder)} are called "{fitted(stem, ending)}". Rename some of them first.')

    @property
    def stem(self):
        """The part of its name that may be renamed (all of it, for a name with no ending)."""
        return split_name(self.filename)[0]

    @property
    def suffix(self):
        """Its ending as it stands after the name, with its dot: ".pdf"; nothing for a name with none."""
        ending = split_name(self.filename)[1]
        return f'.{ending}' if ending else ''

    @property
    def tied(self):
        """Whether it is tied to something, and so not a general file."""
        return self.place.kind != 'general'

    @property
    def ending(self):
        """What kind of file it is, by its name: EXE, PDF, BIN. Nothing for a name with no ending."""
        return split_name(self.filename)[1].upper()


@receiver(m2m_changed, sender=Person.rooms.through)
def rooms_in_their_building(sender, instance, action, reverse, pk_set, **kwargs):
    """Every room of someone's is in the building they are based in, whatever gives it them: someone based in no
    building is based in the building of the room they are given, and a room of another building than theirs is
    refused. (Where giving it means moving them, people.move bases them there first, letting go of their rooms in the
    other.) Asked once for all the rooms, or all the people, of one change. What it says names no building: it is the
    last word on a change that whoever made it may not be shown all of (every save checks first, and says why)."""
    if action != 'pre_add' or not pk_set:
        return
    if reverse:             # (a room's people: room.people.add or set)
        here = instance.floor.building_id
        them = Person.objects.filter(pk__in=pk_set).exclude(building_id=here)
        elsewhere = them.exclude(building=None).first()
        if elsewhere is not None:
            raise ValidationError(f'{elsewhere.name} is based in another building than the room: move them there first.')
        them.update(building_id=here)
        return
    buildings = set(Room.objects.filter(pk__in=pk_set).values_list('floor__building_id', flat=True))
    if instance.building_id is None and len(buildings) == 1:
        instance.building_id = next(iter(buildings))
        Person.objects.filter(pk=instance.pk).update(building_id=instance.building_id)
    elif buildings - {instance.building_id}:
        raise ValidationError(f'{instance.name} is based in another building than the room given them: move them there first.' if instance.building_id is not None
                              else f'{instance.name} can be given rooms of one building only: these are in several.')


def _rooms_changed(rooms):
    """Mark rooms as changed now (Room.updated), with nothing else of them saved."""
    from django.utils import timezone
    if rooms:
        Room.objects.filter(pk__in=list(rooms)).update(updated=timezone.now())


@receiver(m2m_changed, sender=Person.rooms.through)
def rooms_follow_their_people(sender, instance, action, reverse, pk_set, **kwargs):
    """Who is based in a room is part of that room: its panel on the map shows them, and saves them whole. So a room
    whose people change, by whatever road (People, an import, a merge, the map itself), is marked as changed, and a
    panel opened before that is refused when it is saved (pages.check_seen) rather than putting back who was in the
    room then, and taking out whoever was put there since."""
    if action in ('post_add', 'post_remove'):
        _rooms_changed([instance.pk] if reverse else pk_set)
    elif action == 'pre_clear':             # (afterward there is no telling which rooms they were)
        _rooms_changed([instance.pk] if reverse else instance.rooms.values_list('pk', flat=True))


@receiver(pre_delete, sender=Person)
def _their_rooms_changed(sender, instance, **kwargs):
    """Someone deleted leaves their rooms without a word from those rooms (no m2m_changed is sent): marked likewise."""
    if instance.pk:
        _rooms_changed(instance.rooms.values_list('pk', flat=True))


@receiver(pre_delete, sender=Device)
def _held_let_go(sender, instance, **kwargs):
    """A holder deleted leaves what it held where it stood, in nothing (Device.holder): with no place in a rack. A
    stack's top deleted, or something in a stack, leaves the rest of the stack standing as it stood (post_delete)."""
    if instance.pk:
        Device.objects.filter(holder=instance, place=None).update(slot=None)
        if not instance.holds:
            top = instance.holder if instance.stacked else instance
            rest = [d for d in top.stack() if d.pk != instance.pk]
            instance.left = (rest, (top.x, top.y, top.room_id)) if rest else None


@receiver(post_delete, sender=Device)
def _stack_closes_up(sender, instance, **kwargs):
    """What was in the same stack as a device deleted stands as it stood: the next in it is the top if the top was
    deleted, and the rest are under it in their order, with no gap. (Deleted along with it, as a whole floor is, it
    is written to nothing.)"""
    left = getattr(instance, 'left', None)
    if left:
        stack_up(*left)


def stack_up(devices, spot):
    """Make the devices one stack, top first, standing at spot (x, y, room id): the first its top, in nothing; the
    others under it in this order, from place 1. A device alone is just itself, standing there. What differs is
    written at once, and nothing is judged: whoever calls it has seen to the rules (the map's steps, settle_stacks).
    Returns the devices that were moved, with where they stood: [(device, (x, y))]."""
    x, y, room = spot
    moved = []
    for n, d in enumerate(devices):
        now = {'holder_id': devices[0].pk if n else None, 'place': n or None, 'slot': None, 'x': x, 'y': y, 'room_id': room}
        if any(getattr(d, key) != value for key, value in now.items()):
            if (d.x, d.y) != (x, y):
                moved.append((d, (d.x, d.y)))
            for key, value in now.items():
                setattr(d, key, value)
            Device.objects.filter(pk=d.pk).update(**now)
    return moved


def settle_stacks(floor, touched, ordered=(), before=None):
    """The stacks on a floor that touched devices (by id) were or are in, or top, as the rules have them once a
    map's Save has put everything it sent in place (map_page.set_places), or a map file has been read: what is under
    a device that is itself under another goes under that one's top (a stack put on another whole, with what the
    login was not shown of it), just after the device it came after in its own stack (before: {id: (holder id,
    place)} as everything stood before the Save; else just after the one it was under); each stack's places run from
    1 with no gap, in the order they were given (ordered: the devices whose place was sent, which come after one
    whose place was left as it was, where two give the same); and all of it stands where its top does. What would
    still break a rule is refused, and why is said: a rack, a cart or a shelf in a stack, a stack in one of those,
    or two devices each under the other. Returns what moved, as stack_up does."""
    before = before or {}
    near = {d.pk: d for d in Device.objects.filter(floor=floor).filter(models.Q(holder__isnull=False) | models.Q(held__isnull=False))
            .select_related('type').distinct()}

    def top_of(d):
        """The top of the stack it is in (itself, if it is in none, or is in a rack, a cart or a shelf)."""
        seen = set()
        while d.holder_id in near and not near[d.holder_id].holds:
            if d.pk in seen:
                raise ValidationError(f'"{d.name}" would be in its own stack.')
            seen.add(d.pk)
            d = near[d.holder_id]
        return d

    def under(top):
        out = sorted((d for d in near.values() if d.holder_id == top.pk), key=lambda d: (d.place is None, d.place or 0, d.pk in ordered, d.pk))
        done = set()
        # (Each device brought up is looked under in its turn, so a chain of any depth comes up whole: a ← b ← c
        # sent or read in one go is one stack, not one with c still two deep.)
        while (d := next((x for x in out if x.pk not in done), None)) is not None:
            done.add(d.pk)
            for left in sorted((x for x in near.values() if x.holder_id == d.pk), key=lambda x: (x.place or 0, x.pk)):
                was = (before.get(left.pk) or (None, None))[1] or 0
                came_after = max((x for x in out if (before.get(x.pk) or (None,))[0] == d.pk and ((before[x.pk][1] or 0) < was)),
                                 key=lambda x: before[x.pk][1] or 0, default=d)
                out.insert(out.index(came_after) + 1, left)
        for d in out:
            if d.holds:
                raise ValidationError(f'{d.type.name} holds devices itself, so it cannot go in a stack.')
        return out

    moved = []
    for top in {top_of(near[pk]) for pk in touched if pk in near}:
        if top.holds or not (rest := under(top)):
            continue
        if top.holder_id:
            raise ValidationError(f'"{top.name}" tops a stack, so it cannot go in "{near[top.holder_id].name}".')
        moved += stack_up([top, *rest], (top.x, top.y, top.room_id))
    return moved
