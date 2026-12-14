"""A real browser, driven from a script: what the checks in this folder look at the app with.

It needs nothing but Python. It drives a Chromium or Chrome over its DevTools protocol, or a Firefox over
WebDriver BiDi. Start the browser first, with no window, a port to be driven through and a profile of its own:

    chromium --headless=new --remote-debugging-port=9333 --user-data-dir=/tmp/geneseeer-browser about:blank
    firefox --headless --remote-debugging-port=9340 --profile /tmp/geneseeer-firefox --no-remote about:blank

(`google-chrome` takes the same options. For a flatpak browser, make the profile folder first and let the flatpak
into it: `flatpak run --filesystem=FOLDER org.chromium.Chromium ...`. Without that, a flatpak Chromium keeps the
profile in its own /tmp, which is part of the small in-memory /run/user folder; a few profiles fill it, and the
desktop can then no longer start programs. Delete the profile when the run is done.) Chromium is the one driven
unless GENESEEER_BROWSER=firefox is set. Each script opens a tab of its own in a Chromium and closes it when it is
done; a Firefox is driven in the one tab it has.

    from browser import Browser
    with Browser('http://localhost:8000') as page:
        page.login('admin', password)
        page.go('/settings/server/')
        print(page.js('document.title'), page.problems)

Whatever the page logs as an error or a warning, any exception in its scripts and (in a Chromium) any browser
dialog it opens is kept in .problems as it happens. Besides running a script in the page (.js), a page can be given a real pointer and real
keys (.move, .click, .drag, .wheel, .key, .type), which find out what a script calling click() cannot: whether
the thing is where a hand would reach it, and what the browser itself does with the key. A finger (.tap,
.swipe) and what the page costs the browser while it is left alone (.work) are Chromium's alone: .touch says
whether there is one.
"""
import base64
import json
import os
import socket
import struct
import time
import urllib.request
from urllib.parse import urlsplit


