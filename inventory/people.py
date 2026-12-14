"""People: who works where. Used by the map (a room's Occupants), the People page, contact lists, email logins and map files.

Each person is based in one building (Person.building, or none), in one or more of its rooms: every room of theirs is
in it. Whatever bases someone in another building lets go of their rooms in the one they leave (move), wherever it
is done: People's rows, a person's page, Add person, a room's occupants on the map (set_room), a merge, an import and
a map file; and a room of another building is never given them (models.rooms_in_their_building).
"""
import re
from collections import Counter, defaultdict

from config import hosting

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q, Value
from django.db.models.functions import Concat, Trim

from .models import Account, Person, Place, Room, folded, same, usual_email
from .pages import batches, discard


def domain():
    return hosting.load()['email_domain']


class Shared(frozenset):
    """The usual addresses (first initial and last name) that are not simply theirs whose names give them: those two
    people would both be given, and those somebody has typed in as their own. Among a few dozen people there are
    none; among thousands there are many. One of them that the email login of one of the people it would go to holds
    stays theirs, and only theirs (kept: {address: their id}): a login is never parked by someone added or renamed
    after it. The rest are nobody's: an address two people would be given is neither's. typed: the addresses
    somebody has typed in, in small letters."""
    def __new__(cls, addresses=(), kept=None, typed=()):
        made = super().__new__(cls, addresses)
        made.kept, made.typed = dict(kept or {}), frozenset(typed)
        return made

    def usual(self, pk, address):
        """Someone's usual address (pk: their id), as it stands among these: theirs, or ''."""
        return '' if address in self and self.kept.get(address) != pk else address

    def why_none(self, address):
        """Why the usual address of someone it is not given to is not theirs: 'in use' (somebody's, by their login or
        typed in), or 'shared' (two people would be given it, and neither has it)."""
        return 'in use' if address in self.kept or address.lower() in self.typed else 'shared'


def shared(domain):
    """The usual addresses that cannot be said to be simply theirs whose names give them (Shared): those two people
    would both be given (carkwright@ for Cedric Arkwright and for Charlotte Arkwright), and those somebody has as their own,
    typed in; each kept by the one of the people it would go to whose email login holds it, if one does (holder).
    Nothing is written into anyone's record for it: a holder's address goes on following their name and the email
    domain, and their login with it."""
    if not domain:
        return Shared()
    given, own = defaultdict(list), set()
    for pk, first, last, email in Person.objects.order_by().values_list('pk', 'first_name', 'last_name', 'email'):
        if email:
            own.add(email.lower())
        else:
            given[usual_email(first, last, domain)].append(pk)
    common = {address for address, them in given.items() if address and (len(them) > 1 or address.lower() in own)}
    held = logins_held([pk for address in common for pk in given[address]]) if common else {}
    ready = logins_ready(held) if held else set()
    kept = {address: holder(given[address], address, held, ready) for address in common}
    return Shared(common, {address: pk for address, pk in kept.items() if pk}, own)


def logins_held(among=None):
    """The address each email login holds, by its person ({their id: its name, in small letters}): every one that is
    not parked, while email logins are on (among: of these people alone, their ids). (Off, no login holds an address:
    two people who would be given one have it neither.)"""
    from . import logins
    if not logins.on():
        return {}
    held = Account.objects.filter(person__isnull=False).exclude(user__username__startswith=logins.PARKED).values_list('person_id', 'user__username')
    if among is None:
        return dict(held)
    return {pk: name for some in batches(sorted(set(among))) for pk, name in held.filter(person_id__in=some)}      # (theirs alone, a few hundred at a time)


def logins_ready(among):
    """Of these people (their ids), those whose email login has been set up: it has a password, which someone chose."""
    from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
    return {pk for some in batches(sorted(set(among))) for pk in Account.objects.filter(person_id__in=some).exclude(
        user__password__startswith=UNUSABLE_PASSWORD_PREFIX).values_list('person_id', flat=True)}


