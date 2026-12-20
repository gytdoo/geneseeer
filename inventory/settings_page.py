"""The Settings page: the few things set up once rather than on the map.

Buildings and their floors, the types of room and of device, who can log in and what each may do (its
permissions), the files' default access, and how this copy looks. Admins only. Each section is one form with one Save: everything on it is checked and saved together, or, if anything is
wrong, not at all. The lists among them (buildings, room types, device types, accounts) are laid out as every list is: how
many there are, Add and Sort over the list, and column headings that sort.
"""
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from config import hosting

from . import access, appearance, cables, links, logins, mapfile_page, permissions, security
from .downloads_page import listed_names
from .pages import LIMIT, Refused, admins_only, box, by_text, changed_note, columns, count, discard, how_many, ordered, posted, save_from, save_hosted, shares, sorting, still_there, text
from .models import CONNECTIONS, WEB, Account, Building, Device, DeviceType, Download, Drop, Floor, Folder, Person, Product, Role, Room, RoomType, kept_lines

User = get_user_model()


def typed_number(request, key, default):
    """A number typed into the form; what was there before if the box is empty or holds something else."""
    try:
        value = float(request.POST.get(key, ''))
    except ValueError:
        return default
    if value != value or abs(value) > LIMIT:
        raise ValidationError('A number is out of range.')
    return value


# ---------- buildings and floors ----------

# The page sends what was changed on it and nothing else (ui.js), and only that is written: a Settings page left
# open in one tab does not put back, with its next Save, what was changed since from another. (The pages that
# show the whole of one thing and send all of it, a person's, a model's, the Server and Backups pages, are drawn
# with a mark of how it stood instead, and a save from a page drawn before a change is refused: pages.seen.)
# A row of something deleted since the page was drawn (a building, a floor, a type, an account) is refused, as in
# every list (pages.still_there): "Saved" for a change that went nowhere would not be true.

def as_set(floor):
    """A floor as Settings sets it: what a save there can change of it."""
    return floor.name, floor.level, floor.underlay_width, floor.underlay_x, floor.underlay_y, floor.underlay.name


def lets_go(buildings):
    """Who each of these buildings lets go of when it is deleted, by name: {its id: (the people based in it, who are
    then based in none; who managed its files, people then local accounts)}, read in three questions however many
    buildings there are. Nothing of theirs is deleted with it, so nothing stops it: it is said before Save
    (going_says), and by the save that deletes it (gone_said)."""
    found = {building.pk: ([], []) for building in buildings}
    named = lambda first, last: f'{first} {last}'.strip()          # (as Person.name)
    for pk, first, last in Person.objects.filter(building__in=buildings).order_by('last_name', 'first_name').values_list('building_id', 'first_name', 'last_name'):
        found[pk][0].append(named(first, last))
    for pk, first, last in (Building.managers.through.objects.filter(building__in=buildings).order_by('person__last_name', 'person__first_name')
                            .values_list('building_id', 'person__first_name', 'person__last_name')):
        found[pk][1].append(named(first, last))
    for pk, username in Building.manager_accounts.through.objects.filter(building__in=buildings).order_by('user__username').values_list('building_id', 'user__username'):
        found[pk][1].append(username)
    return found


def going_says(building, based, managers):
    """What the question before Save says of a building marked for deletion: who it lets go of (lets_go's of it), or
    nothing."""
    return ' '.join(filter(None, [
        f'{listed_names(based, each=True)} {"is" if len(based) == 1 else "are"} based in {building.name}, and will be in no building.' if based else '',
        f'{listed_names(managers, each=True)} {"manages" if len(managers) == 1 else "manage"} the files of {building.name}.' if managers else '']))


def gone_said(building, based, managers):
    """What the save that deleted a building says, on the page and in the log: its name, and who it let go of (lets_go's
    of it, read before it went)."""
    left = ', and '.join(filter(None, [f'where {listed_names(based, each=True)} {"was" if len(based) == 1 else "were"} based' if based else '',
                                       f'whose files {listed_names(managers, each=True)} managed' if managers else '']))
    return f'Deleted "{building.name}"{f", {left}" if left else ""}.'


