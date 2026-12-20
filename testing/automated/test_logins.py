"""Email logins (inventory/logins.py): everyone in People with an address of their own may log in with it, once an
admin turns them on; what they are given (the Email logins preset, unless an admin gives one its own); their account
created by themselves on the login page, and their profile kept on their own page; and the admin's side: the Users
page, a person's Login card and its Reset password. Enforced on the server."""
import io
import json
import re

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from config import hosting
from inventory import access, downloads, logins, paths, people, permissions
from inventory.models import Account, Building, Device, DeviceType, Download, Drop, Floor, Person, Role, Room
from .base import PeopleBase, cookie, picture


class LoginsBase(PeopleBase):
    def setUp(self):
        super().setUp()
        # Email logins as they are without approval, which a copy starts with on: an account set up here logs in at once.
        # (Approval has tests of its own, test_approval.py, whose base turns it on again; a test here may too.)
        hosting.save({'email_approval': False})
        self.bob.email = 'big.bob@school.example'
        self.bob.save()
        self.printer = DeviceType.objects.create(name='Printer')
        self.copier = Device.objects.create(floor=self.floor, room=self.room, type=self.printer, name='Lab printer', x=8, y=8, ip='10.1.1.9', notes='Toner in the closet')
        self.switch = Device.objects.create(floor=self.floor, room=self.room, type=self.sw, name='Lab switch', x=9, y=9, ip='10.1.1.1')
        Role.objects.get(key='email').types.set([self.ap, self.printer])          # (as the update gives a copy that has them)

    def turn_on(self):
        with self.captureOnCommitCallbacks(execute=True):
            hosting.save({'email_logins': True})
            logins.sync()

    def login_of(self, person):
        return Account.objects.select_related('user').get(person=person).user

    def created(self, person, password='Garden-Lamp-71', **changed):
        """Their account created as they would on the login page: their address, then a password, the boxes for their
        name and phone number left empty as the page has them (but for what is entered here). The answer to the
        second step."""
        self.client.logout()
        address = self.login_of(person).username
        self.client.post('/accounts/setup/', {'step': 'email', 'email': address})
        with self.captureOnCommitCallbacks(execute=True):          # (their login renamed, if their address was changed, as the save goes through)
            return self.client.post('/accounts/setup/', {'step': 'profile', 'first': '', 'last': '', 'email': address,
                                                          'phone': '', 'password1': password, 'password2': password, **changed})

    def log_in(self, username, password):
        self.client.logout()
        return self.client.post('/accounts/login/', {'username': username, 'password': password})


class KeptInStepTests(LoginsBase):
    def test_nothing_until_they_are_turned_on_then_everyone_with_an_address_of_their_own(self):
        self.assertFalse(Account.objects.filter(person__isnull=False).exists())
        Person.objects.create(first_name='Bea', last_name='Ruiz')           # bruiz@ for both: an address two people share is nobody's
        Person.objects.create(first_name='Ben', last_name='Ruiz')
        Person.objects.create(first_name='Cal', last_name='Ruiz')           # cruiz@school.example, the default for their name
        self.turn_on()
        self.assertEqual(sorted(Account.objects.filter(person__isnull=False).values_list('user__username', flat=True)), ['big.bob@school.example', 'cruiz@school.example'])
        self.assertIn("bruiz@school.example, is someone else's in People too", logins.state(Person.objects.get(first_name='Bea'))['why'])
        bob = self.login_of(self.bob)
        self.assertEqual((bob.has_usable_password(), bob.is_staff, Account.objects.get(user=bob).role.key), (False, False, 'email'))
        self.assertEqual(self.log_in('big.bob@school.example', '').status_code, 200)        # (no password yet: nobody gets in)

    def test_a_login_is_named_by_an_address_in_plain_letters_and_by_nothing_that_is_no_address(self):
        jose = Person.objects.create(first_name='José', last_name='Núñez')          # jnunez@, the address a mail system gives them: not jnúñez@
        oleg = Person.objects.create(first_name='Олег', last_name='Петров')          # (no letter an address is written with: no default, no login until one is typed)
        Person.objects.filter(pk=self.garner.pk).update(email='garner at school')          # (no address: saved so before it was asked, or brought in so)
        self.turn_on()
        self.assertEqual(sorted(Account.objects.filter(person__isnull=False).values_list('user__username', flat=True)), ['big.bob@school.example', 'jnunez@school.example'])
        self.assertEqual(logins.claimable('jnunez@school.example')[0].person, jose)
        self.assertFalse(Account.objects.filter(person__in=[oleg, self.garner]).exists())
        # One named by the accented address is renamed to it in plain letters, and keeps its password.
        named = self.login_of(jose)
        named.username = 'jnúñez@school.example'
        named.set_password('Garden-Lamp-71')
        named.save()
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        named.refresh_from_db()
        self.assertEqual((named.username, named.check_password('Garden-Lamp-71')), ('jnunez@school.example', True))
        # An email domain that is a name of the network's own, with no ending (Settings takes one), keeps its logins.
        with self.captureOnCommitCallbacks(execute=True):
            hosting.save({'email_domain': 'school'})
            logins.sync()
        named.refresh_from_db()
        self.assertEqual((named.username, logins.addresses()[jose.pk]), ('jnunez@school', 'jnunez@school'))

    def named_login(self, first, last, name, password=None):
        """Someone in People with an email login of the name given (password None: never set up)."""
        person = Person.objects.create(first_name=first, last_name=last)
        Account.objects.create(user=get_user_model().objects.create_user(name, password=password), role=logins.email_role(), person=person)
        return person

    def test_a_login_renamed_to_its_address_in_plain_letters_keeps_its_password_and_says_so(self):
        self.turn_on()
        zoe = self.named_login('Zoë', 'Brontë', 'zbrontë@school.example', 'Garden-Lamp-71')
        with self.assertLogs('geneseeer.change', 'INFO') as said, self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        login = self.login_of(zoe)
        self.assertEqual((login.username, login.check_password('Garden-Lamp-71'), Account.objects.get(person=zoe).was), ('zbronte@school.example', True, 'zbrontë@school.example'))
        self.assertEqual(said.output, ["INFO:geneseeer.change:The email login zbrontë@school.example, Zoë Brontë's, is now named zbronte@school.example: the address to log in with."])
        self.assertEqual((self.log_in('zbrontë@school.example', 'Garden-Lamp-71').status_code, self.log_in('zbronte@school.example', 'Garden-Lamp-71').status_code), (200, 302))
        plain = lambda page: re.sub(r'<wbr>|<[^>]+>', '', page.content.decode())
        self.assertIn('What you log in with. Renamed from zbrontë@school.example, which no longer logs in.', plain(self.client.get(f'/people/{zoe.pk}/')))         # (their own page, with Edit on)
        self.client.cookies[cookie('editing')] = '0'
        self.assertIn('What you log in with. Renamed from zbrontë@school.example, which no longer logs in.', plain(self.client.get(f'/people/{zoe.pk}/')))         # (and to read)
        self.client.force_login(self.it)
        self.assertIn('What they log in with. Renamed from zbrontë@school.example, which no longer logs in.', plain(self.client.get(f'/people/{zoe.pk}/')))        # (their Login card)

    def test_two_logins_one_address_in_plain_letters_the_one_set_up_keeps_it(self):
        """José Núñez's login is named jnúñez@ and has a password; Jose Nunez's, jnunez@, was never set up. In plain
        letters the two are one address: the login someone logs in with keeps it, renamed with its password, and the
        other is parked, its person's page saying why, as for any address two people share."""
        self.turn_on()
        jose = self.named_login('José', 'Núñez', 'jnúñez@school.example', 'Garden-Lamp-71')
        other = self.named_login('Jose', 'Nunez', 'jnunez@school.example')
        with self.assertLogs('geneseeer.change', 'INFO') as said, self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        kept, parked = self.login_of(jose), self.login_of(other)
        self.assertEqual((kept.username, kept.check_password('Garden-Lamp-71'), parked.username.startswith(logins.PARKED), Account.objects.get(person=jose).was),
                         ('jnunez@school.example', True, True, 'jnúñez@school.example'))
        self.assertEqual(sorted(said.output), ["INFO:geneseeer.change:The email login jnunez@school.example, Jose Nunez's, is off until they have an address of their own (their page says why).",
                                               "INFO:geneseeer.change:The email login jnúñez@school.example, José Núñez's, is now named jnunez@school.example: the address to log in with."])
        self.assertEqual(self.log_in('jnunez@school.example', 'Garden-Lamp-71').status_code, 302)
        self.client.force_login(self.it)
        self.assertIn("Their default address, jnunez@school.example, is someone else's in People too.", logins.state(other)['why'])
        with self.captureOnCommitCallbacks(execute=True):           # (and so it stays: the next sync changes nothing)
            self.assertEqual(sum(logins.sync().values()), 0)

    def test_an_address_changed_renames_the_login_and_one_taken_away_parks_it(self):
        self.turn_on()
        bob = self.login_of(self.bob)
        bob.set_password('x')                           # (one it could log in with: parked, it cannot)
        bob.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.bob.email = 'Robert.Bob@School.example'
            self.bob.save()
        bob.refresh_from_db()
        self.assertEqual(bob.username, 'robert.bob@school.example')        # (in small letters, as it is typed in)
        with self.captureOnCommitCallbacks(execute=True):
            self.bob.email = ''
            self.bob.first_name = ''                    # no address now: no default either
            self.bob.save()
        bob.refresh_from_db()
        self.assertTrue(bob.username.startswith(logins.PARKED))
        self.assertIsNone(logins.Backend().authenticate(None, username=bob.username, password='x'))
        self.assertIn('needs a first and a last name', logins.state(self.bob)['why'])

    def test_two_people_who_trade_addresses_each_keep_their_own_login(self):
        self.garner.email = 'g@school.example'
        self.garner.save()
        self.turn_on()
        bob, garner = self.login_of(self.bob), self.login_of(self.garner)
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.filter(pk=self.bob.pk).update(email='g@school.example')
            Person.objects.filter(pk=self.garner.pk).update(email='big.bob@school.example')
            logins.sync()
        bob.refresh_from_db()
        garner.refresh_from_db()
        self.assertEqual((bob.username, garner.username), ('g@school.example', 'big.bob@school.example'))

    def test_someone_deleted_takes_their_login_and_its_sessions_with_them(self):
        self.turn_on()
        self.created(self.bob)
        self.assertEqual(self.client.get('/').status_code, 200)                         # (in)
        with self.captureOnCommitCallbacks(execute=True):
            self.bob.delete()
        self.assertFalse(get_user_model().objects.filter(username='big.bob@school.example').exists())
        self.assertRedirects(self.client.get('/'), '/accounts/login/?next=/')

    def test_a_local_account_keeps_its_name_and_the_person_with_it_has_no_login(self):
        get_user_model().objects.create_user('big.bob@school.example', password='x')
        self.turn_on()
        self.assertFalse(Account.objects.filter(person=self.bob).exists())
        self.assertIn('A local account is named', logins.state(self.bob)['why'])

    def test_turned_off_nobody_logs_in_with_an_email_and_anyone_in_is_logged_out(self):
        self.turn_on()
        self.created(self.bob)
        self.log_in('BIG.BOB@school.example', 'Garden-Lamp-71')                # (an address however it is capitalized)
        self.assertEqual(self.client.get('/').status_code, 200)
        hosting.save({'email_logins': False})
        self.assertRedirects(self.client.get('/'), '/accounts/login/?next=/')
        self.assertEqual(self.log_in('big.bob@school.example', 'Garden-Lamp-71').status_code, 200)     # refused: the form again
        self.assertEqual(self.log_in('it', 'x').status_code, 302)                                      # local accounts as ever


