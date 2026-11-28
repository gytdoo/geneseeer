"""New accounts that wait for an admin's approval (inventory/logins.py: hold, approve, deny): on as a copy starts, and
turned on or off with the admin's password. While it is on, an account set up on the login page lets nobody in, and
what its person entered is held out of People, until an admin approves it (into People, and in) or denies it
(discarded, the password taken away, the address free to be set up again). Nothing tells anyone who does not know its
password that an address waits. Enforced on the server."""
import re

from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.utils import timezone

from config import hosting
from inventory import logins, paths
from inventory.models import Account, Download, Person, Role

from .base import cookie, picture
from .test_logins import LoginsBase


class ApprovalBase(LoginsBase):
    fetch = {'X-Requested-With': 'fetch'}

    def setUp(self):
        super().setUp()
        self.turn_on()
        hosting.save({'email_approval': True})

    def users(self, **fields):
        self.client.force_login(self.it)
        r = self.client.post('/settings/users/', fields, follow=True)
        return ' '.join(str(m) for m in r.context['messages'])

    def account_of(self, person):
        return Account.objects.select_related('user').get(person=person)

    def decide(self, password='x', **fields):
        """Approve or Deny as an admin's dialog sends it: approve=<tokens>, deny=<token> (logins.token: an account as the
        page drew it). What it answered."""
        self.client.force_login(self.it)
        with self.captureOnCommitCallbacks(execute=True):           # (their login renamed, and a photo let go of, as it goes through)
            return self.client.post('/settings/users/approvals/', {**fields, **({'confirm-password': password} if password else {})}, headers=self.fetch).json()

    def token(self, person):
        """What a page drawn now sends to approve or deny their account."""
        return logins.token(self.account_of(person))

    def approve_all(self):
        """What Approve all sends, as Settings → Users draws it now ('' where there is no such button)."""
        self.client.force_login(self.it)
        found = re.search(r'name="approve" value="([^"]*)" class="primary"', self.client.get('/settings/users/').content.decode())
        return found.group(1) if found else ''

    def waits(self, person, **changed):
        """Their account set up as they would on the login page, with what is changed here: it waits."""
        said = self.created(person, **changed)
        self.assertRedirects(said, '/accounts/setup/', fetch_redirect_response=False)
        return self.account_of(person)


class SwitchTests(ApprovalBase):
    def test_on_as_a_copy_starts_with_nothing_else_on(self):
        """As a copy starts, with nothing saved: new accounts wait for approval, and email logins are off, so nobody can
        set one up yet. The login page offers none and says nothing of approval; Settings → Users says how each stands."""
        self.assertEqual((hosting.FIELDS['email_approval'][0], hosting.FIELDS['email_logins'][0]), (True, False))
        hosting.file().unlink()
        self.assertEqual((hosting.load()['email_approval'], hosting.load()['email_logins'], logins.approval(), logins.on()), (True, False, True, False))
        self.assertEqual(logins.claimable('big.bob@school.example'), (None, 'Accounts cannot be set up here. Ask your IT staff.'))
        self.client.logout()
        page = self.client.get('/accounts/login/').content.decode()
        self.assertNotIn('Set up your account', page)
        self.assertNotIn('approves it', page)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = ''
        users = self.client.get('/settings/users/').content.decode()
        self.assertIn('<span class="tag off">Disabled</span>', users.split('<tr class="under" id="permsemail"')[0].rsplit('<tr', 1)[1])        # (the Email logins row)
        self.assertIn('<span class="permflag on">', users.split('id="permsemail"')[1])
        self.assertIn('New accounts wait for approval</span><span class="sr">: yes</span>', users)

    def test_turned_on_or_off_with_the_admins_password(self):
        hosting.save({'email_approval': False})
        self.assertFalse(hosting.load()['email_approval'])
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        page = self.client.get('/settings/users/').content.decode()
        self.assertIn('name="email_approval"', page.split('id="permsemail"')[1])           # (in the Email logins row's window)
        self.assertIn('Enter your password', self.users(email_approval='on'))
        self.assertFalse(hosting.load()['email_approval'])
        self.assertIn('New accounts wait for approval', self.users(email_approval='on', **{'confirm-password': 'x'}))
        self.assertTrue(hosting.load()['email_approval'])
        self.assertIn('New accounts no longer wait for approval', self.users(email_approval='', **{'confirm-password': 'x'}))
        self.assertFalse(hosting.load()['email_approval'])

    def test_off_an_account_set_up_logs_in_as_ever(self):
        hosting.save({'email_approval': False})
        self.client.logout()
        self.assertNotContains(self.client.get('/accounts/login/'), 'approves it')
        self.assertRedirects(self.created(self.bob, first='Robert'), '/', fetch_redirect_response=False)
        self.assertIn('_auth_user_id', self.client.session)
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.first_name, 'Robert')
        self.assertIsNone(self.account_of(self.bob).waiting)