def save_buildings(request, did):
    changed = []                # the buildings changed by this save (themselves, or a floor of theirs)
    floors_sent = posted(request, 'floor')
    sent = posted(request, 'b') | set(Floor.objects.filter(pk__in=floors_sent).values_list('building_id', flat=True))
    buildings = list(Building.objects.filter(pk__in=sent).prefetch_related('floors'))
    still_there(posted(request, 'b'), buildings, 'A building')
    still_there(floors_sent, [floor for building in buildings for floor in building.floors.all()], 'A floor')
    for building in buildings:
        p = f'b{building.pk}-'
        floors = list(building.floors.all())
        if request.POST.get(p + 'remove'):
            if any(model.objects.filter(floor__building=building).exists() for model in (Room, Device, Drop)):
                raise ValidationError(f'{building.name} still has rooms, devices or wall jacks. Delete them on the map first (export a map file to keep a copy).')
            if Download.objects.filter(building=building).exists() or Folder.objects.filter(building=building).exists():
                raise ValidationError(f'{building.name} still has files or folders in its directory. Delete them in Downloads first.')
            for floor in floors:
                discard(floor.underlay)
            let_go = lets_go([building])[building.pk]
            building.delete()
            did.append(gone_said(building, *let_go))
            continue
        was = (building.name, building.notes, building.hidden)
        if p + 'name' in request.POST and text(request, p + 'name') != ' '.join(building.name.split()):
            building.name = text(request, p + 'name')
        if p + 'notes' in request.POST and kept_lines(request.POST[p + 'notes']) != kept_lines(building.notes):
            building.notes = kept_lines(request.POST[p + 'notes'])
        other = Building.called(building.name, besides=building) if building.name != was[0] else None         # (renamed: another's name, or one that would be taken for it)
        if other is not None:
            raise ValidationError(Building.taken_said(building.name, other))
        if p + 'hidden' in request.POST:          # (a box: sent only when it was changed, empty when it was cleared)
            building.hidden = bool(request.POST[p + 'hidden'])
        if building.hidden != was[2]:          # (who is shown it: a change to what logins may see, so it takes the password)
            security.confirm_it_is_you(request, 'Enter your password to hide or show a building.', 'Nothing was saved.')
        building.full_clean()
        building.save()
        touched = was != (building.name, building.notes, building.hidden)
        for floor in floors:
            if floor.pk not in floors_sent:
                continue
            f = f'floor{floor.pk}-'
            if request.POST.get(f + 'remove'):
                if floor.rooms.exists() or floor.devices.exists() or floor.drops.exists():
                    raise ValidationError(f'{floor.name} in {building.name} still has rooms, devices or wall jacks. Delete them on the map first.')
                # (A building's only floor has no Delete on the page. One drawn while it had another may send it all the
                # same, and so may a page with every floor marked: judged by the floors the building has now.)
                if all(request.POST.get(f'floor{other.pk}-remove') for other in floors):
                    raise ValidationError(f'{building.name} would be left with no floors. A building needs at least one.')
                discard(floor.underlay)
                floor.delete()
                did.append(f'Deleted "{floor.name}" from "{building.name}".')
                continue
            had = as_set(floor)
            floor.name = text(request, f + 'name') or floor.name
            floor.level = int(typed_number(request, f + 'level', floor.level))
            floor.underlay_width = typed_number(request, f + 'width', floor.underlay_width)
            floor.underlay_x = typed_number(request, f + 'x', floor.underlay_x)
            floor.underlay_y = typed_number(request, f + 'y', floor.underlay_y)
            if request.POST.get(f + 'clear'):
                discard(floor.underlay)
            elif request.FILES.get(f + 'image'):
                discard(floor.underlay)
                floor.underlay = request.FILES[f + 'image']
            floor.full_clean()
            floor.save()
            touched = touched or had != as_set(floor)
        if touched:
            changed.append(building.name)
        if text(request, p + 'newfloor'):
            level = max([f.level for f in building.floors.all()], default=0) + 1
            floor = Floor(building=building, name=text(request, p + 'newfloor'), level=level)
            floor.full_clean()
            floor.save()
            did.append(f'Added {floor.name} to {building.name}.')
    if changed:
        did.append(changed_note(changed))
    if text(request, 'newbuilding'):
        building = Building(name=text(request, 'newbuilding'))
        other = Building.called(building.name)
        if other is not None:
            raise ValidationError(Building.taken_said(building.name, other))
        building.full_clean()
        building.save()
        Floor.objects.create(building=building, name='1st floor')        # a building is no use without a floor to draw on
        did.append(f'Added {building.name} with its first floor. Open it on the map to start drawing.')


# ---------- room types ----------

def save_room_types(request, did):
    changed = []
    used = how_many(Room.objects, 'kind')
    sent = posted(request, 'rtype')
    types = list(RoomType.objects.filter(pk__in=sent))
    still_there(sent, types, 'A room type')
    for t in types:
        p = f'rtype{t.pk}-'
        if request.POST.get(p + 'remove'):
            if used.get(t.key):
                raise ValidationError(f'The room type "{t.name}" is still used by {count(used[t.key], "room")}. Change their type on the map first.')
            if RoomType.objects.count() == 1:
                raise ValidationError('At least one room type is needed.')
            t.delete()
            did.append(f'Deleted room type "{t.name}".')
            continue
        was = (t.name, t.color, t.role)
        for key in ('name', 'color', 'role'):
            if p + key in request.POST:
                setattr(t, key, text(request, p + key))
        t.full_clean()
        t.save()
        if was != (t.name, t.color, t.role):
            changed.append(f'"{t.name}"')
    if changed:
        did.append(changed_note(changed, 'room type ', 'room types '))
    if text(request, 'newroomtype-name'):
        t = RoomType(name=text(request, 'newroomtype-name'), color=text(request, 'newroomtype-color') or '#d6d9de', role=text(request, 'newroomtype-role'))
        t.full_clean(exclude=['key'])           # (its key is made from its name as it is saved)
        t.save()
        did.append(f'Added room type "{t.name}".')


