"""Email logins: everyone in People with an email address of their own may log in with it, once an admin turns
email logins on (Settings → Users & permissions). Local accounts are untouched: this is a second way in, beside them.

A person's login is a Django user whose username is their address (in small letters, as it is typed at the login
page), with an Account tied to the person and the built-in role Email logins, unless an admin gives them another
on their page. It is kept in step with People (sync): made for someone added, renamed with their address, and
parked while they have no address of their own (none typed and no email domain, or an address two people would
share, or one a local account has as its name): a parked login keeps its password, but nobody can log in with it.
An address a login holds stays its person's whoever is added or renamed after them (people.shared), and nobody else
may have it typed in (people.address_in_use): no login is parked by someone else's address. Nor does any save log
out the login making it (watching_admins).
It goes with the person: deleting someone ends their login and its sessions (goes_with_its_person).

Nobody is handed a password. Once an admin has entered someone in People, they set up their account themselves:
Set up your account, on the login page, takes their address and, while their login has no password yet (claimable),
the password they choose, with their name, phone number, photo and address as People should have them, if they
enter any. It shows them nothing of what People has (a box left empty keeps it): they see that once they are logged
in, on their own page (people_page: their profile), where they change those from then on, and nothing else of
anyone's unless an admin gives them more. An admin who resets a forgotten password takes it away (reset): they set
it up again the same way.

Nothing proves that whoever types an address is its person: there is no email to send them. So an admin may have new
accounts wait for approval (Settings → Users & permissions, on as a copy starts: approval). Set up while it is on, a
login is given the password chosen (so that nobody else sets it up meanwhile) and waits (Account.waiting): it lets
nobody in, and what its person changed is held with it, out of People (hold), until an admin approves it, which writes
that into People (approve), or denies it, which takes the password away again and lets go of what they entered (deny).
What waits keeps waiting whatever the switch says later: turned off, it approves nobody.
"""
import threading
import time
from collections import Counter, defaultdict
from contextlib import contextmanager

from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX, make_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import OperationalError, transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.crypto import salted_hmac

from config import hosting

from .models import Account, Person, Role
from .people import domain as email_domain, holder, logins_held, logins_ready, shared, usual_email

PARKED = '~'                # the start of a parked login's name: no address begins so, so nobody can log in with it


def on():
    """Whether email logins are let in."""
    return bool(hosting.load()['email_logins'])


def approval():
    """Whether an email login set up from now on waits for an admin's approval (Settings → Users & permissions: New
    accounts wait for approval). One that waits already goes on waiting whatever this says: turned off, it approves
    nobody."""
    return bool(hosting.load()['email_approval'])


class Backend(ModelBackend):
    """Who may log in: Django's own check (the password, and an account not turned off), and then, for an email
    login, only while email logins are on, while it is not parked and while it does not wait for an admin's approval.
    Django asks it again at every request, of the login a session holds, so turning email logins off, or someone's
    login, ends their sessions at once. An address is found however it is capitalized: email logins are named by
    theirs in small letters.

    The right password for a login that waits is told so at the login page (request.waits: security.LoginForm), and
    only the right one: a wrong one is answered as any wrong one is, after the same work, so that nobody who does not
    know its password learns that an address waits."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username and '@' in username and username != username.lower():
            User = get_user_model()
            if not User.objects.filter(username=username).exists() and User.objects.filter(username=username.lower()).exists():
                username = username.lower()
        self.asking = request           # (Django asks user_can_authenticate, below, only once the password has been found right)
        return super().authenticate(request, username=username, password=password, **kwargs)

    def user_can_authenticate(self, user):
        if not super().user_can_authenticate(user):
            return False
        if user.username.startswith(PARKED):
            return False
        try:
            account = user.account
        except Account.DoesNotExist:
            return True                     # a local account (an admin's, one made with `geneseeer login`) or the guest
        if account.person_id is not None and not on():
            return False
        if account.waiting is not None:
            asking = getattr(self, 'asking', None)         # (a session's login, asked about at each request, has no password typed)
            if asking is not None:
                asking.waits = True
            return False
        return True


class Gate:
    """A session whose login may no longer log in (turned off, parked, email logins off, its password taken away)
    ends here, so that it does not come back should the login be let in again (end_sessions ends them as that
    happens; this is for one made in the same moment)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated and SESSION_KEY in request.session:
            request.session.flush()
        return self.get_response(request)


