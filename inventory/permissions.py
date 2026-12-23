"""The permissions window: one for every login (an account on Settings → Users & permissions, a person's email login
on their page) and for each preset (Email logins, Guest), the same everywhere. It shows a set of permissions
(models.Role) as its boxes, reads back what a Save sends of them, and gives a login its permissions: Admin, a preset,
or its own (Custom).

A login's own set is made when its permissions are changed one by one: the window then turns to Custom by itself
(ui.js), and what was changed is set over what the login had. A preset's window has Reset to default instead of a
choice of role. What each permission lets a login see and do is access.py's business; this is only the window.
"""
import json

from django.core.exceptions import ValidationError
from django.db.models.signals import post_delete
from django.dispatch import receiver

from . import access
from .models import FILE_LEVELS, LEVELS, Account, DeviceType, Role, natural

# The window, as it is laid out: a group of permissions under each heading, each with its words.
GROUPS = [
    ('Pages', [('map', 'Map', 'Buildings, floors, rooms and devices.'),
               ('inventory', 'Inventory', 'Every device and stock item, by model and by building.'),
               ('people', 'People', 'Who works where.')]),
    ('Files', [('downloads', 'General', 'Apps, installers, licenses, OS images.'),
               ('device_files', 'Devices & models', 'Files for one device (a configuration can hold passwords) or for every device of a model.'),
               ('own_files', 'My files', "Files of its own in Downloads, which it manages (an email login's are its person's). Off, they are kept, for the admins."),
               ('file_each', 'Max file size', 'In GB, per file.'),
               ('files_all', 'Storage quota', 'In GB, for all its uploads. Empty: no limit.')]),
    ('Can see', [('hidden_buildings', 'Hidden buildings', 'Buildings set to hidden on Settings → Buildings. A login with Settings sees them anyway.'),
                  ('details', 'Notes, photos and serial numbers', "Notes of devices, rooms and people; photos of devices and rooms (people's go with People); camera views."),
                  ('wiring', 'Wiring', 'Wall jacks, cables, patch panels and switch ports.'),
                  ('addresses', 'Network addresses', 'IP and MAC addresses, subnets, gateways, and the pages devices serve.'),
                  ('people_email', 'Email addresses', 'Of people.'),
                  ('people_phone', 'Phone numbers', 'Of people.'),
                  ('equipment', 'Who has what', 'The devices assigned to people, and what they carry.')]),
    ('Other', [('exports', 'Exports', 'Saves Inventory and People lists as Excel, CSV or PDF.'),
              ('settings', 'Settings', 'Full admin power: accounts (so it can make itself an admin), backups, everyone\'s own files. Grant it only as you would Admin.')]),
]
CHOICES = {'map': LEVELS, 'inventory': LEVELS, 'people': LEVELS, 'downloads': FILE_LEVELS, 'device_files': FILE_LEVELS}
# What the guest's window says besides, of the files: anyone can be the guest, who has what is public and no more (links.Sight, as_guest).
GUESTS_OF = {'downloads': "A guest has what is public, and a public folder's link opens with no login.", 'device_files': 'A guest has what is public.'}
# The most a guest has of the files: downloading. Anyone can be the guest, who has no files of its own and adds none
# (access.can), so it has no Manage, nor the sizes of what it would add.
GUEST_MOST = {'downloads': 'view', 'device_files': 'view'}
# What a preset's window does not offer: the guest, whom anyone can be, no files of its own, no sizes, hidden
# buildings nor Settings (access.has_my_files, guestlike); the email logins, everyone in People with an address, no
# Settings, an admin's power, which nobody is handed by an address alone (logins.claimable; access.is_admin).
NOT_OFFERED = {access.GUEST: ('own_files', 'file_each', 'files_all', 'hidden_buildings', 'settings'), access.EMAIL: ('settings',)}
SIZES = {'file_each': 100000, 'files_all': 1000000}         # sizes in GB, up to these (files_all may be empty: no limit)
NEEDS = {'exports': ('inventory', 'people')}                # what a permission does nothing without: shown once one of these is given (ui.js)
WORDS = {field: label for _, fields in GROUPS for field, label, _ in fields}