# ---------- device types ----------

def save_types(request, did):
    changed = []
    held = lambda t: (t.name, t.icon, t.color, t.default_connection, t.role, t.web)
    sent = posted(request, 'type')
    types = list(DeviceType.objects.filter(pk__in=sent))
    still_there(sent, types, 'A device type')
    for t in types:
        p = f'type{t.pk}-'
        if request.POST.get(p + 'remove'):
            if t.devices.exists():
                raise ValidationError(f'The type "{t.name}" is still used by {count(t.devices.count(), "device")}. Change their type on the map first.')
            t.delete()
            did.append(f'Deleted type "{t.name}".')
            continue
        was = held(t)
        for key, field in (('name', 'name'), ('icon', 'icon'), ('color', 'color'), ('connection', 'default_connection'), ('role', 'role'), ('web', 'web')):
            if p + key in request.POST:
                setattr(t, field, text(request, p + key))
        t.full_clean()
        t.save()
        if was != held(t):
            changed.append(f'"{t.name}"')
        if was[0] != t.name:            # (a model's kind is the type it is placed as: models filed under the old name follow it)
            filed = Product.objects.filter(kind__iexact=was[0]).update(kind=t.name, updated=timezone.now())
            if filed:
                Product.changed()
                did.append(f'Filed {filed:,} model{"" if filed == 1 else "s"} under "{t.name}", as {"it was" if filed == 1 else "they were"} under "{was[0]}".')
    if changed:
        did.append(changed_note(changed, 'type ', 'types '))
    if text(request, 'new-name'):
        t = DeviceType(name=text(request, 'new-name'), icon=text(request, 'new-icon') or 'other', role=text(request, 'new-role'),
                       color=text(request, 'new-color') or '#1f6feb',
                       default_connection=text(request, 'new-connection') or 'wired', web=text(request, 'new-web'))
        t.full_clean()
        t.save()
        did.append(f'Added type "{t.name}".')


# ---------- accounts, and who else can log in ----------

def set_password(user, request, prefix):
    first, second = request.POST.get(prefix + 'password1', ''), request.POST.get(prefix + 'password2', '')
    if first != second:
        raise Refused(f'The passwords for "{user.username}" did not match.', prefix + 'password2')
    with box(prefix + 'password1'):         # (the box a password that is refused was typed in, for the page to mark)
        validate_password(first, user)
    user.set_password(first)


