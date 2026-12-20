"""The People page: everyone who works in the buildings, where they are based, how to reach them and what gear
is theirs. The logins given People can look (and, given exports, export); with Edit on, those that edit People
change them where they are shown: in the rows of the list, or on a person's own page, with one Save for the page.
Adding needs no Edit: Add person, Import contacts beside it (people_import: updating those already here takes Edit
on), and Add equipment on a person's page (a path of its own: add_equipment).
Of each person a login is shown their name, job title, rooms and photo, and what else its permissions say: email
addresses, phone numbers, notes (details), who has what (equipment). Nothing else is drawn, searched,
sorted by or exported, and a save leaves what a login is not shown as it was. A person's page also holds, for an
admin, the files kept for them and their email login (logins.py).
"""
from collections import Counter, namedtuple

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Q, prefetch_related_objects
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from config import hosting

from . import access, contacts, downloads, downloads_page, exports, links, logins, paths, people, security, stack
from .api import api
from .models import SIZES, Account, Building, Device, Download, Folder, Item, Person, Place, Room, kept_lines, natural, picks, usual_email
from .models_page import logged
from .pages import Refused, admins_only, after, as_a_room, as_seen, batches, box, by_text, changed_note, columns, count, discard, for_part, forbidden, how_many, number, ordered, posted, save_from, seen, some, sorting, still_there, text, words

# What the people can be sorted by (see pages.ordered), and what the Sort menu calls them.
SORTS = {
    'last': lambda r: by_text(r['person'].last_name, r['person'].first_name), 'first': lambda r: by_text(r['person'].first_name, r['person'].last_name),
    'role': lambda r: by_text(r['person'].role), 'email': lambda r: by_text(r['email']), 'phone': lambda r: by_text(r['person'].phone),
    'building': lambda r: by_text(r['building'].name, *(room.label for room in r['rooms'][:1])) if r['building'] else (),
    'room': lambda r: by_text(r['rooms'][0].label) if r['rooms'] else ()}
SORT_MENU = [('last', 'Last name'), ('first', 'First name'), ('role', 'Title'), ('email', 'Email'), ('phone', 'Phone'), ('building', 'Building'), ('room', 'Room')]
# How to reach someone, sorted the other way round, begins with those who cannot be reached that way: the quick
# way to see who has no address, or no number.
CONTACT = ('email', 'phone')


# A person in the first pass over a long list: the few columns they are put in order by.
Listed = namedtuple('Listed', 'pk first_name last_name role email phone')

# A person's fields as a form names them (p12-first, p12-last and so on).
FIELDS = {'first': 'first_name', 'last': 'last_name', 'role': 'role', 'email': 'email', 'phone': 'phone', 'notes': 'notes'}


def room_boxes(request, rows):
    """While editing, what the room boxes need. Each row gains its rooms as the names its boxes show ('boxes': each by
    its name in its building, which the Building box beside them says) and the ones no name stands for, which stay as
    they are ('fixed'). (The names the boxes offer are not sent with the page: api_room_names, asked for as a room box
    is first used, names.js.)"""
    if not access.editing(request):
        return
    labels = people.room_labels(access.visible_to(request.user))
    for row in rows:
        row['boxes'] = [labels[room.pk][1] for room in row['rooms'] if room.pk in labels]
        row['fixed'] = [room for room in row['rooms'] if room.pk not in labels]


@api(reads=lambda user: access.can(user, 'people', 'edit'))
@require_http_methods(['GET'])
def api_room_names(request):
    """What a room box offers as it is typed in (input[list=roomnames], names.js): the rooms of the building chosen
    beside it, by their names there ("22 – Lab"), for every building this login is shown ({building id: [names]}).
    A district has thousands: a page does not carry them (the list of people, drawn again in place, least of all), and
    they are asked for once, the first time a room box is used: a row's while editing, or Add person's, Edit on or
    not."""
    rooms = {}
    for building, label in people.room_labels(access.visible_to(request.user)).values():
        rooms.setdefault(str(building), []).append(label)
    return JsonResponse({'rooms': {building: sorted(labels, key=natural) for building, labels in rooms.items()}})


def names_people(user):
    """Whether a login is offered people by name as it types one: to assign a device to someone (Inventory's
    Assigned to, for a role that edits the inventory and is shown who has what), or wherever it edits People."""
    return access.can(user, 'people', 'edit') or access.is_admin(user) or (access.can(user, 'inventory', 'edit') and access.sees_equipment(user))


@api(reads=names_people)
@require_http_methods(['GET'])
def api_people_names(request):
    """What a box for a person's name offers as it is typed in (input[list=peoplenames], names.js): everyone this
    login is shown, by name, asked for the first time such a box is used rather than carried by the page and by
    every list drawn again in place."""
    return JsonResponse({'people': [p.name for p in sorted(people.shown_to(request.user).only('first_name', 'last_name'), key=lambda p: (natural(p.last_name), natural(p.first_name)))]})


@api(reads=lambda user: access.can(user, 'people', 'edit'))
@require_http_methods(['GET'])
def api_merge_names(request, pk):
    """Whom a person's page offers to merge into them (Merge with, names.js): everyone else this login is shown, by
    name and role, asked for as that card comes near the window rather than carried by the page."""
    return JsonResponse({'people': [{'id': o.pk, 'label': f'{o.name} ({o.role})' if o.role else o.name}
                                    for o in sorted(people.shown_to(request.user).exclude(pk=pk), key=lambda o: (natural(o.last_name), natural(o.first_name)))]})


def carried(person):
    """What someone carries, line by line, as it is kept: what each line is called, and the model and the name it is kept
    with. (A line typed before its model was in the catalog, then tied to it, reads as it did, and is a change all the same.)"""
    return [(i.pk, i.quantity, i.label, i.product_id, i.name, i.memory, i.storage, i.notes) for i in person.items.select_related('product').order_by('pk')]


def stands(person):
    """How a person stands, as their own page shows them and its Save would write them (see pages.seen): who they are,
    where they are based, and what they carry."""
    # (A line is sent by what it is called, its model's name: a model renamed meanwhile is a change to it. Their
    # devices are not part of it: the page takes one off them by its own mark, and writes nothing else of them.)
    return seen(person.first_name, person.last_name, person.role, person.email, person.phone, person.notes, person.photo.name,
                person.building_id, sorted(person.rooms.values_list('pk', flat=True)), carried(person))


