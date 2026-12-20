"""What every test starts from."""
import json
import logging
import tempfile
import threading
import urllib.error
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from inventory.models import Building, Device, DeviceType, Drop, Floor, Person, Room


logging.getLogger('geneseeer').addHandler(logging.NullHandler())        # what the app logs is checked where it matters, not printed among the dots


def cookie(name):
    """One of this copy's cookies by what it is ('editing', 'sessionid', 'file-3'...), named as the copy names every
    one of its own (access.cookie_name): what a test sets or reads, as the browser would."""
    from inventory import access
    return access.cookie_name(name)


def as_typed(*texts):
    """Model boxes as a page sends them (picker.js): each box's text, with the number of the model picked into it in the
    hidden box beside it; none here, so each is text taken exactly as typed."""
    return [value for text in texts for value in (text, '')]


def picture(name='picture.png', size=(1200, 900), color=(20, 120, 90)):
    """A real picture, as an upload: plain, and larger than any kind is kept at."""
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, 'PNG')
    return SimpleUploadedFile(name, out.getvalue(), content_type='image/png')


def here_only(opener):
    """config.update's _opener as every test has it: what it makes opens addresses on this machine (a stand-in for
    GitHub, testing/github_like.py), and no other, its redirects included."""
    made = opener()
    opening = made.open

    def open(asked, *more, **said):
        host = urlsplit(getattr(asked, 'full_url', asked)).hostname
        if host not in ('127.0.0.1', 'localhost', '::1'):
            raise urllib.error.URLError(f'{host} is beyond this machine, where no test reaches')
        return opening(asked, *more, **said)
    made.open = open
    return made


# What the viewer ("staff") may do to begin with: look at the map, Inventory, People and Downloads, with every detail
# but network addresses, and export them (no hidden buildings, device files, files of its own or Settings).
STAFF = {'map': 'view', 'inventory': 'view', 'people': 'view', 'downloads': 'view', 'device_files': '', 'hidden_buildings': False, 'all_types': True,
         'details': True, 'wiring': True, 'addresses': False, 'people_email': True, 'people_phone': True, 'equipment': True, 'own_files': False,
         'exports': True, 'settings': False}