def save_accounts(request, did):
    """The accounts, each from its row and its permissions window: its name, whether it may log in, a new password,
    and its role (Admin, a preset, or its own: permissions.give); a new one from Add account; email logins and guest
    access turned on or off, and each one's permissions. Any change to who can get in or what they may do takes the
    admin's own password, asked for as it is saved (security.confirm_it_is_you). There is always an admin who can
    get in: nobody changes their own role, and the last enabled admin stays one."""
    asked, named = [], []          # (named: the names accounts were given or let go of, by this save)

    def sure():                 # before the first change to who can get in, and once
        if not asked:
            asked.append(security.confirm_it_is_you(request, 'Enter your password to save these changes to who can log in.', 'Nothing was saved.'))

    sent = posted(request, 'user')
    accounts = list(User.objects.filter(local(), pk__in=sent))         # (an email login is changed on its person's page)
    still_there(sent, accounts, 'An account')          # (deleted since the page was drawn; or no local account, which it has no row for)
    for user in accounts:
        p = f'user{user.pk}-'
        me = user == request.user
        if request.POST.get(p + 'remove'):
            if me:
                raise ValidationError('You cannot delete your own account.')
            # (Its own files would go with it: they are deleted or moved first, where they are seen.)
            held = [count(n, what) for n, what in ((Download.objects.filter(account=user).count(), 'file'), (Folder.objects.filter(account=user).count(), 'folder')) if n]
            if held:
                from . import paths
                raise ValidationError(f'{user.username} still has {" and ".join(held)} in its My files ({paths.place_path("account", user.pk, paths.Known())} in Downloads). '
                                      'Delete or move them there first, then delete the account.')
            sure()
            managed = list(user.manages.order_by('name').values_list('name', flat=True))          # (the buildings whose files it managed lose it)
            user.delete()
            did.append(f'Deleted account "{user.username}"{f", which managed the files of {listed_names(managed)}" if managed else ""}.')
            named.append(user.username)
            continue
        kind = request.POST.get(p + 'role', access.kind(user))
        changed = permissions.sent(request, p + 'p-')
        # (An admin's My files is its own switch, not one of its permissions: kept on its account, Account.own_files.)
        switch = changed.pop('own_files') if kind == 'admin' and 'own_files' in changed else None
        switch = None if switch == (access.kind(user) == 'admin' and access.has_my_files(user)) else switch
        moves = permissions.alters(user, kind, changed)           # (its role, or its permissions, are not as they were)
        # (A box that was cleared is sent empty; one that was not touched is not sent at all.)
        active = bool(request.POST[p + 'active']) if p + 'active' in request.POST else user.is_active
        new_password = bool(request.POST.get(p + 'password1') or request.POST.get(p + 'password2'))
        # A new name, as the login page will read it when it is typed there. Renaming one's own account keeps one
        # logged in: a login is held by the account, not by its name.
        name = User.normalize_username(text(request, p + 'username')) if p + 'username' in request.POST else user.username
        if (active, name) == (user.is_active, user.username) and not moves and not new_password and switch is None:
            continue                            # this account is as it was
        if me and (moves or not active):        # so there is always an admin who can get in
            raise ValidationError('You cannot disable your own account or change its role. Another admin must do that.')
        sure()
        if name != user.username:
            if not name:
                raise ValidationError(f'Enter a username for "{user.username}".')
            security.new_username(name, renaming=user)
            did.append(f'Renamed the account "{user.username}" to "{name}".')
            named.append(name)
            Download.objects.filter(added_by=user.username).update(added_by=name)          # (who added a file is said by the account's name as it now is)
            user.username = name
        if user.is_active and not active:
            logins.end_sessions([user.pk])          # (disabled: logged out at once, and not let back in by an old session)
        if active != user.is_active:
            did.append(f'"{user.username}" {"is enabled" if active else "is disabled"}.')
        user.is_active = active
        if new_password:
            set_password(user, request, p)
            did.append(f'New password set for "{user.username}".')
        user.save()
        given = permissions.give(user, kind, changed) if moves else ''
        if given:
            did.append(f'"{user.username}" {given}.')
        if switch is not None:                  # (an admin's own, after it is made one: its row is let go of as it is given a role)
            Account.objects.update_or_create(user=user, defaults={'own_files': switch})
            access.forget(user)
            did.append(f'"{user.username}" has My files now.' if switch else f'"{user.username}" no longer has My files (its files are kept, for the admins).')
        if me and new_password:                 # stay logged in after changing your own (see pages.save_from)
            request.once_saved.append(lambda user=user: security.still_in(request, user))
    name = User.normalize_username(text(request, 'newlogin-username'))      # (as the login page will read it when it is typed there)
    if name:
        sure()
        security.new_username(name)
        user = User(username=name)
        if not request.POST.get('newlogin-password1'):
            raise Refused(f'Enter a password for the new account "{name}".', 'newlogin-password1')            # (the box it is about, for the page to mark: not the name it quotes)
        set_password(user, request, 'newlogin-')
        user.save()
        kind = request.POST.get('newlogin-role') or access.EMAIL
        permissions.give(user, kind if kind != 'custom' else access.EMAIL, {})
        did.append(f'Added the account "{name}" ({dict(access.ROLES).get(kind, "Email logins")}).')
        named.append(name)
    if not security.has_admin():
        raise ValidationError('There must be at least one enabled Admin account.')
    if named:                                   # (an account's name may be, or have been, an email login's address)
        logins.soon()                           # (once saved: tried again if the database is busy, and never taken for the save failing)
    for key, label in ((access.EMAIL, 'Email logins'), (access.GUEST, 'Guest')):           # each preset's own window
        changed = permissions.sent(request, f'{key}-p-')
        if changed:
            preset = access.built_in(key)
            before = permissions.values_of(preset)
            after = permissions.over(before, changed)
            said = permissions.changes(before, after)
            if said:                                # (by an admin of its own: a preset never has Settings, access.is_admin)
                sure()
                permissions.put(preset, after)
                did.append(f'Changed the {label} permissions: {", ".join(said)}.')
    # Guest access, after the Guest permissions: guests given nothing to open are not let in (access.guest_button), so
    # guest access is not left on for them, turned on or not; it is off until they are given something.
    if 'guest' in request.POST:
        on = bool(request.POST['guest'])
        if on != access.guest_enabled():
            sure()                              # (it changes who can get in, like an account)
            access.set_guest(on)
            if not on:
                did.append('Guest access is off. Anyone browsing as a guest has been logged out.')
            elif access.guest_button() is None:
                access.set_guest(False)
                did.append('Guest access stays off: guests are given nothing to open. Tick Enabled again, choose what guests may do in the window under it, and save.')
            else:
                did.append('Guest access is on: the login page now has a "Continue as guest" button, and a public folder\'s link opens for anyone where guests have Downloads.')
    if access.guest_enabled() and access.guest_button() is None:
        access.set_guest(False)
        did.append('Guest access is off: guests are given nothing to open now.')


# Fields on these pages that live in the hosting file, each named in the form by its key there.
HOSTED = ('throttle_tries', 'throttle_minutes', 'session_days', 'admin_file_each')
# Those of them that keep logging in safe (Login security: the pause after wrong passwords, how long a login lasts).
# They are changed with the admin's own password, as who can log in is: a session left open, or borrowed, takes
# no pause away and makes no login last a year.
LOGIN_SECURITY = ('throttle_tries', 'throttle_minutes', 'session_days')