def about(person):
    """Who someone is and what they carry, as their own page shows it (stands, but for where they are based)."""
    return seen(person.first_name, person.last_name, person.role, person.email, person.phone, person.notes, person.photo.name, carried(person))


def chosen_building(value, see):
    """The building a Building box sends (its id; nothing for No building), of those this login is shown (see)."""
    value = str(value or '').strip()
    if not value:
        return None
    found = Building.objects.filter(pk=value, hidden__in=see).first() if value.isascii() and value.isdigit() and len(value) < 10 else None
    if found is None:
        raise ValidationError('That building is no longer there, or your account is not shown it. Reload the page, then choose one again.')
    return found


def goes_along(them, user):
    """What deleting each of these people takes with them, as an admin is told it: {their id: (what is deleted with
    them, the buildings whose files they manage, by name)}, for those it takes anything from. Their email login, by
    its address, while email logins are on (people.logins_held: a parked one is nobody's to log in with), and how many
    files and folders are kept for them. To anyone else, nothing: logins are the admins' to see, and only an admin
    deletes someone who has files, folders or a building's files to manage. Read by the batch: a list may draw
    thousands."""
    found = {}
    if not access.is_admin(user):
        return found
    held = people.logins_held([person.pk for person in them])
    for some_of_them in batches([person.pk for person in them]):
        files, folders = (how_many(kept.objects.filter(person__in=some_of_them), 'person') for kept in (Download, Folder))
        manages = {}
        for pk, name in Building.managers.through.objects.filter(person__in=some_of_them).order_by('building__name').values_list('person_id', 'building__name'):
            manages.setdefault(pk, []).append(name)
        for pk in some_of_them:
            goes = ([f'their login ({held[pk]})'] if pk in held else []) + [count(n, one) for n, one in ((files.get(pk, 0), 'file'), (folders.get(pk, 0), 'folder')) if n]
            if goes or pk in manages:
                found[pk] = (goes, manages.get(pk, []))
    return found


def deleting_says(person, went):
    """What the question before Save says of someone marked for deletion (the Delete's data-says: ui.js). went:
    goes_along's of them, or nothing."""
    goes, manages = went or ((), ())
    managing = f'manages the files of {downloads_page.listed_names(manages)}' if manages else ''
    if not goes:
        return f'{person.name} {managing}.' if manages else ''
    return f'Deleting {person.name}{f", who {managing}," if manages else ""} also deletes {downloads_page.listed_names(goes, each=True)}.'


def deleted_said(person, went):
    """What the save that deleted someone says, on the page and in the log: their name, and what went with them
    (goes_along's of them, read before they went)."""
    goes, manages = went or ((), ())
    return (f'Deleted {person.name}' + (f', who managed the files of {downloads_page.listed_names(manages)}' if manages else '')
            + (f', and with them {downloads_page.listed_names(goes, each=True)}' if goes else '') + '.')


def links_moved_said(before, named, user):
    """What a save of People says of the links it changed without renaming their owner: someone given the name another
    has, or let go of a name two shared, changes how the other is known in addresses (by their id among namesakes, by
    their name alone: paths.Known), and the links to their files that anyone could open by them (links.renames) are new.
    before: each one's part of an address before the save; named: those the save itself named, whose own rename the
    page said first (links.rename_warns)."""
    now = paths.Known().table('person')[0]
    moved = [pk for pk, part in now.items() if before.get(pk, part) != part and pk not in named]
    held = links.renames('person', user) if moved else {}
    said = []
    for person in Person.objects.filter(pk__in=[pk for pk in moved if held.get(pk)]):
        files, folders = held[person.pk]
        what = ' and '.join(filter(None, [f'{files} file{"" if files == 1 else "s"}' if files else '', f'{folders} folder{"" if folders == 1 else "s"}' if folders else '']))
        why = 'another person has that name now' if now[person.pk] == str(person.pk) else 'nobody else has that name now'
        one = files + folders == 1
        said.append(f'{person.name}\'s files have new links, because {why}: the old {"link" if one else "links"} to {what} no longer {"works" if one else "work"}.')
    return said