def values_of(found):
    """A set of permissions as the window has it: {field: value}, 'types' among them (the ids of its device types).
    The Guest preset's no more of the files than GUEST_MOST, whatever a copy holds (as access.can has it)."""
    values = found.values()
    if getattr(found, 'key', None) == access.GUEST:
        values.update({part: most for part, most in GUEST_MOST.items() if values[part]})
        values.update({size: Role.DEFAULTS[access.GUEST][size] for size in SIZES})         # (never set, and answering nothing: what a login made Custom from it starts with)
    return values


def defaults(key):
    """What a preset starts as, as the window has it (for Reset to default)."""
    return {**{f: v for f, v in Role.DEFAULTS[key].items() if f in Role.VALUES}, 'types': sorted(DeviceType.objects.filter(Role.TYPES[key]).values_list('pk', flat=True))}


def window(prefix, values, role=None, choices=None, reset=None, presets_where='below'):
    """What the template needs to draw a window (_perms.html): its boxes, named with prefix ("user12-p-"), as values has
    them; for a login, the role it has and those it can be given (choices: [(key, label, values)]), and where the
    presets are changed (presets_where: 'below', on Settings → Users & permissions, or that page's name, elsewhere); for
    a preset, what Reset to default puts back. An admin's My files is its own switch, not a permission: changed, it
    leaves the admin one (ui.js), and it is the admin's own to change even in its own window (own_switch). The guest has
    no files of its own, is never shown a hidden building and is never given Settings (anyone can be the guest): its
    window has neither My files, sizes, Hidden buildings nor Settings, nor Manage of the files (GUEST_MOST), and the
    email logins' no Settings (NOT_OFFERED); nor, while Admin or Guest is chosen, a login's sizes: an admin's are the
    Admin upload limits, and a login given the Guest preset adds no files (access.can) (uploads: ui.js)."""
    types = sorted(DeviceType.objects.all(), key=lambda t: natural(t.name))
    guest = prefix == f'{access.GUEST}-p-'
    left_out = next((fields for key, fields in NOT_OFFERED.items() if prefix == f'{key}-p-'), ())
    uploads = role not in ('admin', access.GUEST)
    groups = []
    for heading, fields in GROUPS:
        rows = []
        for field, label, said in fields:
            if field in left_out:
                continue
            row = {'field': field, 'label': label, 'said': said, 'value': values[field], 'name': f'{prefix}{field}', 'own_switch': field == 'own_files' and role == 'admin'}
            if field in GUESTS_OF and guest:
                row['said'] = f'{said} {GUESTS_OF[field]}'
            if field in NEEDS:
                row['needs'], row['needed'] = ' '.join(NEEDS[field]), any(values[part] for part in NEEDS[field])
            if field in CHOICES:
                row['choices'] = [(v, s) for v, s in CHOICES[field] if not (guest and field in GUEST_MOST and v == 'edit')]
            elif field in SIZES:
                row['size'], row['most'] = True, SIZES[field]
            rows.append(row)
        groups.append({'heading': heading, 'rows': rows})
    chosen = set(values['types'])
    listed = [{'pk': t.pk, 'name': t.name, 'icon': t.icon, 'color': t.color, 'on': values['all_types'] or t.pk in chosen} for t in types]
    return {'prefix': prefix, 'groups': groups, 'uploads': uploads, 'all_types': values['all_types'], 'types': listed, 'shown': [t for t in listed if t['on']],
            'role': role, 'roles': [{'key': key, 'label': label, 'values': json.dumps(v)} for key, label, v in (choices or [])],
            'presets_where': presets_where, 'reset': json.dumps(reset) if reset is not None else ''}