def usable_name(address):
    """Whether an address can be a login's name: not empty, no longer than a login's name can be, and not beginning
    as a parked one's does."""
    return bool(address) and len(address) <= 150 and not address.startswith(PARKED)


def addresses(known=None):
    """Each person's address to log in with, in small letters: {person id: address}, for those who have one of their
    own: the one typed in for them, or else the usual one for their name (people.usual_email) where it is not shared,
    or is theirs to keep (people.shared: their login holds it). An address two people both have is nobody's, unless
    the login of one of them holds it: it stays that one's (people.holder), so that no login is parked by someone
    else's address, typed in or given. Only what is an email address is one to log in with (an_address). known: the
    email domain, where it is about to be another."""
    known, kept = email_domain() if known is None else known, {}
    common = shared(known)

    def an_address(address):
        """An email address by the app's own check: a login is never named by what is none. At this copy's own email domain, which may be a name of the network's own with no ending, only the
        part before the @ is asked."""
        before, _, at = address.rpartition('@')
        try:
            validate_email(f'{before}@example.org' if known and at == known else address)
        except ValidationError:
            return False
        return True

    for pk, first, last, email in Person.objects.order_by().values_list('pk', 'first_name', 'last_name', 'email'):
        address = (email or (common.usual(pk, usual_email(first, last, known)) if known else '')).strip().lower()
        if usable_name(address) and an_address(address):
            kept[pk] = address
    both = defaultdict(list)
    for pk, address in kept.items():
        both[address].append(pk)
    both = {address: them for address, them in both.items() if len(them) > 1}
    held = logins_held([pk for them in both.values() for pk in them]) if both else {}
    ready = logins_ready(held) if held else set()
    for address, them in both.items():
        keeps = holder(them, address, held, ready)
        for pk in them:
            if pk != keeps:
                del kept[pk]
    return kept


def renamed(person):
    """The address someone's email login had before it was last renamed (Account.was), which no longer logs in, as
    their Login card and their own page say it; '' where it was never renamed, or while email logins are off."""
    if not on():
        return ''
    return Account.objects.filter(person=person).exclude(user__username__startswith=PARKED).values_list('was', flat=True).first() or ''