def holder(them, address, held, ready=()):
    """Of the people an address would go to (them: their ids), the one whose email login holds it (held:
    logins_held()), or None where none does, or more than one. A login holds the address it is named by; named by
    one at another email domain (the domain changed, and the logins are not renamed yet), the same address at this
    one; and named by it with letters the address writes plain (jnúñez@ for jnunez@), that one.
    Where several hold it so, the one set up keeps it (ready: logins_ready()): a login someone logs in with is
    never parked for one that nobody has set up."""
    address = address.lower()
    local = address.rpartition('@')[0]
    exact = [pk for pk in them if held.get(pk) == address]
    near = [pk for pk in them if pk not in exact and folded(held.get(pk, '').rpartition('@')[0]) == local]
    up = [pk for pk in exact + near if pk in ready]
    for among in ([pk for pk in up if pk in exact], up, exact, near):
        if among:
            return among[0] if len(among) == 1 else None
    return None


def address_in_use(address, pk=None):
    """Whether an address is somebody else's already, so that it cannot be typed in for this person (pk: their id;
    None for someone being added), whether email logins are on or off: another person has it typed in, however it
    is capitalized, or a login is named by it (an email login, on or off, enabled or not, other than their own; a
    local account). A parked login is named ~ and its id, and holds no address. Whose it is, is never said; and what
    is no email address is in use by nobody, whatever exists of that name (an account's name is nobody's business:
    such a one is refused as no address, by the field's own check)."""
    address = ''.join(str(address or '').split()).lower()
    try:
        validate_email(address)
    except ValidationError:
        return False
    if any(other != pk for other in holders([address])[address][0]):
        return True
    from django.contrib.auth import get_user_model
    return any(whose != pk or whose is None for whose in get_user_model().objects.filter(username__iexact=address).values_list('account__person_id', flat=True))


IN_USE = 'That address is already in use.'


def no_address(person, common, had_login=False):
    """What a save says of someone added or renamed who is left with no address of their own for it, or '': their usual
    address is somebody's (whose is not said), or one two people would be given, which is neither's (shared).
    had_login: their own email login, which is then parked until they have one."""
    usual = usual_email(person.first_name, person.last_name, domain())
    if person.email or not usual or common.usual(person.pk, usual):
        return ''
    then = '; their email login is off until then' if had_login else ''
    if common.why_none(usual) == 'in use':
        return f'{person.name} has no email address: the usual one (first initial and last name) is already in use. Enter one for them{then}.'
    return f'{person.name} has no email address: the usual one (first initial and last name) would be someone else\'s too, so it is neither\'s. Enter one for each{then}.'


def in_use(known=None, common=None):
    """Every address someone here has, and whose it is ({address, in small letters: their id}): the one typed in for
    them, or else the usual one for their name, where that is theirs (shared). known, common: the email domain and
    shared(), from whoever has them already. (Everyone read: for a few, holders.)"""
    known = domain() if known is None else known
    common = shared(known) if common is None else common
    held = {}
    for pk, first, last, email in Person.objects.order_by('pk').values_list('pk', 'first_name', 'last_name', 'email'):
        address = (email or common.usual(pk, usual_email(first, last, known))).lower()
        if address:
            held.setdefault(address, pk)
    return held


def other_start(field):
    """As a filter: a field that does not begin with a letter A to Z, whose first letter, as an address has it, may
    be any (Élodie's is e; that of a name with a mark before it, its first letter after the mark)."""
    return Q(**{f'{field}__lt': 'A'}) | Q(**{f'{field}__gte': '[', f'{field}__lt': 'a'}) | Q(**{f'{field}__gte': '{'})


def holders(addresses):
    """Who here has these addresses ({address, in small letters: ([who has it typed in], [whose usual address it is])}),
    read for these alone: of those whose typed address, or first name, begins as one of them does (an address begins
    with its first initial), so that a few take a moment however many people there are."""
    known = domain()
    found = {address.lower(): ([], []) for address in addresses if address}
    if not found:
        return found
    by_email, by_name = other_start('email'), other_start('first_name')
    for initial in {address[0] for address in found}:
        by_email |= Q(email__istartswith=initial)
        by_name |= Q(first_name__istartswith=initial)
    for pk, email in Person.objects.exclude(email='').filter(by_email).order_by('pk').values_list('pk', 'email'):
        if email.lower() in found:
            found[email.lower()][0].append(pk)
    for pk, first, last in Person.objects.filter(by_name, email='').order_by('pk').values_list('pk', 'first_name', 'last_name'):
        usual = usual_email(first, last, known).lower()
        if usual in found:
            found[usual][1].append(pk)
    return found