def sent(request, prefix):
    """What a Save sent of a window: {field: value} of the boxes that were changed (a page sends only those), and
    'types' if its device types were. Nothing that is not one of the window's own boxes: of a preset's, whatever is
    sent of what it never has (NOT_OFFERED) takes that off, as any change to it does; the guest's sizes, which are not
    a thing to take off, are left alone."""
    out = {}
    left_out = next((fields for key, fields in NOT_OFFERED.items() if prefix == f'{key}-p-'), ())
    for field in Role.VALUES:
        key = prefix + field
        if key not in request.POST:
            continue
        if field in left_out:
            if field not in SIZES:
                out[field] = False
            continue
        said = request.POST[key]
        if field in CHOICES:
            if said not in dict(CHOICES[field]) or (prefix == f'{access.GUEST}-p-' and said == 'edit' and field in GUEST_MOST):
                raise ValidationError(f'{WORDS.get(field, field)}: choose one of the options.')
            out[field] = said
        elif field in SIZES:
            said = said.strip()
            if not said and field == 'files_all':
                out[field] = None               # (no limit)
                continue
            if not (said.isascii() and said.isdigit() and 1 <= int(said) <= SIZES[field]):          # (at least 1, as an admin's: a login that may add no file is not given Manage)
                raise ValidationError(f'{WORDS[field]}: enter a number of GB, 1 to {SIZES[field]:,}' + (', or leave it empty for no limit.' if field == 'files_all' else '.'))
            out[field] = int(said)
        else:
            out[field] = bool(said)
    if prefix + 'types' in request.POST:
        asked = {int(t) for t in request.POST.getlist(prefix + 'types') if t.isascii() and t.isdigit() and len(t) < 10}
        out['types'] = sorted(DeviceType.objects.filter(pk__in=asked).values_list('pk', flat=True))
    if left_out and out:
        out.update({field: False for field in left_out if field not in SIZES})
    return out


def put(found, values):
    """Set a set of permissions to these values (as values_of has them), and save it."""
    for field in Role.VALUES:
        if field in values:
            setattr(found, field, values[field])
    found.save()
    if 'types' in values:
        found.types.set(values['types'])
    return found


def said(values):
    """A set of permissions in words, for the log: {what: how}."""
    out = {}
    for _, fields in GROUPS:
        for field, label, _ in fields:
            value = values[field]
            out[label] = (dict(CHOICES[field])[value] if field in CHOICES else ('no limit' if value is None else f'{value} GB') if field in SIZES
                          else 'Yes' if value else 'No')
    names = sorted(DeviceType.objects.filter(pk__in=values['types']).values_list('name', flat=True), key=natural)
    out['Device types'] = 'every one' if values['all_types'] else ', '.join(names) or 'none'
    return out


def changes(before, after):
    """What changed between two sets of permissions, in words: ['Map View → Edit', ...]."""
    was, now = said(before), said(after)
    return [f'{what} {was[what]} → {how}' for what, how in now.items() if was[what] != how]


class Told(str):
    """What a Save tells of in a few words, on the page (a notice there is read in passing), with its whole account for
    the activity log (whole; pages.save_from writes it)."""
    def __new__(cls, brief, whole=None):
        told = super().__new__(cls, brief)
        told.whole = brief if whole is None else whole
        return told

    def within(self, before, after):
        return Told(before + self + after, before + self.whole + after)


BRIEF = 60          # the longest list of changes, in characters, that is told of on the page change by change


def told(before, said):
    """Changes to a set of permissions (changes), told of after these words: each of them, where they are few and
    short; otherwise how many there are, and each of them in the activity log."""
    listed = ', '.join(said)
    return Told(f'{before}: {listed}' if len(listed) <= BRIEF else f'{before} ({len(said)} change{"" if len(said) == 1 else "s"}, listed in Activity)', f'{before}: {listed}')


def held(user):
    """What a login may do now, as its window draws it: every permission, for an admin (and My files, as its own
    switch has it)."""
    return {**access.EVERYTHING.values(), 'own_files': access.has_my_files(user)} if access.kind(user) == 'admin' else values_of(access.role(user))


