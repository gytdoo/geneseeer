"""Who may see what and do what, and what each login is sent.

Every login has permissions (models.Role): an admin's are everything (Everything); any other login's are a preset's
(Email logins, Guest) or its own (custom). They say what it may do in each part of the app:

    map, inventory, people      nothing, view, or edit
    downloads                   nothing, download, or manage: the general files, tied to nothing (apps,
                                installers, licenses, OS images)
    device_files                nothing, download, or manage: the files for a model (each of its devices') and
                                each device's own (configurations among them, which can hold passwords). A login
                                without them is shown no sign that they are there.

whether it is shown the hidden buildings (a building is hidden or not, on Settings → Buildings: the admins see every
one), which device types (every one, or those chosen), and what it is shown of what it sees, and may do besides, each
on or off:

    details         notes (of devices, rooms and people), photos (of devices and rooms), serial numbers, and camera
                    views. (People's photos go with People itself.)
    wiring          wall jacks, cables, patch panels, switch ports, what a device is plugged into
    addresses       network addresses (IP, subnet, gateway, MAC) and the pages devices serve at them
    people_email    people's email addresses          people_phone    their phone numbers
    equipment       who has what: the devices assigned to people, and what they carry
    own_files       My files: files of its own, which it manages (an email login's are its person's, a local
                    account's its own); an admin has its own switch for it (has_my_files)
    exports         lists taken away as Excel, CSV or PDF, and People as contacts (vCard, Google or Outlook CSV)
    settings        Settings, and everything an admin does there (accounts among it), and everyone's own files

None of them brings another with it: a login that edits the map without being shown addresses changes what it is
shown and nothing else (writable). A login's own files (a teacher's documents and videos) are its own: a login with
Settings may have anyone's, and a login with My files its own; nobody else is shown that there are any. Who may have
the files of each place, a building's directory among them, is downloads.sees and manages. People are shown by where
they are based (people.shown_to). All of this is enforced here, on the server, for every request.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils.functional import SimpleLazyObject

from config import hosting

from . import stack
from .models import Account, Device, Role

GUEST = 'guest'                             # the one guest login; the name is reserved
EMAIL = 'email'                             # the email logins' preset (logins.py)
ROLES = [('admin', 'Admin'), (EMAIL, 'Email logins'), (GUEST, 'Guest'), ('custom', 'Custom')]        # what a login's permissions can be, as they are called
LEVEL = {'': 0, 'view': 1, 'edit': 2}


class Everything:
    """What an admin may do: every part, to change; everything shown. (In the place of a set of permissions.)"""
    key, name, pk = 'admin', 'Admin', None
    map = inventory = people = downloads = device_files = 'edit'
    hidden_buildings = all_types = True
    details = wiring = addresses = people_email = people_phone = equipment = exports = settings = True
    own_files = False               # (My files is an admin's own switch, Account.own_files: off for one just made an admin)
    file_each = property(lambda self: hosting.load()['admin_file_each'])           # (an admin's room for uploads: Settings → Users & permissions)
    files_all = property(lambda self: hosting.load()['admin_files_all'])

    def values(self):
        return {**{f: getattr(self, f) for f in Role.VALUES}, 'types': []}


EVERYTHING = Everything()


def built_in(key):
    """A preset. (Every copy has both from the moment its database is made: see the migrations. Should one be missing
    all the same, it is taken as it starts.)"""
    return Role.objects.filter(key=key).first() or Role(key=key, **Role.DEFAULTS[key])


def kind(user):
    """Which permissions a login has (ROLES): 'admin', 'email', 'guest' or 'custom' (its own)."""
    if user.is_staff:
        return 'admin'
    found = role(user)
    return found.key if found.key in (EMAIL, GUEST) else 'custom'


def role_name(user):
    """What a login's permissions are called: Admin, Email logins, Guest or Custom."""
    return dict(ROLES)[kind(user)]