class CreateAccountTests(LoginsBase):
    """Set up your account, on the login page: someone in People sets their own password, by their address, while their
    login has none; and corrects what People has for them as they do."""

    def setUp(self):
        super().setUp()
        self.client.logout()                    # (nobody is logged in on the way to it)

    def step(self, address):
        return self.client.post('/accounts/setup/', {'step': 'email', 'email': address})

    def test_offered_only_while_email_logins_are_on(self):
        self.assertNotContains(self.client.get('/accounts/login/'), 'Set up your account')
        self.assertRedirects(self.client.get('/accounts/setup/'), '/accounts/login/', fetch_redirect_response=False)
        self.turn_on()
        self.assertContains(self.client.get('/accounts/login/'), 'href="/accounts/setup/"')

    def test_they_create_it_with_their_address_enter_their_details_and_are_logged_in(self):
        self.turn_on()
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0142')
        self.assertRedirects(self.step(' Big.Bob@School.example '), '/accounts/setup/', fetch_redirect_response=False)
        page = self.client.get('/accounts/setup/')
        for shown in ('value="big.bob@school.example"', 'name="first" value=""', 'name="phone" value=""', 'name="password1"', 'leave a box empty to keep what your IT staff entered'):
            self.assertContains(page, shown)
        said = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Robert', 'last': '', 'email': 'big.bob@school.example', 'phone': '555-0143',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})
        self.assertEqual(said.status_code, 302)
        self.assertEqual(self.client.get('/').status_code, 200)                 # logged in
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.last_name, self.bob.phone), ('Robert', 'Bob', '555-0143'))        # (the box left empty kept theirs)
        self.client.logout()
        self.assertContains(self.step('big.bob@school.example'), 'already set up')
        self.assertEqual(self.log_in('big.bob@school.example', 'Garden-Lamp-71').status_code, 302)

    def test_the_page_speaks_plainly_to_someone_who_never_sees_the_rest_of_the_app(self):
        self.turn_on()
        first = self.client.get('/accounts/setup/')
        self.assertContains(first, 'Enter your work email address.')
        self.step('big.bob@school.example')
        for page in (first, self.client.get('/accounts/setup/'), self.step('nobody@school.example')):
            self.assertNotIn('People', re.sub(r'<title>.*?</title>|<!--.*?-->', '', page.content.decode(), flags=re.S))        # (a part of the app they have never seen)

    def test_no_browser_keeps_the_page(self):
        # It says whose address was typed, and what was typed with it: a shared browser's Back, or its cache, shows it to nobody after.
        self.turn_on()
        hosting.save({'email_approval': True})
        kept = lambda page: page.headers.get('Cache-Control')
        self.assertEqual(kept(self.client.get('/accounts/setup/')), 'no-store')                                   # the first step
        self.assertEqual(kept(self.step('nobody@school.example')), 'no-store')                                     # ...refused, the address in its box
        self.step('big.bob@school.example')
        self.assertEqual(kept(self.client.get('/accounts/setup/')), 'no-store')                                   # the second
        refused = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Mal', 'email': 'big.bob@school.example', 'password1': 'Garden-Lamp-71', 'password2': 'no'})
        self.assertEqual((kept(refused), 'value="Mal"' in refused.content.decode()), ('no-store', True))            # ...refused, what was typed in its boxes
        self.created(self.bob)
        waits = self.client.get('/accounts/setup/')
        self.assertEqual((kept(waits), 'waiting for approval' in waits.content.decode()), ('no-store', True))       # and that it waits, and for which address

    def test_nothing_people_has_for_them_is_shown_before_they_have_a_password(self):
        # Whoever types an address may not be its person: its name, phone number and photo stay unseen (not as initials,
        # not as a picture, not as whether there is one), whatever is sent to the page before a password is chosen.
        with self.captureOnCommitCallbacks(execute=True):
            cal = Person.objects.create(first_name='Calliope', last_name='Zuniga', email='c7@school.example', phone='555-0177', role='Counselor', notes='Room 12')
            cal.photo.save('cal.png', picture('cal.png'))
        self.turn_on()
        self.step('c7@school.example')
        refused = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Mal', 'last': '', 'email': 'c7@school.example', 'phone': '',
                                                         'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-72'})
        self.assertContains(refused, 'did not match')
        for page in (self.client.get('/accounts/setup/'), refused):
            said = page.content.decode()
            for kept in ('Calliope', 'Zuniga', '555-0177', 'Counselor', 'Room 12', '"avatar">CZ', 'data:image', '/media/', 'nophoto', cal.photo.name):
                self.assertNotIn(kept, said)
            self.assertIn('value="c7@school.example"', said)                # the address they typed, and nothing else
        self.assertContains(refused, 'name="first" value="Mal"')            # (what they typed themselves, back in its box)
        self.assertEqual(self.client.get(f'/media/{cal.photo.name}').status_code, 302)          # (nor fetched: nobody is logged in)

    def test_an_empty_box_keeps_what_people_has_and_no_photo_sent_keeps_theirs(self):
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.get(pk=self.bob.pk).photo.save('bob.png', picture('bob.png'))
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0142')
        self.bob.refresh_from_db()
        had = self.bob.photo.name
        self.turn_on()
        self.assertEqual(self.created(self.bob).status_code, 302)
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.last_name, self.bob.phone, self.bob.photo.name), ('Big', 'Bob', '555-0142', had))
        self.assertEqual(self.client.get(f'/media/{had}').status_code, 200)        # (logged in now: theirs to see)

    def test_each_address_taken_is_a_line_of_the_log(self):
        self.turn_on()
        with self.assertLogs('geneseeer.login', 'INFO') as logged:
            self.client.post('/accounts/setup/', {'step': 'email', 'email': 'Big.Bob@school.example'}, REMOTE_ADDR='10.0.0.7')
        self.assertEqual(logged.output, ['INFO:geneseeer.login:Account setup started for big.bob@school.example, from 10.0.0.7'])
        with self.assertNoLogs('geneseeer.login', 'INFO'):                 # (one not taken says nothing: nothing was begun)
            self.step('nobody@school.example')

    def test_nobody_else_gets_through(self):
        self.turn_on()
        self.assertContains(self.step('nobody@school.example'), 'An account cannot be set up for nobody@school.example')
        self.assertContains(self.step('it'), 'cannot be set up for')                    # (a local account's name)
        self.assertContains(self.step(''), 'Enter your email address')
        said = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Mal', 'last': 'Lory', 'email': 'big.bob@school.example',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})       # (a second step with no first)
        self.assertContains(said, 'Enter your email again')
        get_user_model().objects.filter(pk=self.login_of(self.bob).pk).update(is_active=False)
        self.assertContains(self.step('big.bob@school.example'), 'cannot be set up for')          # (said as of an address not in People)
        self.assertFalse(self.login_of(self.bob).has_usable_password())
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.first_name, 'Big')

    def test_set_up_meanwhile_elsewhere_the_second_step_sets_nothing(self):
        self.turn_on()
        self.step('big.bob@school.example')
        bob = self.login_of(self.bob)
        bob.set_password('Other-Lamp-72')
        bob.save()
        said = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Mal', 'last': 'Lory', 'email': 'big.bob@school.example',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})
        self.assertContains(said, 'Enter your email again')
        self.assertTrue(self.login_of(self.bob).check_password('Other-Lamp-72'))
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.last_name, 'Bob')

    def test_their_address_stays_their_own(self):
        self.turn_on()
        with self.captureOnCommitCallbacks(execute=True):                         # (their login made, as their save goes through)
            Person.objects.create(first_name='Cal', last_name='Ruiz')             # cruiz@school.example: theirs by default
        for typed, said in (('cruiz@school.example', 'not yours to use'), ('', 'cannot be empty'), ('bob@elsewhere.example', 'Use your @school.example address'),
                            ('not an address', 'valid email'), ('IT@school.example', None)):
            if typed == 'IT@school.example':
                get_user_model().objects.create_user('it@school.example', password='x')         # a local account's name: said the same way, whose it is unsaid
                said = 'not yours to use'
            self.step('big.bob@school.example')
            page = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Big', 'last': 'Bob', 'email': typed,
                                                          'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})
            self.assertContains(page, said, msg_prefix=repr(typed))
        self.assertContains(self.created(self.bob, password2='Garden-Lamp-72'), 'did not match')
        self.assertFalse(self.login_of(self.bob).has_usable_password())
        self.assertEqual(self.created(self.bob, email='bob@school.example').status_code, 302)        # their own, changed: they log in with it
        self.assertEqual(self.login_of(self.bob).username, 'bob@school.example')
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_an_address_renamed_or_given_to_another_meanwhile_ends_the_claim(self):
        with self.captureOnCommitCallbacks(execute=True):
            cal = Person.objects.create(first_name='Cal', last_name='Ruiz')       # cruiz@school.example
        self.turn_on()
        self.step('cruiz@school.example')
        with self.captureOnCommitCallbacks(execute=True):                         # (an admin corrects the address meanwhile)
            Person.objects.filter(pk=cal.pk).update(email='cal.ruiz@school.example')
            Person.objects.get(pk=cal.pk).save()
        said = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Mal', 'last': 'Lory', 'email': 'cal.ruiz@school.example',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})
        self.assertContains(said, 'Enter your email again')
        self.assertFalse(self.login_of(cal).has_usable_password())

    def test_a_login_with_an_admins_powers_is_not_created_by_its_address(self):
        self.turn_on()
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Tech', settings=True, map='edit'))
        self.assertContains(self.step('big.bob@school.example'), 'An account cannot be set up for big.bob@school.example')     # (as of one not in People)

    def test_nor_one_with_permissions_of_its_own_unless_new_accounts_wait_for_approval(self):
        # What an admin gave one login alone (Custom) goes to nobody who merely knows its address: only once an admin
        # has seen who set it up. A preset's are what any login set up there has.
        self.turn_on()
        account = Account.objects.get(person=self.bob)
        account.role = Role.objects.create(name='Tech', map='edit', inventory='edit')
        account.save()
        self.assertContains(self.step('big.bob@school.example'), 'An account cannot be set up for big.bob@school.example')     # (as of one not in People)
        self.created(self.bob)                          # (its second step, sent all the same)
        self.assertEqual((self.login_of(self.bob).has_usable_password(), '_auth_user_id' in self.client.session), (False, False))
        self.client.force_login(self.it)
        card = self.client.get(f'/people/{self.bob.pk}/').content.decode().split('id="login"')[1]
        self.assertIn('They cannot set up their account while it has Custom permissions, unless new accounts wait for approval.', card)
        self.assertIn('With Custom permissions, their login is set up on the login page only while new accounts wait for approval', card)
        self.client.logout()
        hosting.save({'email_approval': True})          # (an admin sees who set it up before it lets anyone in)
        self.assertRedirects(self.step('big.bob@school.example'), '/accounts/setup/', fetch_redirect_response=False)
        hosting.save({'email_approval': False})
        self.assertContains(self.client.post('/accounts/setup/', {'step': 'profile', 'first': '', 'last': '', 'email': 'big.bob@school.example', 'phone': '',
                                                                   'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'}), 'Enter your email again')     # (turned off meanwhile)
        self.assertFalse(self.login_of(self.bob).has_usable_password())
        for preset in ('guest', 'email'):
            Account.objects.filter(person=self.bob).update(role=Role.objects.get(key=preset))
            self.assertRedirects(self.step('big.bob@school.example'), '/accounts/setup/', fetch_redirect_response=False)
            self.client.get('/accounts/setup/?again')
        self.client.force_login(self.it)
        card = self.client.get(f'/people/{self.bob.pk}/').content.decode().split('id="login"')[1]
        self.assertIn('They can set up their account and log in.', card)
        self.assertNotIn('while it has Custom permissions', card)

    def test_nor_one_that_manages_a_buildings_files(self):
        self.turn_on()
        building = self.floor.building
        building.managers.add(self.bob)                 # (made a manager while that was allowed: Add a manager takes only those set up now)
        self.assertContains(self.step('big.bob@school.example'), 'An account cannot be set up for big.bob@school.example')     # (said alike)
        self.created(self.bob)                          # (its second step, sent all the same, is checked again)
        self.assertEqual((self.login_of(self.bob).has_usable_password(), '_auth_user_id' in self.client.session), (False, False))
        # Nor once someone who may change People gives a manager with no address one: the login made for it is no more theirs.
        sam = Person.objects.create(first_name='Sam', last_name='Rowe')
        building.managers.add(sam)
        _, clerk = self.role('Clerk', people='edit', people_email=True)
        self.client.force_login(clerk)
        with self.captureOnCommitCallbacks(execute=True):
            said = self.client.post('/people/', {f'p{sam.pk}-email': 'clerk.second@school.example'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(logins.claimable('clerk.second@school.example')[0], None)

    def test_accounts_set_up_cost_their_address_no_tries(self):
        self.turn_on()
        hosting.save({'throttle_tries': 3})
        for _ in range(14):                     # (one short of fifteen: five times a login's own, from one address)
            self.step('nobody@school.example')
        self.assertEqual(self.created(self.bob).status_code, 302)          # its two steps, and in
        self.client.logout()
        self.assertContains(self.step('nobody@school.example'), 'cannot be set up for')         # (the fifteenth: still let through)
        self.assertContains(self.step('nobody@school.example'), 'Too many attempts')

    def test_over_its_tries_a_claim_sends_no_photo(self):
        self.turn_on()
        hosting.save({'throttle_tries': 3})                         # (seventy-five accounts on their way from one address: Login.SETUPS)
        for _ in range(75):
            self.step('big.bob@school.example')
        self.assertContains(self.client.post('/accounts/setup/', {'step': 'profile', 'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-72'}), 'did not match')
        refused = self.client.post('/accounts/setup/', {'step': 'profile', 'filler': 'x' * (2 * 1024 * 1024)})
        self.assertEqual(refused.status_code, 429)                  # (turned away before the form is read)
        self.assertIn(b'Too many accounts are being set up', refused.content)

    def test_a_photo_is_counted_as_it_comes_even_one_the_csrf_check_turns_away(self):
        from django.test import Client
        from inventory.security import by_address
        self.turn_on()
        careful = Client(enforce_csrf_checks=True)
        careful.get('/accounts/setup/')
        careful.post('/accounts/setup/', {'step': 'email', 'email': 'big.bob@school.example', 'csrfmiddlewaretoken': careful.cookies[cookie('csrftoken')].value})
        before = by_address.get('setup-found:127.0.0.1', 0)
        self.assertEqual(careful.post('/accounts/setup/', {'step': 'profile', 'filler': 'x' * (2 * 1024 * 1024)}).status_code, 403)     # (no token)
        self.assertEqual(by_address.get('setup-found:127.0.0.1', 0), before + 1)

    def test_tries_given_back_never_go_below_none(self):
        from inventory.security import by_address
        self.turn_on()
        self.client.post('/accounts/setup/', {'step': 'email', 'email': 'big.bob@school.example'}, REMOTE_ADDR='10.0.0.1')
        self.assertEqual((by_address.get('setup:10.0.0.1', 0), by_address.get('setup-found:10.0.0.1', 0)), (0, 1))     # (an address taken is no wrong one)
        said = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Big', 'last': 'Bob', 'email': 'big.bob@school.example',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'}, REMOTE_ADDR='10.0.0.2')
        self.assertEqual(said.status_code, 302)
        self.assertEqual([by_address.get(f'{kind}:10.0.0.{at}', 0) for kind in ('setup', 'setup-found') for at in (1, 2)], [0, 0, 0, 0])

    def test_a_whole_staff_behind_one_address_all_get_through(self):
        # A staff meeting: seventy people behind one router, each typing their address before any has chosen a password.
        # (Counted with the wrong ones, the forty-first was told to wait ten minutes.)
        with self.captureOnCommitCallbacks(execute=True):
            staff = [Person.objects.create(first_name='Staff', last_name=f'Member{n}', email=f'staff{n}@school.example') for n in range(70)]
        self.turn_on()
        browsers = [self.client_class() for _ in staff]
        for browser, person in zip(browsers, staff):
            said = browser.post('/accounts/setup/', {'step': 'email', 'email': person.email}, REMOTE_ADDR='10.0.0.9')
            self.assertRedirects(said, '/accounts/setup/', fetch_redirect_response=False, msg_prefix=person.email)
        for browser, person in zip(browsers, staff):
            said = browser.post('/accounts/setup/', {'step': 'profile', 'first': '', 'last': '', 'email': person.email, 'phone': '',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'}, REMOTE_ADDR='10.0.0.9')
            self.assertEqual((said.status_code, '_auth_user_id' in browser.session), (302, True), person.email)
        self.assertEqual(sum(self.login_of(person).has_usable_password() for person in staff), 70)

    def test_past_what_one_address_may_have_on_its_way_it_is_busy_not_paused(self):
        from inventory.security import by_address
        with self.captureOnCommitCallbacks(execute=True):
            staff = [Person.objects.create(first_name='Staff', last_name=f'Member{n}', email=f'staff{n}@school.example') for n in range(76)]
        self.turn_on()
        hosting.save({'throttle_tries': 3})                         # (seventy-five on their way from one address: Login.SETUPS)
        browsers = [self.client_class() for _ in staff]
        for browser, person in zip(browsers[:75], staff):
            self.assertEqual(browser.post('/accounts/setup/', {'step': 'email', 'email': person.email}).status_code, 302)
        late = browsers[75].post('/accounts/setup/', {'step': 'email', 'email': staff[75].email})
        self.assertContains(late, 'Too many accounts are being set up from your network right now. Try again in a moment.')
        self.assertNotContains(late, 'minute')                      # (no pause to wait out: one set up makes room)
        self.assertEqual(by_address.get('setup:127.0.0.1', 0), 0)               # (and none of them a wrong one)
        # (An address nobody's is told it is busy, as a taken one is, and neither is counted: otherwise whose addresses
        # are which could be read off.)
        nobody = browsers[75].post('/accounts/setup/', {'step': 'email', 'email': 'nobody.here@school.example'})
        self.assertContains(nobody, 'Too many accounts are being set up from your network right now. Try again in a moment.')
        self.assertNotContains(nobody, 'cannot be set up')
        self.assertEqual((by_address.get('setup:127.0.0.1', 0), by_address.get('setup-found:127.0.0.1', 0)), (0, 75))
        said = browsers[0].post('/accounts/setup/', {'step': 'profile', 'first': '', 'last': '', 'email': staff[0].email, 'phone': '',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})
        self.assertEqual(said.status_code, 302)                     # (the last of them found can still be set up, and gives back its two steps)
        self.assertEqual(browsers[75].post('/accounts/setup/', {'step': 'email', 'email': staff[75].email}).status_code, 302)

    def test_an_address_out_of_wrong_tries_is_told_nothing_of_the_one_it_types(self):
        self.turn_on()
        hosting.save({'throttle_tries': 3})
        for _ in range(15):                     # (five times a login's own: Login.FROM_ONE_ADDRESS)
            self.assertContains(self.step('nobody@school.example'), 'cannot be set up for')
        for address in ('big.bob@school.example', 'nobody@school.example'):             # (one that could be taken, and one that could not: said alike)
            self.assertContains(self.step(address), 'Too many attempts. Wait 10 minutes and try again.')
        self.assertNotIn('setting-up', self.client.session)

    def test_set_up_at_its_own_address_with_six_characters_or_more(self):
        self.turn_on()
        self.assertEqual(self.client.get('/accounts/create/').status_code, 404)              # (set up there, and at no other address)
        self.assertContains(self.created(self.bob, password='abcde'), 'at least 6 characters')
        self.assertEqual(self.created(self.bob, password='abcdef').status_code, 302)          # (and nothing else is asked of it)

    def test_a_new_name_keeps_the_address_they_were_shown(self):
        cal = Person.objects.create(first_name='Cal', last_name='Ruis')            # cruis@: the default for the name as it was typed
        self.turn_on()
        self.created(cal, last='Ruiz')                                            # (the name corrected; the address left as shown)
        cal.refresh_from_db()
        self.assertEqual((cal.last_name, cal.email, self.login_of(cal).username), ('Ruiz', 'cruis@school.example', 'cruis@school.example'))

    def test_tries_are_counted_for_the_address_they_come_from(self):
        self.turn_on()
        hosting.save({'throttle_tries': 3})
        for _ in range(15):                     # (five times a login's own, from one address: Login.FROM_ONE_ADDRESS)
            self.step('nobody@school.example')
        self.assertContains(self.step('big.bob@school.example'), 'Too many attempts')

    def test_a_photo_off_a_phone_comes_in_and_nothing_else_large(self):
        from PIL import Image
        self.turn_on()
        out = io.BytesIO()
        Image.effect_noise((900, 900), 90).convert('RGB').save(out, 'PNG')         # (well over a form's worth, as a phone's is)
        large = out.getvalue()
        self.assertGreater(len(large), 1024 * 1024)
        anonymous = self.client.post('/accounts/setup/', {'step': 'profile', 'photo': io.BytesIO(large)})
        self.assertEqual(anonymous.status_code, 413)                            # nobody's yet: a form's worth, no more
        self.step('big.bob@school.example')
        photo = io.BytesIO(large)
        photo.name = 'me.png'
        said = self.client.post('/accounts/setup/', {'step': 'profile', 'first': 'Big', 'last': 'Bob', 'email': 'big.bob@school.example',
                                                      'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71', 'photo': photo})
        self.assertEqual(said.status_code, 302)
        self.bob.refresh_from_db()
        self.assertTrue(self.bob.photo.name.endswith('.webp'))
        self.assertEqual(self.client.get(f'/media/{self.bob.photo.name}').status_code, 200)        # their own: theirs to see


    def test_anyone_logged_in_changes_their_own_with_the_one_they_have(self):
        self.client.force_login(self.viewer)
        self.assertContains(self.client.get('/'), 'href="/accounts/password/"')         # from the account menu
        said = self.client.post('/accounts/password/', {'confirm-password': 'wrong', 'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})
        self.assertContains(said, 'Incorrect password')
        other = self.client_class()
        other.force_login(self.viewer)
        changed = self.client.post('/accounts/password/', {'confirm-password': 'x', 'password1': 'Garden-Lamp-71', 'password2': 'Garden-Lamp-71'})
        self.assertRedirects(changed, '/accounts/password/', fetch_redirect_response=False)
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.check_password('Garden-Lamp-71'))
        said = self.client.get('/accounts/password/')                     # (still in: this session goes on, and is told what happened)
        self.assertContains(said, '<p class="notice good" role="status">Your password was changed. Your other sessions were logged out.</p>', html=True)
        self.assertContains(said, 'href="/"')                             # the way back to where it starts: the map
        self.assertNotContains(said, 'name="password1"')
        again = self.client.get('/accounts/password/')                    # (said once: the page is the form again)
        self.assertNotContains(again, 'Your password was changed')
        self.assertContains(again, 'name="password1"')
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(other.get('/').status_code, 302)                 # (and the other session was logged out, as it says)
        self.client.force_login(access.set_guest(True))
        self.assertRedirects(self.client.get('/accounts/password/'), '/', fetch_redirect_response=False)       # a guest has none


class EmailRoleTests(LoginsBase):
    """What an email login is given, as it starts: the map, to look at, with only its access points and printers here
    (and phones); People, with email addresses and without phone numbers; the general files to download. No files of
    its own until an admin turns on My files; no inventory, on any page; nothing compromising."""

    def setUp(self):
        super().setUp()
        self.turn_on()
        self.bob_login = self.login_of(self.bob)
        self.client.force_login(self.bob_login)

    def test_the_map_shows_only_the_way_finding_types_and_nothing_compromising(self):
        floor = self.client.get(f'/api/floors/{self.floor.pk}/').json()
        self.assertEqual(sorted(d['name'] for d in floor['devices']), ['Bob iPad', 'Lab printer'])      # no switch
        self.assertEqual(sorted(t['name'] for t in floor['types']), ['Access Point', 'Printer'])
        printer = next(d for d in floor['devices'] if d['name'] == 'Lab printer')
        self.assertEqual((printer['ip'], printer['notes'], printer['person']), ('', '', None))
        self.assertEqual((floor['jacks'], floor['cables']), ([], []))
        told = self.client.get(f'/api/devices/{self.copier.pk}/').json()
        self.assertEqual((told['ip'], told['mac'], told['notes'], told['pages']), ('', '', '', []))
        self.assertEqual(self.client.get(f'/api/devices/{self.switch.pk}/').status_code, 404)
        self.assertEqual(sorted(o['note'] for r in floor['rooms'] for o in r['occupants']), ['', '5th grade'])       # (job titles: they have People)
        found = {r['name'] for r in self.client.get('/api/search/?q=lab').json()['results']}
        self.assertNotIn('Lab switch', found)
        self.assertIn('Lab printer', found)
        self.assertEqual([r['name'] for r in self.client.get('/api/search/?q=10.1.1').json()['results']], [])
        config = self.client.get('/').context['config']
        self.assertEqual((config['editor'], config['details'], config['wiring'], config['equipment']), (False, False, False, False))

    def test_people_but_no_inventory_settings_or_device_files_and_the_bar_says_who_they_are(self):
        for path, status in (('/inventory/', 403), ('/people/', 200), (f'/people/{self.bob.pk}/', 200), ('/settings/buildings/', 403), ('/settings/', 403),
                             ('/downloads/', 200), ('/downloads/models/', 404)):
            self.assertEqual(self.client.get(path).status_code, status, path)
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0142')
        Person.objects.filter(pk=self.garner.pk).update(phone='555-0177', email='garner@school.example')
        for path, address in (('/people/', 'garner@school.example'), ('/people/?view=cards', 'garner@school.example'), (f'/people/{self.garner.pk}/', 'garner@school.example'),
                              (f'/people/{self.bob.pk}/', 'big.bob@school.example')):          # the list, another's page and their own:
            page = self.client.get(path)
            self.assertContains(page, address)                                          # email addresses,
            for hidden in ('555-0177', 'Bob iPad', 'Equipment'):                        # no phone numbers, and nothing of the inventory
                self.assertNotContains(page, hidden)
            if path != f'/people/{self.bob.pk}/':
                self.assertNotContains(page, '555-0142')
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), '555-0142')        # (but their own, on their own page)
        self.assertEqual(self.client.get('/people/?q=ipad').context['found'], 0)
        self.assertEqual(self.client.get('/downloads/').context['page'].views, ['general'])           # (My files, only once an admin turns it on)
        Role.objects.filter(key='email').update(own_files=True)
        self.assertEqual(self.client.get('/downloads/').context['page'].views, ['mine', 'general'])
        bar = self.client.get('/').content.decode()
        self.assertIn('<b>Big</b>', bar)                        # by their first name in People, not their address
        self.assertNotIn('<small>', bar.split('class="menu who"')[1].split('</summary>')[0])        # (and no tag: that is for an admin)
        self.assertIn('>BB</span>', bar)
        self.assertNotIn('id="editmode"', bar)                  # nothing to change on the map
        access.forget(self.bob_login)
        self.assertTrue(downloads.manages(self.bob_login, access.own_place(self.bob_login)))

    def test_what_the_preset_says_is_what_they_get(self):
        Drop.objects.create(floor=self.floor, label='22-01', x=3, y=3)
        self.assertEqual((self.client.get(f'/api/floors/{self.floor.pk}/').json()['jacks'], self.client.get('/inventory/').status_code), ([], 403))
        Role.objects.filter(key='email').update(inventory='view', wiring=True, people_phone=True)
        self.assertEqual([j['label'] for j in self.client.get(f'/api/floors/{self.floor.pk}/').json()['jacks']], ['22-01'])
        self.assertEqual(self.client.get('/inventory/').status_code, 200)

    def test_given_permissions_of_their_own_they_have_them(self):
        permissions.give(self.bob_login, 'custom', {'inventory': 'view', 'all_types': True})
        self.assertEqual(self.client.get('/inventory/').status_code, 200)
        self.assertEqual(self.client.get(f'/api/devices/{self.switch.pk}/').status_code, 200)
        self.assertEqual((Role.objects.get(key='email').inventory, Role.objects.get(key='email').all_types), ('', False))      # (the preset as it was)


class ProfileTests(LoginsBase):
    """An email login's own page is its profile: open to it whatever else it may do, and with Edit on, its name,
    address, phone number and photo changed there, and nothing else; nobody else's page."""

    def setUp(self):
        super().setUp()
        self.turn_on()
        Role.objects.filter(key='email').update(people='')            # (not even People: their own page is theirs all the same)
        self.bob_login = self.login_of(self.bob)
        self.client.force_login(self.bob_login)
        self.client.cookies[cookie('editing')] = '1'

    def save(self, person, files=None, **fields):
        return self.client.post(f'/people/{person.pk}/', {**{f'p{person.pk}-{k}': v for k, v in fields.items()}, **(files or {})}, headers={'X-Requested-With': 'fetch'})

    def test_their_own_page_opens_with_edit_on_it_and_nobody_elses(self):
        page = self.client.get(f'/people/{self.bob.pk}/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="editmode"')
        for box in ('first', 'last', 'email', 'phone', 'photo'):
            self.assertContains(page, f'name="p{self.bob.pk}-{box}"')
        for box in ('role', 'notes', 'remove', 'merge', 'room'):                 # what People keeps, and deleting themselves
            self.assertNotContains(page, f'name="p{self.bob.pk}-{box}"')
        self.assertEqual(self.client.get(f'/people/{self.garner.pk}/').status_code, 403)
        self.assertEqual(self.client.get('/people/').status_code, 403)
        self.assertContains(self.client.get('/'), f'href="/people/{self.bob.pk}/"')          # My profile, in the account menu
        self.assertNotContains(self.client.get('/'), 'id="editmode"')                     # (the map: nothing of theirs to change)
        self.assertContains(self.client.get('/'), 'class="editctl idle"')                 # (its place kept, so nothing in the bar moves)

    def test_they_change_their_name_number_and_address_and_nothing_else(self):
        said = self.save(self.bob, first='Robert', phone='555-0199', role='Principal', notes='Moved', remove='on').json()
        self.assertTrue(said['ok'], said)
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.phone, self.bob.role, self.bob.notes), ('Robert', '555-0199', '5th grade', ''))
        self.assertIn('cannot be empty', self.save(self.bob, email='').json()['message'])
        with self.captureOnCommitCallbacks(execute=True):                         # (their login made, as their save goes through)
            Person.objects.create(first_name='Cal', last_name='Ruiz')             # cruiz@school.example: theirs by default
        self.assertIn('not yours to use', self.save(self.bob, email='cruiz@school.example').json()['message'])
        self.assertEqual(self.save(self.garner, first='Gar').status_code, 403)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.save(self.bob, email='robert@school.example').json()['ok'])
        self.assertEqual(self.login_of(self.bob).username, 'robert@school.example')            # their login, renamed with it
        self.assertEqual(self.client.get(f'/people/{self.bob.pk}/').status_code, 200)          # and they are still in
        self.assertEqual(self.log_in('robert@school.example', 'nothing').status_code, 200)

    def test_their_photo_off_a_phone_on_their_own_page_alone(self):
        from PIL import Image
        out = io.BytesIO()
        Image.effect_noise((900, 900), 90).convert('RGB').save(out, 'PNG')
        large = out.getvalue()
        photo = io.BytesIO(large)
        photo.name = 'me.png'
        self.assertTrue(self.save(self.bob, files={f'p{self.bob.pk}-photo': photo}).json()['ok'])
        self.bob.refresh_from_db()
        self.assertEqual(self.client.get(f'/media/{self.bob.photo.name}').status_code, 200)          # theirs: shown to them
        self.assertEqual(self.save(self.garner, files={f'p{self.garner.pk}-photo': io.BytesIO(large)}).status_code, 413)     # anyone else's: a form's worth

    def test_one_who_edits_people_changes_their_own_number_where_their_page_shows_it(self):
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Front office', people='edit', people_phone=False, people_email=False))
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), f'name="p{self.bob.pk}-phone"')
        self.assertTrue(self.save(self.bob, phone='555-0100').json()['ok'])
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.phone, '555-0100')
        self.assertNotContains(self.client.get(f'/people/{self.garner.pk}/'), f'name="p{self.garner.pk}-phone"')         # (nobody else's)

    def test_one_who_edits_people_takes_no_address_for_their_own_that_their_profile_would_refuse(self):
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Front office', people='edit', people_email=False))
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.create(first_name='Cal', last_name='Ruiz')
        for typed, said in (('cruiz@school.example', 'not yours to use'), ('', 'cannot be empty'), ('me@elsewhere.example', 'Use your @school.example')):
            answer = self.save(self.bob, email=typed).json()
            self.assertEqual((answer['ok'], said in answer.get('message', '')), (False, True), typed)
        self.assertEqual(self.login_of(self.bob).username, 'big.bob@school.example')

    def test_one_who_edits_people_saves_their_own_page_with_their_default_address_as_it_is(self):
        with self.captureOnCommitCallbacks(execute=True):
            cal = Person.objects.create(first_name='Cal', last_name='Ruiz')              # cruiz@school.example, by default: nothing typed
        Account.objects.filter(person=cal).update(role=Role.objects.create(name='Front office', people='edit', people_email=False))
        self.client.force_login(self.login_of(cal))
        self.client.cookies[cookie('editing')] = '1'
        said = self.save(cal, first='Cal', last='Ruiz', email='', phone='555-0102').json()          # (every box sent, the email box as shown: empty)
        self.assertTrue(said['ok'], said)
        cal.refresh_from_db()
        self.assertEqual((cal.phone, cal.email, self.login_of(cal).username), ('555-0102', '', 'cruiz@school.example'))
        Person.objects.filter(pk=self.garner.pk).update(email='g.arner@elsewhere.example')
        said = self.save(cal, merge=self.garner.pk).json()                       # (a merge takes no address for theirs they could not type)
        self.assertEqual((said['ok'], 'change the address you log in with' in said['message']), (False, True))
        self.assertTrue(Person.objects.filter(pk=self.garner.pk).exists())

    def test_their_files_are_added_with_edit_off_and_changed_with_it_on(self):
        Role.objects.filter(key='email').update(own_files=True)
        access.forget(self.bob_login)
        self.client.cookies[cookie('editing')] = '0'
        mine = paths.place_path('person', self.bob.pk, paths.Known())
        self.assertEqual(downloads.first_page(self.bob_login), mine)        # (Downloads opens on them)
        page = self.client.get(mine).content.decode()
        self.assertIn('Add files</summary>', page)                       # adding needs no Edit
        self.assertIn('data-track', page)
        self.assertNotIn('-remove"', page)
        doc = io.BytesIO(b'%PDF-1.4 sample')
        doc.name = 'plan.pdf'
        said = self.client.post(mine, {'new-file': doc}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(list(Download.objects.filter(person=self.bob).values_list('filename', flat=True)), ['plan.pdf'])
        self.assertNotIn('Add files</summary>', self.client.get('/downloads/').content.decode())      # (the general ones: only to download)

    def test_the_account_button_says_their_first_name_and_no_tag(self):
        summary = self.client.get('/').content.decode().split('class="menu who"')[1].split('</summary>')[0]
        self.assertIn('<b>Big</b>', summary)
        self.assertNotIn('<small>', summary)
        self.client.force_login(self.it)
        summary = self.client.get('/').content.decode().split('class="menu who"')[1].split('</summary>')[0]
        self.assertIn('<small>Admin</small>', summary)

    def test_downloads_is_my_files_and_edit_is_offered_there_alone(self):
        Role.objects.filter(key='email').update(own_files=True)
        page = self.client.get(paths.place_path('person', self.bob.pk, paths.Known()))
        self.assertContains(page, '<span>My files</span>')
        self.assertContains(page, 'id="editmode"')                            # their own files: theirs to change
        general = self.client.get('/downloads/')
        self.assertNotContains(general, 'id="editmode"')                      # the general ones: only to download
        self.assertContains(general, 'class="editctl idle"')
        self.client.force_login(self.it)
        self.assertContains(self.client.get('/downloads/'), '<span>Downloads</span>')


class GuestPeopleTests(LoginsBase):
    """Guests given People: names, job titles and rooms, and nothing more of anyone (their permissions as they start,
    with People turned on)."""

    def setUp(self):
        super().setUp()
        self.bob.phone = '555-0142'
        self.bob.notes = 'Allergic to cats'
        self.bob.save()
        Role.objects.filter(key='guest').update(people='view')
        self.client.force_login(access.set_guest(True))

    def test_the_list_and_a_page_say_who_and_where_and_nothing_else(self):
        page = self.client.get('/people/')
        self.assertEqual(page.status_code, 200)
        for hidden in ('big.bob@', '555-0142', 'Bob iPad', 'mailto:', 'Equipment'):
            self.assertNotContains(page, hidden)
        self.assertContains(page, '5th grade')
        self.assertEqual([key for key, _ in page.context['sorts']], ['last', 'first', 'role', 'building', 'room'])
        self.assertEqual(self.client.get('/people/?q=555').context['found'], 0)                    # nobody found by what they are not shown
        self.assertEqual(self.client.get('/people/?q=ipad').context['found'], 0)
        self.assertEqual(self.client.get('/people/?q=lab').context['found'], 2)                     # by their rooms, yes
        person = self.client.get(f'/people/{self.bob.pk}/')
        for hidden in ('big.bob@', '555-0142', 'Bob iPad', 'Allergic', 'Equipment'):
            self.assertNotContains(person, hidden)
        self.assertContains(person, 'Show on the map')
        self.assertEqual([r['type'] for r in self.client.get('/api/search/?q=big').json()['results'] if r['kind'] == 'person'], ['5th grade'])
        self.assertEqual([r for r in self.client.get('/api/search/?q=555-0142').json()['results'] if r['kind'] == 'person'], [])
        occupants = [o for r in self.client.get(f'/api/floors/{self.floor.pk}/').json()['rooms'] for o in r['occupants']]
        self.assertEqual({(o['email'], o['phone'], o['photo']) for o in occupants}, {('', '', '')})
        self.assertIn('5th grade', [o['note'] for o in occupants])

    def test_their_photos_go_with_people(self):
        from django.core.files.base import ContentFile
        self.bob.photo.save('bob.png', ContentFile(b'\x89PNG'), save=True)
        self.assertEqual(self.client.get(f'/media/{self.bob.photo.name}').status_code, 200)          # (People given them: their photos too)
        self.assertContains(self.client.get('/people/'), self.bob.photo.url)
        Role.objects.filter(key='guest').update(people='')
        self.assertEqual(self.client.get(f'/media/{self.bob.photo.name}').status_code, 404)


class OnlySomeTypesTests(LoginsBase):
    def test_a_login_shown_some_types_is_shown_no_other_anywhere(self):
        role, account = self.role('Help desk', map='view', inventory='view', device_files='view', details=True, all_types=False)
        role.types.set([self.printer])
        Download.objects.create(device=self.switch, filename='config.txt', file='config.txt', size=1)
        self.client.force_login(account)
        self.assertEqual([d['name'] for d in self.client.get(f'/api/floors/{self.floor.pk}/').json()['devices']], ['Lab printer'])
        self.assertEqual(self.client.get(f'/api/devices/{self.switch.pk}/').status_code, 404)
        self.assertEqual({r['name'] for r in self.client.get('/api/search/?q=lab').json()['results'] if r['kind'] == 'device'}, {'Lab printer'})
        self.assertNotContains(self.client.get('/inventory/?view=list'), 'Lab switch')
        self.assertEqual(self.client.get('/downloads/models/').context['found'], 0)
        self.assertTrue(access.sees_details(account))
        self.assertEqual(self.client.get(f'/api/devices/{self.copier.pk}/').json()['notes'], 'Toner in the closet')


class AdminSideTests(LoginsBase):
    def users(self, **fields):
        self.client.force_login(self.it)
        r = self.client.post('/settings/', fields, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def test_turning_them_on_takes_the_admins_password_and_makes_the_logins(self):
        self.assertIn('Enter your password', self.users(email_logins='on'))
        self.assertFalse(hosting.load()['email_logins'])
        self.assertIn('Email logins are on', self.users(email_logins='on', **{'confirm-password': 'x'}))
        self.assertTrue(Account.objects.filter(person=self.bob).exists())
        page = self.client.get('/settings/')
        self.assertEqual(page.context['emails']['can'], 1)                  # Big Bob; Garner has no first name, and no address
        self.assertNotIn('big.bob@school.example', [u.username for u in page.context['rows']])          # not among the local accounts
        self.assertIn('Email logins are off', self.users(email_logins='', **{'confirm-password': 'x'}))

    def test_a_persons_login_card_says_how_it_stands_and_changes_with_the_admins_password(self):
        self.turn_on()
        self.client.force_login(self.it)
        page = self.client.get(f'/people/{self.bob.pk}/')
        self.assertEqual((page.context['login']['address'], page.context['login']['stands']), ('big.bob@school.example', 'never'))
        self.assertNotContains(page, 'Reset password</button>')               # (nothing to reset until they set up their account)
        card = page.content.decode().split('id="login"')[1]
        self.assertEqual(re.findall(rf'name="login{self.bob.pk}-role" value="(\w+)"', card), ['email', 'guest', 'custom'])         # (an admin is a local account)
        self.assertIn('big.bob@school.example', page.content.decode().split('id="login"')[0].replace('<wbr>', ''))         # (their address is said once, with their facts in the panel:
        self.assertNotIn('What they log in with', card)                                                                   # the card says it again only where there is more to it, as for a login renamed)
        self.assertIn('needs a first and a last name', self.client.get(f'/people/{self.garner.pk}/').context['login']['why'])
        self.assertIn('no password to reset', self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()['message'])
        self.created(self.bob)                                  # (they set up their account, and forget its password)
        elsewhere = self.client_class()
        elsewhere.force_login(self.login_of(self.bob))
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), 'Reset password</button>')
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'wrong'}).json()
        self.assertEqual((said['ok'], 'Incorrect password' in said['message']), (False, True))
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()
        self.assertTrue(said['ok'])
        self.assertIn('Set up your account', said['message'])
        self.assertFalse(self.login_of(self.bob).has_usable_password())          # taken away: they set it up again
        self.assertEqual(elsewhere.get('/').status_code, 302)                   # and logged out
        self.assertEqual(self.client.get(f'/people/{self.bob.pk}/').context['login']['stands'], 'never')
        self.assertEqual(self.created(self.bob, password='Garden-Lamp-73').status_code, 302)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        fields = {f'login{self.bob.pk}-role': 'custom', f'login{self.bob.pk}-p-inventory': 'view', f'login{self.bob.pk}-active': ''}
        said = self.client.post(f'/people/{self.bob.pk}/', fields, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((said['ok'], said.get('password')), (False, True))
        said = self.client.post(f'/people/{self.bob.pk}/', {**fields, 'confirm-password': 'x'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        login = self.login_of(self.bob)
        own = Account.objects.get(person=self.bob).role
        self.assertEqual((own.key, own.inventory, own.people_email, login.is_active), (None, 'view', True, False))       # the preset's, and Inventory
        said = self.client.post(f'/people/{self.bob.pk}/', {f'login{self.bob.pk}-role': 'admin', 'confirm-password': 'x'}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertEqual((said['ok'], 'Choose one of the roles' in said['message'], login.is_staff), (False, True, False))
        self.assertEqual(self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()['ok'], False)      # turned off: nothing reset
        self.assertIsNone(logins.Backend().authenticate(None, username=login.username, password='Garden-Lamp-73'))

    def test_an_admin_deletes_someone_from_their_page_whatever_else_the_save_holds(self):
        self.turn_on()
        self.client.force_login(self.it)
        said = self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-remove': 'on', f'login{self.bob.pk}-active': '', 'confirm-password': 'x'},
                                headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        self.assertFalse(Person.objects.filter(pk=self.bob.pk).exists())

    def test_reset_password_is_not_for_a_login_with_an_admins_powers(self):
        self.turn_on()
        self.created(self.bob)
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Tech', settings=True))
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get(f'/people/{self.bob.pk}/')
        self.assertNotContains(page, 'Reset password</button>')
        self.assertContains(page, 'take Settings off their login first')
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()
        self.assertEqual((said['ok'], 'Take Settings off' in said['message']), (False, True))
        self.assertTrue(self.login_of(self.bob).has_usable_password())

    def test_nor_for_one_with_permissions_of_its_own_unless_new_accounts_wait_for_approval(self):
        self.turn_on()
        self.created(self.bob)
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Tech', map='edit'))
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get(f'/people/{self.bob.pk}/')
        self.assertNotContains(page, 'Reset password</button>')
        self.assertContains(page, 'To reset their password, turn on approval for new accounts or give them a preset first')
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()
        self.assertEqual((said['ok'], "Big Bob's login has Custom permissions: nobody can set it up again by its address alone." in said['message']), (False, True), said)
        self.assertTrue(self.login_of(self.bob).has_usable_password())
        hosting.save({'email_approval': True})          # (set up again, it waits for an admin: reset as any is)
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), 'Reset password</button>')
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()
        self.assertEqual((said['ok'], 'Their account then waits for approval again.' in said['message']), (True, True), said)
        self.assertFalse(self.login_of(self.bob).has_usable_password())

    def test_nor_for_one_that_manages_a_buildings_files(self):
        self.turn_on()
        building = self.floor.building
        building.managers.add(self.bob)                 # (made a manager before they set up their account, while that was allowed)
        self.client.force_login(self.it)
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), "While they manage a building's files, their login cannot be set up on the login page")
        login = self.login_of(self.bob)
        login.set_password('Garden-Lamp-71')
        login.save()
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get(f'/people/{self.bob.pk}/')
        self.assertNotContains(page, 'Reset password</button>')
        self.assertContains(page, 'take them off as a manager first')
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()
        self.assertEqual((said['ok'], f'Big Bob manages the files of {building.name}:' in said['message'], 'Take them off as a manager first' in said['message']),
                         (False, True, True), said)
        self.assertTrue(self.login_of(self.bob).has_usable_password())

    def test_only_an_admin_sees_a_login_or_makes_a_password(self):
        self.turn_on()
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        self.assertIsNone(self.client.get(f'/people/{self.bob.pk}/').context['login'])
        self.assertEqual(self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).status_code, 403)
        said = self.client.post(f'/people/{self.bob.pk}/', {f'login{self.bob.pk}-active': ''}, headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(self.login_of(self.bob).is_active, said)                 # (not theirs to change: nothing of it is read)


class GuardsTests(LoginsBase):
    """Guards of email logins and own files: who may delete someone with files, a login let go of for good, the name a
    file is said to be added by, the password a new email domain takes, and the people the guest is shown."""
    fetch = {'X-Requested-With': 'fetch'}

    def users(self, **fields):
        self.client.force_login(self.it)
        r = self.client.post('/settings/', fields, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def test_only_an_admin_deletes_or_merges_away_someone_with_files(self):
        self.staff_may(people='edit')
        Download.objects.create(person=self.garner, filename='e.pdf', file='e.pdf', size=1)
        self.client.force_login(self.viewer)
        said = self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-merge': str(self.garner.pk)}, headers=self.fetch).json()
        self.assertEqual((said['ok'], 'Only an admin can merge' in said['message']), (False, True))
        said = self.client.post('/people/', {f'p{self.garner.pk}-remove': 'on'}, headers=self.fetch).json()
        self.assertEqual((said['ok'], 'Only an admin can delete' in said['message']), (False, True))
        self.assertEqual((Person.objects.filter(pk=self.garner.pk).exists(), Download.objects.filter(person=self.garner).count()), (True, 1))
        self.assertTrue(self.client.post('/people/', {f'p{self.bob.pk}-role': 'Lead teacher'}, headers=self.fetch).json()['ok'])     # (the rest as ever)
        self.client.force_login(self.it)
        self.assertTrue(self.client.post(f'/people/{self.bob.pk}/', {f'p{self.bob.pk}-merge': str(self.garner.pk)}, headers=self.fetch).json()['ok'])
        self.assertEqual(Download.objects.get().person, self.bob)

    def test_a_login_let_go_of_is_logged_out_for_good(self):
        from django.test import Client
        self.turn_on()
        bob = self.login_of(self.bob)
        bob.set_password('x')
        bob.save()
        elsewhere = Client()
        elsewhere.force_login(bob)
        self.assertEqual(elsewhere.get('/').status_code, 200)
        self.assertIn('Email logins are off', self.users(email_logins='', **{'confirm-password': 'x'}))
        self.users(email_logins='on', **{'confirm-password': 'x'})
        self.assertEqual(elsewhere.get('/').status_code, 302)               # turned back on: the old session does not come back
        elsewhere.force_login(bob)
        self.client.post(f'/people/{self.bob.pk}/', {f'login{self.bob.pk}-active': '', 'confirm-password': 'x'}, headers=self.fetch)
        self.client.post(f'/people/{self.bob.pk}/', {f'login{self.bob.pk}-active': 'on', 'confirm-password': 'x'}, headers=self.fetch)
        self.assertEqual(elsewhere.get('/').status_code, 302)               # turned off and on again: the same
        get_user_model().objects.filter(pk=self.viewer.pk).update(is_active=True)
        elsewhere.force_login(self.viewer)
        self.users(**{f'user{self.viewer.pk}-active': '', 'confirm-password': 'x'})
        self.users(**{f'user{self.viewer.pk}-active': 'on', 'confirm-password': 'x'})
        self.assertEqual(elsewhere.get('/').status_code, 302)               # a local account disabled: likewise

    def test_a_file_added_by_an_email_login_says_their_name_not_their_address(self):
        self.turn_on()
        bob = self.login_of(self.bob)
        self.client.force_login(bob)
        from django.core.files.uploadedfile import SimpleUploadedFile
        Role.objects.filter(key='email').update(own_files=True)
        said = self.client.post(paths.place_path('person', self.bob.pk, paths.Known()), {'new-file': [SimpleUploadedFile('Plans.pdf', b'%PDF plans')]}, headers=self.fetch).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(Download.objects.get().added_by, 'Big Bob')

    def test_a_new_email_domain_takes_the_password_while_email_logins_are_on(self):
        Person.objects.create(first_name='Cal', last_name='Ruiz')
        self.turn_on()
        self.assertIn('Enter your password', self.users(email_domain='elsewhere.example'))
        self.assertEqual(hosting.load()['email_domain'], 'school.example')
        self.users(email_domain='elsewhere.example', **{'confirm-password': 'x'})
        self.assertTrue(Account.objects.filter(user__username='cruiz@elsewhere.example').exists())
        self.users(email_logins='', **{'confirm-password': 'x'})
        self.assertNotIn('Enter your password', self.users(email_domain='school.example'))       # off: the domain is only the default address

    def test_a_guest_is_shown_the_people_of_the_public_buildings(self):
        from inventory.models import Building, Floor, Room
        annex = Floor.objects.create(building=Building.objects.create(name='Annex', hidden=True))
        vault = Room.objects.create(floor=annex, number='9', name='Vault', points=[[0, 0], [5, 0], [5, 5], [0, 5]])
        pat = Person.objects.create(first_name='Pat', last_name='Kim', role='Registrar')
        pat.rooms.add(vault)
        Role.objects.filter(key='guest').update(people='view')
        self.client.force_login(access.set_guest(True))
        self.assertNotIn('Pat Kim', [r['person'].name for r in self.client.get('/people/?rows=all').context['rows']])
        self.assertEqual(self.client.get('/people/').context['stack']['head']['sub'], '2 people')
        self.assertEqual(self.client.get(f'/people/{pat.pk}/').status_code, 404)
        self.assertEqual([r for r in self.client.get('/api/search/?q=kim').json()['results'] if r['kind'] == 'person'], [])
        self.client.force_login(self.viewer)                                # any login but the guest: everyone
        self.assertEqual(self.client.get(f'/people/{pat.pk}/').status_code, 200)

    def test_model_files_follow_the_types_a_role_is_shown(self):
        from inventory.models import Product
        switch_model, printer_model = Product.objects.create(maker='Aruba', name='2930F', kind='Switch'), Product.objects.create(maker='HP', name='M402n', kind='Printer')
        Device.objects.filter(pk=self.switch.pk).update(product=switch_model)
        Device.objects.filter(pk=self.copier.pk).update(product=printer_model)
        for model in (switch_model, printer_model):
            Download.objects.create(product=model, filename=f'{model.name} firmware.bin', file='fw.bin', size=1)
        role, account = self.role('Help desk', map='view', device_files='view', all_types=False)
        role.types.set([self.printer])
        self.client.force_login(account)
        self.assertEqual([f.filename for f in self.client.get('/downloads/models/').context['rows']], ['M402n firmware.bin'])

    def test_an_address_no_login_can_have_is_said_so(self):
        self.bob.email = '~bob@school.example'
        self.bob.save()
        self.turn_on()
        self.assertFalse(Account.objects.filter(person=self.bob).exists())
        self.assertIn('cannot be a username', logins.state(self.bob)['why'])

    def test_a_login_parked_and_given_its_address_back_keeps_its_own_permissions(self):
        self.turn_on()
        permissions.give(self.login_of(self.bob), 'custom', {'inventory': 'view'})
        for email, first in (('', ''), ('big.bob@school.example', 'Big')):          # parked (no address of his own), then not
            with self.captureOnCommitCallbacks(execute=True):
                Person.objects.filter(pk=self.bob.pk).update(email=email, first_name=first)
                logins.sync()
        self.assertEqual((self.login_of(self.bob).username, Account.objects.get(person=self.bob).role.inventory), ('big.bob@school.example', 'view'))

    def test_an_account_let_go_of_frees_its_name_for_an_email_login(self):
        Person.objects.create(first_name='Cal', last_name='Ruiz')
        local = get_user_model().objects.create_user('cruiz@school.example', password='x')
        self.turn_on()
        self.assertFalse(Account.objects.filter(person__first_name='Cal').exists())
        self.users(**{f'user{local.pk}-remove': 'on', 'confirm-password': 'x'})
        self.assertEqual(Account.objects.get(person__first_name='Cal').user.username, 'cruiz@school.example')

    def test_an_email_login_sends_large_bodies_to_its_own_files_alone(self):
        from unittest import mock
        from django.test import RequestFactory
        from inventory.security import Limits
        self.turn_on()
        bob = self.login_of(self.bob)

        def answer(path, size=100 * 1024 ** 2):
            request = RequestFactory().post(path, CONTENT_LENGTH=str(size))
            request.user = bob
            with mock.patch('inventory.security.shutil.disk_usage', return_value=mock.Mock(free=10 * 1024 ** 3)):
                return Limits(lambda request: mock.Mock(status_code=200))(request).status_code
        mine = paths.place_path('person', self.bob.pk, paths.Known())
        self.assertEqual(answer(mine), 413)                 # (no files of its own: nothing to send)
        Role.objects.filter(key='email').update(own_files=True)
        access.forget(bob)
        self.assertEqual([answer(mine), answer('/accounts/password/'), answer(f'/people/{self.bob.pk}/')], [200, 413, 413])

    def test_a_login_parked_and_given_an_address_again_is_logged_out(self):
        from django.test import Client
        self.turn_on()
        bob = self.login_of(self.bob)
        elsewhere = Client()
        elsewhere.force_login(bob)
        self.assertEqual(elsewhere.get('/').status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.filter(pk=self.bob.pk).update(email='', first_name='')
            logins.sync()                                                   # parked: no address of his own
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.filter(pk=self.bob.pk).update(email='big.bob@school.example', first_name='Big')
            logins.sync()                                                   # and given it back
        self.assertEqual(self.login_of(self.bob).username, 'big.bob@school.example')
        self.assertEqual(elsewhere.get('/').status_code, 302)

    def test_a_session_made_as_its_login_is_let_go_of_ends_at_its_next_page(self):
        from django.test import Client
        self.turn_on()
        bob = self.login_of(self.bob)
        elsewhere = Client()
        elsewhere.force_login(bob)
        get_user_model().objects.filter(pk=bob.pk).update(is_active=False)       # (as if in the same moment as end_sessions ran)
        self.assertEqual(elsewhere.get('/').status_code, 302)
        get_user_model().objects.filter(pk=bob.pk).update(is_active=True)
        self.assertEqual(elsewhere.get('/').status_code, 302)                     # ended there, not merely kept out

    def test_an_address_too_long_for_a_login_gets_none(self):
        self.bob.email = 'b' * 140 + '@school.example'
        self.bob.save()
        self.turn_on()
        self.assertFalse(Account.objects.filter(person=self.bob).exists())
        self.assertIn('too long', logins.state(self.bob)['why'])

    def test_an_account_renamed_away_from_an_address_frees_it_and_none_takes_one_in_use(self):
        Person.objects.create(first_name='Cal', last_name='Ruiz')
        local = get_user_model().objects.create_user('cruiz@school.example', password='x')
        self.turn_on()
        self.users(**{f'user{local.pk}-username': 'cal-local', 'confirm-password': 'x'})
        self.assertEqual(Account.objects.get(person__first_name='Cal').user.username, 'cruiz@school.example')
        said = self.users(**{'newlogin-username': 'Big.Bob@school.example', 'newlogin-password1': 'Garden-Lamp-71', 'newlogin-password2': 'Garden-Lamp-71',
                             'confirm-password': 'x'})
        self.assertIn('is already taken', said)                               # (an email login's name is its own)

    def test_taking_someone_out_of_their_last_room_on_the_map_keeps_them_while_they_have_files(self):
        Download.objects.create(person=self.garner, filename='e.pdf', file='e.pdf', size=1)
        self.client.force_login(self.it)
        self.typed('rooms', self.room.id, {'occupants': ['Big Bob - 5th grade']})
        self.assertTrue(Person.objects.filter(pk=self.garner.pk).exists())
        self.assertEqual(self.garner.downloads.count(), 1)

    def test_a_models_files_are_for_a_role_shown_one_of_its_devices_wherever_they_are_asked_for(self):
        from inventory.models import Product
        switch_model = Product.objects.create(maker='Aruba', name='2930F', kind='Switch')
        Device.objects.filter(pk=self.switch.pk).update(product=switch_model)
        f = Download.objects.create(product=switch_model, filename='fw.bin', file='fw.bin', size=1)
        role, account = self.role('Help desk', map='view', inventory='view', device_files='edit', all_types=False)
        role.types.set([self.printer])
        self.client.force_login(account)
        self.assertEqual(self.client.get(paths.file_path(f, paths.Known())).status_code, 404)
        said = self.client.post('/downloads/models/', {f'f{f.pk}-remove': 'on'}, headers=self.fetch).json()
        self.assertEqual((said['ok'], Download.objects.filter(pk=f.pk).exists()), (False, True))
        self.assertIsNone(self.client.get(f'/inventory/models/{switch_model.pk}/').context['files'])
        from django.core.files.uploadedfile import SimpleUploadedFile
        said = self.client.post('/downloads/models/', {'new-file': [SimpleUploadedFile('x.bin', b'x')], 'new-for': 'model', 'new-model-id': switch_model.pk}, headers=self.fetch).json()
        self.assertEqual((said['ok'], 'cannot add files for' in said['message']), (False, True))

    def test_a_login_not_shown_details_is_not_told_who_added_a_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.it)
        self.client.post('/downloads/', {'new-file': [SimpleUploadedFile('setup.exe', b'MZ setup')], 'new-tag': 'Apps'}, headers=self.fetch)
        Role.objects.filter(key='guest').update(downloads='view')
        self.client.force_login(access.set_guest(True))
        page = self.client.get('/downloads/')
        self.assertContains(page, 'setup')
        self.assertNotContains(page, 'by <b>it</b>')          # (under the day, to a login shown details)
        self.client.force_login(self.viewer)
        self.assertContains(self.client.get('/downloads/'), 'by <b>it</b>')


class LoginsHoldTheirAddressesTests(LoginsBase):
    """An address an email login holds stays its person's, whoever is added or renamed after them and however it is
    typed in, through a map file put back, a new email domain, and email logins turned off and on again; nothing is
    written into anyone's record for it, so that a holder's address goes on following their own name. With no login
    holding it, an address two people would be given is neither's (people.shared)."""

    def setUp(self):
        super().setUp()
        self.anthony = Person.objects.create(first_name='Anthony', last_name='Aguilar')
        self.anthony.rooms.add(self.room)
        self.turn_on()
        self.his = self.login_of(self.anthony)

    def added(self, *names):
        """People added to the lab (names: first, last), in one save: their logins, for those who get one, made as it
        goes through. The last of them."""
        with self.captureOnCommitCallbacks(execute=True):
            for first, last in [names] if isinstance(names[0], str) else names:
                person = Person.objects.create(first_name=first, last_name=last)
                person.rooms.add(self.room)
        return person

    def address(self, person):
        """Someone's address as every page shows it, and their login's name (None: no login)."""
        person = Person.objects.get(pk=person.pk)
        login = Account.objects.filter(person=person).values_list('user__username', flat=True).first()
        return person.address(people.domain(), people.shared(people.domain())), login

    def users(self, **fields):
        self.client.force_login(self.it)
        return ' '.join(str(m) for m in self.client.post('/settings/', fields, follow=True).context['messages'])

    def his_login_stands(self, address='aaguilar@school.example'):
        """Anthony's login, the one it was, named by his address: not parked, nothing typed into his record."""
        user = get_user_model().objects.get(pk=self.his.pk)
        self.assertEqual((user.username, Person.objects.get(pk=self.anthony.pk).email), (address, ''))

    def test_an_address_a_login_holds_is_refused_wherever_it_is_typed(self):
        self.client.force_login(self.it)
        self.assertEqual(self.save(**{'new-first': 'Zed', 'new-last': 'Zero', 'new-email': 'aaguilar@school.example'}), 'That address is already in use: enter another for Zed Zero.')
        self.assertFalse(Person.objects.filter(last_name='Zero').exists())
        self.assertEqual(self.save(**{f'p{self.garner.pk}-email': 'AAguilar@school.example'}), 'That address is already in use: enter another for Garner.')           # (the list)
        page = self.client.post(f'/people/{self.garner.pk}/', {f'p{self.garner.pk}-email': 'aaguilar@school.example'}, follow=True)         # (a person's page)
        self.assertEqual(' '.join(str(m) for m in page.context['messages']), 'That address is already in use: enter another for Garner.')
        # By a login not shown him (the guest, given People: he is based in a hidden building), whose refusal says nothing of him.
        annex = Room.objects.create(floor=Floor.objects.create(building=Building.objects.create(name='Annex', hidden=True)), number='9', points=[[0, 0], [9, 0], [9, 9], [0, 9]])
        people.move(self.anthony, annex.floor.building)
        self.anthony.rooms.set([annex])
        Role.objects.filter(key='guest').update(people='edit', people_email=True, all_types=True)
        self.client.force_login(access.set_guest(True))
        page = self.client.post('/people/', {'new-first': 'Zed', 'new-last': 'Zero', 'new-email': 'aaguilar@school.example', 'new-building': self.floor.building_id, 'new-room': '22 – Lab'}, follow=True)
        self.assertEqual(' '.join(str(m) for m in page.context['messages']), 'That address is already in use: enter another for Zed Zero.')
        # And in a contact list imported: it is left out of the row.
        card = 'BEGIN:VCARD\r\nVERSION:3.0\r\nN:Zero;Zed;;;\r\nEMAIL:aaguilar@school.example\r\nX-GENESEEER-ROOM:22 – Lab (Northgate)\r\nEND:VCARD\r\n'
        upload = SimpleUploadedFile('c.vcf', card.encode())
        rows = self.client.post('/people/import/', {'file': upload}, follow=True).context['rows']
        self.assertEqual((rows[0].sets['email'], rows[0].notes[0]), ('', 'Email left out: the address is already in use here.'))
        self.his_login_stands()

    def test_someone_renamed_into_an_address_a_login_holds_has_none_and_it_stays_its_holders(self):
        joseph = self.added('Joseph', 'Ellis')
        self.client.force_login(self.it)
        said = self.save(**{f'p{joseph.pk}-first': 'Adam'})          # Joseph Ellis is Adam Ellis now ...
        self.assertEqual(self.address(joseph), ('aellis@school.example', 'aellis@school.example'))          # (his address follows his name, his login with it)
        said = self.save(**{f'p{joseph.pk}-last': 'Aguilar'})        # ... and Adam Aguilar, whose usual address Anthony's login holds
        self.assertIn('Adam Aguilar has no email address: the usual one (first initial and last name) is already in use. Enter one for them; their email login is off until then.', said)
        self.his_login_stands()
        self.assertEqual(self.address(joseph)[0], '')
        self.assertTrue(self.address(joseph)[1].startswith(logins.PARKED))
        self.save(**{f'p{joseph.pk}-first': 'Joseph', f'p{joseph.pk}-last': 'Ellis'})          # (named back: his own address, and his login, again)
        self.assertEqual(self.address(joseph), ('jellis@school.example', 'jellis@school.example'))

    def test_an_address_cleared_that_leaves_them_the_one_a_login_holds_is_said_so(self):
        with self.captureOnCommitCallbacks(execute=True):
            ann = Person.objects.create(first_name='Ann', last_name='Aguilar', email='ann@school.example')
            ann.rooms.add(self.room)
        self.client.force_login(self.it)
        said = self.save(**{f'p{ann.pk}-email': ''})          # (her usual address, aaguilar@, is Anthony's: his login holds it)
        self.assertIn('Ann Aguilar has no email address: the usual one (first initial and last name) is already in use. Enter one for them; their email login is off until then.', said)
        self.his_login_stands()

    def test_a_holders_address_follows_their_own_rename(self):
        amy = self.added('Amy', 'Aguilar')          # (added after him: aaguilar@ would be hers too)
        self.assertEqual((self.address(self.anthony), self.address(amy)), (('aaguilar@school.example', 'aaguilar@school.example'), ('', None)))
        self.client.force_login(self.it)
        self.save(**{f'p{self.anthony.pk}-last': 'Smithers'})
        self.his_login_stands('asmithers@school.example')
        self.assertEqual(self.address(amy), ('aaguilar@school.example', 'aaguilar@school.example'))         # (hers, now that it is nobody else's)

    def test_a_new_email_domain_moves_every_login_one_holding_a_shared_address_too(self):
        amy = self.added('Amy', 'Aguilar')
        self.users(email_domain='elsewhere.example', **{'confirm-password': 'x'})
        self.assertEqual(hosting.load()['email_domain'], 'elsewhere.example')
        self.his_login_stands('aaguilar@elsewhere.example')
        self.assertEqual((self.address(amy), self.address(self.bob)), (('', None), ('big.bob@school.example', 'big.bob@school.example')))

    def test_email_logins_turned_off_and_on_again_give_back_who_holds_what(self):
        amy = self.added('Amy', 'Aguilar')
        self.assertEqual((self.address(self.anthony)[0], self.address(amy)[0]), ('aaguilar@school.example', ''))
        self.users(email_logins='', **{'confirm-password': 'x'})
        self.assertEqual((self.address(self.anthony)[0], self.address(amy)[0]), ('', ''))         # (off, no login holds an address: two would be given it, it is neither's)
        self.his_login_stands()                                                                  # (his login, kept as it was while they are off)
        self.users(email_logins='on', **{'confirm-password': 'x'})
        self.assertEqual((self.address(self.anthony), self.address(amy)), (('aaguilar@school.example', 'aaguilar@school.example'), ('', None)))
        self.his_login_stands()

    def test_delete_then_a_map_file_replace_gives_back_what_was_there_in_any_order(self):
        self.added(('Cedric', 'Arkwright'), ('Charlotte', 'Arkwright'))          # (together: carkwright@ for both, so neither has it, nor a login)
        stands = lambda: sorted((p.name, p.email, *self.address(p)) for p in Person.objects.all())
        stood = stands()
        self.assertIn(('Cedric Arkwright', '', '', None), stood)                   # (carkwright@ for both, neither with a login: neither's)
        self.client.force_login(self.it)
        data = json.loads(self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content)
        for order in (data['people'], data['people'][::-1]):
            with self.captureOnCommitCallbacks(execute=True):
                Person.objects.filter(last_name='Arkwright').delete()
            said = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps({**data, 'people': order}).encode()), 'replace': 'on'}, follow=True)
            self.assertContains(said, 'Imported Northgate')
            self.assertEqual(stands(), stood)