def look_changes(request):
    """What the Appearance section asks to change: this copy's name, its logo, its two colors and the colors of
    its cables, as settings for the hosting file. A color put back to what it starts as is not kept as a choice."""
    changes, saved = {}, hosting.load()
    for key in ('site_name', 'color_main', 'color_highlight'):
        if key in request.POST:
            changes[key] = text(request, key)
    if request.POST.get('colors-reset'):
        changes.update(color_main=appearance.MAIN, color_highlight=appearance.HIGHLIGHT)
    sent = {key: text(request, f'cable-{key}').lower() for key, *_ in cables.KINDS if f'cable-{key}' in request.POST}
    if sent or request.POST.get('cables-reset'):
        usual = {key: color for key, _, color, *_ in cables.KINDS}
        chosen = {} if request.POST.get('cables-reset') else {**saved['cable_colors'], **sent}
        changes['cable_colors'] = {key: color for key, color in chosen.items() if color != usual.get(key)}
    if request.FILES.get('logo'):
        changes['logo'] = appearance.keep_logo(request.FILES['logo'])          # (refused, saying why, if it is not a picture)
    elif request.POST.get('logo-remove'):
        changes['logo'] = ''
    return changes


def save_all(request, did):
    links.save_defaults(request, did)           # (first: what it asks the password with says how many files change)
    save_buildings(request, did)
    save_room_types(request, did)
    save_types(request, did)
    save_accounts(request, did)
    changes = {key: text(request, key) for key in HOSTED if text(request, key)}
    saved = hosting.load()
    if any(key in changes for key in LOGIN_SECURITY):
        wanted = hosting.clean({**saved, **changes})            # (one that cannot be is refused here, saying why, before any password is asked for)
        if any(wanted[key] != saved[key] for key in LOGIN_SECURITY):
            security.confirm_it_is_you(request, 'Enter your password to change login security.', 'Nothing was changed.')
    if 'email_domain' in request.POST:              # (empty is a value here: no default address)
        changes['email_domain'] = request.POST['email_domain']
    if 'admin_files_all' in request.POST:           # (and here: no limit)
        changes['admin_files_all'] = request.POST['admin_files_all'].strip() or None
    if 'email_logins' in request.POST and bool(request.POST['email_logins']) != saved['email_logins']:
        changes['email_logins'] = bool(request.POST['email_logins'])          # (it changes who can get in, as an account does)
        if not changes['email_logins'] and access.own_person(request.user):           # (no save logs out the login making it)
            raise ValidationError('You are logged in with an email login, which turning them off would log out. Turn them off from a local account, such as an admin\'s.')
        security.confirm_it_is_you(request, 'Enter your password to turn email logins on or off.', 'Nothing was changed.')
        did.append('Email logins are on: everyone in People with an address of their own can set up their account with it, on the login page.' if changes['email_logins']
                   else 'Email logins are off: nobody can log in with an email address, and those logged in with one have been logged out.')
        if not changes['email_logins']:
            logins.end_sessions(Account.objects.filter(person__isnull=False).values_list('user_id', flat=True))
    if 'email_approval' in request.POST and bool(request.POST['email_approval']) != saved['email_approval']:
        changes['email_approval'] = bool(request.POST['email_approval'])          # (it changes who can get in, as email logins do)
        security.confirm_it_is_you(request, 'Enter your password to change whether new accounts wait for approval.', 'Nothing was changed.')
        waits = logins.how_many_wait()
        did.append('New accounts wait for approval: an account set up on the login page can log in once an admin approves it.' if changes['email_approval']
                   else 'New accounts no longer wait for approval.' + (f' It approves nobody: {waits} still wait{"s" if waits == 1 else ""} for an admin to approve or deny {"it" if waits == 1 else "them"}.' if waits else ''))
    domain = str(changes.get('email_domain', saved['email_domain'])).strip().lstrip('@').lower()
    if access.own_person(request.user) and changes.get('email_logins', saved['email_logins']):          # (no save logs out the login making it)
        after = logins.addresses(domain).get(access.own_person(request.user))
        if not after or User.objects.filter(local(), username__iexact=after).exists():         # (no address, or a local account's name: parked)
            raise ValidationError('You are logged in with an email login, which this would leave with no address to log in with, and log out. '
                                  'Do it from a local account, or as another admin.')
        if after != request.user.username:
            did.append(f'You now log in with {after}.')
    if domain != saved['email_domain'] and changes.get('email_logins', saved['email_logins']):
        # (the default addresses are logins' names while email logins are on: a new domain renames them all)
        security.confirm_it_is_you(request, 'Enter your password to change the email domain: everyone\'s default address logs in with it.', 'Nothing was changed.')
    had = appearance.logo_file()          # (the logo shown now: none where the setting names a picture gone from the data folder)
    changes.update(look_changes(request))
    save_hosted(changes, did)
    if request.FILES.get('logo') and changes['logo'] == saved['logo']:          # (the picture in use, sent again: the setting stays, and the save says what came of it)
        did.append('That logo is already in use.' if had else 'Changed: Logo.')          # (...where its file had gone, it is put back: the logo is shown again)
    if {'email_logins', 'email_domain'} & set(changes):
        logins.soon()                               # (once the setting is written, which save_hosted asked for first)
    if 'logo' in changes:
        transaction.on_commit(appearance.sweep_logos, robust=True)       # (after the setting is written: the logo it replaced goes)