def role(user):
    """What a login may do: its permissions, EVERYTHING for an admin, None for nobody logged in. Looked up once for
    each login a request has in hand (it is asked about again and again while a floor is made), with whose login it
    is. (A local login with no permissions of its own, made by hand, has the email logins'.)"""
    if not getattr(user, 'is_authenticated', False):
        return None
    try:
        return user._role
    except AttributeError:
        pass
    account = None if user.username == GUEST else Account.objects.select_related('role').filter(user=user).first()
    user._person = account.person_id if account else None
    user._own_files = bool(account and account.own_files)          # (an admin's My files: its own switch)
    if user.is_staff:
        found = EVERYTHING
    elif user.username == GUEST:
        found = built_in(GUEST)
    else:
        found = account.role if account and account.role_id else built_in(EMAIL)
    user._role = found
    return found


def forget(user):
    """Let go of the permissions a login was found to have (role), after changing them: looked up again when next asked."""
    for kept in ('_role', '_person', '_own_files', '_own_place', '_managed', '_directories', '_users'):
        user.__dict__.pop(kept, None)


def own_person(user):
    """The id of the person whose email login this is (logins.py), or None: a local account, or nobody."""
    return user._person if role(user) is not None else None


def called(user):
    """What the bar calls a login: an email login by its person's name (short: their first name alone, which the
    button has room for), any other by its username; with the two letters its button shows, and the person whose
    login it is (their page is the login's profile). {'name', 'short', 'initials', 'person'}"""
    from .models import Person
    person = Person.objects.filter(pk=own_person(user)).first() if own_person(user) else None
    if person:
        return {'name': person.name, 'short': person.first_name or person.last_name, 'initials': person.initials, 'person': person.pk}
    return {'name': user.username, 'short': user.username, 'initials': user.username[:2].upper(), 'person': None}


def has_my_files(user):
    """Whether a login has My files: files of its own, kept for it, which it manages. Its permissions say
    (Role.own_files); an admin's own switch does for an admin (Account.own_files, set on Settings → Users &
    permissions). Never the guest's, whom anyone can be. Turned off, a login's files are kept, out of its sight: only
    admins have them then."""
    found = role(user)
    if found is None or is_guest(user):
        return False
    return user._own_files if found is EVERYTHING else bool(found.own_files)


def own_place(user):
    """Where a login's own files are kept (models.Place): an email login's, its person's; a local account's, its own."""
    from .models import Person, Place
    try:
        return user._own_place
    except AttributeError:
        pass
    person = Person.objects.filter(pk=own_person(user)).first() if own_person(user) else None
    user._own_place = Place('person', person) if person else Place('account', user)
    return user._own_place


def my_files(user):
    """Whether Downloads is called My files in the bar: an email login's, while it has them (it opens on them, with
    whatever else it may have beside)."""
    return bool(own_person(user)) and not is_admin(user) and has_my_files(user)


def has(user, flag):
    """Whether a login's permissions have one of Role.FLAGS on (details, wiring, addresses, people_email, ...)."""
    found = role(user)
    return bool(found and getattr(found, flag))


def everything(user):
    """Whether a login is an admin (EVERYTHING): sent and allowed everything, with nothing to filter. A login given
    Settings is not one of these: it is shown what its other permissions say, like any other."""
    return role(user) is EVERYTHING


def is_admin(user):
    """Whether a login may use Settings, and do everything an admin does there: an admin's (Django's is_staff), or
    any whose permissions of its own have Settings. Never a preset's: anyone can be the guest, and the Email logins
    preset is everyone in People with an address (permissions.NOT_OFFERED)."""
    return has(user, 'settings') and getattr(role(user), 'key', None) not in (GUEST, EMAIL)


def guestlike(user):
    """Whether a login has the Guest preset's permissions: the guest itself, or a local account given them. Anyone can
    be the guest, so whatever that preset says, neither is ever given Settings or shown a hidden building."""
    return getattr(role(user), 'key', None) == GUEST


def is_guest(user):
    return bool(getattr(user, 'is_authenticated', False)) and user.username == GUEST


def can(user, part, need='view'):
    """Whether a login may look at (need 'view': for files, download) or change ('edit': for files, manage) a
    part of the app: 'map', 'inventory', 'people', 'downloads', 'device_files'. (A login's own files, and a building's
    directory, are not parts of their own: downloads.sees and manages.) Files are never managed with the Guest preset's
    permissions, whatever a copy holds (permissions.GUEST_MOST): anyone can be the guest, who has no files of its own."""
    found = role(user)
    if not found:
        return False
    if need == 'edit' and part in ('downloads', 'device_files') and guestlike(user):
        return False
    return LEVEL[getattr(found, part)] >= LEVEL[need]