def whose(address, holding, held):
    """Whose an address is, by what holders() found of it: the one who has it typed in, or else the one whose usual
    address it is, or of two or more who would be given it, the one whose login holds it (holder; held:
    logins_held()); None where it is nobody's."""
    typed, given = holding
    return typed[0] if typed else given[0] if len(given) == 1 else holder(given, address, held()) if given else None


def as_json(person, others=None):
    """others: the shared addresses, from whoever is asking about many people and has worked them out already."""
    others = shared(domain()) if others is None and not person.email else others or ()
    return {'id': person.id, 'name': person.name, 'initials': person.initials, 'note': person.role, 'email': person.address(domain(), others),
            'phone': person.phone, 'photo': person.photo.url if person.photo else ''}


def drop_if_forgotten(person):
    """Someone taken out of their last room, with nothing else recorded about them, was most likely a typing slip.
    (Not one with files or folders kept for them: those would go too, and only an admin deletes them; nor one with a
    login, or the buildings whose files they manage.) Whether they were deleted."""
    if not person.rooms.exists() and not person.devices.exists() and not person.items.exists() and not person.downloads.exists() and not person.folders.exists() and not (
            person.first_name or person.role or person.email or person.phone or person.photo or person.notes) and not person.manages.exists() and not Account.objects.filter(person=person).exists():
        person.delete()
        return True
    return False


def named(name, among=None):
    """Everyone here under exactly this name ('Bob Bobson'). The name is matched whole, as it is shown, however it is
    divided between first and last ('Mary Ann' Stone, or the one name 'Van Dyke'). among: the people to look in
    (shown_to: those the login is shown); everyone, without. However it is capitalized: the database tells A from a
    alike and no other letter, so a name with one (José, typed JOSÉ) is looked for here, as names are told apart
    (models.same); a district's people are read in a moment."""
    name = ' '.join(str(name).split())
    them = Person.objects if among is None else among
    if not name:
        return them.none()
    if name.isascii():
        return them.annotate(whole=Trim(Concat('first_name', Value(' '), 'last_name'))).filter(whole__iexact=name)
    key = same(name)
    return them.filter(pk__in=[pk for pk, first, last in them.values_list('pk', 'first_name', 'last_name') if same(f'{first} {last}'.strip()) == key])


def only(name, among=None):
    """Someone already here under exactly this name (as named matches it), or None: for a save that names someone typed
    or picked by name, refused where two people have that name, so that neither is taken for the other."""
    name = ' '.join(str(name).split())
    found = list(named(name, among)[:6])
    if len(found) > 1:
        raise ValidationError(f'{len(found)} people are called "{name}" ({", ".join(p.role or "no title" for p in found)}). Choose them on their own page, '
                              'or give one of them a name of their own.')
    return found[0] if found else None


def sees_everyone(user):
    """Whether a login is shown everyone in People (shown_to): any login but the guest, whom anyone can be."""
    from . import access
    return access.role(user) is not None and not access.is_guest(user)


def named_to(user):
    """The people a login may be told of by name (whose a device is, who carries something): None for everyone,
    for a login shown everyone; else the ids of those it is shown (shown_to). Worked out once for each login a
    request has in hand."""
    if sees_everyone(user):
        return None
    try:
        return user._named
    except AttributeError:
        user._named = frozenset(shown_to(user).values_list('pk', flat=True))
        return user._named


def shown_to(user):
    """The people a login is shown: to the guest, those based in a building it is shown (one not hidden), and nobody
    else; to any other login, everyone. (Where someone is based in a hidden building a login is not shown, it is not
    told that: to it they are based in no building, and have no rooms: building_of.)"""
    from . import access
    if sees_everyone(user):
        return Person.objects.all()
    if access.role(user) is None:
        return Person.objects.none()
    return Person.objects.filter(building__hidden__in=access.visible_to(user))


def building_of(person, see):
    """The building someone is based in, as a login shown these buildings (see: access.visible_to) is told it: None
    for someone based in none, or in one it is not shown."""
    building = person.building if person.building_id is not None else None
    return building if building is not None and building.hidden in see else None


def nowhere(see):
    """As a filter: those based in no building, as a login shown these buildings is told it (building_of)."""
    return Q(building=None) | ~Q(building__hidden__in=list(see))


def placeable(see):
    """As a filter: those a login shown these buildings may base somewhere (move): those based in none, or in one of
    them. Someone based in a building it is not shown is not moved by it, nor put in a room by it."""
    return Q(building=None) | Q(building__hidden__in=list(see))