class SettingUpTests(ApprovalBase):
    def test_set_up_it_waits_logs_nobody_in_and_people_is_as_it_was(self):
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0142')
        self.client.logout()
        self.assertContains(self.client.get('/accounts/login/'), 'Set up your account with your email address. Your IT staff then approves it.')
        self.client.post('/accounts/setup/', {'step': 'email', 'email': 'big.bob@school.example'})
        self.assertContains(self.client.get('/accounts/setup/'), 'leave a box empty to keep what your IT staff entered. You can log in once your IT staff approves it.')        # (said before, too)
        with self.assertLogs('geneseeer.login', 'INFO') as logged:
            account = self.waits(self.bob, first='Robert', phone='555-0143')
        self.assertIn('big.bob@school.example set up their account, from 127.0.0.1, waiting for approval', logged.output[-1])
        self.assertNotIn('_auth_user_id', self.client.session)
        page = self.client.get('/accounts/setup/')
        self.assertContains(page, 'Your account is set up and waiting for approval.')
        self.assertContains(page, 'You can log in once your IT staff approves it.')
        self.assertContains(page, 'Then log in with <b>big.bob<wbr>@school.example</b> and the password you chose.')
        self.assertNotContains(self.client.get('/accounts/setup/'), 'waiting for approval')          # (said once: the first step again)
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.phone), ('Big', '555-0142'))           # nothing reaches People yet
        self.assertEqual(account.held, {'first': 'Robert', 'phone': '555-0143'})
        self.assertTrue(account.user.has_usable_password())
        self.assertEqual((account.waiting_from, account.waiting is not None), ('127.0.0.1', True))
        self.assertEqual(self.client.get('/').status_code, 302)

    def test_a_second_try_at_the_address_is_told_what_one_set_up_is(self):
        self.waits(self.bob)
        said = self.client.post('/accounts/setup/', {'step': 'email', 'email': 'big.bob@school.example'})
        self.assertContains(said, 'big.bob@school.example is already set up. Log in with it, or ask your IT staff to reset its password.')

    def test_already_set_up_says_it_may_be_waiting_alike_for_every_address(self):
        cal = Person.objects.create(first_name='Cal', last_name='Ruiz')           # cruiz@school.example
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        hosting.save({'email_approval': False})
        self.created(cal)                                   # (set up, and let in: approval was off)
        hosting.save({'email_approval': True})
        self.waits(self.bob)                                # (set up, and waiting)

        def told(address):
            said = self.client.post('/accounts/setup/', {'step': 'email', 'email': address}).content.decode()
            return re.search(r'role="alert">([^<]*)<', said).group(1).replace(address, 'X')
        waiting, set_up = told('big.bob@school.example'), told('cruiz@school.example')
        self.assertEqual(waiting, set_up)                   # (nothing tells anyone which waits)
        self.assertEqual(waiting, 'X is already set up. Log in with it, or ask your IT staff to reset its password. '
                                  'If you just set it up, it may be waiting for approval: log in to see.')
        hosting.save({'email_approval': False})
        self.assertEqual(told('cruiz@school.example'), 'X is already set up. Log in with it, or ask your IT staff to reset its password.')

    def test_the_address_they_chose_is_said_and_held_and_their_login_keeps_its_own(self):
        account = self.waits(self.bob, email='bob@school.example')
        self.assertContains(self.client.get('/accounts/setup/'), 'Then log in with <b>bob<wbr>@school.example</b>')
        self.assertEqual((account.user.username, account.held), ('big.bob@school.example', {'email': 'bob@school.example'}))
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.email, 'big.bob@school.example')

    def test_a_photo_is_held_where_peoples_are_and_shown_to_the_admins_alone(self):
        account = self.waits(self.bob, photo=picture('me.png'))
        held = account.held_photo.name
        self.assertTrue(held.startswith('people/') and held.endswith('.webp'), held)
        self.assertTrue(default_storage.exists(held))
        self.bob.refresh_from_db()
        self.assertFalse(self.bob.photo)
        self.assertEqual(self.client.get(f'/media/{held}').status_code, 302)                     # (nobody logged in: asked to log in)
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(f'/media/{held}').status_code, 404)                     # People, but not Settings
        self.client.force_login(self.it)
        self.assertEqual(self.client.get(f'/media/{held}').status_code, 200)
        page = self.client.get('/settings/users/').content.decode()
        self.assertIn(f'src="/media/{held}"', page.split('id="waiting"')[1])

    def test_empty_boxes_hold_nothing_and_the_photo_people_has_stays(self):
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.get(pk=self.bob.pk).photo.save('bob.png', picture('bob.png'))
        Person.objects.filter(pk=self.bob.pk).update(phone='555-0142')
        self.bob.refresh_from_db()
        had = self.bob.photo.name
        account = self.waits(self.bob)
        self.assertEqual((account.held, account.held_photo.name), ({}, ''))
        self.assertEqual(self.decide(approve=self.token(self.bob))['ok'], True)
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.last_name, self.bob.phone, self.bob.photo.name), ('Big', 'Bob', '555-0142', had))
        self.assertTrue(default_storage.exists(had))

    def test_what_is_entered_is_checked_as_ever_and_a_refused_step_holds_nothing(self):
        self.assertContains(self.created(self.bob, first='x' * 61), 'at most 60 characters')
        self.assertContains(self.created(self.bob, email='bob@elsewhere.example'), 'Use your @school.example address')
        account = self.account_of(self.bob)
        self.assertEqual((account.waiting, account.held, account.user.has_usable_password()), (None, {}, False))

    def test_the_throttles_are_as_ever(self):
        hosting.save({'throttle_tries': 3})
        self.client.logout()
        for _ in range(14):                     # (one short of fifteen: five times a login's own, from one address)
            self.client.post('/accounts/setup/', {'step': 'email', 'email': 'nobody@school.example'})
        self.waits(self.bob)                    # its two steps, given back
        self.assertContains(self.client.post('/accounts/setup/', {'step': 'email', 'email': 'nobody@school.example'}), 'cannot be set up for')
        self.assertContains(self.client.post('/accounts/setup/', {'step': 'email', 'email': 'nobody@school.example'}), 'Too many attempts')