def changes_anything(user):
    """Whether a login may change anything in a part of the app: only one that may is let send more than a form's
    worth (but for a photo of its own: security.Limits). (Its own files, and a building's it manages, a login sends to Downloads alone: security.Limits.UPLOADS.)"""
    found = role(user)
    return bool(found) and (is_admin(user) or any(can(user, part, 'edit') for part in Role.PARTS))


def picks_models(user):
    """Whether a login may choose a model anywhere: on the map, in Inventory, for what a person carries, or for a
    model's files (Devices & models, managed on Downloads)."""
    return any(can(user, part, 'edit') for part in ('map', 'inventory', 'people', 'device_files'))


def sees_details(user):
    """Notes (of devices, rooms and people), photos (of devices and rooms), serial numbers, and camera views."""
    return has(user, 'details')


def sees_wiring(user):
    """Wall jacks, cables, patch panels and switch ports: how things are wired. A login that is not shown them is
    sent no jack and no cable, nor what a device is plugged into."""
    return has(user, 'wiring')


def sees_addresses(user):
    return has(user, 'addresses')


def sees_equipment(user):
    """Who has what: the devices assigned to people, and what they carry."""
    return has(user, 'equipment')


def exports(user):
    """Whether a login may take lists away as files."""
    return has(user, 'exports')


class Sight(list):
    """What a login is shown: the buildings it sees, as the list of what their hidden switch may be (hidden__in=see):
    [False], or [False, True] for a login shown the hidden ones too; and the ids of the device types it is shown
    (types; None: every one)."""
    types = None


def visible_to(user):
    """What this login is shown (Sight), for filtering. The hidden buildings are shown to the logins given them and to
    any with Settings (an admin's power: it sees everything), and never to one with the Guest preset's permissions
    (guestlike), whom anyone can be."""
    found = role(user)
    if found is None:
        return Sight()
    see = Sight([False, True] if (found.hidden_buildings and not guestlike(user)) or is_admin(user) else [False])
    if not found.all_types:
        try:
            see.types = found._types
        except AttributeError:
            see.types = found._types = frozenset(found.types.values_list('pk', flat=True)) if found.pk else frozenset()
    return see


def types_shown(see, via=''):
    """As a filter: the device types a login is shown (see: what visible_to gave for it; via: the way to the type
    from what is being filtered, 'type__' for devices)."""
    return Q(**{f'{via}pk__in': see.types}) if getattr(see, 'types', None) is not None else Q()


def gear(see, via=''):
    """As a filter: the devices a login may see, by their type and by their building. see: what visible_to gave for
    the login; via: the way to the device from what is being filtered ('device__', 'devices__'), nothing for devices."""
    return types_shown(see, f'{via}type__') & Q(**{f'{via}floor__building__hidden__in': see})


def sees_gear(see, device):
    """The same question, of one device already in hand."""
    types = getattr(see, 'types', None)
    return device.floor.building.hidden in see and (types is None or device.type_id in types)


def guest():
    """The guest login while guests are let in; None while they are not."""
    return get_user_model().objects.filter(username=GUEST, is_active=True, is_staff=False).first()


def guest_enabled():
    return guest() is not None


def guest_button():
    """The guest login, while guests are let in and their permissions open something; None otherwise. A guest who
    could open nothing is not offered the button that would leave them at a closed door."""
    let_in = guest()
    return let_in if let_in is not None and home(let_in) else None


def set_guest(on):
    """Switch guest access on or off. The guest login has no password, so it can only be entered by the button.
    (Each switch leaves it with a new no-password marker, which ends every guest session there was: this is for
    the switch on the Users page, not for letting a guest in.)"""
    User = get_user_model()
    guest, _ = User.objects.get_or_create(username=GUEST)
    guest.is_active, guest.is_staff, guest.is_superuser = bool(on), False, False
    guest.set_unusable_password()
    guest.save()
    return guest