def shown_or_own(user):
    """Those a login is shown (shown_to), and its own person, whose page is its profile whatever else it is shown
    (people_page.person_page): who a person's page's Save and its Add equipment may change."""
    from . import access
    own = access.own_person(user)
    return shown_to(user) | Person.objects.filter(pk=own) if own else shown_to(user)


def find(first, last, among):
    """Someone already known by this name, or None. A single word finds the one person who has it as a first or
    a last name ("Avery" is Avery Collins when there is only one Avery), so a short name typed in a room does
    not make a second person. Several people sharing the word is a question to ask, not a guess to make. among:
    the people to look in (shown_to: those the login is shown)."""
    exact = only(f'{first} {last}', among)
    if exact or first:
        return exact
    if last.isascii():
        alike = list(among.filter(Q(first_name__iexact=last) | Q(last_name__iexact=last))[:6])
    else:               # (a letter the database does not fold: looked for here, as named does)
        key = same(last)
        alike = list(among.filter(pk__in=[pk for pk, first, name in among.values_list('pk', 'first_name', 'last_name') if key in (same(first), same(name))])[:6])
    if len(alike) > 1:
        raise ValidationError(f'More than one person matches "{last}" ({", ".join(p.name for p in alike)}). Select one from the list '
                              'or enter the full name.')
    return alike[0] if alike else None


def move(person, building, see=None):
    """Base someone in a building (None: in none), as the rule has it everywhere: every room of theirs is in the one
    building they are based in, so their rooms in any other are let go. Returns those rooms. see: the buildings the
    login moving them is shown (access.visible_to): someone based in one it is not shown is not moved by it (to it,
    they are based nowhere), nor is anyone moved into one it is not shown. Someone not saved yet is simply based
    there."""
    to = building.pk if building is not None else None
    if person.building_id == to:
        return []
    if see is not None and person.building_id is not None and person.building.hidden not in see:
        raise ValidationError(f'{person.name} is based in a building your account is not shown, so it cannot move them.')
    if see is not None and building is not None and building.hidden not in see:
        raise ValidationError('That building is no longer there, or your account is not shown it.')
    person.building = building
    if person.pk is None:
        return []
    gone = [room for room in person.rooms.select_related('floor__building') if room.floor.building_id != to]
    Person.objects.filter(pk=person.pk).update(building=building)
    if gone:
        person.rooms.remove(*gone)
    return gone


def moved_said(moves):
    """What a save says of the people it moved: moves, [(their name, the building they left or None, the one they
    are based in now or None)]. Those moved to one building are said together ("Avery Collins and Ben Diaz moved to
    Lakeview HS."), and so are those moved out of one into none."""
    to, out = {}, {}
    for name, was, now in moves:
        if now is not None:
            to.setdefault(now.name, []).append(name)
        elif was is not None:
            out.setdefault(was.name, []).append(name)
    return [f'{named_some(them)} moved to {where}.' for where, them in to.items()] + [f'{named_some(them)} moved out of {where}.' for where, them in out.items()]


def named_some(names):
    """Names as a save says them: "A", "A and B", "A, B and C", up to six, and how many more."""
    names = list(dict.fromkeys(names))
    if len(names) > 6:
        return f'{", ".join(names[:6])} and {len(names) - 6} more'
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'