@transaction.atomic
def sync():
    """Bring the email logins in step with People: one for each person with an address of their own, named by it;
    parked while they have none (or a local account has it as its name). Nothing while email logins are off: they
    are brought in step when they are turned on. What was done: {'made', 'renamed', 'parked'}, how many of each."""
    done = Counter()
    if not on():
        return done
    User = get_user_model()
    want = addresses()
    local = {name.lower() for name in User.objects.filter(Q(account__isnull=True) | Q(account__person__isnull=True)).values_list('username', flat=True)}
    want = {pk: address for pk, address in want.items() if address not in local}
    logins = {a.person_id: a.user for a in Account.objects.filter(person__isnull=False).select_related('user')}
    # Every login whose name is to change is parked first, so that two people who trade addresses do not meet in the middle.
    moving = {pk: user for pk, user in logins.items() if want.get(pk) != user.username}
    done['renamed'] = sum(1 for pk in moving if want.get(pk))
    parked = [user.pk for pk, user in moving.items() if not want.get(pk) and not user.username.startswith(PARKED)]
    done['parked'] = len(parked)
    end_sessions(parked)                    # (a login parked is logged out, and stays so when it is given an address again)
    was = {pk: user.username for pk, user in moving.items() if not user.username.startswith(PARKED)}
    for pk, user in moving.items():
        if pk in was:
            user.username = f'{PARKED}{pk}'
            user.save(update_fields=['username'])
    for pk, user in moving.items():
        if want.get(pk):
            user.username = want[pk]
            user.save(update_fields=['username'])
    # What became of each, said in the activity log, and a renamed one's address before kept beside it (Account.was):
    # their page says it, since that one no longer logs in.
    if was:
        from . import security
        names = {person.pk: person.name for person in Person.objects.filter(pk__in=was)}
        for pk, old in was.items():
            if want.get(pk):
                Account.objects.filter(person_id=pk).update(was=old)
                said = ('The email login %s, %s\'s, is now named %s: the address to log in with.', old, names.get(pk, ''), want[pk])
            else:
                said = ('The email login %s, %s\'s, is off until they have an address of their own (their page says why).', old, names.get(pk, ''))
            transaction.on_commit(lambda said=said: security.changes.info(*said))
    role = email_role()
    new = [(pk, address) for pk, address in want.items() if pk not in logins]
    if new:
        made = User.objects.bulk_create([User(username=address, password=make_password(None)) for _, address in new])
        Account.objects.bulk_create([Account(user=user, role=role, person_id=pk) for user, (pk, _) in zip(made, new)])
        done['made'] += len(new)
    # (Whatever was left of one whose person went another way than the receiver below: nobody can log in with it.)
    User.objects.filter(username__startswith=PARKED, account__isnull=True).delete()
    return done


def email_role():
    """The email logins' preset. (Every copy has it from its migrations; should it be missing all the same, it is
    made again as it starts.)"""
    from . import access
    found = Role.objects.filter(key=access.EMAIL).first()
    if found is None:
        found = Role(key=access.EMAIL)
        found.reset()
    return found


def end_sessions(users):
    """End every session of these logins (their ids) at once: a login that may no longer log in is logged out,
    and is not let back in by its old session should it be let in again."""
    from django.contrib.sessions.models import Session
    from django.utils import timezone
    wanted = {str(pk) for pk in users}
    if not wanted:
        return
    ended = [kept.pk for kept in Session.objects.filter(expire_date__gt=timezone.now()) if kept.get_decoded().get(SESSION_KEY) in wanted]
    for at in range(0, len(ended), 500):            # (a few hundred at a time: a database takes only so many at once)
        Session.objects.filter(pk__in=ended[at:at + 500]).delete()


def usable():
    """Every email login that someone can log in with (not parked), with its person."""
    return Account.objects.filter(person__isnull=False).exclude(user__username__startswith=PARKED).select_related('user', 'person')


NONE_YET = Q(user__password__startswith=UNUSABLE_PASSWORD_PREFIX)          # no password yet (Django marks a login without one so)


def own_permissions(account):
    """Whether an email login has permissions of its own (Custom), not a preset's: what an admin gave that one login,
    which nobody is handed by its address alone (claimable, and Reset password)."""
    from . import access
    return account.role_id is not None and account.role.key not in (access.EMAIL, access.GUEST)


def claimable(address):
    """The email login someone sets up their account for (Set up your account), by the address they type: one that may
    log in (email logins on, not parked, enabled), has no password yet, and holds nothing more than a login's own (no
    Settings, no building's files to manage; and no permissions of its own, unless new accounts wait for approval: an
    admin then sees who set it up before it lets anyone in). (account, '') or (None, what to tell them)."""
    address = ''.join(str(address or '').split()).lower()
    if not on():
        return None, 'Accounts cannot be set up here. Ask your IT staff.'
    if not address:
        return None, 'Enter your email address.'
    account = Account.objects.select_related('user', 'person', 'role').filter(person__isnull=False, user__username=address).first() if usable_name(address) else None
    if account is not None and account.user.has_usable_password():
        # (While new accounts wait for approval, one set up a moment ago may be waiting: said of every address alike, so it
        # tells nobody which waits. Its try stands: given back, anyone could list the addresses set up as fast as they liked.)
        return None, f'{address} is already set up. Log in with it, or ask your IT staff to reset its password.' + (
            ' If you just set it up, it may be waiting for approval: log in to see.' if approval() else '')
    # (Not in People, disabled, or with an admin's powers or a building's files to manage, which go to nobody who merely
    # knows the address; nor with permissions of its own, unless an admin approves whoever set it up: said alike, so
    # that nobody learns which addresses are which.)
    if (account is None or not account.user.is_active or account.user.is_staff or (account.role.settings and account.role.key is None) or account.person.manages.exists()
            or (own_permissions(account) and not approval())):
        return None, f'An account cannot be set up for {address} here. Check the address, or ask your IT staff.'
    return account, ''