def save_people(request, did):
    """A save of the People list or a person's page: of each person sent, what this login may change of them, which
    is what it is shown (an email address, for one shown them; what they carry, for one shown who has what), and
    nothing else, whatever is sent."""
    gone = set()                # entries joined into another on this save
    changed = []                # who was changed by it, for the page and the log to say
    moves = []                  # who was based in another building by it: said as such (people.moved_said)
    named = []                  # who was added or renamed by it, or had their typed address cleared: each is told if left with no address of their own (people.no_address)
    user = request.user
    see, admin, own = access.visible_to(user), access.is_admin(user), access.own_person(user)
    shown = {'email': access.has(user, 'people_email'), 'phone': access.has(user, 'people_phone'), 'notes': access.sees_details(user)}
    fields = {key: field for key, field in FIELDS.items() if shown.get(key, True)}
    theirs = {**fields, 'phone': 'phone'}          # (one's own number, shown on one's own page whatever else is; one's own address below)
    details, has_what = access.sees_details(user), access.sees_equipment(user)          # (a photo goes with People: whoever edits them changes it)
    labels = people.room_labels(see)          # (a room in a building this login is not shown stays as it is: set_rooms)
    # (How each is known in the addresses of their files, where the save may give or take a name: links_moved_said.)
    parts = paths.Known().table('person')[0] if any(key.startswith('new-') or key.endswith(('-first', '-last', '-remove', '-merge')) for key in request.POST) else None
    sent = posted(request, 'p')
    admins_kept = logins.watching_admins(user)          # (an email login that has Settings is changed by an admin alone)
    everyone = list(people.shown_or_own(user).filter(pk__in=sent).select_related('building').prefetch_related('rooms'))          # (one's own page sends one's own person)
    still_there(sent, everyone, 'Someone')
    for person in everyone:
        p = f'p{person.pk}-'
        if person.pk in gone:
            continue
        if p + 'seen' in request.POST:              # (their own page: a row of the list sends no mark, and only what was changed in it)
            as_seen(request, p + 'seen', stands(person))
        if request.POST.get(p + 'remove'):
            if person.pk == own:                # (their login would go with them, and they would be logged out)
                raise ValidationError('You cannot delete your own entry in People: it is the login you are using. Ask an admin.')
            if not admin and (person.downloads.exists() or person.folders.exists() or person.manages.exists()):          # (their files and folders would go with them, theirs and the admins' alone; so would the buildings whose files they manage, whom an admin chooses)
                raise ValidationError(f'Only an admin can delete {person.name}.')
            # (What they carry would go with them, and their devices would be theirs no longer, unseen by this login.)
            if (not has_what and (person.items.exists() or person.devices.exists())) or person.devices.exclude(access.gear(see)).exists():
                raise ValidationError(f'Your account cannot delete {person.name}: some of what is recorded with them is not shown to your account. Ask an admin.')
            discard(person.photo)
            went = goes_along([person], user).get(person.pk)
            theirs = None if admin else people.logins_held([person.pk]).get(person.pk)
            person.delete()
            did.append(deleted_said(person, went))
            if theirs:          # (their login went with them, whoever deleted them: said in the log, which only admins read, as logins are theirs to see)
                logged(request, '%s deleted %s, and with them their login (%s)', person.name, theirs)
            continue
        stood, was_about, took, moved = stands(person), about(person), False, False
        was = [getattr(person, field) for field in FIELDS.values()]
        had = dict(zip(FIELDS.values(), was))
        for key, field in (theirs if person.pk == own else fields).items():           # a row of the list sends fewer of these than a person's page does
            if p + key not in request.POST:
                continue
            plain = kept_lines if key == 'notes' else lambda said: ' '.join(said.split())          # (the same words on the same lines are no change)
            if plain(request.POST[p + key]) != plain(getattr(person, field)):
                setattr(person, field, plain(request.POST[p + key]))
        if person.email != had['email'] and person.email:
            with box(p + 'email'):          # (of the rows a list sends, the one with the address that is refused: the page marks it)
                Person._meta.get_field('email').run_validators(person.email)          # (its form first: whether an account has some name is nobody's business)
                if people.address_in_use(person.email, person.pk):
                    raise ValidationError(f'{people.IN_USE[:-1]}: enter another for {person.name}.')          # (whose it is, is not said)
        renamed = (person.first_name, person.last_name) != (had['first_name'], had['last_name'])
        if person.pk == own and renamed and person.email == had['email'] and not user.username.startswith(logins.PARKED):
            logins.keep_address(person, user.username)          # (one's own address stays as it was on a new name, as one's profile keeps it, and one's login with it)
            if person.email != had['email']:
                did.append(f'Your address stays {user.username}: you log in with it.')
        if renamed or (had['email'] and not person.email):
            named.append(person)            # (renamed, or their typed address cleared: their usual address is theirs now, or nobody's)
        if person.pk == own and not shown['email'] and p + 'email' in request.POST:          # (one's own address, not shown one for everyone: as one's profile takes it,
            sent = ''.join(request.POST[p + 'email'].split())                                  # if changed: the box shows the one typed, empty for the default)
            if sent.lower() != person.email.lower():
                logins.keep_address(person, logins.own_address(person, sent))
        if request.POST.get(p + 'nophoto'):
            discard(person.photo)
        elif request.FILES.get(p + 'photo'):
            discard(person.photo)
            person.photo = request.FILES[p + 'photo']
        elif was == [getattr(person, field) for field in FIELDS.values()]:
            was = None                              # nothing about them was changed: the row is left alone
        if was:
            person.full_clean()
            person.save()
        if p + 'building' in request.POST:            # where they are based: the building first, then their rooms in it
            chosen, home = chosen_building(request.POST[p + 'building'], see), people.building_of(person, see)
            if chosen != home:
                people.move(person, chosen, see)
                moves.append((person.name, home, chosen))
                moved = True
        if p + 'room' in request.POST:
            people.set_rooms(person, request.POST.getlist(p + 'room'), labels, see)
        for what in request.POST.getlist(p + 'drop') if has_what else ():       # equipment taken off them: a device ("d:12") is theirs no longer, a carried line ("i:7") goes
            kind, _, pk = what.partition(':')
            if not (pk.isascii() and pk.isdigit() and len(pk) < 10):
                continue
            if kind == 'd':          # (only one this login is shown)
                took = bool(person.devices.filter(access.gear(see), pk=pk).update(person=None)) or took
            elif kind == 'i':
                person.items.filter(pk=pk).delete()
        added = picks(request.POST.getlist(p + 'add'))[:1] if has_what else []
        if added and (added[0][0] or added[0][1]):          # and one more thing they carry, by its model (picked: its number)
            line = Item(person=person)
            line.put({'name': added[0][0], 'model_id': added[0][1]})
            line.save()
        if has_what and p + 'what' in request.POST:            # (what a line says of itself, for one shown the details)
            lines = Item.posted(request.POST, p[:-1])
            Item.fill(person, lines if details else Item.keeping_details(person, lines))
        if number(request.POST, p + 'merge'):               # this entry and another are one person (after the lines above:
            other = people.shown_to(user).filter(pk=number(request.POST, p + 'merge')).first()     # what the other carries is added to them, not weighed against them)
            if other and other.pk != person.pk:
                if other.pk == own:                 # (merged away, their login would go with them, and they would be logged out)
                    raise ValidationError(f'Merging your own entry into {person.name} would delete it, and the login you are using with it. Ask an admin.')
                if not admin and (other.downloads.exists() or other.folders.exists() or other.manages.exists()):       # (their files and folders would be the other's, and so would the buildings whose files they manage: whom an admin chooses)
                    raise ValidationError(f'Only an admin can merge {other.name} into {person.name}.')
                before = logins.addresses().get(own) if person.pk == own and not shown['email'] else None
                let_go, lost = people.merge(person, other, see)
                if person.pk == own and not shown['email'] and logins.addresses().get(own) != before:          # (an address one may not type, not taken by a merge either)
                    raise ValidationError(f'Merging {other.name} into your own entry would change the address you log in with. Ask an admin.')
                gone.add(other.pk)
                # (The login of the one merged away, where it was set up and went with them, and whether the one kept is
                # set up: if not, they set up their account again. Said to an admin, and of anyone else's merge in the
                # log, which only admins read, as logins are theirs to see.)
                went = ''
                if lost:
                    kept = '' if Account.objects.filter(person=person).exclude(logins.NONE_YET).exists() else ', not set up yet'
                    went = f', deleting the login {lost} (set up): {person.name} keeps their own{kept}'
                did.append(f'Merged {other.name} into {person.name}{went if admin else ""}.')
                if lost and not admin:
                    logged(request, '%s merged %s into %s%s', other.name, person.name, went)
                if let_go:          # (their rooms in another building than the one kept's)
                    rooms = ', '.join(f'{room.label or "Room"} ({room.floor.building.name})' for room in let_go)
                    did.append(f'{person.name} is based in {person.building.name}, so {other.name}\'s room{"" if len(let_go) == 1 else "s"} {rooms} '
                               f'{"was" if len(let_go) == 1 else "were"} let go.')
                continue
        if took or (stands(person) != stood and not (moved and about(person) == was_about)):         # (what they are, where they are, what they carry: as their page shows them; one moved, and given rooms there, is said as a move)
            changed.append(person.name)
    if changed:
        did.append(changed_note(changed))
    did += people.moved_said(moves)
    if text(request, 'new-last') or text(request, 'new-first'):
        person = Person(first_name=text(request, 'new-first'), last_name=text(request, 'new-last'), role=text(request, 'new-role'),
                        email=text(request, 'new-email') if shown['email'] else '', phone=text(request, 'new-phone') if shown['phone'] else '',
                        building=chosen_building(request.POST.get('new-building'), see))
        if not person.last_name:
            raise Refused('A last name is required.', 'new-last')
        person.full_clean()                 # (its form first, the address's too: then whether it is in use)
        if people.address_in_use(person.email):
            raise ValidationError(f'{people.IN_USE[:-1]}: enter another for {person.name}.')
        person.save()
        people.set_rooms(person, request.POST.getlist('new-room'), labels, see)
        did.append(f'Added {person.name}.')
        request.leads_to = reverse('person', args=[person.pk]), 'Open their page'
        named.append(person)
    if named and shown['email']:            # (an address taken by someone else's login stays theirs: whose, is not said)
        common, held = people.shared(people.domain()), people.logins_held([person.pk for person in named])
        did += [said for said in (people.no_address(person, common, person.pk in held) for person in named if person.pk not in gone) if said]
    if parts is not None:
        did += links_moved_said(parts, {person.pk for person in named}, user)
    admins_kept()