class LoggingInTests(ApprovalBase):
    def test_the_right_password_is_told_it_waits_and_no_session_is_made(self):
        self.waits(self.bob)
        with self.assertLogs('geneseeer.login', 'INFO') as logged:
            said = self.log_in('big.bob@school.example', 'Garden-Lamp-71')
        self.assertContains(said, 'Your account is waiting for approval by your IT staff.')
        self.assertNotContains(said, 'Incorrect username or password')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertIn('Not let in: "big.bob@school.example" is waiting for approval, from 127.0.0.1', logged.output[-1])
        self.assertContains(self.log_in('BIG.BOB@school.example', 'Garden-Lamp-71'), 'waiting for approval')          # (however it is capitalized)

    def test_the_right_password_costs_no_try_and_a_staff_behind_one_router_keeps_its_logins(self):
        hosting.save({'throttle_tries': 3})                 # (one address may get 15 wrong, all names together: Login.FROM_ONE_ADDRESS)
        with self.captureOnCommitCallbacks(execute=True):           # (their logins made, as the saves go through)
            for n in range(20):
                Person.objects.create(first_name='Pat', last_name=f'Teacher {n}', email=f'pat{n}@school.example')
        waiting = Account.objects.filter(person__email__startswith='pat').select_related('user')
        self.assertEqual(waiting.count(), 20)
        for account in waiting:                             # (each set up, and waiting)
            account.user.set_password('Garden-Lamp-71')
            account.user.save()
            account.waiting = timezone.now()
            account.save()
        for n in range(20):
            for _ in range(2):                              # (each looks twice whether theirs is approved yet, all from one address)
                self.assertContains(self.log_in(f'pat{n}@school.example', 'Garden-Lamp-71'), 'Your account is waiting for approval')
        self.assertContains(self.log_in('pat0@school.example', 'Garden-Lamp-71'), 'Your account is waiting for approval')         # (no pause for theirs)
        self.assertEqual(self.log_in('it', 'x').status_code, 302)          # (and that address's logins work as ever)

    def test_the_right_password_sent_over_and_over_is_paused_and_crowds_no_failed_login_out_of_the_log(self):
        from unittest import mock
        from django.test import Client
        hosting.save({'throttle_tries': 3})
        self.waits(self.bob)
        here = Client(REMOTE_ADDR='198.51.100.4')
        said = [here.post('/accounts/login/', {'username': 'big.bob@school.example', 'password': 'Garden-Lamp-71'}).content.decode() for _ in range(5)]
        self.assertEqual(['Your account is waiting for approval' in one for one in said], [True, True, True, False, False])
        self.assertIn('Too many failed attempts', said[-1])          # (sent over and over: paused, for that login, as wrong ones are)
        self.assertEqual(here.post('/accounts/login/', {'username': 'it', 'password': 'x'}).status_code, 302)          # (that address works as ever)
        with mock.patch('inventory.security.time') as clock, self.assertLogs('geneseeer.login', 'INFO') as logged:
            clock.time.return_value = 1_700_000_000.0               # (all in one minute, whatever the clock does meanwhile)
            for n in range(65):                                     # (from as many addresses: none paused)
                Client(REMOTE_ADDR=f'198.51.100.{100 + n}').post('/accounts/login/', {'username': 'big.bob@school.example', 'password': 'Garden-Lamp-71'})
            Client(REMOTE_ADDR='203.0.113.9').post('/accounts/login/', {'username': 'it', 'password': 'guess'})
        self.assertEqual(sum('Not let in' in line for line in logged.output), 60)          # (an allowance of its own...)
        self.assertTrue(any('Wrong password for "it" from 203.0.113.9' in line for line in logged.output))          # (...which crowds no failed login out)

    def test_a_wrong_password_is_answered_as_any_and_counted(self):
        self.waits(self.bob)
        said = self.log_in('big.bob@school.example', 'wrong-password')
        self.assertContains(said, 'Incorrect username or password.')
        self.assertNotContains(said, 'waiting')
        hosting.save({'throttle_tries': 3})
        for _ in range(3):
            self.log_in('big.bob@school.example', 'wrong-password')
        self.assertContains(self.log_in('big.bob@school.example', 'Garden-Lamp-71'), 'Too many failed attempts')        # (counted as any: the password is not even looked at)

    def test_a_waiting_login_reaches_nothing(self):
        account = self.waits(self.bob)
        self.assertIsNone(logins.Backend().authenticate(None, username='big.bob@school.example', password='Garden-Lamp-71'))
        self.client.force_login(account.user)               # (a session, made however it was: let go of at once)
        self.assertRedirects(self.client.get('/'), '/accounts/login/?next=/')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.client.force_login(account.user)
        self.assertEqual(self.client.get('/api/search/?q=lab').status_code, 401)
        self.client.force_login(account.user)
        self.assertEqual(self.client.get(f'/people/{self.bob.pk}/').status_code, 302)
        file = Download.objects.create(filename='plan.pdf', file='plan.pdf', size=3, access='signed')          # (a file for those signed in)
        self.client.force_login(account.user)
        taken = self.client.get(paths.file_path(file, paths.Known()))
        self.assertEqual((taken.status_code, taken['Location'].startswith('/accounts/login/')), (302, True))