def reset(user):
    """Take a login's password away (an admin's Reset password, for someone who forgot theirs): its sessions end, and
    they set up their account again, as at first."""
    user.set_unusable_password()
    user.save(update_fields=['password'])
    end_sessions([user.pk])


# ---------- new accounts that wait for an admin's approval ----------

HELD = (('first', 'first_name', 'First name'), ('last', 'last_name', 'Last name'), ('phone', 'phone', 'Phone'))       # what is held of what they changed: (its key, Person's field, what it is called)


def hold(account, person, address, photo, sent_from):
    """Set up your account's second step while new accounts wait for approval (security.set_up), under its lock: what
    someone changed of what People has for them is held with their login (Account.held: their name, phone number and the
    address they log in with, where they changed it; held_photo, the photo they chose), checked as People would check
    it, and their login waits from now (sent_from: the address it came from). person: as they corrected it, never
    saved; address: the one they log in with (own_address). Nothing reaches People until an admin approves it."""
    kept = Person.objects.get(pk=person.pk)                 # (as People has them: what they changed is what differs)
    keep_address(person, address)
    person.full_clean()
    held = {key: getattr(person, field) for key, field, _ in HELD if getattr(person, field) != getattr(kept, field)}
    if address != account.user.username:
        held['email'] = address
    account.held, account.waiting, account.waiting_from = held, timezone.now(), str(sent_from)[:45]
    if photo:
        account.held_photo = photo
    account.full_clean(exclude=['user', 'role', 'person'])           # (the photo: a picture, or nothing is kept)
    account.save(update_fields=['held', 'held_photo', 'waiting', 'waiting_from'])


def waiting():
    """The email logins that wait for an admin's approval, the longest waiting first (Account rows, with their login and person)."""
    return Account.objects.filter(waiting__isnull=False).select_related('user', 'person', 'role').order_by('waiting', 'pk')


def how_many_wait():
    """How many email logins wait for an admin's approval: the count the bar and Settings show admins."""
    return Account.objects.filter(waiting__isnull=False).count()


def token(account):
    """What a page that shows a waiting account sends back to approve or deny it (settings_page.approvals): its id and a
    mark of the very request it shows (whose login it is and by what name, since when it waits, what it holds), so that
    a press acts on what the admin saw and on nothing else: never on one that began waiting after the page was drawn,
    nor on one set up again since (after a Deny), renamed, or moved to another entry by a merge. Keyed with this copy's
    secret, apart from every other mark (its own salt): no mark made for something else is ever one of these."""
    said = repr((account.pk, account.person_id, account.user.username, account.waiting, account.held, account.held_photo.name))
    return f'{account.pk}.{salted_hmac("geneseeer.approval", said, algorithm="sha256").hexdigest()[:16]}'