def save_profile(request, person, did):
    """One's own page, for a login that does not edit People (an email login's profile): their name, address, phone
    number and photo, which are theirs to keep right, and nothing else of the page. Their address is how they log in:
    it is never emptied, nor made someone else's (logins.own_address), and changing their name leaves it as it was
    unless they change it too (logins.keep_address). They delete neither themselves nor their address."""
    p = f'p{person.pk}-'
    if p + 'seen' in request.POST:
        as_seen(request, p + 'seen', stands(person))
    was = (person.first_name, person.last_name, person.email, person.phone, person.photo.name)
    before = logins.addresses().get(person.pk)
    for key in ('first', 'last', 'phone'):
        if p + key in request.POST:
            setattr(person, FIELDS[key], text(request, p + key))
    if not person.last_name:
        raise ValidationError('Enter your last name.')
    typed = request.POST.get(p + 'email') if p + 'email' in request.POST else before
    if typed or p + 'email' in request.POST:
        logins.keep_address(person, logins.own_address(person, typed))
    if request.POST.get(p + 'nophoto'):
        discard(person.photo)
    elif request.FILES.get(p + 'photo'):
        discard(person.photo)
        person.photo = request.FILES[p + 'photo']
    if was == (person.first_name, person.last_name, person.email, person.phone, person.photo.name):
        return
    person.full_clean()
    person.save()
    did.append(changed_note([person.name]))
    now = logins.addresses().get(person.pk)
    if now and now != before:
        did.append(f'You now log in with {now}.')


def save_person_page(request, did):
    """A person's page's Save: the person (for a role that edits people; on one's own page, one's profile), then, for
    an admin, their files (each kind of change checked by downloads_page.save_files) and their email login
    (logins.save_login)."""
    request.FILES                           # (what was sent is read in full first: a file let go of as it came, the disk all but full,
    downloads.room_left(request)            # refuses the whole Save, and the page says why, as Downloads does)
    pk = request.resolver_match.kwargs['pk']
    if access.can(request.user, 'people', 'edit'):
        save_people(request, did)
    elif access.own_person(request.user) == pk and Person.objects.filter(pk=pk).exists():
        save_profile(request, Person.objects.get(pk=pk), did)
    person = Person.objects.filter(pk=pk).first()          # (as the save above left them: someone deleted has no files or login left to change)
    files = posted(request, 'f') or request.FILES.getlist('new-file')
    if files and not access.is_admin(request.user):
        raise ValidationError('Your account cannot add or change files for this person.')
    if person and access.is_admin(request.user):          # (someone deleted by this save has no files or login left to change)
        if files:
            downloads_page.save_files(request, did)
        logins.save_login(request, person, did)


def add_line(request, person, did):
    """One more line of what someone carries (Add equipment with Edit off), and nothing else: unlike the page's Save
    with Edit on, which sends every line and takes off any it does not send (Item.fill), it changes no line they
    have. The line is read and checked as that Save reads and checks it (Item.posted, Item.put), and held to what
    the database keeps besides (full_clean); a login not shown the details gives it none, as that Save gives a new
    line none (Item.keeping_details)."""
    if not access.sees_equipment(request.user):
        raise ValidationError('Your account is not shown who has what, so it cannot add equipment.')
    # (They were read before this save took its turn to write (add_equipment): deleted meanwhile by another, the line
    # would be nobody's, which Django says in its own words. Read again here, inside the save.)
    if not Person.objects.filter(pk=person.pk).exists():
        raise ValidationError(f'{person.name} was deleted while you were adding to them.')
    rows = Item.posted(request.POST, f'p{person.pk}')
    if len(rows) != 1 or rows[0]['id']:
        raise ValidationError('Select a model to add.' if not rows else 'Add one new line at a time.')
    row = rows[0] if access.sees_details(request.user) else Item.keeping_details(person, rows)[0]
    line = Item(person=person)
    line.put(row)
    line.full_clean()
    line.save()
    did.append(f'Added {f"{line.quantity} × " if line.quantity != 1 else ""}{line.label} to {person.name}.')