def set_room(room, lines, makes, among, see=None, unplaceable=None, dropped=None):
    """Make the people based in a room match a list: each entry is someone already known ({'id': 12}) or a
    name typed in ('Bob Bobson', or 'Mercer - IC' with a role).

    A typed name that means someone already known moves that person in; it does not make them twice. Someone
    left off the list is moved out, not deleted, since their email, photo and devices belong to them and not
    to the room. makes: whether whoever is changing the room may change People too (a role that edits the map
    and not people may only move people already there in and out: a name it types makes nobody, and says no
    role, and someone it moves out is not let go of as a typing slip). among: the people it may move in (shown_to:
    those the login is shown). Someone based in another building who is put in the room moves to its building,
    their rooms in the other let go (move: see, the buildings the login is shown). unplaceable: those the login is
    shown but may not move (based in a building it is not shown): a name typed for one of them is refused, rather than
    made a second person of that name (where they are based is not said). Returns those moves, as moved_said takes
    them; someone based in no building is simply based here, and not said. dropped: a list that is given the names
    of those deleted for being taken out of their last room with nothing else recorded of them (drop_if_forgotten),
    for whoever asked to say and to log.
    """
    if not isinstance(lines, list):
        raise ValueError('occupants must be a list')
    here, keep, moves = room.floor.building, [], []
    for line in lines:
        if isinstance(line, dict):
            person = among.filter(pk=line.get('id')).first()
            if not person:
                continue
        else:
            name, _, role = str(line).partition(' - ')
            first, last = Person.split(name)
            if not last:
                continue
            person = find(first, last, among)
            if person is None and unplaceable is not None:
                try:
                    theirs = find(first, last, unplaceable) is not None
                except ValidationError:         # (a word several of them share: none of them is this login's to move, nor to be asked about)
                    theirs = True
                if theirs:
                    raise ValidationError(f'Your account cannot put "{name.strip()}" in a room. Ask an admin.')
            if not makes:
                if not person:
                    raise ValidationError(f'"{name.strip()}" is not in People. Choose someone listed there: adding people needs permission to edit People.')
            else:
                person = person or Person(first_name=first[:60], last_name=last[:60], building=here)
                if role.strip():
                    person.role = role.strip()[:100]
                person.save()
        if person.building_id != here.pk:
            was = person.building if person.building_id is not None else None
            move(person, here, see)
            if was is not None:
                moves.append((person.name, was, here))
        person.rooms.add(room)
        keep.append(person.pk)
    for person in room.people.exclude(pk__in=keep):
        person.rooms.remove(room)
        if makes and drop_if_forgotten(person) and dropped is not None:
            dropped.append(person.name)
    return moves


def room_labels(see):
    """{room id: (its building's id, '22 – Lab')} for every room of the buildings the reader is shown (see:
    access.visible_to) that such a name tells apart from the others of its building: what a person's room boxes show
    and offer on the People pages, beside the building chosen for them. A room with no number or name, or one of two
    in a building that read the same, is not in it; that one is assigned on the map. A room in a building the reader
    is not shown is neither offered nor touched."""
    labels, same = {}, Counter()
    # (Read as bare columns: a district has thousands of rooms, and People with Edit on asks for this with every list
    # it draws.)
    for pk, number, name, building in Room.objects.filter(floor__building__hidden__in=see).values_list('pk', 'number', 'name', 'floor__building_id'):
        # (As it reads, its spaces made one: a room kept with a space after its name is offered and found again as a
        # box sends it back, set_rooms.)
        label = Room.label_of(' '.join(number.split()), ' '.join(name.split()))
        if label:
            labels[pk] = (building, label)
            same[(building, label.lower())] += 1
    return {pk: (building, label) for pk, (building, label) in labels.items() if same[(building, label.lower())] == 1}


def room_names(see):
    """{room id: '22 – Lab (Main Building)'} for every room that such a name tells apart from all the others: what a
    contact list names a room by (contacts.room_named), and finds it by as one is imported (contacts.Rooms). A room
    with no number or name, or one of two that read the same, is not in it. see: the buildings whose rooms the reader
    is shown (access.visible_to): a room in one it is not shown is neither named nor found."""
    names, same = {}, {}
    # (Read as bare columns: a district's thousands of rooms made into rooms, floors and buildings first took twelve
    # times as long.)
    for pk, number, name, building in Room.objects.filter(floor__building__hidden__in=see).values_list('pk', 'number', 'name', 'floor__building__name'):
        label = Room.label_of(number, name)
        if label:
            names[pk] = f'{label} ({building})'
            same.setdefault(names[pk].lower(), []).append(pk)
    return {pk: name for pk, name in names.items() if len(same[name.lower()]) == 1}


def set_rooms(person, lines, labels, see=None):
    """Make the rooms a person is based in match what their room boxes say: each line a room of the building they are
    based in, by its name there (labels: room_labels()), or as it is typed by hand: "104 - Reception", with the dash a
    keyboard has, or its number or its name alone, where one room there is called that. A line that is no room of theirs
    is refused, and one that names a room of another building says so. A room no name stands for stays as it is. see:
    the buildings the login is shown, to which someone based in one it is not shown is based in none (building_of)."""
    home = person.building if see is None else building_of(person, see)
    theirs = {label.lower(): pk for pk, (building, label) in labels.items() if home is not None and building == home.pk}
    short = {}                  # {its number, or its name: the rooms called that}
    for label, pk in theirs.items():
        for part in {part for part in label.split(' – ', 1) if part != label}:
            short.setdefault(part, set()).add(pk)
    wanted = set()
    for line in lines:
        line = ' '.join(line.split())
        if not line:
            continue
        said = as_labeled(line)
        called = {theirs[said]} if said in theirs else short.get(said, set())
        if len(called) != 1:
            raise ValidationError(not_theirs(line, person, home, labels, len(called)))
        wanted |= called
    now = {room.pk for room in person.rooms.all()}
    wanted |= {pk for pk in now if pk not in labels}
    if wanted != now:
        person.rooms.set(wanted)