# ---------- what each section shows ----------

# What each list can be sorted by (see pages.ordered), and what its Sort menu calls them. A name with a - in front
# starts with the largest.
ROOM_TYPE_SORTS = {'name': lambda t: by_text(t.name), 'role': lambda t: by_text(t.get_role_display()), 'used': lambda t: t.n}
ROOM_TYPE_MENU = [('name', 'Name'), ('role', 'Behaves as'), ('-used', 'Rooms')]
TYPE_SORTS = {'name': lambda t: by_text(t.name), 'role': lambda t: by_text(t.get_role_display()),
              'connection': lambda t: by_text(t.get_default_connection_display()), 'web': lambda t: (not t.web, t.web),       # (those that serve a page first)
              'used': lambda t: t.n}
TYPE_MENU = [('name', 'Name'), ('role', 'Behaves as'), ('connection', 'Connection'), ('web', 'Link'), ('-used', 'In use')]
BUILDING_SORTS = {'name': lambda b: by_text(b.name), 'hidden': lambda b: not b.hidden, 'floors': lambda b: len(b.floor_list),       # (hidden: the hidden ones first)
                  'rooms': lambda b: b.n_rooms, 'devices': lambda b: b.n_devices}
BUILDING_MENU = [('name', 'Name'), ('hidden', 'Hidden'), ('-floors', 'Floors'), ('-rooms', 'Rooms'), ('-devices', 'Devices')]
ACCOUNT_SORTS = {'name': lambda u: by_text(u.username), 'role': lambda u: [key for key, _ in access.ROLES].index(u.kind), 'login': lambda u: u.last_login}
ACCOUNT_MENU = [('name', 'Username'), ('role', 'Role'), ('-login', 'Last login')]


def listed(request, rows, sorts, menu):
    """A list for its section: its rows in the order the address asks for (by name otherwise; rows that are alike
    in what was asked for stay in the order of their names), and what the headings and the Sort menu need to say
    which that is."""
    sort = sorting(request.GET, sorts, 'name')
    return {'rows': ordered(ordered(rows, 'name', sorts), sort, sorts), 'sort': sort, 'sorts': menu}


def buildings_shown(request):
    rooms, devices = how_many(Room.objects), how_many(Device.objects)
    jacks, cables = how_many(Drop.objects.exclude(x=None)), how_many(Drop.objects)
    buildings = list(Building.objects.prefetch_related('floors'))
    renamed = links.renames('building', request.user) if access.editing(request) else {}          # (renamed, its files' links change: said before Save)
    filed = {*Download.objects.exclude(building=None).values_list('building', flat=True), *Folder.objects.exclude(building=None).values_list('building', flat=True)}      # (a directory with something in it)
    for b in buildings:
        b.floor_list = list(b.floors.all())
        for f in b.floor_list:              # only an empty floor, and so only an empty building, is offered for removal
            f.n_rooms, f.n_devices, f.n_jacks = rooms.get(f.pk, 0), devices.get(f.pk, 0), jacks.get(f.pk, 0)
            f.empty = not (f.n_rooms or f.n_devices or cables.get(f.pk, 0))
        b.empty = all(f.empty for f in b.floor_list) and b.pk not in filed
        b.warns = links.rename_warns(b.name, renamed.get(b.pk))
        b.n_rooms, b.n_devices = sum(f.n_rooms for f in b.floor_list), sum(f.n_devices for f in b.floor_list)
    let_go = lets_go([b for b in buildings if b.empty]) if access.editing(request) else {}          # (who each that can be deleted lets go of, said before Save deletes it)
    for b in buildings:
        b.says = going_says(b, *let_go[b.pk]) if b.pk in let_go else ''
    # (Hidden and Notes are columns where a building drawn is hidden or has notes, and while editing, when each is a box:
    # pages.columns. How many columns that makes: what a building opens onto spans them all.)
    shown, editing = listed(request, buildings, BUILDING_SORTS, BUILDING_MENU), access.editing(request)
    cols = columns(shown['rows'], shown['sort'], hidden=lambda b: editing or b.hidden, notes=lambda b: editing or b.notes)
    return {**shown, 'cols': cols, 'shares': shares(cols, name='third', notes=''), 'columns': 5 + cols['hidden'] + cols['notes'], **mapfile_page.looked_at(request)}


def room_types_shown(request):
    used = how_many(Room.objects, 'kind')
    types = list(RoomType.objects.all())
    for t in types:
        t.n = used.get(t.key, 0)
    return {**listed(request, types, ROOM_TYPE_SORTS, ROOM_TYPE_MENU), 'room_roles': RoomType.ROLES, 'n_device_types': DeviceType.objects.count(), 'n_room_types': len(types)}