def home(user):
    """Where a login starts: the map, or else the first part of the app it opens, as {url, label, icon}; None if it
    opens none."""
    from . import downloads
    if can(user, 'map'):
        return {'url': reverse('map'), 'label': 'the map', 'icon': 'map'}
    if downloads.opens(user):
        return {'url': downloads.first_page(user), 'label': 'your files' if has_my_files(user) else 'Downloads', 'icon': 'download'}
    for part, name, label, icon in (('people', 'people', 'People', 'people'), ('inventory', 'inventory', 'Inventory', 'box')):
        if can(user, part):
            return {'url': reverse(name), 'label': label, 'icon': icon}
    if is_admin(user):
        return {'url': reverse('settings'), 'label': 'Settings', 'icon': 'gear'}
    return None


# The sections of Settings, in the order they are listed: (the name of its address, its icon, what it is called,
# what it holds). The panel of every Settings page is drawn from this, as a stack (stack.py): its heading is the
# section, full size where it stands among the others. Never folded: all of them are wanted in sight.
SETTINGS = [('settings', 'key', 'Users & permissions', 'Accounts, roles, logging in'),
            ('settings_buildings', 'building', 'Buildings', 'Floors, hidden ones, map files'),
            ('settings_types', 'shapes', 'Types', 'Devices and rooms'),
            ('settings_appearance', 'palette', 'Appearance', 'Name, logo, colors'),
            ('settings_backups', 'clock', 'Backups', 'Copies of everything, restoring'),
            ('server', 'server2', 'Server', 'Address, updates, status'),
            ('activity', 'pulse', 'Activity', 'Logins, changes, problems')]

# A page of a section that is not the section's first: the name of its address, and its section's.
PART_OF = {'settings_room_types': 'settings_types', 'settings_backup': 'settings_backups'}

# The pages where something can be changed, by the name of their address, and the parts whose Edit (Manage, for
# files) changes something there. The Edit switch is offered on a page only to a login that may change something on it:
# on Downloads, in the place open (editable: the page says, downloads.manages).
CHANGES = {'map': ('map', 'device_files'), 'inventory': ('inventory',), 'model': ('inventory', 'device_files'), 'people': ('people',), 'person': ('people',), 'people_import': ('people',)}


def editable(request):
    """Whether this login may change anything on the page asked for: by the Edit (Manage, for files) of the parts
    changed there; with Settings, also on the Settings pages and on a person's page (their login and their files); and
    on its own person's page, its profile. On Downloads, in the place that is open, as the page found it
    (request.manages_files: downloads.manages): an email login manages its own files, and only looks at the general ones."""
    user = request.user
    match = getattr(request, 'resolver_match', None)
    name = getattr(match, 'url_name', None)
    if is_admin(user) and (name == 'person' or any(PART_OF.get(name, name) == page for page, *_ in SETTINGS)):
        return True
    if name == 'person' and own_person(user) and own_person(user) == match.kwargs.get('pk'):
        return True
    if name == 'downloads':
        return bool(getattr(request, 'manages_files', False))
    return any(can(user, part, 'edit') for part in CHANGES.get(name, ()))


def edits_somewhere(user):
    """Whether this login may change something on some page: its bar then keeps the Edit switch's place on every
    page, shown only where it applies, so that nothing in the bar moves from page to page. (A login with a person of
    its own changes its profile, at least.)"""
    from . import downloads
    found = role(user)
    return bool(found) and (changes_anything(user) or bool(own_person(user)) or downloads.manages_any(user))


def cookie_name(name):
    """What one of this copy's cookies is called, by what it is (editing, mapfloor, file-3...): each is named for this
    copy (settings.COOKIE_PREFIX), so that another copy on the same machine, whose cookies a browser keeps with these,
    names its own apart."""
    return settings.COOKIE_PREFIX + name


def cookie(request, name):
    """One of this copy's cookies as the browser sent it: '' where it sent none."""
    return request.COOKIES.get(cookie_name(name), '')


# The themes a browser may ask for, and for each: when a page then asks for the dark values (dark.css), in the words
# a stylesheet's "media" is told in (on a screen whose system is dark; on any screen; on none: never on paper), and
# what the browser itself is told to draw in until the stylesheets have come (its own page, boxes and scrollbars).
THEMES = {'': ('screen and (prefers-color-scheme: dark)', 'light dark'), 'light': ('not all', 'light'), 'dark': ('screen', 'dark')}
# ...and what each is called where it is chosen, with what its choice says under the pointer.
THEME_NAMES = (('', 'Auto', 'Follows this device: light or dark'), ('light', 'Light', 'Always light'), ('dark', 'Dark', 'Always dark'))


