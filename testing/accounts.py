"""What only a browser can try of email logins: an account created on the login page, and a profile kept.

    python3 testing/accounts.py http://localhost:8000 ADDRESS ADMIN

ADDRESS is someone's in People whose email login has no password yet (Set up your account takes it); ADMIN is an
admin's login there (its password: GENESEEER_PASSWORD, or it is asked for). It creates the account with the
address, sees that nothing People has for them is shown on the way, enters a few things (a phone number, a photo),
looks at the bar the new login has (My files, My profile, the Edit switch only where something can be changed, its
place kept elsewhere), changes the phone number on the profile and saves it, and logs out. Where new accounts wait
for approval, the account waits first, and the admin approves it on Settings → Users & permissions. Then, as the admin, it resets
the password, so the copy is left as it was found but for the phone number and photo. Run it against a copy for
trying things, with email logins on, once with New accounts wait for approval off and once with it on. A browser
must be listening first: see browser.py.

The automated tests read what the server sends (test_logins); this presses things.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import Browser, password_for         # noqa: E402  (found beside this file, however it was started)

# A small picture, as a phone's would be chosen: a 2x2 PNG.
PHOTO = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGPUiFrAwMDAxMDAwMDAAAANSgEmo0LrwgAAAABJRU5ErkJggg=='
CHOOSE = """(() => {{ const box = document.querySelector({box}); const bytes = Uint8Array.from(atob('{png}'), (c) => c.charCodeAt(0));
  const picked = new DataTransfer(); picked.items.add(new File([bytes], 'me.png', {{ type: 'image/png' }}));
  box.files = picked.files; box.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()"""


def main():
    base, address, admin = sys.argv[1:4]
    admins = password_for(admin)               # (asked for once, if it must be)
    wrong = []

    def check(what, got, want=True):
        good = got == want
        if not good:
            wrong.append(what)
        print(('  ok  ' if good else 'WRONG ') + what + ('' if good else f'  (got {got!r}, wanted {want!r})'))

    password = 'Garden-Lamp-71-check'
    with Browser(base) as page:
        q = page.js
        page.size(1280, 900)
        page.forget()                               # (nobody logged in: as someone new to it comes)
        page.go('/accounts/login/', settle=1)
        check('the login page offers Set up your account', q("!!document.querySelector('a[href=\"/accounts/setup/\"]')"))
        page.go('/accounts/setup/', settle=1)
        q(f"document.querySelector('input[name=email]').value = {address!r}")
        q("document.querySelector('form.flow button[type=submit]').click()")
        page.wait(1.5)
        shown = q("['first', 'last', 'phone', 'email'].map((n) => document.querySelector('input[name=' + n + ']')?.value ?? '?').join('|')")
        check('...and, given their address, a password to choose, and the address they typed',
              (q("!!document.querySelector('input[name=password1]')"), shown.rpartition('|')[2]), (True, address.lower()))
        check('...with nothing People has for them shown: the name and phone boxes empty, no photo, no initials',
              (shown.rpartition('|')[0], q("!!document.querySelector('label.pic img')"), q("document.querySelector('label.pic .avatar').textContent.trim()")), ('||', False, ''))
        approval = q("document.querySelector('main').textContent.includes('once your IT staff approves it')")          # (New accounts wait for approval: on here)
        q(CHOOSE.format(box="'input[name=photo]'", png=PHOTO))
        page.wait(0.5)
        check('a photo chosen shows in its place, before it is saved', q("!!document.querySelector('label.pic[data-chosen] img')"))
        q("document.querySelector('input[name=phone]').value = '555-0144'")
        q(f"document.querySelector('input[name=password1]').value = {password!r}; document.querySelector('input[name=password2]').value = {password!r}")
        q("document.querySelector('form.flow button[type=submit]').click()")
        page.wait(2.5)
        if approval:
            # ---- it waits: nobody is let in until the admin approves it, on Settings → Users & permissions
            check('Set up account says it waits for approval, and logs nobody in',
                  (q("document.querySelector('main').textContent.includes('waiting for approval')"), q("!!document.querySelector('.topbar details.who')")), (True, False))
            page.login(admin, admins)
            page.go('/settings/', settle=1.5)
            row = f"[...document.querySelectorAll('#waiting tbody tr')].find((tr) => tr.textContent.replace(/\\s+/g, '').includes({address.lower()!r}))"
            check('the admin sees it under Waiting for approval, with what they entered', q(f"({row})?.textContent.includes('555-0144') ?? null"))
            q(f"({row}).querySelector('button[name=approve]').click()")
            page.wait(0.6)
            q(f"document.querySelector('#askpass input').value = {admins!r}")
            q("document.querySelector('#askbox [data-do=ok]').click()")
            page.wait(2.5)
            said = q("document.getElementById('askbox').open ? document.getElementById('asktitle').textContent : ''")
            q("document.querySelector('#askbox [data-do=ok]')?.click()")          # (what it says is read: then the page is drawn again)
            page.wait(2.5)
            check('...and Approve, with their password, says so and takes it off the list', (said, q(f"!({row})")), ('Approved', True))
            page.login(address, password)
        check('they are logged in' if approval else 'Set up account logs them in', q("!!document.querySelector('.topbar details.who')"))
        named = q("[...document.querySelectorAll('.topbar nav a')].map((a) => a.textContent.trim())")
        check('...and their bar calls Downloads My files', 'My files' in named and 'Downloads' not in named)
        called = q("document.querySelector('.who > summary .name b')?.textContent.trim() || ''")
        check('...and their account button says a name, and no tag', (bool(called), q("!!document.querySelector('.who > summary .name small')")), (True, False))
        check('...with no Edit switch where nothing of theirs is (the map), its place kept', (q("!!document.getElementById('editmode')"), q("!!document.querySelector('.editctl.idle')")), (False, True))
        profile = q("document.querySelector('details.who a[href^=\"/people/\"]')?.getAttribute('href') || ''")
        check('their account menu has My profile', profile.startswith('/people/'))
        page.go(profile, settle=1.5)
        check('their profile shows their photo and their number', (q("!!document.querySelector('.head .avatar img')"), q("document.body.textContent.includes('555-0144')")), (True, True))
        check('...and offers Edit', q("!!document.getElementById('editmode')"))
        page.editing(True)
        page.go(profile, settle=1.5)
        # (the boxes of their own entry: not the box over the panel's stack that finds the others of their building)
        boxes = q("[...document.querySelectorAll('.panel input[name]:not(.pickfind)')].map((i) => i.name.replace(/^p[0-9]+-/, '')).filter((n) => n !== 'seen').sort().join(' ')")
        check('with Edit on: their name, email, phone and photo (and the × that takes it off), and nothing else', boxes, 'email first last nophoto phone photo')
        check('...the name People has for them, which they see only now, is what their account button says',
              called in (q("document.querySelector('.panel input[name$=-first]')?.value"), q("document.querySelector('.panel input[name$=-last]')?.value")))
        q("(() => { const box = document.querySelector('.panel input[name$=-phone]'); box.value = '555-0145'; box.dispatchEvent(new Event('input', {bubbles: true})); })()")
        page.wait(0.4)
        check('typing wakes Save', q("!document.getElementById('savebtn').disabled"))
        q("document.getElementById('savebtn').click()")
        page.wait(2.5)
        check('...and Save keeps it', (q("document.getElementById('savebtn').disabled"), q("document.querySelector('.panel input[name$=-phone]')?.value")), (True, '555-0145'))
        page.go(q("document.querySelector('.topbar a[aria-label=\"My files\"]').getAttribute('href')"), settle=1.5)
        check('My files: theirs to change (the Edit switch, on)', (q("!!document.getElementById('editmode')"), q("document.getElementById('editmode')?.checked")), (True, True))
        # (General a choice away in the panel, the list drawn again in place: a collection they may only look at
        # is gone to in full, so the switch is never left standing where it cannot apply, nor gone where it can.)
        q("document.querySelector('#stack a[data-layer=\"files:general\"]')?.click()")
        page.wait(2.5)
        check('General, from the panel: no switch, its place kept', (q("location.pathname === '/downloads/'"), q("!!document.getElementById('editmode')"),
                                                                   q("!!document.querySelector('.editctl.idle')")), (True, False, True))
        q("[...document.querySelectorAll('#stack a')].find((a) => /My files/.test(a.textContent))?.click()")
        page.wait(2.5)
        check('...and back to My files: the switch again, still on', (q("location.pathname === '/downloads/'"), q("!!document.getElementById('editmode')"),
                                                                     q("document.getElementById('editmode')?.checked")), (False, True, True))
        page.editing(False)
        page.go(q("document.querySelector('.topbar a[aria-label=\"My files\"]').getAttribute('href')"), settle=1.5)
        check('with Edit off, Add files is offered all the same', q("!!document.querySelector('details.menu.add > summary')"))
        # ---- as the admin: their password reset, as for one forgotten (and the copy left as it was found)
        page.login(admin, admins)
        page.editing(True)
        page.go(profile, settle=1.5)
        check('the admin sees their account set up: enabled, their password chosen by them', (q("document.querySelector('#login input[name$=-active]')?.checked"),
              q("document.querySelector('#login .tag.warn') === null"), q("document.getElementById('login').textContent.includes('Chosen by them')")), (True, True, True))
        q("document.querySelector('button[form=newpassword]').click()")
        page.wait(0.6)
        q(f"document.querySelector('#askpass input').value = {admins!r}")
        q("document.querySelector('#askbox [data-do=ok]').click()")
        page.wait(2.5)
        said = q("document.getElementById('askbox').open ? [document.getElementById('asktitle').textContent, document.getElementById('asktext').textContent].join(' / ') : ''")
        check('Reset password says it is done, and that they set up their account again', said.startswith('Password reset / ') and 'Set up your account' in said)
        q("document.querySelector('#askbox [data-do=ok]')?.click()")
        page.wait(1.5)
        check('...and the card says it is not set up', q("document.querySelector('#login .tag.warn')?.textContent.trim()"), 'Not set up')
        page.editing(False)
        for problem in page.problems:
            print('WRONG the page said:', problem)
        wrong += page.problems
    print('Everything went as it should.' if not wrong else f'{len(wrong)} things went wrong.')
    sys.exit(1 if wrong else 0)


if __name__ == '__main__':
    main()