def types_shown(request):
    return {**listed(request, DeviceType.objects.annotate(n=Count('devices')), TYPE_SORTS, TYPE_MENU),
            'n_device_types': DeviceType.objects.count(), 'n_room_types': RoomType.objects.count(),
            'n_jacks': Drop.objects.exclude(x=None).count(), 'icons': DeviceType.ICONS, 'roles': DeviceType.ROLES, 'connections': CONNECTIONS, 'webs': WEB}


def local():
    """The local accounts, as a filter: every login but the guest and the email logins (logins.py), which People keeps."""
    return ~Q(username=access.GUEST) & (Q(account__isnull=True) | Q(account__person__isnull=True))


def summary(values, preset=False):
    """What a set of permissions opens, as the tags of its row: ['Map · View', ..., 'My files'], and whether it has
    Settings (a preset never has: access.is_admin)."""
    opens = [f'{label} · {dict(permissions.CHOICES[part])[values[part]]}' for part, label in Role.PARTS.items() if values[part]]
    return {'opens': opens + (['My files'] if values['own_files'] else []), 'settings': values['settings'] and not preset}


def waiting_shown(photos=True):
    """Waiting for approval, on Settings → Users & permissions: each email login that waits (logins.waiting), with the
    name they entered, the address they log in with once approved, what they changed beside People as it now stands
    (logins.changes), whether approving hands over permissions of its own (custom: logins.own_permissions), and why
    Approve cannot give it them now, where it cannot: the address they chose is someone else's since, or they have none
    left (Approve says the same: logins.approve). photos: whether People's photos are drawn (access.may_be_sent: for an
    admin who opens People; one without is shown initials, never a picture it would be refused)."""
    rows = list(logins.waiting())
    for w in rows:
        parked = w.user.username.startswith(logins.PARKED)          # (left with no address meanwhile: logins.sync)
        w.name = ' '.join(filter(None, [w.held.get('first', w.person.first_name), w.held.get('last', w.person.last_name)]))
        w.address, w.changes = w.held.get('email') or ('' if parked else w.user.username), logins.changes(w, photos)
        w.initials = ((w.held.get('first', w.person.first_name)[:1] + w.held.get('last', w.person.last_name)[:1]) or '?').upper()
        w.photo = w.held_photo.url if w.held_photo else w.person.photo.url if w.person.photo and photos else ''
        w.trouble, w.token, w.custom = logins.why_not(w), logins.token(w), logins.own_permissions(w)          # (the token: what Approve and Deny send, this very request)
    return rows


def users_shown(request):
    """Users: who can log in and what each can do, on one page. Those who wait for approval, where any do; the local
    accounts, each a row that opens onto its permissions window (permissions.window: Admin, a preset or its own); email
    logins and guest access, each turned on and off in its row, which opens onto its preset's window; how logging in is
    kept safe; who is about."""
    saved = hosting.load()
    email, guest = logins.email_role(), access.built_in(access.GUEST)
    if guest.pk is None:
        guest.reset()
    presets = {key: permissions.values_of(found) for key, found in ((access.EMAIL, email), (access.GUEST, guest))}
    choices = [('admin', 'Admin', access.EVERYTHING.values()), ('email', 'Email logins', presets[access.EMAIL]), ('guest', 'Guest', presets[access.GUEST])]
    accounts, waiting = list(User.objects.filter(local()).select_related('account__role')), waiting_shown(access.can(request.user, 'people'))
    managed = {}                # (the buildings whose files each manages: said before Save deletes it, as they lose it)
    for pk, name in (Building.manager_accounts.through.objects.filter(user__in=accounts).order_by('building__name').values_list('user_id', 'building__name')
                     if access.editing(request) else ()):
        managed.setdefault(pk, []).append(name)
    for u in accounts:
        u.says = f'{u.username} manages the files of {listed_names(managed[u.pk])}.' if u.pk in managed else ''
        u.kind = access.kind(u)
        values = permissions.held(u)
        u.window = permissions.window(f'user{u.pk}-p-', values, role=u.kind, choices=[*choices, ('custom', 'Custom', values)])
        u.summary, u.fixed = summary(values), u.pk == request.user.pk           # (one's own role is changed by another admin)
    return {**listed(request, accounts, ACCOUNT_SORTS, ACCOUNT_MENU), 'guest_on': access.guest_enabled(), 'guest_opens': access.guest_button() is not None,
            'emails': logins.counted(), 'roles': access.ROLES[:3], 'waiting': waiting, 'stuck': sum(1 for w in waiting if w.trouble),
            'approve_all': ','.join(w.token for w in waiting),          # (Approve all: exactly those drawn; those it cannot approve, it says why)
            'email_window': permissions.window(f'{access.EMAIL}-p-', presets[access.EMAIL], reset=permissions.defaults(access.EMAIL)),
            'guest_window': permissions.window(f'{access.GUEST}-p-', presets[access.GUEST], reset=permissions.defaults(access.GUEST)),
            'email_summary': summary(presets[access.EMAIL], preset=True), 'guest_summary': summary(presets[access.GUEST], preset=True),
            'active': security.active(), 'people_active': security.people(security.active()), 'sessions': Session.objects.filter(expire_date__gt=timezone.now()).count(),
            'session_waits': saved['session_days'] != hosting.RUNNING['session_days'], 'session_running': hosting.RUNNING['session_days'],
            **links.settings_rows(request)}           # (who each collection's files are for by default)