def theme(request):
    """The theme this browser asked for: 'light', 'dark', or '' for as its system has it (Auto: what it is until
    someone chooses, in the menu under their name). Kept by the browser, as Edit and Help are, so a phone can be
    dark where the desk is light, and the login page has it before anyone has logged in. (A page drawn with no
    request, the one that says something went wrong, is as the system has it.)"""
    chosen = cookie(request, 'theme') if request is not None else ''
    return chosen if chosen in THEMES else ''


def editing(request):
    """Whether the Edit switch (in the bar at the top) is on, where this login may change something. Off, every page
    is for looking: nothing can be changed by accident. It is a guard for people, not a lock: what a login may
    change is decided by its permissions, for every request."""
    return editable(request) and cookie(request, 'editing') == '1'


def pages(request):
    """For every page: what this login may open and do, and whether Edit is switched on."""
    user = getattr(request, 'user', None)           # (a page shown before the login is looked up, such as a refusal, has none)
    if user is None or not user.is_authenticated:
        return {}
    def sections():             # (worked out when a page draws them: the Settings pages do, and no other)
        choices = [stack.choice(f'section:{url}', url, label, sub=sub, icon=icon) for url, icon, label, sub in ((reverse(name), *rest) for name, *rest in SETTINGS)]
        for c in choices:           # (Users says how many wait for approval there, while any do; Backups, that they need attention)
            if c['url'] == reverse('settings') and waiting():
                c.update(due=waiting(), due_said='waiting for approval')
            if c['url'] == reverse('settings_backups') and backup_trouble():
                c.update(due='!', due_said='the backups need attention')
        part = getattr(getattr(request, 'resolver_match', None), 'url_name', None)
        at = reverse(PART_OF[part]) if part in PART_OF else request.path
        here = next((c['key'] for c in choices if c['url'] == at), None)
        return stack.stack([], choices, here, fold=False) if here and is_admin(user) else None
    counted = []

    def backup_trouble():       # (whether the backups need an admin's attention: failing, damaged or a location away, backups.trouble; said by the bar's Settings on every page)
        if not troubled:
            from . import backups
            troubled.append(bool(is_admin(user) and backups.trouble_lately()))
        return troubled[0]
    troubled = []

    def waiting():              # (how many email logins wait for approval, for an admin alone: asked once, where a page says it, the bar's Settings and Settings' Users)
        if not counted:
            from . import logins
            counted.append(logins.how_many_wait() if is_admin(user) else 0)
        return counted[0]
    # (switched: the page is being drawn again because Edit was turned on or off a moment ago, and not come to by a link.
    # Undo and Save then slide out from the switch, or back in, as they do where nothing is drawn again; ui.js sets and
    # clears it.)
    mine = role(user)
    from . import downloads
    return {'my_role_name': SimpleLazyObject(lambda: role_name(user)), 'admin': is_admin(user), 'guest': is_guest(user),
            'sees_map': can(user, 'map'), 'sees_people': can(user, 'people'), 'sees_inventory': can(user, 'inventory'),
            'sees_downloads': SimpleLazyObject(lambda: downloads.opens(user)), 'downloads_home': SimpleLazyObject(lambda: downloads.first_page(user)),
            'exports': exports(user), 'addresses': sees_addresses(user),
            'details': sees_details(user), 'sees': mine, 'me': SimpleLazyObject(lambda: called(user)),
            'edits_map': can(user, 'map', 'edit'),
            'editable': editable(request), 'editing': editing(request), 'edits_somewhere': edits_somewhere(user), 'my_files': my_files(user),
            'switched': editable(request) and cookie(request, 'switched') == '1', 'settings_stack': SimpleLazyObject(sections),
            'start': SimpleLazyObject(lambda: home(user)),          # (where it starts, for a page that leads back there: one not found, one refused)
            'links_base': SimpleLazyObject(links_base), 'waiting_logins': waiting, 'backup_trouble': backup_trouble}


def links_base():
    """What Copy link puts before an address: the copy's Address for links (Settings → Server), or nothing, and the page's own then."""
    from config import hosting
    return hosting.load()['link_address']


# ---------- what is taken out of the map's data before it is sent ----------