class Socket:
    """A WebSocket, as far as the DevTools protocol needs one: whole text messages, sent and received."""

    def __init__(self, address):
        at = urlsplit(address)
        self.line = socket.create_connection((at.hostname, at.port), timeout=120)
        key = base64.b64encode(os.urandom(16)).decode()
        self.line.sendall(f'GET {at.path} HTTP/1.1\r\nHost: {at.hostname}:{at.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                          f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n'.encode())
        self.unread = bytearray()
        while b'\r\n\r\n' not in self.unread:
            self._more()
        answer, _, rest = bytes(self.unread).partition(b'\r\n\r\n')
        first = answer.split(b'\r\n')[0]
        if b' 101 ' not in first:
            raise ConnectionError('the browser refused the connection: ' + first.decode(errors='replace'))
        self.unread = bytearray(rest)

    def _more(self):
        piece = self.line.recv(1 << 16)
        if not piece:
            raise ConnectionError('the browser closed the connection')
        self.unread += piece

    def _read(self, count):
        while len(self.unread) < count:
            self._more()
        out = bytes(self.unread[:count])
        del self.unread[:count]
        return out

    def _frame(self, kind, data):
        size = len(data)
        head = bytes([0x80 | kind]) + (bytes([0x80 | size]) if size < 126 else bytes([0xfe]) + struct.pack('>H', size) if size < 1 << 16 else bytes([0xff]) + struct.pack('>Q', size))
        mask = os.urandom(4)            # what a browser's side of the conversation must do to what it sends
        hidden = (int.from_bytes(data, 'big') ^ int.from_bytes((mask * (size // 4 + 1))[:size], 'big')).to_bytes(size, 'big')
        self.line.sendall(head + mask + hidden)

    def send(self, text):
        self._frame(0x1, text.encode())

    def receive(self):
        message = bytearray()
        while True:
            first, second = self._read(2)
            size = second & 0x7f
            if size == 126:
                size = struct.unpack('>H', self._read(2))[0]
            elif size == 127:
                size = struct.unpack('>Q', self._read(8))[0]
            data = self._read(size)
            kind = first & 0x0f
            if kind == 0x9:             # a ping: answered, and not part of any message
                self._frame(0xa, data)
            elif kind == 0x8:
                raise ConnectionError('the browser closed the connection')
            elif kind in (0x0, 0x1, 0x2):
                message += data
                if first & 0x80:
                    return message.decode()

    def close(self):
        self.line.close()


# The keys a script presses by name, as each protocol names them: (DevTools' key code, WebDriver's character).
KEYS = {'Enter': (13, '\ue007'), 'Escape': (27, '\ue00c'), 'Tab': (9, '\ue004'), 'Backspace': (8, '\ue003'), 'Delete': (46, '\ue017'), ' ': (32, ' '),
        'ArrowLeft': (37, '\ue012'), 'ArrowUp': (38, '\ue013'), 'ArrowRight': (39, '\ue014'), 'ArrowDown': (40, '\ue015'), 'Home': (36, '\ue011'), 'End': (35, '\ue010')}


class Chromium:
    """One tab of the Chromium listening on `port`, pointed at the copy of the app at `base`."""
    touch = True                # a finger can be played

    def __init__(self, base, port=9333):
        self.base, self.port, self.problems, self.count = base.rstrip('/'), port, [], 0
        try:
            made = urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}/json/new?about:blank', method='PUT'), timeout=20)
        except OSError as e:
            raise SystemExit(f'No browser is listening on port {port} ({e}). Start one first: see the top of testing/browser.py.') from None
        self.tab = json.load(made)
        self.socket = Socket(self.tab['webSocketDebuggerUrl'])
        for part in ('Runtime', 'Page', 'Log', 'Network'):
            self.cmd(f'{part}.enable')
        self.cmd('Network.setCacheDisabled', cacheDisabled=True)
        self.size(1500)

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        self.close()

    def close(self):
        self.socket.close()
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{self.port}/json/close/{self.tab["id"]}', timeout=20).close()
        except OSError:
            pass

    def cmd(self, method, **params):
        """One instruction to the browser, and its answer. What the page says in the meantime is noted."""
        self.count += 1
        mine = self.count
        self.socket.send(json.dumps({'id': mine, 'method': method, 'params': params}))
        while True:
            said = json.loads(self.socket.receive())
            if said.get('id') == mine:
                if 'error' in said:
                    raise RuntimeError(f'{method}: {said["error"].get("message")}')
                return said.get('result', {})
            event, about = said.get('method'), said.get('params', {})
            if event == 'Runtime.exceptionThrown':
                self.problems.append('exception: ' + str(about['exceptionDetails'].get('exception', {}).get('description') or about['exceptionDetails'].get('text'))[:500])
            elif event == 'Runtime.consoleAPICalled' and about['type'] in ('error', 'warning'):
                self.problems.append(f'console {about["type"]}: ' + ' '.join(str(arg.get('value', arg.get('description', ''))) for arg in about['args'])[:300])
            elif event == 'Log.entryAdded' and about['entry']['level'] == 'error':
                self.problems.append(f'error: {about["entry"]["text"]} {about["entry"].get("url", "")}')
            elif event == 'Page.javascriptDialogOpening':       # the app has dialogs of its own: the browser's are a slip
                self.problems.append(f'browser dialog: {about["message"]}')
                self.count += 1
                self.socket.send(json.dumps({'id': self.count, 'method': 'Page.handleJavaScriptDialog', 'params': {'accept': True}}))

    def js(self, expression):
        """What an expression comes to in the page (a promise is waited for). Raises if it throws."""
        got = self.cmd('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
        if 'exceptionDetails' in got:
            raise RuntimeError(str(got['exceptionDetails'].get('exception', {}).get('description') or got['exceptionDetails'].get('text'))[:500])
        return got.get('result', {}).get('value')

    def wait(self, seconds=0.5):
        time.sleep(seconds)
        try:
            self.js('1')                # (and hear whatever the page has said since)
        except RuntimeError:
            pass

    def settled(self, seconds=15):
        """Wait until the page has finished loading, then a moment more for its scripts."""
        until = time.time() + seconds
        while time.time() < until:
            try:
                if self.js('document.readyState') == 'complete':
                    break
            except RuntimeError:        # between two pages
                pass
            time.sleep(0.1)
        self.wait(0.4)

    def go(self, path, settle=0.0):
        self.cmd('Page.navigate', url=self.base + path)
        self.settled()
        if settle:
            self.wait(settle)

    def size(self, width, height=900):
        """The window, as wide as that; under 800 it is a phone's screen, touched rather than clicked."""
        self.cmd('Emulation.setDeviceMetricsOverride', width=width, height=height, deviceScaleFactor=1, mobile=width < 800)
        # (A finger, not a pointer: the styles give a finger larger things to press, and a page that fits a
        # phone only at a pointer's sizes does not fit a phone.)
        self.cmd('Emulation.setTouchEmulationEnabled', enabled=width < 800, maxTouchPoints=5 if width < 800 else 1)

    def login(self, name, password):
        self.forget()
        self.go('/accounts/login/?next=/')
        if name:
            self.js(f"(() => {{ document.querySelector('[name=username]').value = {json.dumps(name)}; document.querySelector('[name=password]').value = {json.dumps(password)};"
                    " document.getElementById('loginform').requestSubmit(); })()")
        else:                   # (nobody by name: the guest, by its button)
            self.js("document.querySelector('#loginform button[name=guest]').click()")
        self.wait(0.5)
        self.settled()
        if self.js("!!document.getElementById('loginform')"):
            raise SystemExit(f'Could not log in as {name}: wrong name or password.')

    def editing(self, on):
        """The header's Edit switch, as the next page loaded will find it: the copy's own cookie, named as the page open
        now says its copy's cookies are named (data-cookies; a page that says nothing, as an older release's does,
        leaves the name as it is: update.py drives one)."""
        self.js("document.cookie = `${document.documentElement.dataset.cookies || ''}editing=" + ("1; path=/`" if on else "; path=/; max-age=0`"))

    def shot(self, file, selector=None):
        """A picture of the window, or of one thing on the page, saved as a PNG."""
        clip = {}
        if selector:
            box = json.loads(self.js(f"(() => {{ const r = document.querySelector({json.dumps(selector)}).getBoundingClientRect();"
                                     " return JSON.stringify([r.left + scrollX, r.top + scrollY, r.width, r.height]); })()"))
            clip = {'clip': {'x': max(0, box[0] - 12), 'y': max(0, box[1] - 12), 'width': box[2] + 24, 'height': box[3] + 24, 'scale': 1}, 'captureBeyondViewport': True}
        with open(file, 'wb') as out:
            out.write(base64.b64decode(self.cmd('Page.captureScreenshot', format='png', **clip)['data']))

    # ---- a real pointer and real keys
    def _mouse(self, kind, x, y, **more):
        self.cmd('Input.dispatchMouseEvent', type=kind, x=x, y=y, **more)

    def move(self, x, y):
        self._mouse('mouseMoved', x, y)

    def click(self, x, y, times=1, button='left', held=False):
        """A click at a point; button='right' for the other button (what brings a context menu). held: while the
        first button is down, half way through a drag (the point is then where the pointer has got to)."""
        down = 1 if held else 0
        if not held:
            self.move(x, y)
        self._mouse('mousePressed', x, y, button=button, buttons=down | (2 if button == 'right' else 1), clickCount=times)
        self._mouse('mouseReleased', x, y, button=button, buttons=down, clickCount=times)
        self.wait(0.15)

    def _alt(self, down):
        self.cmd('Input.dispatchKeyEvent', type='rawKeyDown' if down else 'keyUp', key='Alt', code='AltLeft', windowsVirtualKeyCode=18, nativeVirtualKeyCode=18, modifiers=1 if down else 0)

    def drag(self, x, y, dx, dy, steps=6, alt=False, midway=None):
        """Pressed at a point, moved by so much and let go. alt: with the Alt key held (Option, on a Mac): True, from
        before the press until after the letting go; 'late', pressed once the thing is held and let go of last of
        all (the order that no desktop takes for something of its own). midway: something done half way there, with
        the button still down."""
        held = {'modifiers': 1} if alt is True else {}
        if alt is True:
            self._alt(True)
        self.move(x, y)
        self._mouse('mousePressed', x, y, button='left', buttons=1, clickCount=1, **held)
        try:
            for step in range(1, steps + 1):
                self._mouse('mouseMoved', x + dx * step / steps, y + dy * step / steps, button='left', buttons=1, **held)
                time.sleep(0.04)
                if step == max(1, steps // 2):
                    if alt == 'late':
                        self._alt(True)
                        held = {'modifiers': 1}
                    if midway:
                        midway()
        finally:                    # (whatever went wrong on the way, nothing is left pressed for what follows)
            self._mouse('mouseReleased', x + dx, y + dy, button='left', clickCount=1, **held)
            if alt:
                self._alt(False)
        self.wait(0.25)

    def wheel(self, x, y, turn):
        """The wheel turned over a point: turn is how far, away from the hand (zooming in) when below zero."""
        self._mouse('mouseWheel', x, y, deltaX=0, deltaY=turn)
        time.sleep(0.25)

    def key(self, name, ctrl=False, alt=False):
        """A key pressed where the keyboard is: one of KEYS by its name, or a character; with Ctrl or Alt held, if so said."""
        code = KEYS.get(name, (0, name))[0] or ord(name.upper())
        more = {'key': name, 'windowsVirtualKeyCode': code, 'nativeVirtualKeyCode': code, 'modifiers': (2 if ctrl else 0) + (1 if alt else 0)}
        self.cmd('Input.dispatchKeyEvent', type='keyDown', **more, **({'text': name} if len(name) == 1 and not (ctrl or alt) else {'text': '\r'} if name == 'Enter' else {}))
        self.cmd('Input.dispatchKeyEvent', type='keyUp', **more)
        self.wait(0.1)

    def type(self, text):
        for letter in text:
            self.key(letter)

    def paste(self, text):
        """Text put in whole where the keyboard is, as a paste does."""
        self.cmd('Input.insertText', text=text)

    # ---- a finger (a phone's screen: see size)
    def _touch(self, kind, points):
        self.cmd('Input.dispatchTouchEvent', type=kind, touchPoints=[{'x': x, 'y': y, 'id': n} for n, (x, y) in enumerate(points)])

    def tap(self, x, y):
        self._touch('touchStart', [(x, y)])
        self._touch('touchEnd', [])
        self.wait(0.35)

    def swipe(self, x, y, dx, dy, steps=8, second=None, hold=0.08, rested=None):
        """A finger put down at a point, moved and lifted: on the map, what drags a marker. second: where a second
        finger comes down half way there (and both are then lifted): a pinch begun on what the first one holds.
        hold: how long the finger rests before it moves. rested: something done once it has rested (a finger played
        this way is never taken for a long press by the browser: what a long press brings has to be sent by hand)."""
        self._touch('touchStart', [(x, y)])
        time.sleep(hold)
        if rested:
            rested()
        for step in range(1, steps + 1):
            at = (x + dx * step / steps, y + dy * step / steps)
            self._touch('touchMove', [at])
            time.sleep(0.04)
            if second and step == max(1, steps // 2):       # (it comes down and stays where it is: nothing is pinched in or out)
                self._touch('touchStart', [at, second])
                time.sleep(0.15)
                break
        self._touch('touchEnd', [])
        self.wait(0.3)

    def work(self):
        """How long the browser has worked on this page so far, in milliseconds (asked twice, the difference is what a stretch of time cost)."""
        if not getattr(self, 'measured', False):
            self.cmd('Performance.enable')
            self.measured = True
        return next(m['value'] for m in self.cmd('Performance.getMetrics')['metrics'] if m['name'] == 'TaskDuration') * 1000

    def forget(self):
        """Every cookie is let go of: whoever was logged in is no longer."""
        self.cmd('Network.clearBrowserCookies')


class Firefox:
    """The tab of the Firefox listening on `port` (WebDriver BiDi), with the same methods as Chromium's."""
    touch = False               # no finger, and no account of its own work: those checks are Chromium's

    def __init__(self, base, port=9340):
        self.base, self.problems, self.count = base.rstrip('/'), [], 0
        try:
            self.socket = Socket(f'ws://127.0.0.1:{port}/session')
        except OSError as e:
            raise SystemExit(f'No Firefox is listening on port {port} ({e}). Start one first: see the top of testing/browser.py.') from None
        try:
            self.cmd('session.new', capabilities={})
        except RuntimeError as e:
            raise SystemExit(f'The Firefox on port {port} is being driven by something else ({e}): start it again.') from None
        self.tab = self.cmd('browsingContext.create', type='tab')['context']          # (one of its own, in front: the tab the browser starts with leaves the focus to the address bar, and a page without it hears of none)
        self.cmd('session.subscribe', events=['log.entryAdded'], contexts=[self.tab])          # (what this tab says, and the frames in it: not what a downloaded PDF, opened in a tab of its own by the browser, has to say)
        self.size(1500)

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        self.close()

    def close(self):
        try:
            self.cmd('browsingContext.close', context=self.tab)
            self.cmd('session.end')
        except (RuntimeError, OSError):
            pass
        self.socket.close()

    def cmd(self, method, **params):
        self.count += 1
        mine = self.count
        self.socket.send(json.dumps({'id': mine, 'method': method, 'params': params}))
        while True:
            said = json.loads(self.socket.receive())
            if said.get('type') == 'event':
                about = said.get('params', {})
                if said.get('method') == 'log.entryAdded' and about.get('level') in ('error', 'warn', 'warning'):
                    kind = 'exception' if about.get('type') == 'javascript' and about.get('level') == 'error' else f"console {about.get('level')}"
                    # (A Firefox that comes with a content blocker, a LibreWolf, has it put a script of its own into
                    # every page. The app's Content-Security-Policy refuses any script that is not a file of the
                    # app's, and the browser says so: that is the policy working, and no fault of the page's. The app
                    # has no script of that kind; if it ever had, a Chromium, which has no blocker, would say.)
                    if 'blocked an inline script' in (about.get('text') or ''):
                        continue
                    self.problems.append(f"{kind}: {(about.get('text') or '')[:400]}")
            elif said.get('id') == mine:
                if said.get('type') == 'error':
                    raise RuntimeError(f"{method}: {said.get('error')}: {said.get('message')}")
                return said.get('result', {})

    def js(self, expression):
        got = self.cmd('script.evaluate', expression=expression, target={'context': self.tab}, awaitPromise=True, resultOwnership='none')
        if got.get('type') == 'exception':
            raise RuntimeError(str(got.get('exceptionDetails', {}).get('text'))[:500])
        return self._plain(got.get('result', {}))

    def _plain(self, said):
        """What a script answered, as Python has it. (A list comes as a list of such answers, an object as its pairs.)"""
        kind, value = said.get('type'), said.get('value')
        if kind == 'array':
            return [self._plain(one) for one in value or []]
        if kind == 'object':
            return {name if isinstance(name, str) else self._plain(name): self._plain(one) for name, one in value or []}
        if kind == 'number' and isinstance(value, str):       # (NaN, Infinity: said as words)
            return float(value)
        return None if kind in ('undefined', 'null') else value

    wait, settled, login, editing = Chromium.wait, Chromium.settled, Chromium.login, Chromium.editing

    def go(self, path, settle=0.0):
        try:
            self.cmd('browsingContext.navigate', context=self.tab, url=self.base + path, wait='complete')
        except RuntimeError:            # (a page that answers with an error is still a page: what it shows is looked at)
            pass
        self.settled()
        if settle:
            self.wait(settle)

    def size(self, width, height=900):
        self.cmd('browsingContext.setViewport', context=self.tab, viewport={'width': width, 'height': height})

    def shot(self, file, selector=None):
        clip = {'clip': {'type': 'element', 'element': self.cmd('browsingContext.locateNodes', context=self.tab, locator={'type': 'css', 'value': selector})['nodes'][0]}} if selector else {}
        with open(file, 'wb') as out:
            out.write(base64.b64decode(self.cmd('browsingContext.captureScreenshot', context=self.tab, **clip)['data']))

    def _act(self, kind, name, actions, **parameters):
        self.cmd('input.performActions', context=self.tab, actions=[{'type': kind, 'id': name, **({'parameters': parameters} if parameters else {}), 'actions': actions}])

    def _pointer(self, *actions):
        self._act('pointer', 'mouse', list(actions), pointerType='mouse')

    def move(self, x, y):
        self._pointer({'type': 'pointerMove', 'x': round(x), 'y': round(y), 'duration': 0})

    def click(self, x, y, times=1, button='left', held=False):
        which = 2 if button == 'right' else 0
        to = [] if held else [{'type': 'pointerMove', 'x': round(x), 'y': round(y), 'duration': 0}]
        self._pointer(*to, *([{'type': 'pointerDown', 'button': which}, {'type': 'pointerUp', 'button': which}] * times))          # (in one go: two clicks asked for apart are no double-click to it)
        self.wait(0.15)

    def _mouse(self, kind, x, y, button='left', **more):
        """A drag a piece at a time, as a check asks it of a Chromium: mousePressed, mouseMoved, mouseReleased."""
        does = {'mousePressed': 'pointerDown', 'mouseReleased': 'pointerUp'}.get(kind)
        self._pointer({'type': 'pointerMove', 'x': round(x), 'y': round(y), 'duration': 0}, *([{'type': does, 'button': 2 if button == 'right' else 0}] if does else []))

    def _alt(self, down):
        self._act('key', 'keys', [{'type': 'keyDown' if down else 'keyUp', 'value': '\ue00a'}])

    def drag(self, x, y, dx, dy, steps=6, alt=False, midway=None):
        alt_key = lambda kind: self._act('key', 'keys', [{'type': kind, 'value': '\ue00a'}])
        moves = [{'type': 'pointerMove', 'x': round(x + dx * step / steps), 'y': round(y + dy * step / steps), 'duration': 40} for step in range(1, steps + 1)]
        try:                        # (what is pressed stays pressed from one of these to the next)
            if alt is True:
                alt_key('keyDown')
            half = max(1, steps // 2)
            self._pointer({'type': 'pointerMove', 'x': round(x), 'y': round(y), 'duration': 0}, {'type': 'pointerDown', 'button': 0}, *moves[:half])
            if alt == 'late':
                alt_key('keyDown')
                self._pointer(*moves[half:half + 1])          # (a LibreWolf keeps Shift, Ctrl and Alt themselves from every page, for privacy: that one is held is heard with the next move)
                half += 1
            if midway:
                midway()
            self._pointer(*moves[half:], {'type': 'pause', 'duration': 80}, {'type': 'pointerUp', 'button': 0})          # (held still for a moment, as Chromium's is: let go of on the move, a map glides on)
            if alt:
                alt_key('keyUp')
        except Exception:           # (whatever went wrong on the way, nothing is left pressed for what follows)
            self.cmd('input.releaseActions', context=self.tab)
            raise
        self.wait(0.25)

    def wheel(self, x, y, turn):
        self._act('wheel', 'wheel', [{'type': 'scroll', 'x': round(x), 'y': round(y), 'deltaX': 0, 'deltaY': round(turn)}])
        time.sleep(0.25)

    def key(self, name, ctrl=False, alt=False):
        value, held = KEYS.get(name, (0, name))[1], (['\ue009'] if ctrl else []) + (['\ue00a'] if alt else [])
        self._act('key', 'keys', [*({'type': 'keyDown', 'value': k} for k in held), {'type': 'keyDown', 'value': value}, {'type': 'keyUp', 'value': value},
                                  *({'type': 'keyUp', 'value': k} for k in reversed(held))])
        self.wait(0.1)

    type = Chromium.type

    def paste(self, text):
        self.js(f"document.execCommand('insertText', false, {json.dumps(text)})")

    def work(self):
        return None

    def forget(self):
        try:
            self.cmd('storage.deleteCookies')
        except RuntimeError:
            pass


def Browser(base, port=None):
    """The browser to drive: a Chromium, or with GENESEEER_BROWSER=firefox a Firefox, on its usual port unless one
    is given (or GENESEEER_BROWSER_PORT names another: one browser apiece for checks run side by side)."""
    port = port or int(os.environ.get('GENESEEER_BROWSER_PORT') or 0) or None
    if os.environ.get('GENESEEER_BROWSER', '').lower() == 'firefox':
        return Firefox(base, port or 9340)
    return Chromium(base, port or 9333)


def password_for(name):
    """The password to log in with: GENESEEER_PASSWORD if it is set, or asked for (and not shown)."""
    import getpass
    return os.environ.get('GENESEEER_PASSWORD') or getpass.getpass(f'Password for {name}: ')