def look_shown(request):
    saved = hosting.load()
    return {'cable_kinds': appearance.cable_kinds(), 'own_logo': bool(appearance.logo_file()), 'cables_changed': bool(saved['cable_colors']),
            'colors_changed': (saved['color_main'], saved['color_highlight']) != (appearance.MAIN, appearance.HIGHLIGHT)}


# section: (the name of its address, what it shows)
SECTIONS = {'buildings': ('settings_buildings', buildings_shown), 'roomtypes': ('settings_room_types', room_types_shown), 'types': ('settings_types', types_shown),
            'users': ('settings', users_shown), 'appearance': ('settings_appearance', look_shown)}


@admins_only
def settings_page(request, section='users'):
    here, shown = SECTIONS[section]
    if request.method == 'POST':
        return save_from(request, save_all, here, 'settings')
    return render(request, 'inventory/settings.html', {'section': section, 'hosted': hosting.load(), **shown(request)})


TOKEN = re.compile(r'[0-9]{1,11}\.[0-9a-f]{16}')          # an account as Approve and Deny send it: its id and the mark of the request drawn (logins.token)


@admins_only
@require_POST
def approvals(request):
    """Approve and Deny, from Waiting for approval (Settings → Users & permissions) or a person's Login card:
    approve=<tokens>, every one that Approve all's list drew, comma-separated, or one; deny=<token>. Each is an account as the page drew it
    (logins.token): only those very requests are acted on, so that one that began waiting after the page was drawn, or
    changed since (set up again after a Deny, renamed, merged), stays waiting, and is said. What someone changed as they
    set up their account goes into People and they are let in, or it is let go of and their password taken away
    (logins.approve, deny). With
    the admin's own password, as every change to who can get in; said in the page's dialog (form[data-answer]), and a
    line each in the activity log. Approving several, one whose address cannot be theirs now is left waiting, and said."""
    approving = 'approve' in request.POST
    sent = [part.strip() for part in str(request.POST.get('approve' if approving else 'deny', '')).split(',')]
    try:
        security.confirm_it_is_you(request, 'Enter your password to approve or deny accounts.', 'Nothing was changed.')
        if (not approving and 'deny' not in request.POST) or not all(TOKEN.fullmatch(part) for part in sent) or (not approving and len(sent) > 1):
            raise ValidationError('Nothing to approve or deny was sent. Reload the page, then try again.')
        asked = {int(part.partition('.')[0]): part for part in sent}
        done, left, said = [], [], []
        with transaction.atomic():
            found = list(logins.waiting().filter(pk__in=asked))
            them = [account for account in found if logins.token(account) == asked[account.pk]]
            changed = [account for account in found if account not in them]          # (set up again, renamed or merged since the page was drawn: not what it showed)
            left += [f"{account.person.name}'s account changed since this page was drawn: reload the page to see it as it is now." for account in changed]
            if not them:
                raise ValidationError(' '.join(left) if left else 'Nobody is waiting for approval there now: another admin may have approved or denied them. Reload the page.')
            for account in them:
                if not approving:
                    said.append(('%s denied the account of %s (%s), set up from %s: what they entered was discarded', account.user.username, account.person.name, account.waiting_from or '?'))
                    logins.deny(account)
                    done.append(account)
                    continue
                was = account.user.username
                try:
                    with transaction.atomic():
                        now = logins.approve(account)
                except ValidationError as e:
                    left.append(' '.join(e.messages))
                    continue
                said.append(('%s approved the account of %s (%s)%s', was, account.person.name, f', now {now}' if now != was else ''))
                done.append((account.person.name, now))
    except ValidationError as e:
        return JsonResponse({'ok': False, 'message': ' '.join(e.messages)})
    for line, *args in said:
        security.changes.info(line, request.user.username, *args)
    if not approving:
        account = done[0]
        again = '' if account.user.username.startswith(logins.PARKED) else f' {account.user.username} can be set up again.'        # (one with no address now has none to set up)
        return JsonResponse({'ok': True, 'title': 'Denied', 'message': f'What {account.person.name} entered was discarded.{again}'})
    if not done:
        return JsonResponse({'ok': False, 'message': ' '.join(left)})
    when = 'now' if logins.on() else 'once email logins are on'            # (approved while they are off, they wait for those)
    if len(done) == 1 and not left:
        return JsonResponse({'ok': True, 'title': 'Approved', 'message': f'{done[0][0]} can log in {when}, with {done[0][1]}.'})
    return JsonResponse({'ok': True, 'title': 'Approved', 'message': f'{len(done)} account{"" if len(done) == 1 else "s"} approved: {"it" if len(done) == 1 else "they"} can log in {when}.'
                                                                    + (f' Still waiting: {" ".join(left)}' if left else '')})