class Base(TestCase):
    def setUp(self):
        # Every test gets its own empty data folder: nothing is read from, or written to, a real one.
        from config import hosting
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, hosting, 'DATA', hosting.DATA)
        hosting.DATA = Path(folder.name)
        self.addCleanup(setattr, hosting, 'lookup', hosting.lookup)
        hosting.lookup = lambda name: []            # no test asks the network where a name leads,
        self.addCleanup(setattr, hosting, 'discover', hosting.discover)
        self.really_discover = hosting.discover
        hosting.discover = lambda: ['127.0.0.1', '[::1]', 'localhost']     # nor this machine what it is called,
        hosting._found.update(at=0.0, names=[])
        self.addCleanup(setattr, hosting, 'port_problem', hosting.port_problem)
        self.really_try_port = hosting.port_problem
        hosting.port_problem = lambda port, listen: ''                     # nor tries a port to see whether it is free
        # Nor does it look for updates beyond this machine: a new copy's update address is GitHub's, and a test that
        # checks with no address of its own is told it cannot be reached.
        from config import update
        self.addCleanup(setattr, update, '_opener', update._opener)
        update._opener = partial(here_only, update._opener)
        # Pictures go there too. And passwords are scrambled the quick way: the proper way is slow on purpose.
        settings = override_settings(MEDIA_ROOT=Path(folder.name) / 'media',
                                     PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
        settings.enable()
        self.addCleanup(settings.disable)
        # What the server keeps in memory between requests starts empty for every test: counts of wrong passwords,
        # how files' passwords stand, who is about, what was downloaded and by whom, who came in as the guest and
        # whose changes were refused (lines put together), how many lines anyone brought about this minute, and the
        # files on their way (a test that never reads a download it was given holds its place until it is let go of).
        from django.core.cache import caches
        from config import web
        from inventory import links, security
        self.addCleanup(setattr, web, 'sending', web.sending)
        web.sending = threading.BoundedSemaphore(web.FILES)
        self.addCleanup(setattr, web, 'playing', web.playing)
        web.playing = threading.BoundedSemaphore(web.FILES)
        for kept in ('default', 'addresses'):
            caches[kept].clear()
        links._slowed.clear()
        security.SEEN.clear()
        for together in (security.taken, security.guests_seen, security.refusals):
            together.said.clear()
        security.by_anyone.forget()
        self.client.cookies[cookie('editing')] = '1'         # the header's Edit switch, on
        # A test runs inside a transaction that never commits, so what a save does "once it has gone through"
        # (writing the hosting file, deleting a replaced picture) is done here as each form post returns.
        post = self.client.post

        def post_and_commit(*args, **kwargs):
            with self.captureOnCommitCallbacks(execute=True):
                return post(*args, **kwargs)
        if isinstance(self, TestCase):              # the classes that really commit need no help
            self.client.post = post_and_commit
            # Nor can a backup be taken inside a test's transaction: here it is only noted that one was asked for.
            from unittest import mock
            taking = mock.patch('inventory.backups.take')
            self.backups_taken = taking.start()
            self.addCleanup(taking.stop)
            # (and where what came of it is asked for too, as a new one each time: backups.taking)
            told = mock.patch('inventory.backups.taking', side_effect=lambda *a, **k: (self.backups_taken(*a, **k), True, False))
            told.start()
            self.addCleanup(told.stop)
        User = get_user_model()
        self.it = User.objects.create_user('it', password='x', is_staff=True)
        self.viewer = User.objects.create_user('staff', password='x')
        # The viewer has permissions of its own: STAFF's, to begin with (see staff_may).
        from inventory.models import Account, Role
        Account.objects.create(user=self.viewer, role=Role.objects.create(key=None, name='', **STAFF))
        self.floor = Floor.objects.create(building=Building.objects.create(name='Northgate'))
        self.ap = DeviceType.objects.create(name='Access Point')
        self.sw = DeviceType.objects.create(name='Switch', role='switch')
        self.room = Room.objects.create(floor=self.floor, number='22', name='Lab',
                                        points=[[0, 0], [20, 0], [20, 20], [0, 20]])

    def keep_types(self, user, *types):
        """Device types a login with permissions of its own is not shown: it is shown every other there is now (one
        made later, it is not)."""
        from inventory.models import DeviceType, Role
        role = Role.objects.get(accounts__user=user)
        role.all_types = False
        role.save()
        role.types.set(DeviceType.objects.exclude(pk__in=[t.pk for t in types]))

    def keep_from_staff(self, *types):
        """Device types the viewer ("staff") is not shown."""
        self.keep_types(self.viewer, *types)

    def show_guests(self, *types):
        """The device types guests are shown (as a new copy starts, none)."""
        from inventory.models import Role
        Role.objects.get(key='guest').types.set(types)

    def staff_may(self, **what):
        """Change what the viewer ("staff") may do (map='edit', people='', addresses=True...): every test starts with it
        as STAFF has it."""
        from inventory.models import Role
        Role.objects.filter(accounts__user=self.viewer).update(**what)

    def role(self, name, **what):
        """A role of one's own, with what it may do (Role's fields), and an account that has it: (role, account)."""
        from inventory.models import Account, Role
        made = Role(name=name, **what)
        made.full_clean()
        made.save()
        account = get_user_model().objects.create_user(name.lower().replace(' ', '-'), password='x')
        Account.objects.create(user=account, role=made)
        return made, account

    def email_login(self, person, password='x'):
        """Email logins turned on, and this person's login (inventory/logins.py), with a password of their own."""
        from config import hosting
        from inventory import logins
        from inventory.models import Account
        hosting.save({'email_logins': True})
        logins.sync()
        user = Account.objects.get(person=person).user
        user.set_password(password)
        user.save()
        return user

    def send(self, method, url, data=None):
        return getattr(self.client, method)(url, json.dumps(data or {}), content_type='application/json')

    def tried(self, then, floor=None):
        """A change on the map as the map makes it: asked for as a look ahead (nothing saved), then saved with
        what it led to. Returns the look ahead's answer; what it said besides the floor is its .told."""
        floor = floor or self.floor
        saved = self.client.get(f'/api/floors/{floor.id}/').json()
        answer = self.send('post', f'/api/floors/{floor.id}/try/', {'pending': {}, 'then': then})
        if answer.status_code == 200:
            answer.told = answer.json()
            answer.mine = answer.told.pop('mine')           # (which things of the floor it answered with are this page's own changes)
            self.send('post', f'/api/floors/{floor.id}/changes/', differing(saved, answer.told.pop('floor')))
        return answer

    def auto_route(self, what=None, floor=None):
        """The map's Auto-route, then Save. Returns what it said: how many drawn, guessed and skipped."""
        return self.tried({'autoroute': what or {}}, floor).told

    def typed(self, kind, pk, data, **places):
        """What is typed into the map's panel for one room, device or wall jack (kind: 'rooms', 'devices' or 'jacks'),
        saved as the map's Save sends it, to the floor the thing is on: the boxes changed, with where things stand
        and run beside them (places: rooms={id: outline}, jacks={id: {route: ...}} and so on). Returns the answer."""
        floor = {'rooms': Room, 'devices': Device, 'jacks': Drop}[kind].objects.filter(pk=pk).values_list('floor_id', flat=True).first() or self.floor.id
        return self.send('post', f'/api/floors/{floor}/changes/', {**places, 'typed': {'kind': kind, 'id': pk, 'data': data}})

    def room_told(self, pk):
        """A room as the map is sent it with its floor: as the map draws it again once its Save has gone through."""
        floor = Room.objects.get(pk=pk).floor_id
        return next(r for r in self.client.get(f'/api/floors/{floor}/').json()['rooms'] if r['id'] == pk)


def taken_in(saved, answer):
    """What the map makes of a look ahead's answer ({floor, mine}), beside the floor as it had it saved: the floor it
    now holds as saved (map.js: takeIn). What is not in mine is as saved, whoever saved it, and is taken so; what is
    mine stays as this page last saw it saved. With differing, what its Save then sends: its own changes and nobody
    else's."""
    out = {}
    for kind in ('rooms', 'devices', 'jacks', 'cables'):
        was = {o['id']: o for o in saved[kind]}
        out[kind] = [was[o['id']] if o['id'] in answer['mine'][kind] and o['id'] in was else o for o in answer['floor'][kind]]
    return out


# What a map's Save sends of each kind of thing (map.js: SENT).
SENT = {'rooms': ['points'], 'devices': ['x', 'y', 'route', 'aim', 'reach', 'holder', 'slot', 'units', 'place'], 'jacks': ['x', 'y', 'route'], 'cables': ['route']}


def seen_of(floor, places):
    """What a map's Save sends beside the places it moves: where each of those things stood and ran on the floor as it
    holds it saved (map.js: lastSeen, placeOf)."""
    held = {kind: {str(o['id']): {f: o.get(f) for f in fields} for o in floor[kind]} for kind, fields in SENT.items()}
    return {kind: {str(pk): held[kind].get(str(pk)) for pk in places.get(kind) or {}} for kind in held}


def differing(saved, now):
    """What differs between a floor as it is saved and as the map now has it, the way Save sends it."""
    out = {'rooms': {}, 'devices': {}, 'jacks': {}, 'cables': {}}
    for kind, fields in SENT.items():
        was = {o['id']: o for o in saved[kind]}
        for o in now[kind]:
            changed = {f: o[f] for f in fields if o['id'] in was and o[f] != was[o['id']][f]}
            if changed:
                out[kind][o['id']] = changed['points'] if kind == 'rooms' else changed
    return out


class PeopleBase(Base):
    """Two people in the lab, an email ending, and a device of Bob's: what the People and Inventory tests start from."""

    def setUp(self):
        super().setUp()
        from config import hosting
        from inventory.models import Product
        hosting.save({'email_domain': 'school.example'})
        self.client.force_login(self.it)
        self.typed('rooms', self.room.id, {'occupants': ['Big Bob - 5th grade', 'Garner']})
        self.bob, self.garner = Person.objects.get(last_name='Bob'), Person.objects.get(last_name='Garner')
        self.pad = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='Bob iPad', x=4, y=4, ip='10.1.1.8', person=self.bob)
        self.air = Product.objects.create(maker='Apple', name='MacBook Air (M1, 2020)', kind='Laptop', notes='A2337')
        self.cr1 = Product.objects.create(maker='Asus', name='Chromebook CR1', kind='Chromebook', notes='CR1100CK')

    def save(self, **changes):
        """Save the People page as the browser would, with these fields changed. Returns what the page said."""
        rows = {}
        for p in Person.objects.all():
            rows.update({f'p{p.pk}-first': p.first_name, f'p{p.pk}-last': p.last_name, f'p{p.pk}-role': p.role,
                         f'p{p.pk}-email': p.email, f'p{p.pk}-notes': p.notes})
        r = self.client.post('/people/', {**rows, **changes}, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def patch(self, device, **data):
        return self.send('patch', f'/api/devices/{device.id}/', data)

    def fill_the_cart(self):
        """The iPad's cart lines, as the map's form sends them: one of a catalog model, picked (by its number), and one
        that is no model, used as typed."""
        return self.patch(self.pad, contents=[{'quantity': '25', 'name': self.cr1.label, 'model_id': self.cr1.pk, 'notes': 'two cracked'}, {'name': 'Chargers', 'quantity': 25}])

    def give_bob_a_laptop(self):
        return self.save(**{f'p{self.bob.pk}-qty': ['', ''], f'p{self.bob.pk}-what': as_typed('macbook air (m1, 2020)', ''), f'p{self.bob.pk}-inote': ['serial C02XYZ', '']})

    def as_staff(self, path):
        self.client.force_login(self.viewer)
        return self.client.get(path)