def hidden_gear(user):
    """The ids of devices a login may not see, by their type or by their building."""
    see = visible_to(user)
    if True in see and see.types is None:          # (every building shown, the hidden ones too, and every type)
        return set()
    return set(Device.objects.exclude(gear(see)).values_list('id', flat=True))


def hide_jack_ends(jack, hidden):
    """A jack that runs to gear this login may not see says nothing about where it goes, nor is its cable drawn:
    the line would end where that gear stands."""
    if jack.get('switch') in hidden or jack.get('panel') in hidden:
        jack.update(route=[], route_notes='')
    if jack.get('switch') in hidden:
        jack.update(switch=None, port='', vlan='', enabled=None)
    if jack.get('panel') in hidden:
        jack.update(panel=None, panel_port='')
        if 'panel_name' in jack:
            jack.update(panel_name='', panel_floor=None)
    return jack


def hide_unseen(data, user):
    """Take out of a device's or jack's details anything about gear this login may not see."""
    hidden = hidden_gear(user)
    keep = lambda rows: [c for c in rows if c['id'] not in hidden]
    ports, panel_ports, wiring = data.get('ports', []), data.get('panel_ports', []), data.get('wiring', {})
    if (wiring.get('uplink') or {}).get('switch_id') in hidden or wiring.get('panel_id') in hidden:
        data.update(route=[], route_notes='')           # its cable is not drawn either: the line would end where that gear stands
    for row in ports + panel_ports:
        row['devices'] = keep(row['devices'])
    if 'devices' in data:
        data['devices'] = keep(data['devices'])
    data['feeds'] = [i for i in data.get('feeds', []) if i not in hidden]
    # Its other cables: one that leads to gear this login may not see is not listed, and one that leads to a wall
    # jack says nothing of what the jack runs to when that is.
    data['cables'] = [c for c in data.get('cables', []) if c['to_device'] not in hidden]
    data['cables_in'] = [c for c in data.get('cables_in', []) if c['device'] not in hidden]
    for c in data['cables']:
        via = c.get('via')
        if via and via['panel_id'] in hidden:
            via.update(panel='', panel_id=None, panel_floor=None, panel_port='')
        if via and via['uplink'] and via['uplink']['switch_id'] in hidden:
            via['uplink'] = None
    if not sees_wiring(user):        # no jacks for this login: nor their names in anything else's details
        wiring.update(jack='', jack_id=None, jack_floor=None, jack_state='')
        data['feeds_jacks'], data['runs_here'] = [], []
        data['cables'] = [c for c in data['cables'] if not c['to_jack']]
        for row in ports:
            row['jacks'] = []
        for row in panel_ports:
            row['jack'], row['jack_id'] = '', None
    for up in [wiring.get('uplink'), data.get('uplink')] + [row['uplink'] for row in panel_ports]:
        if up and up['switch_id'] in hidden:
            up.update(switch='a switch', switch_id=None, switch_floor=None, port='', unknown=True, hidden=True, vlan='', enabled=None)
    hide_jack_ends(data, hidden)
    if wiring.get('panel_id') in hidden:
        wiring.update(panel='a patch panel', panel_id=None, panel_port='')
    return data


def no_addresses(data):
    """Network addresses are for the roles shown them: the ones listed beside other devices (in a switch's table of
    ports, on a jack) are taken out here; a device's own go by the table below."""
    for row in data.get('ports', []) + data.get('panel_ports', []) + [data]:
        for c in row.get('devices', []):
            if 'ip' in c:
                c['ip'] = ''
    return data


def told_of(data, user, table):
    """The details of one device or wall jack (table: DEVICE or JACK), as this login is sent them."""
    if everything(user):
        return data
    hide_unseen(data, user)
    if not sees_addresses(user):
        no_addresses(data)
    return sent(data, user, table)