class NoSaveLogsOutItsLoginTests(LoginsBase):
    """No save logs out the login making it: one renaming its own entry, wherever it renames it, keeps its address, as
    its profile does (logins.keep_address); one that would leave its own entry with no address, or delete it, is
    refused. And an address another person already has, typed in or a login's name, is refused whether email logins
    are on or off: typed in on People, or brought in by an import or a map file."""

    def setUp(self):
        super().setUp()
        self.tim = Person.objects.create(first_name='Tim', last_name='Bailey')
        self.joan = Person.objects.create(first_name='Joan', last_name='Ellis', role='Nurse')
        for person in (self.tim, self.joan):
            person.rooms.add(self.room)
        self.turn_on()                              # (logins: big.bob@, tbailey@ and jellis@school.example)
        self.joans = self.login_of(self.joan)

    def as_joan(self, **role):
        """Joan logged in, with her email login given these permissions."""
        Account.objects.filter(user=self.joans).update(role=Role.objects.create(key=None, name='', **role))
        self.client.force_login(self.joans)

    def said(self, page):
        return ' '.join(str(m) for m in page.context['messages'])

    def still_in(self, address='jellis@school.example'):
        """Joan's login, named as it was, and her session not ended: she is still logged in."""
        self.joans.refresh_from_db()
        self.assertEqual(self.joans.username, address)
        self.assertEqual(self.client.get('/people/').status_code, 200)

    def test_renaming_its_own_row_into_an_address_another_login_holds_it_stays_logged_in(self):
        self.as_joan(settings=True, people='edit')
        said = self.said(self.client.post('/people/', {f'p{self.joan.pk}-first': 'Tess', f'p{self.joan.pk}-last': 'Bailey'}, follow=True))
        self.assertIn('Your address stays jellis@school.example: you log in with it.', said)
        self.still_in()
        self.assertEqual((Person.objects.get(pk=self.joan.pk).email, self.login_of(self.tim).username), ('jellis@school.example', 'tbailey@school.example'))

    def test_so_too_on_its_own_page_and_by_an_import(self):
        self.as_joan(people='edit', people_email=True)
        self.client.post(f'/people/{self.joan.pk}/', {f'p{self.joan.pk}-first': 'Tess', f'p{self.joan.pk}-last': 'Bailey'}, follow=True)
        self.still_in()
        card = 'BEGIN:VCARD\r\nVERSION:3.0\r\nN:Bailey;Tina;;;\r\nEMAIL:jellis@school.example\r\nEND:VCARD\r\n'          # (her, found by her address, renamed again)
        page = self.client.post('/people/import/', {'file': SimpleUploadedFile('c.vcf', card.encode())}, follow=True)
        self.assertEqual(page.context['rows'][0].notes, ['Your own address stays as it is: you log in with it.'])
        take = [w.contact.n for w in page.context['rows'] if w.ticked]
        done = self.client.post('/people/import/', {'file': page.context['token'], 'seen': page.context['seen'], 'drawn': page.context['drawn'], 'take': take}, follow=True)
        self.assertIn('Saved. Imported c.vcf.', self.said(done))
        self.assertEqual(Person.objects.get(pk=self.joan.pk).name, 'Tina Bailey')
        self.still_in()

    def test_its_own_page_offers_no_delete_which_the_save_would_refuse(self):
        self.as_joan(people='edit', people_email=True)
        own, other = (self.client.get(f'/people/{pk}/').content.decode() for pk in (self.joan.pk, self.garner.pk))
        self.assertIn(f'name="p{self.joan.pk}-merge"', own)                 # (merging another entry into her own stays)
        self.assertNotIn(f'name="p{self.joan.pk}-remove"', own)            # (nothing is offered that cannot apply)
        self.assertNotIn('Merge or delete', own)
        self.assertIn(f'name="p{self.garner.pk}-remove"', other)
        self.assertIn('Merge or delete', other)

    def test_leaving_its_own_entry_without_an_address_or_deleting_it_is_refused(self):
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.filter(pk=self.joan.pk).update(email='joan@school.example', first_name='Tess', last_name='Bailey')
            logins.sync()
        self.as_joan(settings=True, people='edit', people_email=True)
        self.still_in('joan@school.example')
        refused = {
            'email cleared (her usual address is Tim\'s)': ({f'p{self.joan.pk}-email': ''},
                                                             'This would leave your own entry in People with no address to log in with, and log you out'),
            'deleted': ({f'p{self.joan.pk}-remove': '1'}, 'You cannot delete your own entry in People: it is the login you are using.'),
            'merged away': ({f'p{self.garner.pk}-merge': str(self.joan.pk)}, 'Merging your own entry into Garner would delete it, and the login you are using with it.'),
        }
        for what, (sent, why) in refused.items():
            self.assertIn(why, self.said(self.client.post('/people/', sent, follow=True)), what)
            self.still_in('joan@school.example')
        self.assertIn('which turning them off would log out', ' '.join(str(m) for m in self.client.post('/settings/', {'email_logins': ''}, follow=True).context['messages']))
        self.assertTrue(hosting.load()['email_logins'])
        self.still_in('joan@school.example')

    def test_its_own_entry_is_offered_no_delete_on_its_page_or_in_the_list(self):
        """What the save refuses is not offered: its own page has Merge alone, and its own row and card no Delete. Anyone
        else's have theirs."""
        self.as_joan(people='edit', people_email=True)
        own, other = (self.client.get(f'/people/{person.pk}/').content.decode() for person in (self.joan, self.garner))
        self.assertEqual((f'name="p{self.joan.pk}-remove"' in own, f'name="p{self.joan.pk}-merge"' in own, 'Merge or delete' in own, 'Your own entry has no Delete' in own), (False, True, False, True))
        self.assertEqual((f'name="p{self.garner.pk}-remove"' in other, 'Merge or delete' in other, 'Your own entry has no Delete' in other), (True, True, False))
        for view in ('', '?view=cards'):
            page = self.client.get(f'/people/{view}').content.decode()
            self.assertEqual((f'name="p{self.joan.pk}-remove"' in page, f'name="p{self.garner.pk}-remove"' in page, f'name="p{self.joan.pk}-last"' in page), (False, True, True), view)

    def test_an_address_another_person_already_has_is_refused_with_logins_on_or_off(self):
        get_user_model().objects.create_user('desk@school.example', password='x')            # (a local account named as an address)
        self.client.force_login(self.it)
        for on in (False, True):
            hosting.save({'email_logins': on})
            for first, address in (('Olga', 'TBailey@school.example'), ('Ann', 'Big.Bob@School.example'), ('Dee', 'desk@school.example')):
                said = self.said(self.client.post('/people/', {'new-first': first, 'new-last': 'Off', 'new-email': address}, follow=True))
                self.assertEqual(said, f'That address is already in use: enter another for {first} Off.', (on, address))
            self.assertEqual(self.said(self.client.post('/people/', {f'p{self.garner.pk}-email': 'jellis@SCHOOL.example'}, follow=True)),
                             'That address is already in use: enter another for Garner.')
        self.assertFalse(Person.objects.filter(last_name='Off').exists())
        common = people.shared('school.example')
        self.assertEqual(sorted(p.address('school.example', common) for p in Person.objects.all()),
                         ['', 'big.bob@school.example', 'jellis@school.example', 'tbailey@school.example'])         # (Garner has none; nobody has one twice)

    def test_a_map_file_brings_nobody_in_with_an_address_in_use_and_gives_back_their_own(self):
        self.client.force_login(self.it)
        data = json.loads(self.client.get(f'/mapfiles/{self.floor.building_id}/export/').content)
        strangers = [{'name': 'Olga Off', 'first': 'Olga', 'last': 'Off', 'email': 'TBAILEY@school.example'},          # (Tim's login's name)
                     {'name': 'Ann Other', 'first': 'Ann', 'last': 'Other', 'email': 'big.bob@school.example'}]        # (Big Bob's, typed in)
        said = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps({**data, 'people': data['people'] + strangers}).encode()), 'replace': 'on'}, follow=True).content.decode()
        self.assertIn('Imported Northgate', said)
        for name in ('Olga Off', 'Ann Other'):
            self.assertIn(f'{name} was brought in without their email address: it is already in use here.', said)
        self.assertNotIn('Tim Bailey', said)
        self.assertEqual(list(Person.objects.filter(last_name__in=['Off', 'Other']).values_list('email', flat=True)), ['', ''])
        # Those here were found by name, and left as they are: their own addresses, and their logins.
        self.assertEqual((Person.objects.get(pk=self.bob.pk).email, self.login_of(self.tim).username), ('big.bob@school.example', 'tbailey@school.example'))
        # Big Bob deleted (his login with him), then his building put back: he comes back with his own address.
        Person.objects.filter(last_name__in=['Off', 'Other']).delete()
        with self.captureOnCommitCallbacks(execute=True):
            self.bob.delete()
        said = self.client.post('/mapfiles/', {'file': SimpleUploadedFile('n.json', json.dumps(data).encode()), 'replace': 'on'}, follow=True).content.decode()
        self.assertNotIn('already in use', said)
        self.assertEqual(Person.objects.get(last_name='Bob').email, 'big.bob@school.example')

    def test_a_settings_save_that_would_park_its_own_login_is_refused(self):
        self.joans.set_password('x')
        self.joans.save()
        self.as_joan(settings=True, people='edit', people_email=True)
        get_user_model().objects.create_user('jellis@new.example', password='x')          # (a local account, named as her address would be there)
        settings = lambda **fields: self.said(self.client.post('/settings/', {**fields, 'confirm-password': 'x'}, follow=True))
        refused = 'You are logged in with an email login, which this would leave with no address to log in with, and log out. Do it from a local account, or as another admin.'
        for domain in ('', 'new.example'):
            self.assertEqual(settings(email_domain=domain), refused, domain)
            self.assertEqual(hosting.load()['email_domain'], 'school.example')
            self.still_in()
        self.assertIn('You now log in with jellis@elsewhere.example.', settings(email_domain='elsewhere.example'))         # (a domain her address is at, as before)
        self.still_in('jellis@elsewhere.example')

    def test_what_is_no_email_address_is_said_so_whatever_exists_of_that_name(self):
        for name in ('pio3', 'desk@school.example'):
            get_user_model().objects.create_user(name, password='x')
        _, clerk = self.role('Clerk', people='edit', people_email=True, hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        for typed in ('it', 'IT', 'pio3', 'nosuchuser', f'~{self.joan.pk}'):            # (accounts, one that is not, a parked login's name)
            self.assertEqual(self.said(self.client.post('/people/', {f'p{self.garner.pk}-email': typed}, follow=True)), 'Enter a valid email address.', typed)
            self.assertEqual(self.said(self.client.post('/people/', {'new-first': 'Ann', 'new-last': 'Probe', 'new-email': typed}, follow=True)), 'Enter a valid email address.', typed)
        self.assertEqual(self.said(self.client.post('/people/', {'new-first': 'Ann', 'new-last': 'Probe', 'new-email': 'desk@school.example'}, follow=True)),
                         'That address is already in use: enter another for Ann Probe.')            # (an account named as an address: in use, by the rule)

    def test_a_login_taking_itself_out_of_its_last_room_on_the_map_stays_logged_in(self):
        self.as_joan(people='edit', map='edit', all_types=True)
        r = self.typed('rooms', self.room.id, {'occupants': [{'id': self.bob.pk}, {'id': self.garner.pk}, {'id': self.tim.pk}]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(list(Person.objects.get(pk=self.joan.pk).rooms.all()), [])            # (out of the room, and still in People: she has an address)
        self.still_in()