@for_part('people')
@require_POST
def add_equipment(request, pk):
    """Add equipment on a person's page with Edit off: adding needs no Edit, which is for changing and deleting what
    is there. A path of its own, for a login that edits People and is shown who has what: it adds one line (add_line)
    and is said in the activity log as any save is."""
    person = get_object_or_404(people.shown_or_own(request.user), pk=pk)          # (someone this login is not shown is not there, to it; itself is)
    return save_from(request, lambda request, did: add_line(request, person, did), reverse('person', args=[pk]), 'people')


@for_part('people', settings=True, own=True)
def person_page(request, pk):
    """One person: where they are based, and as far as this login is shown them, how to reach them and what they
    have; and, for one with Settings, their files and their email login. A login's own person's page is its profile,
    open to it whatever else it may do: its own address and number shown, and, with Edit on, its name, address, phone
    number and photo changed there (save_profile)."""
    user = request.user
    own = access.own_person(user) == pk
    person = get_object_or_404(people.shown_or_own(user), pk=pk)
    if request.method == 'POST':
        answer = save_from(request, save_person_page, 'people', 'people')
        return after(request, answer, not Person.objects.filter(pk=pk).exists(), 'people')
    see, domain = access.visible_to(user), hosting.load()['email_domain']
    editing, opens_people = access.editing(request), access.can(user, 'people')
    admin, has_what = access.is_admin(user), access.sees_equipment(user)
    email_on, phone_on = access.has(user, 'people_email') or own, access.has(user, 'people_phone') or own
    shared = people.shared(domain) if email_on else ()
    home = people.building_of(person, see)          # (where they are based, as this login is told it: their rooms are all in it)
    row = {'building': home, 'rooms': list(person.rooms.select_related('floor__building')) if home else []}
    devices = [d for d in person.devices.select_related('type', 'floor__building', 'room', 'product') if access.sees_gear(see, d)] if has_what else []
    items = list(person.items.select_related('product')) if has_what else []
    edits_person = editing and access.can(user, 'people', 'edit')
    edits_self = editing and own and not edits_person
    if edits_person:
        room_boxes(request, [row])
    if edits_person or edits_self:              # (renamed, their files' links change: said before Save)
        person.warns = links.rename_warns(person.name, links.renames('person', user).get(person.pk))
    # (What is assigned to them is listed as Inventory lists it: a column where a row says something. How many is said
    # of what they carry; a size or a note, to a login shown them, where one of theirs has any, and with Edit on,
    # where what they carry has the boxes for them.)
    details = access.sees_details(user)
    cols = columns([*items, *devices], qty=lambda x: isinstance(x, Item), specs=lambda x: details and bool(x.specs or edits_person and isinstance(x, Item)),
                   notes=lambda x: details and bool(x.notes or edits_person and isinstance(x, Item)))
    # Where they stand in People's tree: under All buildings and their building (or No building), the heading among the
    # other people of it, who fold away behind it where there are more than a few (a box finds one, and in a building of
    # more than a hundred, the server does: stack.capped). A login that opens only its own page has its heading alone:
    # People's lists are not its to go to.
    made = {**stack.choice(f'person:{person.pk}', request.path, person.name, sub=person.role, person=person), 'tall': True, 'inner': 'inventory/_personhead.html'}
    level = stack.choice(f'building:{home.pk if home else "none"}', f'{reverse("people")}?building={home.pk if home else "none"}', home.name if home else 'No building', icon='building')
    if opens_people:
        mates = people.shown_to(user).filter(building=home) if home else people.shown_to(user).filter(people.nowhere(see))
        mates = sorted(mates.only('pk', 'first_name', 'last_name', 'role', 'photo'), key=lambda m: (natural(m.last_name), natural(m.first_name), m.pk))          # (in the list's own order)
        choices = [made if m.pk == person.pk else stack.choice(f'person:{m.pk}', reverse('person', args=[m.pk]), m.name, sub=m.role, person=m) for m in mates]
        tree = stack.stack([stack.choice('building:all', reverse('people'), 'All buildings', icon='building'), level],
                           choices if any(m.pk == person.pk for m in mates) else stack.among(choices, made), made['key'], find='Find a person', g=request.GET)
    else:
        tree = stack.stack([], [made], made['key'])
    return render(request, 'inventory/person.html', {
        'tree': tree, 'home': home, 'level': level, 'buildings': sorted(Building.objects.filter(hidden__in=see), key=lambda b: natural(b.name)) if edits_person else [],
        'p': person, 'prefix': f'p{person.pk}', 'seen': stands(person), 'domain': domain, 'email': person.address(domain, shared) if email_on else '',
        'own': own, 'edits_self': edits_self, 'shows_email': email_on, 'shows_phone': phone_on,
        'renamed': logins.renamed(person) if admin or own else '',          # (their login's address before it was renamed: their Login card, their own page)
        'usual': person.usual_email(domain, shared), 'taken': bool(person.usual_email(domain)) and not person.usual_email(domain, shared),
        'r': row,
        'devices': devices, 'items': items, 'owned': len(devices) + len(items), 'cols': cols, 'sizes': SIZES,
        # Their files and their login, for an admin; and which of the page's parts this login changes while editing.
        'files': links.described(downloads.listed(person.downloads.filter(links.sight(user).files_q)), user) if admin else None,
        'folders': person.folders.count() if admin else 0, 'login': logins.state(person, opens_people) if admin else None,
        'files_home': paths.of_place(Place('person', person), paths.Known()) if admin else '',
        'edits_person': edits_person, 'edits_files': editing and admin, 'adds_files': admin, 'may_edit_person': access.can(user, 'people', 'edit'),
        'adds_equipment': access.can(user, 'people', 'edit') and has_what,          # (Edit on or not: add_equipment)
        'says': deleting_says(person, goes_along([person], user).get(person.pk)) if edits_person and not own else '',          # (what goes with them, said before Save deletes them)
        'files_for': 'person', **downloads.told_room(user)})