class ApproveTests(ApprovalBase):
    def test_approve_writes_what_they_entered_into_people_and_lets_them_in(self):
        account = self.waits(self.bob, first='Robert', phone='555-0143', email='bob@school.example', photo=picture('me.png'))
        held = account.held_photo.name
        with self.assertLogs('geneseeer.change', 'INFO') as logged:
            said = self.decide(approve=self.token(self.bob))
        self.assertEqual((said['ok'], said['title']), (True, 'Approved'), said)
        self.assertIn('Robert Bob can log in now, with bob@school.example.', said['message'])
        self.assertIn('it approved the account of big.bob@school.example (Robert Bob), now bob@school.example', '\n'.join(logged.output))
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.phone, self.bob.email, self.bob.photo.name), ('Robert', '555-0143', 'bob@school.example', held))
        account = self.account_of(self.bob)
        self.assertEqual((account.waiting, account.held, account.held_photo.name, account.user.username), (None, {}, '', 'bob@school.example'))
        self.assertTrue(default_storage.exists(held))
        self.assertEqual(self.log_in('bob@school.example', 'Garden-Lamp-71').status_code, 302)
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_approve_all_where_more_than_one_waits(self):
        cal = Person.objects.create(first_name='Cal', last_name='Ruiz')           # cruiz@school.example
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        one = self.waits(self.bob, first='Robert')
        self.client.force_login(self.it)
        self.assertNotContains(self.client.get('/settings/users/'), 'Approve all')          # (one: its own Approve)
        two = self.waits(cal)
        self.client.force_login(self.it)
        page = self.client.get('/settings/users/')
        self.assertContains(page, 'Approve all</button>')
        self.assertEqual([w.pk for w in page.context['waiting']], [one.pk, two.pk])           # (the longest waiting first)
        said = self.decide(approve=self.approve_all())
        self.assertEqual((said['ok'], said['message']), (True, '2 accounts approved: they can log in now.'), said)
        self.assertFalse(Account.objects.exclude(waiting=None).exists())
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.first_name, 'Robert')
        self.assertNotContains(self.client.get('/settings/users/'), 'id="waiting"')            # (the list goes once nobody waits)

    def test_approve_all_approves_exactly_those_the_page_drew(self):
        cal = Person.objects.create(first_name='Cal', last_name='Ruiz')           # cruiz@school.example
        dee = Person.objects.create(first_name='Dee', last_name='Lund')           # dlund@school.example
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        self.waits(self.bob)
        self.waits(cal)
        sent = self.approve_all()                           # (the list drawn: Big Bob and Cal Ruiz)
        self.waits(dee)                                     # (she sets up hers while the admin reads it)
        said = self.decide(approve=sent)
        self.assertEqual((said['ok'], said['message']), (True, '2 accounts approved: they can log in now.'), said)
        self.assertEqual((self.account_of(self.bob).waiting, self.account_of(cal).waiting), (None, None))
        self.assertIsNotNone(self.account_of(dee).waiting)          # (never seen: she waits, for the admin to see)
        self.client.force_login(self.it)
        self.assertEqual([w.person for w in self.client.get('/settings/users/').context['waiting']], [dee])

    def test_no_press_acts_on_a_request_set_up_again_since_the_page_was_drawn(self):
        self.waits(self.bob, first='Robert')
        drawn = self.token(self.bob)                        # (what the page shows: Robert Bob, set up just now)
        self.assertEqual(self.decide(deny=self.token(self.bob))['ok'], True)          # (another admin denies it meanwhile...)
        self.waits(self.bob, first='Mallory')               # (...and it is set up again, by whoever types the address next)
        for press in ('approve', 'deny'):
            said = self.decide(**{press: drawn})
            self.assertEqual((said['ok'], said['message']), (False, "Big Bob's account changed since this page was drawn: reload the page to see it as it is now."), said)
        account = self.account_of(self.bob)
        self.assertEqual((account.waiting is not None, account.held), (True, {'first': 'Mallory'}))          # (left as it is, for the admin to see)
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.first_name, 'Big')
        cal = Person.objects.create(first_name='Cal', last_name='Ruiz')
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        self.waits(cal)
        said = self.decide(approve=f'{drawn},{self.token(cal)}')           # (Approve all, from the page drawn before: Cal's as drawn, Bob's not)
        self.assertEqual((said['ok'], said['message']), (True, "1 account approved: it can log in now. Still waiting: Big Bob's account changed since "
                                                                'this page was drawn: reload the page to see it as it is now.'), said)
        self.assertEqual((self.account_of(cal).waiting, self.account_of(self.bob).waiting is not None), (None, True))
        self.assertEqual(self.decide(approve=self.token(self.bob))['ok'], True)          # (drawn anew, seen: approved)
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.first_name, 'Mallory')

    def test_no_press_acts_on_an_account_merged_or_renamed_since_the_page_was_drawn(self):
        from inventory.pages import seen
        account = self.waits(self.bob, first='Mallory')
        for marked in ((account.pk, account.waiting, account.held, account.held_photo.name),          # (a page's mark of the same: keyed apart, never one of these)
                       (account.pk, account.person_id, account.user.username, account.waiting, account.held, account.held_photo.name)):
            self.assertEqual(self.decide(approve=f'{account.pk}.{seen(*marked)}')['ok'], False)
        drawn = self.token(self.bob)                        # (the admin's row: "Approve big.bob@school.example?")
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)                # (meanwhile one who edits People merges Big Bob into Garner: the login goes with it)
        said = self.client.post(f'/people/{self.garner.pk}/', {f'p{self.garner.pk}-last': 'Garner', f'p{self.garner.pk}-merge': self.bob.pk}, headers=self.fetch).json()
        self.assertTrue(said['ok'], said)
        self.assertEqual(Account.objects.get(pk=int(drawn.partition('.')[0])).person_id, self.garner.pk)
        said = self.decide(approve=drawn)
        self.assertEqual((said['ok'], 'account changed since this page was drawn' in said['message']), (False, True), said)
        self.garner.refresh_from_db()
        self.assertNotEqual(self.garner.first_name, 'Mallory')          # (nothing went into the entry nobody saw)
        self.assertIsNotNone(self.account_of(self.garner).waiting)
        drawn = self.token(self.garner)                     # (drawn again, as it now is: Garner's)
        with self.captureOnCommitCallbacks(execute=True):           # (and then renamed: an admin gives Garner another address)
            Person.objects.filter(pk=self.garner.pk).update(email='g.garner@school.example')
            logins.sync()
        self.assertEqual(self.account_of(self.garner).user.username, 'g.garner@school.example')
        said = self.decide(approve=drawn)
        self.assertEqual((said['ok'], 'account changed since this page was drawn' in said['message']), (False, True), said)
        self.assertTrue(self.decide(approve=self.token(self.garner))['ok'])          # (as it is now, seen: approved)

    def test_with_the_admins_password_and_for_the_admins_alone(self):
        account = self.waits(self.bob)
        said = self.decide(password='', approve=self.token(self.bob))
        self.assertEqual((said['ok'], 'Enter your password' in said['message']), (False, True))
        said = self.decide(password='wrong', approve=self.token(self.bob))
        self.assertEqual((said['ok'], 'Incorrect password' in said['message']), (False, True))
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post('/settings/users/approvals/', {'approve': self.token(self.bob), 'confirm-password': 'x'}).status_code, 403)
        self.client.force_login(self.it)
        self.assertEqual(self.client.get('/settings/users/approvals/').status_code, 405)
        for sent in ('nobody', str(account.pk), f'{account.pk}.xyz', 'all', ''):          # (an account by its id alone, or anything else, is no request drawn)
            said = self.decide(approve=sent)
            self.assertEqual((said['ok'], said['message']), (False, 'Nothing to approve or deny was sent. Reload the page, then try again.'), sent)
        said = self.decide(deny=f'{self.token(self.bob)},{self.token(self.bob)}')          # (Deny, one at a time)
        self.assertEqual(said['ok'], False, said)
        self.assertIn('Nobody is waiting for approval there now', self.decide(approve=f'{self.viewer.pk}.{"0" * 16}')['message'])
        self.assertIsNotNone(self.account_of(self.bob).waiting)
        self.assertEqual(self.client.post('/settings/users/approvals/', {'approve': self.token(self.bob), 'confirm-password': 'x'},
                                          headers=self.fetch).json()['ok'], True)       # (and with it, in)

    def test_an_address_taken_meanwhile_is_not_approved_and_says_so(self):
        self.waits(self.bob, email='bob@school.example')
        cal = Person.objects.create(first_name='Cal', last_name='Ruiz')
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        other = self.waits(cal, first='Calvin')
        Person.objects.filter(pk=self.garner.pk).update(email='bob@school.example')       # (an admin gives it to another meanwhile)
        self.client.force_login(self.it)
        page = self.client.get('/settings/users/')
        self.assertContains(page, 'bob@school.example is someone else&#x27;s now')
        self.assertContains(page, f'name="approve" value="{self.token(self.bob)}" class="small" disabled title="bob@school.example is someone else')       # (nothing offered that cannot apply)
        card = self.client.get(f'/people/{self.bob.pk}/').content.decode().split('id="login"')[1]
        self.assertIn('class="small" disabled title="bob@school.example is someone else', card)
        said = self.decide(approve=self.token(self.bob))                  # (sent all the same: refused, and said)
        self.assertEqual((said['ok'], 'cannot be approved' in said['message']), (False, True), said)
        self.assertEqual(self.approve_all(), f'{self.token(self.bob)},{self.token(cal)}')          # (Approve all sends those drawn...)
        said = self.decide(approve=self.approve_all())          # (...and approves those it can: the other is left, and said)
        self.assertEqual(said['ok'], True, said)
        self.assertIn('1 account approved: it can log in now.', said['message'])
        self.assertIn('Still waiting: Big Bob', said['message'])
        self.assertIsNotNone(self.account_of(self.bob).waiting)
        self.assertIsNone(self.account_of(cal).waiting)
        self.assertEqual(other.pk, self.account_of(cal).pk)


