"""An update, done the way an admin does it: in the browser, through Settings → Server.

    python3 testing/update.py http://localhost:8797 NAME [--address ADDRESS] [--shots FOLDER]

For a scratch copy of the binary that a newer release is waiting for (NAME: an admin login there; its password:
GENESEEER_PASSWORD, or it is asked for). With --address the copy's update address is set first, typed into the
page and saved with the password; without it, the copy's own is used only if it is on this machine (a folder, or the
stand-in for GitHub: github_like.py), since a new copy's own is GitHub's. Then: Check for updates, Update, the password in the dialog, the page that
waits while the server restarts, and the Server page as it comes back. It reports

    - the version before and after;
    - how long the page took to come back by itself, and by what steps;
    - what the Server page said when it did ("Updated to version ...");
    - anything the pages logged as an error on the way (the one refused connection while the server is down is expected).

The exit code says whether the copy ended up on the release it was offered, with nothing unexpected on the way. What
only the server can say is
looked at afterward: `geneseeer status`, the previous version kept beside the program, the Activity page, and
an empty errors.log. A browser must be listening first: see browser.py.
"""
import json
import os
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import Browser, password_for         # noqa: E402  (found beside this file, however it was started)

SAID = "[...document.querySelectorAll('main .notice')].filter((e) => e.offsetParent).map((e) => e.textContent.trim().replace(/\\s+/g, ' ')).join(' | ')"
INSTALLED = "(document.querySelector('#updates .tiles b') || {}).textContent || ''"


def main():
    base, name = sys.argv[1:3]
    option = lambda flag: sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else ''
    address, shots = option('--address'), option('--shots')
    password = password_for(name)
    if shots:
        os.makedirs(shots, exist_ok=True)
    with Browser(base) as page:
        picture = lambda file, of=None: page.shot(os.path.join(shots, file), of) if shots else None
        typed = lambda box, text: page.js(f"(() => {{ const box = document.querySelector({json.dumps(box)}); box.focus(); box.value = {json.dumps(text)};"
                                          " box.dispatchEvent(new Event('input', {bubbles: true})); })()")
        page.size(1280)
        page.login(name, password)
        page.editing(True)
        page.go('/settings/server/')
        before = page.js(INSTALLED)
        print('Installed:', before)
        own = page.js("document.querySelector('#updates input[name=update_source]').value")
        if not address and not (own.startswith('/') or urlsplit(own).hostname in ('127.0.0.1', 'localhost', '::1')):
            sys.exit(f'This copy looks for updates at {own or "no address"}: give it --address (a folder of releases, or github_like.py\'s address).')
        if address and page.js("document.querySelector('#updates input[name=update_source]').value") != address:
            typed('#updates input[name=update_source]', address)
            page.js("document.getElementById('savebtn').click()")
            page.wait(1.5)
            if page.js("document.getElementById('askbox').open"):          # (a change to where updates come from takes the admin's password)
                typed('#askpass input', password)
                page.js("document.querySelector('#askbox [data-do=ok]').click()")
                page.wait(2.5)
            page.settled()
            print('Update address saved:', page.js("document.querySelector('#updates input[name=update_source]').value") == address)
        page.js("document.querySelector('button[value=update_check]').click()")
        page.wait(1)
        page.settled()
        print('Check for updates:', page.js(SAID))
        picture('1-found.png', '#updates')
        offered = page.js("(document.querySelector('button[value^=update_install]') || {}).value || ''").partition(':')[2]
        if not offered:
            print('No update is offered:', page.js("document.querySelector('#updates').innerText").replace('\n', ' | ')[:400])
            sys.exit(1)
        page.js("document.querySelector('button[value^=update_install]').click()")
        page.wait(0.6)
        print('It asks:', page.js("document.querySelector('#askbox h2').textContent + ' ' + document.querySelector('#askbox p').textContent"))
        picture('2-question.png')
        page.js(f"document.querySelector('#askpass input').value = {json.dumps(password)}")
        began, steps, waited = time.time(), [], False
        page.js("document.querySelector('#askbox [data-do=ok]').click()")
        while time.time() - began < 180:
            time.sleep(0.2)
            try:
                title = page.js('document.title')
            except (RuntimeError, ConnectionError):
                title = '(loading)'
            if not steps or steps[-1][1] != title:
                steps.append((round(time.time() - began, 1), title))
                if 'Restarting' in title and not waited:
                    waited = True
                    picture('3-waiting.png')
            if waited and title.startswith('Server'):
                break
            if waited and title.startswith('Log in'):       # (an update that logs everyone out, as one renaming the cookies does: in again)
                steps.append((round(time.time() - began, 1), 'Log in (logged out by the update: logged in again)'))
                page.login(name, password)
                page.go('/settings/server/')
                break
        page.settled()
        after, said = page.js(INSTALLED), page.js(SAID)
        picture('4-after.png', '#updates')
        print('The page, by the second:', ', '.join(f'{at} s {title.split(" – ")[0]}' for at, title in steps))
        print('Installed:', after, '| the Server page says:', said or 'nothing')
        unexpected = [p for p in page.problems if 'ERR_CONNECTION_REFUSED' not in p]
        print('Logged as errors on the way:', unexpected or 'nothing')
    sys.exit(0 if after == offered and not unexpected else 1)


if __name__ == '__main__':
    main()