# ---------- who is sent what, and may write what, thing by thing ----------
# For everything the map is told about a device, a wall jack or a room: who may have it and, for a login that may
# not, what is put in its place (something of the same sort that says nothing, so the page still works). Who:
#     ANYONE      whoever is sent the thing at all
#     DETAILS     the logins shown notes, photos and serial numbers (sees_details)
#     WIRING      the logins shown how things are wired (sees_wiring)
#     ADDRESSES   the logins shown network addresses
#     EQUIPMENT   the logins shown who has what
#     INVENTORY   the logins that may open Inventory (what a cart holds)
#     EDITORS     the logins that edit the map (what only a form needs)
#     FILES       the logins that may have device and model files
# The same tables say what a login may write (writable): of what it sends, only what it would be sent, so a form
# that never showed a box cannot clear what the box would have held. Anything not listed is for those with
# Settings only: something new stays in until it is decided who may have it, and a test (test_access) fails until
# it is listed here.
LINE_DETAILS = {'memory': '', 'storage': '', 'notes': ''}         # what a line in a cart, on a shelf or with a person says of itself: details
ANYONE, DETAILS, WIRING, ADDRESSES, EQUIPMENT, INVENTORY, EDITORS, FILES, ADMINS = (
    'anyone', 'details', 'wiring', 'addresses', 'equipment', 'inventory', 'editors', 'device_files', 'admins')
NO_WIRING = {'jack': '', 'jack_id': None, 'jack_floor': None, 'jack_state': '', 'panel': '', 'panel_id': None, 'panel_port': '', 'uplink': None}
DEVICE = {
    # what and where it is (and, sent with a change, the mark of how it stood when it was drawn)
    **dict.fromkeys(('id', 'stamp', 'name', 'type', 'x', 'y', 'room', 'model', 'model_id', 'picture', 'floor', 'seen', 'holder', 'slot', 'units', 'place'), (ANYONE, None)),
    # its upkeep, what it looks like, what a camera sees
    'serial': (DETAILS, ''), 'memory': (DETAILS, ''), 'storage': (DETAILS, ''), 'notes': (DETAILS, ''), 'photo': (DETAILS, ''),
    'aim': (DETAILS, None), 'spread': (DETAILS, Device.VIEW['spread']), 'reach': (DETAILS, Device.VIEW['reach']),
    # how it is wired
    'connection': (WIRING, 'none'), 'traced': (WIRING, True), 'port_count': (WIRING, 0), 'route': (WIRING, []), 'route_notes': (WIRING, ''),
    'wiring': (WIRING, NO_WIRING), 'cables': (WIRING, []), 'cables_in': (WIRING, []), 'runs_here': (WIRING, []), 'ports': (WIRING, []),
    'panel_ports': (WIRING, []), 'feeds': (WIRING, []), 'feeds_jacks': (WIRING, []), 'panel_port': (WIRING, ''),
    # whose it is, and what it holds
    'person': (EQUIPMENT, None), 'person_name': (EQUIPMENT, ''), 'contents': (INVENTORY, []),
    # its place on the network
    'ip': (ADDRESSES, ''), 'subnet': (ADDRESSES, ''), 'gateway': (ADDRESSES, ''), 'mac': (ADDRESSES, ''), 'dhcp': (ADDRESSES, False),
    'links': (ADDRESSES, []), 'pages': (ADDRESSES, []),             # (the pages a device serves are at its address)
    # its files: its own, and those for every device of its model
    'files': (FILES, []), 'model_files': (FILES, []),
    # what an edit form needs: what it could be wired to (worked out only for an editor's form), the subnets and
    # gateways used nearby (for the address boxes)
    'choices': (WIRING, {}), 'known': (ADDRESSES, {}),
}
JACK = {      # (a login that is not shown the wiring is sent no wall jack at all: see sees_wiring)
    **dict.fromkeys(('id', 'stamp', 'label', 'kind', 'x', 'y', 'room', 'state', 'floor', 'seen'), (WIRING, None)),
    'notes': (DETAILS, ''), 'photo': (DETAILS, ''), 'panel': (WIRING, None), 'panel_port': (WIRING, ''), 'panel_name': (WIRING, ''), 'panel_floor': (WIRING, None),
    'switch': (WIRING, None), 'port': (WIRING, ''), 'enabled': (WIRING, None), 'vlan': (WIRING, ''), 'uplink': (WIRING, None),
    'route': (WIRING, []), 'route_notes': (WIRING, ''), 'devices': (WIRING, []), 'wiring': (WIRING, {}), 'choices': (EDITORS, {}),
}
ROOM = {
    **dict.fromkeys(('id', 'stamp', 'number', 'name', 'kind', 'label', 'points', 'measured', 'open', 'occupants', 'floor', 'seen'), (ANYONE, None)),
    'notes': (DETAILS, ''), 'photo': (DETAILS, ''),
}