class NoPowersForAClaimTests(ApprovalBase):
    """What approving would hand to whoever set an account up, that nobody is handed by an address alone: Settings (an
    admin's powers), or a building's files to manage. A login that waits is not given Settings; and Approve refuses one
    that has either all the same (given some other way: a merge carries a building's files over), saying which and what
    to do, on its row, on the person's page and in what Approve all answers."""

    def test_a_waiting_login_is_not_given_settings_and_anything_else_may_be(self):
        self.waits(self.bob)
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        p = f'login{self.bob.pk}-'
        said = self.client.post(f'/people/{self.bob.pk}/', {p + 'role': 'custom', p + 'p-settings': 'on', 'confirm-password': 'x'}, headers=self.fetch).json()
        self.assertEqual((said['ok'], said['message'].endswith('Approve or deny their account first.')), (False, True), said)
        self.assertFalse(self.account_of(self.bob).role.settings)
        said = self.client.post(f'/people/{self.bob.pk}/', {p + 'role': 'custom', p + 'p-inventory': 'view', 'confirm-password': 'x'}, headers=self.fetch).json()
        self.assertTrue(said['ok'], said)                   # (what else it may do is the admin's to set, waiting or not)
        self.assertEqual(self.account_of(self.bob).role.inventory, 'view')

    def test_one_with_permissions_of_its_own_is_set_up_to_wait_and_tagged_for_the_admin(self):
        # While new accounts wait, an admin sees who set a login up before it lets anyone in: one with permissions of its
        # own may be set up, and what waits says that approving hands them over.
        cal = Person.objects.create(first_name='Cal', last_name='Ruiz')
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Tech', map='edit'))
        self.waits(self.bob, first='Mallory')
        self.waits(cal)
        self.client.force_login(self.it)
        rows = self.client.get('/settings/users/').content.decode().split('id="waiting"')[1].split('</section>')[0].split('<tr>')
        ours, theirs = (next(row for row in rows if address in row.replace('<wbr>', '')) for address in ('big.bob@school.example', 'cruiz@school.example'))
        self.assertIn('>Custom permissions</span>', ours)
        self.assertIn('Their login has Custom permissions.', ours)                      # (said as Approve asks, too)
        self.assertNotIn('Custom permissions', theirs)
        self.assertNotIn('disabled', ours.split('name="approve"')[1].split('>')[0])     # (the admin's to approve: nothing is in its way)
        card = self.client.get(f'/people/{self.bob.pk}/').content.decode().split('id="login"')[1]
        self.assertIn('>Custom permissions</span>', card)
        self.assertNotIn('Custom permissions</span>', self.client.get(f'/people/{cal.pk}/').content.decode().split('id="login"')[1])
        self.assertTrue(self.decide(approve=self.token(self.bob))['ok'])
        self.assertEqual(self.log_in('big.bob@school.example', 'Garden-Lamp-71').status_code, 302)
        self.assertEqual(self.account_of(self.bob).role.map, 'edit')

    def test_approve_refuses_one_with_settings_or_a_buildings_files_and_says_what_to_do(self):
        cal, dee = (Person.objects.create(first_name=first, last_name=last) for first, last in (('Cal', 'Ruiz'), ('Dee', 'Lund')))
        with self.captureOnCommitCallbacks(execute=True):
            logins.sync()
        for person in (self.bob, cal, dee):
            self.waits(person)
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Tech', settings=True))          # (Settings, given some other way)
        self.floor.building.managers.add(cal)               # (a building's files, as a merge carries them over)
        settings = "Big Bob's login has Settings, an admin's powers, which approving would hand to whoever set it up. Take Settings off their login (their page), then approve."
        files = 'Cal Ruiz manages the files of Northgate, which approving would hand to whoever set up their account. Take them off as a manager, then approve.'
        self.client.force_login(self.it)
        rows = self.client.get('/settings/users/').content.decode().split('id="waiting"')[1].split('</section>')[0].replace('&#x27;', "'")
        for said, person in ((settings, self.bob), (files, cal)):
            self.assertIn(f'name="approve" value="{self.token(person)}" class="small" disabled title="{said}"', rows)          # (said on its row, Approve greyed)
        card = self.client.get(f'/people/{self.bob.pk}/').content.decode().split('id="login"')[1].replace('&#x27;', "'")
        self.assertIn(f'class="small" disabled title="{settings}"', card)
        for person, said in ((self.bob, settings), (cal, files)):
            answer = self.decide(approve=self.token(person))
            self.assertEqual((answer['ok'], answer['message']), (False, said))          # (sent all the same: refused)
        answer = self.decide(approve=self.approve_all())
        self.assertEqual((answer['ok'], answer['message']), (True, f'1 account approved: it can log in now. Still waiting: {settings} {files}'))
        self.assertEqual([self.account_of(x).waiting is not None for x in (self.bob, cal, dee)], [True, True, False])
        self.assertContains(self.log_in('big.bob@school.example', 'Garden-Lamp-71'), 'Your account is waiting for approval')          # (Settings and all: not let in)
        Account.objects.filter(person=self.bob).update(role=logins.email_role())          # (once taken off, approved as anyone)
        self.assertTrue(self.decide(approve=self.token(self.bob))['ok'])