def changes(account, photos=True):
    """What someone changed as they set up their account, beside what People has for them now (an admin or an import
    may have changed it since: what they entered is what Approve writes, so it is what is shown): [{'label', 'was', 'now'}]
    for each that still differs; a photo's, with 'photo': True and the addresses of the two pictures ('' where People has none).
    photos: whether People's photo is drawn for whoever looks (access.may_be_sent); where it is not, its 'initials' in its place."""
    person, held, said = account.person, account.held, []
    for key, field, label in HELD:
        if key in held and held[key] != getattr(person, field):
            said.append({'label': label, 'was': getattr(person, field), 'now': held[key]})
    if 'email' in held and held['email'] != account.user.username:
        said.append({'label': 'Email', 'was': '' if account.user.username.startswith(PARKED) else account.user.username, 'now': held['email']})
    if account.held_photo:
        said.append({'label': 'Photo', 'photo': True, 'was': person.photo.url if person.photo and photos else '', 'now': account.held_photo.url,
                     'initials': person.initials if person.photo and not photos else ''})
    return said


def powers_held(account):
    """What approving someone's account would hand to whoever set it up, that nobody is handed by an address alone (as
    claimable and Reset password have it): Settings, an admin's powers, on its login, or a building's files to manage
    (a merge carries them over). In words for the admin, saying which and what to do; '' if neither."""
    person = account.person
    if account.user.is_staff or (account.role_id and account.role.settings and account.role.key is None):          # (a preset's is never Settings: access.is_admin)
        return (f"{person.name}'s login has Settings, an admin's powers, which approving would hand to whoever set it up. "
                'Take Settings off their login (their page), then approve.')
    managed = list(person.manages.order_by('name').values_list('name', flat=True))
    if managed:
        where = managed[0] if len(managed) == 1 else f'{managed[0]} and {len(managed) - 1} more buildings'
        return (f'{person.name} manages the files of {where}, which approving would hand to whoever set up their account. '
                'Take them off as a manager, then approve.')
    return ''


def why_not(account):
    """Why Approve cannot give someone's account what they entered, as things stand now, or '': powers it would hand
    over (powers_held), the address they chose someone else's since (or not at the email domain), or none left them
    (approve refuses the same)."""
    held = powers_held(account)
    if held:
        return held
    if 'email' in account.held:
        try:
            own_address(account.person, account.held['email'])
        except ValidationError:
            return f'{account.held["email"]} is someone else\'s now, or not at the email domain: Approve cannot give it to them.'
        return ''
    return 'They have no address to log in with now: their page says why.' if account.user.username.startswith(PARKED) else ''


def approve(account):
    """An admin's Approve, under its lock: what someone changed as they set up their account goes into People (their
    name, phone number and photo, and the address they log in with, which their login is named by once this is saved:
    sync), and their login lets them in from now on. ValidationError, saying why to the admin, if it would hand them an
    admin's powers or a building's files (powers_held), or the address they would log in with cannot be theirs now
    (someone else's since, not at the email domain, or none left them): then nothing is changed. The address they log
    in with."""
    from .pages import discard
    person, held = account.person, account.held
    powers = powers_held(account)
    if powers:
        raise ValidationError(powers)
    for key, field, _ in HELD:
        if key in held:
            setattr(person, field, held[key])
    address = held.get('email') or addresses().get(person.pk)
    if not address:
        raise ValidationError(f'{person.name} has no address to log in with now (their page says why). Give them one in People, then approve.')
    try:
        keep_address(person, own_address(person, address))
    except ValidationError:
        raise ValidationError(f'{person.name}\'s account cannot be approved: {address}, the address they would log in with, is someone else\'s now, '
                              'or not at the email domain. Deny it, and they can set up their account again.') from None
    if account.held_photo:
        discard(person.photo)
        person.photo = account.held_photo.name          # (the picture held is theirs now, where it is: People's photos are kept with it)
    person.full_clean()
    person.save()
    account.held, account.held_photo, account.waiting, account.waiting_from = {}, '', None, ''
    account.save(update_fields=['held', 'held_photo', 'waiting', 'waiting_from'])
    return address


def deny(account):
    """An admin's Deny, under its lock: what someone entered as they set up their account is let go of, the photo they
    chose with it, and their password is taken away, as Reset password takes it (reset): their address can be set up again."""
    from .pages import discard
    discard(account.held_photo)
    account.held, account.waiting, account.waiting_from = {}, None, ''
    account.save(update_fields=['held', 'held_photo', 'waiting', 'waiting_from'])
    reset(account.user)