def as_labeled(line):
    """A room as it was typed, to be compared with how rooms are written (Room.label_of): in small letters, and with the
    dash a keyboard has ("104 - Reception") as the one between a number and a name."""
    return re.sub(' [-—] ', ' – ', line.lower(), count=1)


def not_theirs(line, person, home, labels, several=0):
    """Why a room box's line is no room of someone's: no building chosen for them (home: theirs, as the login is told
    it), what several rooms there are called (how many), a room of another building (which is said), or no room at all."""
    if home is None:
        return f'"{line}": choose a building for {person.name} first. Their rooms are rooms of that building.'
    if several:
        return f'{several} rooms of {home.name} are called "{line}". Choose one of the rooms offered.'
    from .models import Building
    elsewhere = {building for building, label in labels.values() if label.lower() == as_labeled(line) and building != home.pk}
    if len(elsewhere) == 1:
        return f'"{line}" is a room of {Building.objects.get(pk=elsewhere.pop()).name}, not of {home.name}. Choose one of its rooms, or change the building first.'
    return f'"{line}" is not a room of {home.name}. Choose one of the rooms offered, or assign the room on the map.'


def merge(keep, other, see=None):
    """Two entries that turned out to be one person: everything the other has (rooms, devices, what they carry,
    their files, the buildings whose files they manage) goes to the one kept, gaps in the kept one are filled from the
    other, and the other is removed. The one kept stays based in its building, or takes the other's if it has none;
    the other's rooms in any other building are let go, and returned; with them, the address of the other's login, where
    it had been set up and went with them (the one kept has a login of its own, and keeps it): a password someone
    chose, gone ('' otherwise). see: the buildings the login merging them is shown: where either is based in one it
    is not shown, it may not merge them (it is told nothing of that building, and moves nobody into it or out of
    it), and the refusal does not name it."""
    if keep.pk == other.pk:
        return [], ''
    for one in (other, keep) if see is not None else ():
        if one.building_id is not None and one.building.hidden not in see:
            raise ValidationError(f'{one.name} is based in a building your account is not shown, so it cannot merge '
                                  + (f'them into {keep.name}' if one is other else f'{other.name} into them') + '. Ask an admin.')
    if keep.building_id is None and other.building_id is not None:
        move(keep, other.building)          # (theirs as it was, whoever merges them: nothing is let go)
    theirs = list(other.rooms.select_related('floor__building'))
    gone = [room for room in theirs if room.floor.building_id != keep.building_id]
    for room in theirs:
        if room not in gone:
            keep.rooms.add(room)
    other.devices.update(person=keep)
    other.items.update(person=keep)
    for building in other.manages.all():                # (the buildings whose files they manage: the one kept manages them now)
        building.managers.add(keep)
    from .downloads import move_place
    move_place(Place('person', other), Place('person', keep))          # (their files, folders and tags are kept for the one kept)
    for field in ('first_name', 'role', 'email', 'phone', 'notes'):
        if not getattr(keep, field) and getattr(other, field):
            setattr(keep, field, getattr(other, field))
    if not keep.photo and other.photo:
        keep.photo = other.photo
        other.photo = None
    discard(other.photo)                # (if the one kept has a photo of their own, the other's is no longer anyone's)
    from . import logins
    from .models import Account
    lost = ''
    if not Account.objects.filter(person=keep).exists():
        Account.objects.filter(person=other).update(person=keep)      # (their login, its password and permissions, are the one kept's now)
    else:                               # (the one kept has its own: the other's goes with them, logins.goes_with_its_person)
        theirs = Account.objects.filter(person=other).exclude(user__username__startswith=logins.PARKED).select_related('user').first()
        lost = theirs.user.username if theirs is not None and theirs.user.has_usable_password() else ''
    keep.save()
    Person.objects.filter(pk=other.pk).delete()
    return gone, lost