@for_part('people')
@exports.out_of_turn(*exports.KINDS, *contacts.KINDS)
def people_page(request):
    if request.method == 'POST':
        return save_from(request, save_people, 'people', 'people')

    user = request.user
    see, email_on, phone_on, has_what = access.visible_to(user), access.has(user, 'people_email'), access.has(user, 'people_phone'), access.sees_equipment(user)
    domain = hosting.load()['email_domain']
    everyone = people.shown_to(user)
    g = request.GET
    # Their rooms, what they carry and their devices are each asked about as a question of its own (is there one
    # that...), never joined on: a join for every word typed multiplies the rows to go through, word by word.
    rooms = Room.objects.filter(people=OuterRef('pk'), floor__building__hidden__in=see)
    if g.get('building') == 'none':             # (No building: as this login is told it, people.building_of)
        everyone = everyone.filter(people.nowhere(see))
    elif number(g, 'building'):
        everyone = everyone.filter(building_id=number(g, 'building'), building__hidden__in=see)
    for word in words(as_a_room(g.get('q', ''))):          # each word typed must be found somewhere: "big bob" is a first and a last name
        in_room = Exists(rooms.filter(Q(number__icontains=word) | Q(name__icontains=word)))
        found = Q(first_name__icontains=word) | Q(last_name__icontains=word) | Q(role__icontains=word) | in_room      # (found by what this login is shown of them)
        if email_on:
            found |= Q(email__icontains=word)
        if phone_on:
            found |= Q(phone__icontains=word)
        if has_what:
            said = Q(name__icontains=word) | Q(product__name__icontains=word) | Q(product__maker__icontains=word)
            if access.sees_details(user):                   # (what a line says of itself is a detail)
                said |= Q(notes__icontains=word)
            found |= Exists(Item.objects.filter(person=OuterRef('pk')).filter(said))         # (as the bar's search finds what people carry)
            found |= Exists(Device.objects.filter(access.gear(see), person=OuterRef('pk'), name__icontains=word))
        everyone = everyone.filter(found)
    def in_full(them):
        """A row for each of them, with their building, their rooms, their devices and what they carry (fetched by the batch)."""
        rows, them = [], list(them)
        for some_of_them in batches(them):
            prefetch_related_objects(some_of_them, 'building', 'rooms__floor', *(('devices__type', 'devices__floor__building', 'items__product') if has_what else ()))
        for person in them:
            building = people.building_of(person, see)
            rooms = [r for r in person.rooms.all() if building is not None and r.floor.building_id == building.pk]          # (all in it: none, where it is not shown)
            devices = [d for d in person.devices.all() if access.sees_gear(see, d)] if has_what else []
            items = list(person.items.all()) if has_what else []
            rows.append({'person': person, 'email': person.address(domain, shared) if email_on else '', 'usual': person.usual_email(domain, shared),
                         'building': building, 'rooms': rooms, 'devices': devices, 'items': items})
        return rows

    sorts = {key: how for key, how in SORTS.items() if {'email': email_on, 'phone': phone_on}.get(key, True)}     # (not by how anyone is reached, for one not shown it)
    sort = sorting(g, sorts, 'last')
    shared = people.shared(domain)              # (the usual addresses nobody is shown as theirs: two people would both be given them)
    exporting = g.get('export') and access.exports(request.user)
    if exporting and g['export'] in contacts.KINDS:         # as contacts, for an address book: written as they are sent, a few hundred at a time
        return contacts.answer(g['export'], contacts.listed(everyone, user), 'People' + (f' matching "{g["q"]}"' if g.get('q') else ''), user.username, photos=g.get('photos') == '1')
    if exporting or sort.lstrip('-') in ('building', 'room'):         # everything about everyone is needed: to be written out, or to put them in order
        rows = ordered(ordered(in_full(everyone), 'last', SORTS), sort, SORTS, CONTACT)          # (by name first: those alike in what they are sorted by stand in the list's own order)
        if exporting:
            detailed = access.sees_details(user)            # (a line's notes, for the logins shown them)
            table = [[r['person'].name, r['person'].role, r['email'], r['person'].phone if phone_on else '', r['building'].name if r['building'] else '', ', '.join(room.label or 'Room' for room in r['rooms']),
                      ', '.join([(str(i) if detailed else f'{i.quantity} × {i.label}' if i.quantity != 1 else i.label) for i in r['items']] + [d.name for d in r['devices']]),
                      r['person'].first_name, r['person'].last_name] for r in rows]
            export = exports.answer(g['export'], table, 'People' + (f' matching "{g["q"]}"' if g.get('q') else ''), exports.PEOPLE, 'People',
                                    keep=exports.PEOPLE_READ, widths=[1.5, 1.4, 2.1, 1.0, 1.0, 1.4, 1.6], counted=('person', 'people'), who=request.user.username)
            if export:
                return export
        rows, found, more = some(rows, g)
    else:
        # Their names put them in order, and a long list is drawn a hundred rows at a time: only for
        # those rows is the rest asked for (among thousands of people, that is most of the work saved). What
        # they are put in order by is read as bare columns; an address is worked out only to sort by it.
        by_email = sort.lstrip('-') == 'email'
        address = lambda pk, first, last, email: email or shared.usual(pk, usual_email(first, last, domain))      # (as Person.address has it)
        known = [{'person': Listed(*told), 'email': address(told[0], told[1], told[2], told[4]) if by_email else ''}
                 for told in everyone.order_by('last_name', 'first_name').values_list('pk', 'first_name', 'last_name', 'role', 'email', 'phone')]
        first, found, more = some(ordered(ordered(known, 'last', SORTS), sort, SORTS, CONTACT), g)
        drawn = {row['person'].pk: row for row in in_full(person for ids in batches(row['person'].pk for row in first) for person in everyone.filter(pk__in=ids))}
        rows = [drawn[row['person'].pk] for row in first if row['person'].pk in drawn]
    # The panel's stack: everyone, or the people of one building (or of none), the buildings about it as the map's front
    # has them (folded away behind it when there are more than a few). A person is a level down from their building.
    buildings = sorted(Building.objects.filter(hidden__in=see).annotate(n_people=Count('people')), key=lambda b: natural(b.name))          # (counted, a query keeps no order of its own)
    at = 'none' if g.get('building') == 'none' else next((b.pk for b in buildings if str(b.pk) == g.get('building')), None)
    counts = {'all': people.shown_to(user).count(), 'none': people.shown_to(user).filter(people.nowhere(see)).count(), **{b.pk: b.n_people for b in buildings}}
    counted = counts[at if at is not None else 'all']
    scopes = stack.buildings(g, buildings, counts, clears='rows')
    if counts['none'] or at == 'none':          # (No building last, for a login shown someone based in none)
        scopes.append(stack.choice('building:none', stack.address(g, building='none', rows=''), 'No building', n=counts['none'], set='building=none', clears='rows', icon='building'))
    how_many = f'{counted:,} {"person" if counted == 1 else "people"}'
    room_boxes(request, rows)
    # The list's columns that say something in the rows drawn (pages.columns). While editing each is boxes; with Edit
    # off, a login that edits People has a box in every row to add what one carries. A building that is chosen is
    # named once, in the panel, and not again in every row: its people's rooms are where they are, there.
    editing, adds = access.editing(request), access.editable(request)
    cols = columns(rows, sort, role=lambda r: editing or r['person'].role, email=lambda r: editing or r['email'], phone=lambda r: editing or phone_on and r['person'].phone,
                   building=lambda r: editing or r['building'] and not isinstance(at, int), room=lambda r: editing or r['rooms'],
                   equipment=lambda r: has_what and (adds or r['devices'] or r['items']))
    cols = {'role': cols['role'], 'contact': (email_on or phone_on) and (cols['email'] or cols['phone']), 'location': cols['building'] or cols['room'], 'equipment': cols['equipment']}
    if access.editing(request):                 # (renamed, their files' links change: said before Save)
        renamed = links.renames('person', user)
        for r in rows:
            r['warns'] = links.rename_warns(r['person'].name, renamed.get(r['person'].pk))
        went = goes_along([r['person'] for r in rows], user)          # (deleted, what goes with them: said before Save too)
        for r in rows:
            r['says'] = deleting_says(r['person'], went.get(r['person'].pk))
    return render(request, 'inventory/people.html', {
        'rows': rows, 'cols': cols, 'one_building': isinstance(at, int), 'found': found, 'more': more, 'domain': domain, 'everyone': counts['all'],
        # A tree: every building at the top, the buildings listed open under it; one picked is the heading under it,
        # the others standing about it as small rows, as Settings' parts and Downloads' buildings do, so that another
        # building is one press away (folded away behind it only where there are more than a few: stack.folds_buildings).
        # A person is a level down, where the buildings fold into the line of theirs.
        'stack': (stack.stack([scopes[0]], scopes[1:], f'building:{at}', said=how_many, find='Find a building', fold=stack.folds_buildings(scopes))
                  if at is not None else stack.stack([], scopes, 'building:all', said=how_many, find='Find a building', listed=True, fold=stack.folds_buildings(scopes))),
        # What a Building box offers (a row's, while editing; Add person's, with the building open chosen to begin with).
        'buildings': list(buildings) if access.editable(request) else [], 'adds_in': at if isinstance(at, int) else None,
        'g': g, 'filtered': bool(g.get('q')),
        'own': access.own_person(user),          # (the login's own entry has no Delete: the login it is using would go with it)
        'view': 'cards' if g.get('view') == 'cards' else 'list', 'sort': sort, 'sorts': [(key, said) for key, said in SORT_MENU if key.lstrip('-') in sorts],
    })