def own_address(person, typed):
    """What someone may make their own address (Set up your account, their profile), in small letters: a valid one,
    nobody else's (in People, typed or by default, nor a local account's name) and, where this copy has an email
    domain, at it, unless it is the one they have. ValidationError, in words for them, if not."""
    address = ''.join(str(typed or '').split()).lower()
    if not address:
        raise ValidationError('Your email address is how you log in: it cannot be empty.')
    if address == addresses().get(person.pk):
        return address
    try:
        validate_email(address)
    except ValidationError:
        raise ValidationError('Enter a valid email address.') from None
    if not usable_name(address):
        raise ValidationError('This address cannot be used to log in. Enter another.')
    known = email_domain()
    if known and not address.endswith('@' + known):
        raise ValidationError(f'Use your @{known} address.')
    others = Person.objects.exclude(pk=person.pk)
    # (Whose it is, a person's or a local account's, is not said: an admin's login name is nobody's business.)
    if (others.filter(email__iexact=address).exists() or (known and address in {usual_email(first, last, known) for first, last in others.filter(email='').values_list('first_name', 'last_name')})
            or get_user_model().objects.filter(Q(account__isnull=True) | Q(account__person__isnull=True), username__iexact=address).exists()):
        raise ValidationError('That address is not yours to use here. Enter your own.')
    return address


def keep_address(person, address):
    """Set someone's address (in People) to this one (own_address), as their name now stands: kept as their default
    (nothing typed) where the default for their name is this one, and typed in otherwise, so that the address they
    log in with is the one they were shown, whatever their name was changed to."""
    known = email_domain()
    if person.email:
        if person.email.lower() != address:
            person.email = address
    elif not (known and usual_email(person.first_name, person.last_name, known) == address):
        person.email = address


def counted():
    """How the email logins stand, for the Users page: whether they are on, how many people there are, how many can
    log in (with an address of their own) and of those, how many have set up their account, have not yet, or are
    turned off."""
    found = {'on': on(), 'people': Person.objects.count()}
    if found['on']:
        every = usable()
        found.update(can=every.count(), off=every.filter(user__is_active=False).count(), never=every.filter(NONE_YET, user__is_active=True).count(),
                     waiting=every.filter(waiting__isnull=False, user__is_active=True).count())
        found['chosen'] = found['can'] - found['off'] - found['never'] - found['waiting']
        found['without'] = found['people'] - found['can']
    return found


def state(person, photos=True):
    """A person's email login as their page shows it to an admin: its address, role and how it stands, or why they
    have none; and while it waits for approval, since when, from where and what they changed (waits). None while email
    logins are off. photos: whether People's photo is drawn for the admin who looks (changes)."""
    if not on():
        return None
    account = Account.objects.select_related('user', 'role').filter(person=person).first()
    if account is None or account.user.username.startswith(PARKED):
        return {'address': '', 'why': why_none(person)}
    from . import access, permissions
    user, account.person = account.user, person
    stands = 'off' if not user.is_active else 'never' if not user.has_usable_password() else 'waiting' if account.waiting else 'chosen'
    powers = user.is_staff or account.role.settings                 # (then nobody creates it by its address alone: claimable)
    manages = person.manages.exists()                               # (nor while they manage a building's files)
    own = own_permissions(account)                                  # (nor with permissions of its own, unless new accounts wait for approval)
    kind, values = access.kind(user), permissions.held(user)          # (what it may do: everything, for an admin)
    presets = [(key, label, permissions.values_of(access.built_in(key))) for key, label in access.ROLES[1:3]]
    admin = [('admin', 'Admin', values)] if kind == 'admin' else []       # (offered to none: an admin is a local account; shown for one made so by hand)
    waits = {'token': token(account), 'since': account.waiting, 'from': account.waiting_from, 'changes': changes(account, photos), 'trouble': why_not(account)} if account.waiting else None
    return {'address': user.username, 'role': dict(access.ROLES)[kind], 'stands': stands, 'last': user.last_login, 'powers': powers, 'manages': manages, 'own': own, 'waits': waits, 'approval': approval(),
            'window': permissions.window(f'login{person.pk}-p-', values, role=kind, choices=[*admin, *presets, ('custom', 'Custom', values)], presets_where='Settings → Users & permissions')}