class DenyTests(ApprovalBase):
    def test_deny_discards_what_they_entered_and_the_address_can_be_set_up_again(self):
        account = self.waits(self.bob, first='Mal', photo=picture('me.png'))
        held = account.held_photo.name
        with self.assertLogs('geneseeer.change', 'INFO') as logged:
            said = self.decide(deny=self.token(self.bob))
        self.assertEqual((said['ok'], said['title']), (True, 'Denied'), said)
        self.assertIn('big.bob@school.example can be set up again', said['message'])
        self.assertIn('it denied the account of big.bob@school.example (Big Bob), set up from 127.0.0.1: what they entered was discarded', logged.output[-1])
        self.assertFalse(default_storage.exists(held))
        account = self.account_of(self.bob)
        self.assertEqual((account.waiting, account.held, account.held_photo.name, account.user.has_usable_password()), (None, {}, '', False))
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.photo.name), ('Big', ''))
        self.client.logout()
        self.assertRedirects(self.client.post('/accounts/setup/', {'step': 'email', 'email': 'big.bob@school.example'}), '/accounts/setup/', fetch_redirect_response=False)
        self.assertEqual(self.waits(self.bob).user.username, 'big.bob@school.example')          # (and it waits again)

    def test_the_dialogs_ask_first_and_take_the_password(self):
        self.waits(self.bob)
        self.client.force_login(self.it)
        page = self.client.get('/settings/users/').content.decode().split('id="waiting"')[1].split('</section>')[0]
        self.assertIn(f'name="deny" value="{self.token(self.bob)}" class="small danger" data-ask-password data-ask-title="Deny big.bob@school.example?"', page)
        self.assertIn('data-ask="What they entered is discarded, and the address can be set up again."', page)
        self.assertIn(f'name="approve" value="{self.token(self.bob)}" class="small" data-ask-password', page)