def over(values, sent):
    """A window's permissions once what a Save sent of it is set over them (values: as the window drew them), read
    as the window reads its boxes (ui.js): Every type taken off with the types left as they were drawn, every one
    ticked, is every type there is now, by name; a type unticked takes Every type off."""
    now = {**values, **sent}
    every = sorted(DeviceType.objects.values_list('pk', flat=True))
    if values['all_types'] and not now['all_types'] and 'types' not in sent:
        now['types'] = every
    elif values['all_types'] and 'all_types' not in sent and 'types' in sent and sent['types'] != every:
        now['all_types'] = False
    return now


def chosen(kind, changed):
    """The role a window's Save gives: the one it says (kind), unless its permissions were changed from that role's
    afterwards, which makes them the login's own (Custom), as the window itself does (ui.js) whether or not the page
    said so. (Choosing a role fills the window with that role's permissions: those are no change.)"""
    if kind == 'custom' or not changed or kind not in dict(access.ROLES):
        return kind
    shown = access.EVERYTHING.values() if kind == 'admin' else values_of(access.built_in(kind))
    return 'custom' if changes(shown, over(shown, changed)) else kind


def alters(user, kind, changed):
    """Whether a window's Save changes what a login may do: another role, or permissions not as they were."""
    kind = chosen(kind, changed)
    return kind != access.kind(user) or kind == 'custom' and bool(changes(held(user), over(held(user), changed)))


def give(user, kind, changed, admin_allowed=True):
    """Give a login its permissions: kind, the role chosen ('admin', 'email', 'guest', 'custom'); changed, what was
    changed of its window (sent). Custom: a set of its own, what it had with the changes over it. Returns what was
    done, in words that follow the login's name ("now has the role Admin (was Custom)"), for the page and the log
    (Told); '' when nothing was."""
    was = access.kind(user)
    if kind not in dict(access.ROLES) or (kind == 'admin' and was != 'admin' and not admin_allowed):
        raise ValidationError('Choose one of the roles.')
    kind = chosen(kind, changed)
    account = Account.objects.select_related('role').filter(user=user).first()
    before = held(user)
    own = account.role if account and account.role_id and account.role.key is None else None          # (an admin's row, kept for its My files, has none)
    if kind == 'custom':
        after = over(before, changed)
        said = changes(before, after)
        if was == 'custom' and not said:
            return ''
        found = put(own or Role(key=None, name=''), after)
        user.is_staff = user.is_superuser = False
        user.save(update_fields=['is_staff', 'is_superuser'])
        Account.objects.update_or_create(user=user, defaults={'role': found, 'own_files': False})         # (an admin's own switch goes with being one)
        access.forget(user)
        if was == 'custom':
            return told('had its permissions changed', said)
        now = f'now has permissions of its own (was {dict(access.ROLES)[was]})'
        return told(now, said) if said else Told(now)
    if kind == was:
        return ''
    if kind == 'admin':
        user.is_staff = user.is_superuser = True
        user.save(update_fields=['is_staff', 'is_superuser'])
        if account and account.person_id is None:
            account.delete()
    else:
        user.is_staff = user.is_superuser = False
        user.save(update_fields=['is_staff', 'is_superuser'])
        Account.objects.update_or_create(user=user, defaults={'role': access.built_in(kind), 'own_files': False})
    if own is not None and not own.accounts.exists():
        own.delete()                        # (its own set, which nobody has now)
    access.forget(user)
    return Told(f'now has the role {dict(access.ROLES)[kind]} (was {dict(access.ROLES)[was]})')


@receiver(post_delete, sender=Account)
def let_go(sender, instance, **kwargs):
    """A login gone, however it went (deleted on Settings → Users & permissions, or with its person): permissions of
    its own go with it. (A preset stays.)"""
    Role.objects.filter(pk=instance.role_id, key__isnull=True, accounts__isnull=True).delete()