def why_none(person):
    """Why someone has no email login: what their page says, so the admin knows what to change."""
    domain = email_domain()
    address = (person.email or (usual_email(person.first_name, person.last_name, domain) if domain else '')).strip().lower()
    said = 'Their address' if person.email else 'Their default address'
    if not address:
        return ('They have no email address. Enter one, or set the email domain in Settings → Users & permissions.' if not domain
                else 'Their default address needs a first and a last name. Enter both, or enter an address.')
    if not usable_name(address):
        return f'{said} cannot be a username (too long, or starting with ~). Enter another.'
    if get_user_model().objects.filter(Q(account__isnull=True) | Q(account__person__isnull=True), username__iexact=address).exists():
        return f'A local account is named {address}, so it cannot be their login too.'
    return f'{said}, {address}, is someone else\'s in People too. Enter an address of their own.'


def save_login(request, person, did):
    """The Login card of a person's page (for one with Settings, with Edit on): whether their login may log in, and
    its permissions (its window: Email logins, Guest, or its own; an admin is a local account). A change takes the
    admin's own password, as a change to an account does, asked for as it is saved."""
    from . import access, permissions, security
    p = f'login{person.pk}-'
    if not any(key.startswith(p) for key in request.POST):
        return
    account = Account.objects.select_related('user', 'role').filter(person=person).first()
    if account is None or account.user.username.startswith(PARKED):
        raise ValidationError(f'{person.name} has no login to change.')
    user = account.user
    kind = request.POST.get(p + 'role', access.kind(user))
    changed = permissions.sent(request, p + 'p-')
    moves = permissions.alters(user, kind, changed)
    active = bool(request.POST[p + 'active']) if p + 'active' in request.POST else user.is_active
    if active == user.is_active and not moves:
        return
    if user == request.user:                # (as with an account: nobody takes their own way in, or widens it)
        raise ValidationError('You cannot disable your own login or change its permissions. Another admin must do that.')
    if moves and account.waiting is not None:          # (nobody has vouched for whoever set it up yet: no admin's powers for them)
        target = permissions.chosen(kind, changed)
        after = (permissions.over(permissions.held(user), changed) if target == 'custom'
                 else permissions.values_of(access.built_in(target)) if target in (access.EMAIL, access.GUEST) else {})
        if after.get('settings'):
            raise ValidationError(f"{person.name}'s account is waiting for approval, so their login cannot be given Settings. Approve or deny their account first.")
    security.confirm_it_is_you(request, 'Enter your password to change their login.', 'Nothing was saved.')
    said = []
    if active != user.is_active:
        said.append('is enabled' if active else 'is disabled')
        user.is_active = active
        user.save(update_fields=['is_active'])
        if not active:
            end_sessions([user.pk])
    given = permissions.give(user, kind, changed, admin_allowed=False) if moves else ''
    if given:
        said.append(given)
    if said:
        whole = ' and '.join(getattr(one, 'whole', one) for one in said)
        did.append(permissions.Told(' and '.join(said), whole).within(f"{person.name}'s login ({user.username}) ", '.'))


@receiver(pre_delete, sender=Person)
def goes_with_its_person(sender, instance, **kwargs):
    """Someone deleted: their login goes too, and with it its sessions, and a photo held for it while it waited for
    approval. (Its account would go by itself; the login left behind, with a password and no permissions of its own,
    would be let in as an email login.)"""
    from .pages import discard
    for account in Account.objects.filter(person=instance).exclude(held_photo=''):
        discard(account.held_photo)                 # (once the row naming it is gone: pages.discard)
    get_user_model().objects.filter(account__person=instance).delete()          # (a session of a login that is gone is nobody's)