def entitled(user):
    """Which of those this login is."""
    met = {ANYONE}
    for need, test in ((DETAILS, sees_details), (WIRING, sees_wiring), (ADDRESSES, sees_addresses), (EQUIPMENT, sees_equipment),
                       (INVENTORY, lambda user: can(user, 'inventory')), (EDITORS, lambda user: can(user, 'map', 'edit')),
                       (FILES, lambda user: can(user, 'device_files'))):
        if test(user):
            met.add(need)
    return met


def sent(data, user, told, met=None):
    """What is sent to this login of a device, a jack or a room (told: its table above; met: what entitled gave
    for the login, from whoever sends many). Of what a cart or shelf holds, each line's memory, storage and notes
    go with the details."""
    if everything(user):
        return data
    met = entitled(user) if met is None else met
    for key in data:
        need, blank = told.get(key, (ADMINS, None))
        if need not in met:
            data[key] = type(blank)(blank) if isinstance(blank, (list, dict)) else blank       # (a copy: nobody shares one empty list)
    if DETAILS not in met and isinstance(data.get('contents'), list):
        data['contents'] = [{**line, **LINE_DETAILS} for line in data['contents']]
    if data.get('person') and EQUIPMENT in met:              # whose it is, only where that someone is one this login is shown
        from .people import named_to
        named = named_to(user)
        if named is not None and data['person'] not in named:
            data['person'] = None
            if 'person_name' in data:
                data['person_name'] = ''
    return data


def writable(data, user, told):
    """Of what a login sends to change a device, a jack or a room (told: its table above), what it may write: what
    it would be sent, and nothing else. The rest is let go of, unsaid: a form shows only what the login is shown.
    (What a cart's lines say of themselves, for a login not shown details, is kept as it is where it is written:
    models.Item.keeping_details.)"""
    if everything(user) or not isinstance(data, dict):
        return data
    met = entitled(user)
    return {key: value for key, value in data.items() if told.get(key, (ADMINS,))[0] in met}


def may_be_sent(user, path):
    """Whether a login may be sent the picture kept at this address under media/. Each kind of picture goes with
    what it is a picture of, and with the pages that show it: nobody is sent one of a thing they are not shown, nor
    one that no page they may open shows (its address guessed, or kept from before a permission was taken away); and a
    file that nothing here shows is sent to nobody (whatever was left in the folder, or put there by a restore)."""
    from .models import Drop, Floor, Product, Room
    from .people import shown_to
    kind, see = path.partition('/')[0], visible_to(user)
    mapped, listed = can(user, 'map'), can(user, 'inventory')
    if kind == 'models':                    # a model's picture: on the map, in Inventory, among Devices & models' files, and beside what a person has
        shown = mapped or listed or can(user, 'device_files') or (sees_equipment(user) and (can(user, 'people') or bool(own_person(user))))
        return shown and Product.objects.filter(picture=path).exists()
    if kind == 'people':                    # a person's photo goes with the People pages, for the logins shown them; and one's own, to oneself
        from .models import Person
        return ((can(user, 'people') and shown_to(user).filter(photo=path).exists())
                or (bool(own_person(user)) and Person.objects.filter(pk=own_person(user), photo=path).exists())
                or (is_admin(user) and Account.objects.filter(held_photo=path).exists()))          # (one held while its account waits for approval: the admins', to decide)
    if kind == 'underlays':                 # a floor's tracing image: the map's, for those who may see the building
        return mapped and Floor.objects.filter(underlay=path, building__hidden__in=see).exists()
    if kind == 'brand':                     # the logo, which the login page shows too (it has an address of its own: security.brand)
        return path == hosting.load()['logo']
    if kind == 'photos':                    # a photo of the real thing: for the logins shown photos, on the map or in Inventory
        if not sees_details(user) or not (mapped or listed):
            return False
        return (Room.objects.filter(photo=path, floor__building__hidden__in=see).exists()
                or Device.objects.filter(gear(see), photo=path).exists()
                or (sees_wiring(user) and Drop.objects.filter(photo=path, floor__building__hidden__in=see).exists()))
    return False