class EdgesTests(ApprovalBase):
    def test_turned_off_it_approves_nobody(self):
        account = self.waits(self.bob)
        self.assertIn('It approves nobody: 1 still waits for an admin to approve or deny it.', self.users(email_approval='', **{'confirm-password': 'x'}))
        self.assertIsNotNone(self.account_of(self.bob).waiting)
        self.assertContains(self.log_in('big.bob@school.example', 'Garden-Lamp-71'), 'waiting for approval')
        self.client.force_login(self.it)
        page = self.client.get('/settings/users/')
        self.assertEqual([w.pk for w in page.context['waiting']], [account.pk])
        self.assertContains(page, '1 still waiting, above, until an admin decides.')
        hosting.save({'email_logins': False})               # (nor do email logins turned off and on again)
        self.users(email_logins='on', **{'confirm-password': 'x'})
        self.assertContains(self.log_in('big.bob@school.example', 'Garden-Lamp-71'), 'waiting for approval')

    def test_turned_on_it_touches_no_account_set_up(self):
        hosting.save({'email_approval': False})
        self.created(self.bob)
        self.users(email_approval='on', **{'confirm-password': 'x'})
        self.assertEqual(self.log_in('big.bob@school.example', 'Garden-Lamp-71').status_code, 302)

    def test_a_password_reset_waits_again_and_says_so(self):
        hosting.save({'email_approval': False})
        self.created(self.bob)
        hosting.save({'email_approval': True})
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = '1'
        self.assertContains(self.client.get(f'/people/{self.bob.pk}/'), 'Their account then waits for approval again.')
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()
        self.assertIn('Their account then waits for approval again.', said['message'])
        account = self.waits(self.bob)
        self.client.force_login(self.it)
        said = self.client.post(f'/people/{self.bob.pk}/password/', {'confirm-password': 'x'}).json()
        self.assertEqual((said['ok'], 'approve or deny it' in said['message']), (False, True))
        self.assertTrue(self.account_of(self.bob).user.has_usable_password())
        self.assertEqual(account.pk, self.account_of(self.bob).pk)

    def test_local_accounts_never_wait(self):
        said = self.users(**{'newlogin-username': 'frontdesk', 'newlogin-password1': 'Garden-Lamp-71', 'newlogin-password2': 'Garden-Lamp-71', 'confirm-password': 'x'})
        self.assertIn('Added the account "frontdesk"', said)
        self.assertEqual(self.log_in('frontdesk', 'Garden-Lamp-71').status_code, 302)

    def test_someone_deleted_while_waiting_takes_their_login_and_the_photo_held(self):
        account = self.waits(self.bob, photo=picture('me.png'))
        held = account.held_photo.name
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.get(pk=self.bob.pk).delete()
        self.assertFalse(get_user_model().objects.filter(username='big.bob@school.example').exists())
        self.assertFalse(default_storage.exists(held))

    def test_people_changed_meanwhile_shows_both_and_approve_writes_what_they_entered(self):
        self.waits(self.bob, first='Robert')
        Person.objects.filter(pk=self.bob.pk).update(first_name='Bobby', phone='555-9999')           # (an admin, or an import, meanwhile)
        self.client.force_login(self.it)
        row = self.client.get('/settings/users/').content.decode().split('id="waiting"')[1].split('</section>')[0]
        self.assertIn('First name: <span class="quiet">Bobby</span>', row)
        self.assertIn('<b>Robert</b>', row)
        self.assertNotIn('555-9999', row)                 # (not theirs to change: left as People has it)
        self.assertEqual(self.decide(approve=self.token(self.bob))['ok'], True)
        self.bob.refresh_from_db()
        self.assertEqual((self.bob.first_name, self.bob.phone), ('Robert', '555-9999'))

    def test_approved_while_email_logins_are_off_they_log_in_once_those_are_on(self):
        self.waits(self.bob)
        hosting.save({'email_logins': False})
        said = self.decide(approve=self.token(self.bob))
        self.assertEqual((said['ok'], said['message']), (True, 'Big Bob can log in once email logins are on, with big.bob@school.example.'), said)
        self.assertIsNone(self.account_of(self.bob).waiting)

    def test_one_left_with_no_address_meanwhile_is_said_so_and_not_approved(self):
        self.waits(self.bob)
        with self.captureOnCommitCallbacks(execute=True):
            Person.objects.filter(pk=self.bob.pk).update(email='', first_name='')          # (no address of their own now: parked)
            logins.sync()
        self.client.force_login(self.it)
        self.assertContains(self.client.get('/settings/users/'), 'They have no address to log in with now')
        said = self.decide(approve=self.token(self.bob))
        self.assertEqual((said['ok'], 'Bob has no address to log in with now' in said['message']), (False, True), said)
        said = self.decide(deny=self.token(self.bob))                 # (Deny always can)
        self.assertEqual((said['ok'], said['message']), (True, 'What Bob entered was discarded.'), said)

    def test_a_waiting_login_reads_so_in_add_a_manager_and_is_not_added(self):
        self.waits(self.bob)
        building, found = self.floor.building, lambda: next(f for f in self.client.get('/api/managers/', {'q': 'big'}).json()['found'] if f['key'] == f'p{self.bob.pk}')
        self.client.force_login(self.it)
        self.assertEqual((found()['line'], found()['cannot']), ('5th grade · Waiting for approval', True))          # (listed muted, with why)
        theirs = paths.place_path('building', building.pk, paths.Known())
        said = self.client.post(theirs, {f'b{building.pk}-add': f'p{self.bob.pk}'}, headers=self.fetch).json()
        self.assertEqual((said['ok'], said['message'].endswith('Big Bob is waiting for approval (Settings → Users): add them once approved.')), (False, True), said)
        self.assertFalse(building.managers.exists())
        building.managers.add(self.bob)                     # (one made a manager otherwise: their chip says how they stand)
        self.client.cookies[cookie('editing')] = '1'
        chip = next(m for m in self.client.get(theirs).context['managers'] if m['key'] == f'p{self.bob.pk}')
        self.assertEqual(chip['says'], "Big Bob's account is waiting for approval (Settings → Users): they can manage these files once it is approved.")
        self.assertFalse(self.decide(approve=self.token(self.bob))['ok'])          # (nor is it approved while it manages them: NoPowersForAClaimTests)
        building.managers.remove(self.bob)
        self.assertTrue(self.decide(approve=self.token(self.bob))['ok'])
        self.assertEqual((found()['line'], found()['cannot']), ('5th grade', False))          # (approved: as anyone set up)

    def test_the_counts_are_for_the_admins_alone_while_anyone_waits(self):
        self.client.force_login(self.it)
        self.assertNotContains(self.client.get('/people/'), 'class="due')
        self.waits(self.bob)
        self.client.force_login(self.it)
        page = self.client.get('/people/').content.decode()
        self.assertIn('aria-label="Settings, 1 waiting for approval"><span class="ico">', page)
        self.assertIn('<b class="due" aria-hidden="true">1</b>', page)
        self.assertIn('<b class="due">1<span class="sr"> waiting for approval</span></b>', page)          # (in the account menu, on a phone)
        settings = self.client.get('/settings/').content.decode()
        users = settings.split('data-layer="section:/settings/users/"')[1].split('</a>')[0]
        self.assertIn('<b class="due" title="1 waiting for approval">1', users)          # (Users, among the sections)
        self.assertEqual(self.client.get('/settings/users/').context['emails']['waiting'], 1)
        self.staff_may(people='edit')
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get('/people/'), 'class="due')

    def test_their_login_card_reads_right_at_each_stage_while_new_accounts_wait(self):
        """Not set up yet, they can set it up and log in once it is approved (with Custom permissions too: set up, it waits
        like any); set up, they log in once it is approved; approved, they log in."""
        self.client.force_login(self.it)
        self.client.cookies[cookie('editing')] = ''
        card = lambda: self.client.get(f'/people/{self.bob.pk}/').content.decode().split('id="login"')[1]
        self.assertIn('They can set up their account and log in once it is approved.', card())
        self.assertIn('None yet: they set up their account on the login page', card())
        Account.objects.filter(person=self.bob).update(role=Role.objects.create(name='Tech', map='edit'))
        self.assertIn('They can set up their account and log in once it is approved.', card())
        Account.objects.filter(person=self.bob).update(role=Role.objects.get(key='email'))
        self.waits(self.bob)
        self.client.force_login(self.it)
        self.assertIn('They can log in once their account is approved.', card())
        self.assertEqual(self.decide(approve=self.token(self.bob))['ok'], True)
        self.assertIn('They can log in.', card())

    def test_their_page_shows_it_with_approve_and_deny_edit_on_or_not(self):
        account = self.waits(self.bob, phone='555-0143')
        self.client.force_login(self.it)
        for editing in ('', '1'):
            self.client.cookies[cookie('editing')] = editing
            page = self.client.get(f'/people/{self.bob.pk}/')
            card = page.content.decode().split('id="login"')[1]
            self.assertIn(f'Waiting for approval since {timezone.localtime(account.waiting):%b} ', card)
            self.assertIn('from <span class="mono">127.0.0.1</span>', card)
            self.assertIn('Phone: <span class="quiet">none</span>', card)
            self.assertIn(f'form="approval" name="approve" value="{self.token(self.bob)}"', card)          # (this very request)
            self.assertIn(f'form="approval" name="deny" value="{self.token(self.bob)}"', card)
            self.assertContains(page, 'action="/settings/users/approvals/" id="approval" data-answer')
            self.assertNotIn('Reset password</button>', card)
            self.assertEqual(page.context['login']['stands'], 'waiting')