@receiver([post_save, post_delete], sender=Person)
def people_changed(sender, **kwargs):
    """Someone added, renamed, given another address or deleted: the logins are brought in step once what is being
    saved is saved, however many people it changed (a map file, a merge); or after a run of saves (at_the_end)."""
    if on() and not getattr(_later, 'held', False):
        soon()


_later = threading.local()


@contextmanager
def at_the_end():
    """Around many saves of People in a row, each on its own (an import made a lot at a time, contacts.bring_in): the
    logins are brought in step once, after the last of them, rather than after each, which reads everyone again each
    time. (Meanwhile someone just added has no login yet, as before any save of them.)"""
    _later.held = True
    try:
        yield
    finally:
        _later.held = False
        if on():
            soon()


def held_by_admins():
    """The email logins that have Settings (an admin's power), each by its person: {person id: (address, name)}."""
    held = Account.objects.filter(Q(role__settings=True) | Q(user__is_staff=True), person__isnull=False).exclude(user__username__startswith=PARKED)
    them = {a.person_id: a.person.name for a in held.select_related('person')}
    known = addresses() if them else {}
    return {pk: (known.get(pk), name) for pk, name in them.items()}


def watching_admins(user):
    """Before a change to People, wherever it is made (People, a person's page, a room's occupants on the map, an
    import): what to call once it is made (touched: the ids of those it changed, where that is known), which refuses
    it (ValidationError) if it would log out the login making it (an email login: its own person deleted, or left with
    no address to log in with); or, made by a login without Settings, if it renamed an email login that has Settings
    (an address changed), parked one (its person left with no address) or took one away (with its person): their
    login would be gone from under them. (Nobody else's address takes theirs: people.shared.)"""
    from . import access, people
    guarded = {} if access.is_admin(user) or not on() else held_by_admins()
    own = access.own_person(user) if on() else None

    def check(touched=None):
        mine = own is not None and (touched is None or own in touched)
        if not guarded and not mine:
            return
        now = addresses()
        if mine:
            if not Person.objects.filter(pk=own).exists():
                raise ValidationError('This would delete your own entry in People, and with it the login you are using.')
            address = now.get(own)
            if not address or get_user_model().objects.filter(Q(account__isnull=True) | Q(account__person__isnull=True), username__iexact=address).exists():
                raise ValidationError('This would leave your own entry in People with no address to log in with, and log you out: enter an address of your own, or ask an admin.')
        if not guarded:
            return
        moved = [pk for pk, (address, _) in guarded.items() if now.get(pk) != address]
        if moved:
            shown = set(people.shown_to(user).filter(pk__in=moved).values_list('pk', flat=True))
            names = [guarded[pk][1] for pk in moved if pk in shown]
            raise ValidationError(f'Only an admin can change or remove the email login of {", ".join(names) or "someone your account is not shown"}.')
    return check


def soon():
    """Bring the logins in step (sync) once the change in hand is saved, and once however many people it changes.
    (What waits for a save is let go of with it, should it not go through: then the next change asks again.)"""
    connection = transaction.get_connection()
    due = getattr(connection, 'logins_due', None)
    if due is not None:             # (asked again: it goes after whatever has been asked for since, a setting written, say)
        connection.run_on_commit = [waiting for waiting in connection.run_on_commit if waiting[1] is not due]

    def now():
        connection.logins_due = None
        for left in (2, 1, 0):                  # (a database busy a moment longer with another save: tried again, twice)
            try:
                return sync()
            except OperationalError:
                if not left:
                    raise
                time.sleep(1)
    connection.logins_due = now
    transaction.on_commit(now, robust=True)         # (should it fail, the change it followed stands, and the log says why)