ORDER = {'add': 1, 'update': 2, 'skip': 3}          # what an import would do with a contact, in the order its preview lists them


@for_part('people')
def people_import(request):
    """Import, from the People list's Add menu, for a login that edits People: a contact list chosen there is read and
    held (contacts.hold), and its preview drawn here, at an address of its own: who would be added, who updated and who
    skipped, and why, a hundred at a time, as worked out once for the list (Held.plan_for). It is imported only when
    that is confirmed, with the contacts left in (import_confirmed). Adding needs no Edit; updating the people already
    here takes Edit on, as changing them anywhere does."""
    user = request.user
    if not access.can(user, 'people', 'edit'):
        return forbidden(request, 'people', change=True)
    if request.method == 'POST' and ('file' in request.FILES or getattr(request, 'out_of_room', False)):
        try:
            downloads.room_left(request)            # (a file let go of as it came, the disk all but full)
            token = contacts.hold(request.FILES['file'], user)
        except (ValueError, ValidationError) as e:
            messages.error(request, ' '.join(e.messages if isinstance(e, ValidationError) else [str(e)]))
            return redirect('people')
        return redirect(f'{reverse("people_import")}?file={token}')
    token = (request.POST if request.method == 'POST' else request.GET).get('file', '')
    kept = contacts.held(token, user)
    if kept is None:              # (opened again once it was imported, or by its bare address: nothing was to be saved, and nothing failed)
        if request.method == 'POST':
            messages.error(request, contacts.gone(token, user))
        elif token:
            messages.info(request, contacts.gone(token, user))
        return redirect('people')
    editing = access.editing(request)
    if request.method == 'POST':
        return import_confirmed(request, kept, token, editing)
    worked = kept.plan_for(user)
    weighed = contacts.offered(worked.rows, editing)
    # (Those it would add first, then those it would update, then the rest: each in the file's order.)
    drawn, found, more = some(sorted(weighed, key=lambda w: ORDER[w.kind]), request.GET, whole=True)
    whose = Person.objects.in_bulk([w.person for w in drawn if w.person])
    for w in drawn:
        w.who, w.ticked = whose.get(w.person), w.offered and w.contact.n not in kept.left
    kinds = Counter(w.kind for w in weighed)
    return render(request, 'inventory/people_import.html', {
        'token': token, 'filename': kept.name, 'kind': kept.kind, 'said': kept.said, 'seen': contacts.mark(weighed, editing), 'logins': worked.logins,
        'rows': drawn, 'found': found, 'more': more, 'drawn': ','.join(str(w.contact.n) for w in drawn if w.offered),
        'adds': kinds['add'], 'updates': kinds['update'], 'skips': kinds['skip'], 'offered': sum(w.offered for w in weighed),
        'up': [stack.choice('building:all', reverse('people'), 'All buildings', icon='building')],
        'shows_email': access.has(user, 'people_email'), 'shows_phone': access.has(user, 'people_phone'), 'everyone': people.sees_everyone(user), 'logins_on': logins.on()})


def import_confirmed(request, kept, token, editing):
    """The import preview's form, sent: the boxes of the contacts it drew are kept (the others stand as they were),
    then more of them drawn (Show more), or the import made, of those left in (contacts.bring_in). The import claims
    the list first (Held.claim), so that a second confirmation, a retry or a double click makes nothing; it is refused
    if People changed, or Edit was switched, since the preview was drawn (contacts.mark), and the preview is drawn
    again. Said and logged as a save of People is; one that stops part way (an email login that has Settings, say,
    which only an admin changes) says how far it got, and the rest is shown again."""
    here = f'{reverse("people_import")}?file={token}'
    numbers = lambda sent: {int(n) for n in sent if n.isascii() and n.isdigit() and len(n) < 7}           # (the contacts' numbers in the file)
    drawn = numbers(request.POST.get('drawn', '').split(','))
    left = (kept.left - drawn) | (drawn - numbers(request.POST.getlist('take')))
    if number(request.POST, 'more'):
        try:
            kept.leave(left)
        except FileNotFoundError:           # (claimed by its import meanwhile, from another tab)
            messages.error(request, contacts.gone(token, request.user))
            return redirect('people')
        return redirect(f'{here}&rows={number(request.POST, "more")}')
    if not kept.claim():
        messages.error(request, contacts.gone(token, request.user))
        return redirect('people')
    kept.left = left
    made = stale = False
    try:
        weighed = contacts.offered(kept.plan_for(request.user, fresh=True).rows, editing)
        if request.POST.get('seen') != contacts.mark(weighed, editing):
            messages.error(request, 'People changed, or Edit was switched, while this preview was open. It is shown again as things now stand: check it, then import.')
            return redirect(here)
        chosen = {w.contact.n for w in weighed} - kept.left
        # It changes people already here: the data as it was is backed up first, as before a building is replaced, and
        # the page says so. (Before the saves themselves: a backup is not taken inside one.)
        backed = any(w.offered and w.kind == 'update' and w.contact.n in chosen for w in weighed)
        if backed:
            import sqlite3

            from . import backups
            try:
                kept_in, new, _ = backups.taking('before-import')
            except (sqlite3.Error, OSError) as e:            # (no room on the disk, as a rule: nothing is changed without its way back)
                security.log.error('The data could not be backed up before an import of %s (%s), so nothing was imported.', kept.name, e)
                messages.error(request, f'The data could not be backed up first ({type(e).__name__}: {str(e)[:200]}), so nothing was imported. '
                                        'Nothing was changed. Check the free disk space (Settings → Server, under Health), then try again.')
                return redirect(here)
        try:
            added, changed, unread, meanwhile, stopped, moves = contacts.bring_in(weighed, chosen, request.user, kept)
        except ValidationError as e:
            messages.error(request, ' '.join(e.messages))
            return redirect(here)
        stale = bool(added or changed or moves)          # (what it was worked out to do is done, in part at least: worked out again for the preview)
        if stopped and not stale:
            messages.error(request, stopped)
            return redirect(here)
        did = ([f'Imported {kept.name}{" in part" if stopped else ""}.'] + ([f'Added {contacts.some(added)}.'] if added else []) + ([changed_note(changed)] if changed else [])
               + people.moved_said(moves) + [f'{what}: {contacts.some(whom)}.' for what, whom in meanwhile.items()]
               + ([f'The photo of {contacts.some(unread)} could not be read, and was left out.'] if unread else [])
               + ([('A backup was taken before the import.' if new else
                    f'The data as it was is kept as the backup of {backups.said_when(kept_in)} (nothing had changed since it).')] if backed else []))
        security.changes.info('%s changed %s: %s', request.user.username, 'people', ' '.join(did + ([f'It stopped there: {stopped}'] if stopped else [])))
        messages.success(request, ' '.join(['Saved.', *did]))
        if stopped:
            messages.error(request, f'{stopped} What was not imported is shown again.')
            return redirect(here)
        made = True
        contacts.let_go(token, request.user)
        return redirect('people')
    finally:
        if not made:
            kept.give_back(stale)


@admins_only
@require_POST
def reset_password(request, pk):
    """Someone forgot their password: it is taken away, and they are logged out everywhere. They set up their account
    again from the login page, as at first (logins.claimable). Takes the admin's own password."""
    person = get_object_or_404(people.shown_to(request.user), pk=pk)
    account = Account.objects.select_related('user', 'role').filter(person=person).first()
    try:
        security.confirm_it_is_you(request, 'Enter your password to reset their password.', 'The password was not reset.')        # (before anyone is named)
        if not logins.on() or account is None or account.user.username.startswith(logins.PARKED):
            raise ValidationError(f'{person.name} has no login.')
        if not account.user.is_active:
            raise ValidationError(f'{person.name}\'s login is disabled. Enable it first.')
        if not account.user.has_usable_password():
            raise ValidationError(f'{person.name} has not set up their account yet: there is no password to reset.')
        if account.waiting is not None:             # (Deny takes it away, and what they entered with it)
            raise ValidationError(f'{person.name}\'s account is waiting for approval: approve or deny it.')
        if account.user.is_staff or (account.role.settings and account.role.key is None):          # (a preset's is never Settings: access.is_admin)
            raise ValidationError(f'{person.name}\'s login has Settings, an admin\'s powers: nobody can set it up again by its address alone. '
                                  'Take Settings off their login first, and give it back once they have set up their account.')
        managed = list(person.manages.order_by('name').values_list('name', flat=True))
        if managed:                         # (nor a building's files to manage, as claimable refuses them)
            where = managed[0] if len(managed) == 1 else f'{managed[0]} and {len(managed) - 1} more buildings'
            raise ValidationError(f'{person.name} manages the files of {where}: nobody can set their login up again by its address alone. '
                                  'Take them off as a manager first, and add them back once they have set up their account.')
        if logins.own_permissions(account) and not logins.approval():         # (nor permissions of its own, while nobody approves who sets it up)
            raise ValidationError(f'{person.name}\'s login has Custom permissions: nobody can set it up again by its address alone. '
                                  'Turn on New accounts wait for approval first (Settings → Users & permissions), or give them a preset until they have set up their account.')
    except ValidationError as e:
        return JsonResponse({'ok': False, 'message': ' '.join(e.messages)})
    logins.reset(account.user)
    security.changes.info('%s reset the password of %s', request.user.username, account.user.username)
    return JsonResponse({'ok': True, 'title': 'Password reset', 'message': f'{person.name} is logged out, and sets a new password with Set up your account, '
                                                                           f'on the login page, using {account.user.username}.'
                                                                           + (' Their account then waits for approval again.' if logins.approval() else '')})
