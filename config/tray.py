"""The tray icon: shows that Geneseeer is running, with a menu to open it, restart it or shut it down.

It speaks the desktop's tray protocol (StatusNotifierItem, plus dbusmenu for the menu) directly over D-Bus,
with one small library and no GUI toolkit. KDE shows such icons as they are; Ubuntu's GNOME shows them
through its AppIndicator extension, which it ships switched on. Plain GNOME has no tray at all; there the
command says so and opens the Server page instead.

When the server comes back from a restart and the program on disk is newer than the one this icon was started
from (an update), the icon starts itself afresh from it too.

The icon only *controls* the server, through the data folder (the same way `geneseeer stop` does). It starts
one if none is running. While the server runs the icon cannot be closed from its menu, so a running server
always shows; once the server is shut down the menu offers to close the icon.
"""
import os
import sys
import time
import webbrowser

from jeepney import DBusAddress, HeaderFields, MessageType, new_error, new_method_call, new_method_return, new_signal
from jeepney.bus_messages import message_bus
from jeepney.io.blocking import open_dbus_connection

from . import hosting

ITEM, MENU = '/StatusNotifierItem', '/MenuBar'
SNI, DBUSMENU, PROPS = 'org.kde.StatusNotifierItem', 'com.canonical.dbusmenu', 'org.freedesktop.DBus.Properties'
WATCHER = DBusAddress('/StatusNotifierWatcher', bus_name='org.kde.StatusNotifierWatcher', interface='org.kde.StatusNotifierWatcher')


def picture(size, on):
    """The icon: this copy's logo if it has one of its own, and otherwise the mark that comes with the program,
    in this copy's colors, on nothing (the panel shows through). All gray when the server is stopped."""
    from inventory import appearance
    logo = appearance.logo_file()
    if logo:
        try:
            return picture_of(logo, size, on)
        except Exception:               # a logo that cannot be read is no reason to have no icon
            pass
    from inventory.geometry import inside
    from inventory.icons import mark_outlines
    disc, eye, needle, pivot, dot = mark_outlines()
    colors = appearance.palette()
    ink, south = (appearance.parts(colors['bar']), appearance.parts(colors['highlight'])) if on else ((120, 128, 124), (176, 182, 179))

    def color_at(x, y):                 # x, y in the mark's own 100 by 100 box; None where nothing is drawn
        if inside(needle, x, y):
            return ink if inside(dot, x, y) else None if inside(pivot, x, y) else ink if y < 50 else south
        return ink if inside(disc, x, y) and not inside(eye, x, y) else None

    # Each pixel: how much of it the mark covers, and in what color. Then a thin pale edge is laid under the mark
    # (and so fills the eye), which is what keeps a dark mark readable on a dark panel; on a light one it is
    # all but invisible.
    grid, scale, edge = 3, 0.9, max(1, size // 24)
    cover, color = {}, {}
    for y in range(size):
        for x in range(size):
            red = green = blue = n = 0
            for sy in range(grid):
                for sx in range(grid):
                    px, py = (x + (sx + .5) / grid) * 100 / size, (y + (sy + .5) / grid) * 100 / size
                    c = color_at((px - 50) / scale + 50, (py - 50) / scale + 50)
                    if c:
                        red, green, blue, n = red + c[0], green + c[1], blue + c[2], n + 1
            cover[x, y], color[x, y] = n / grid ** 2, (red // max(n, 1), green // max(n, 1), blue // max(n, 1))
    out = bytearray()
    for y in range(size):
        for x in range(size):
            near = max(cover.get((x + dx, y + dy), 0) for dx in range(-edge, edge + 1) for dy in range(-edge, edge + 1))
            a, pale = cover[x, y], 0.85 * near
            alpha = a + pale * (1 - a)
            mix = [round((c * a + 245 * pale * (1 - a)) / alpha) if alpha else 0 for c in color[x, y]]
            out += bytes((round(255 * alpha), *mix))            # ARGB, as the protocol asks
    return (size, size, bytes(out))


def picture_of(logo, size, on):
    """A logo of this copy's own as the icon: fitted into the square, with the same thin pale edge under it, and
    gray when the server is stopped."""
    from PIL import Image, ImageFilter, ImageOps
    with Image.open(logo) as given:
        given = given.convert('RGBA')
    given.thumbnail((round(size * 0.92), round(size * 0.92)), Image.Resampling.LANCZOS)
    icon = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    icon.paste(given, ((size - given.width) // 2, (size - given.height) // 2))
    alpha = icon.getchannel('A')
    if not on:
        gray = ImageOps.grayscale(icon).point(lambda v: 110 + v * 80 // 255)
        icon = Image.merge('RGBA', (gray, gray, gray, alpha))
    edge = alpha.filter(ImageFilter.MaxFilter(2 * max(1, size // 24) + 1)).point(lambda v: round(v * 0.85))
    icon = Image.alpha_composite(Image.merge('RGBA', (*[Image.new('L', (size, size), 245)] * 3, edge)), icon)
    red, green, blue, alpha = icon.split()
    return (size, size, Image.merge('RGBA', (alpha, red, green, blue)).tobytes())         # ARGB, as the protocol asks


class Tray:
    def __init__(self):
        self.bus = open_dbus_connection(bus='SESSION')
        self.revision = 1
        self.was = None
        self.started, self.problem = 0, ''          # when a start was asked for, and why it failed if it did
        self.program = program_changed()            # the program this icon is running, as it was on disk when it started
        self.looked = False                         # whether the server's state has been looked at yet
        self.look = None                            # the name and the icons as they were last made: see dress
        self.dress()

    def dress(self):
        """Take up this copy's name, logo and colors as they stand (Settings → Appearance can change them while the
        icon is up). True if they have changed since the last look."""
        saved = hosting.load()
        look = (saved['site_name'], saved['logo'], saved['color_main'], saved['color_highlight'], bool(hosting.awaiting_setup()))
        if look == self.look:
            return False
        self.look, self.name = look, saved['site_name']
        self.icons = {on: [picture(24, on), picture(48, on)] for on in (True, False)}
        return True

    # ---------- the server, seen through the data folder ----------
    def info(self):
        return hosting.running()

    def url(self, path=''):
        info = self.info() or {}
        return f'http{"s" if info.get("https") else ""}://localhost:{info.get("port") or hosting.load()["port"]}/{path}'

    def to_open(self):
        """Where "open it" leads: the map, or, on a new copy nobody can log in to yet, its setup page."""
        word = hosting.awaiting_setup()
        return self.url(f'welcome/{word}/' if word else '')

    def start(self):
        self.started, self.problem = time.time(), ''
        hosting.launch()

    def tell(self, what):
        info = self.info()
        try:
            if info:
                os.kill(info['pid'], hosting.signal_for(what, info))
        except OSError:                 # it went in the meantime, or it runs under another account
            pass

    # ---------- what the desktop asks for ----------
    def item_properties(self):
        on = bool(self.info())
        text = f'Running at {self.url()}' if on else self.problem or 'Stopped'
        return {
            'Category': ('s', 'ApplicationStatus'), 'Id': ('s', 'geneseeer'), 'Title': ('s', self.name),
            'Status': ('s', 'Active'), 'WindowId': ('i', 0), 'ItemIsMenu': ('b', False), 'Menu': ('o', MENU),
            'IconName': ('s', ''), 'IconPixmap': ('a(iiay)', self.icons[on]),
            'OverlayIconName': ('s', ''), 'OverlayIconPixmap': ('a(iiay)', []),
            'AttentionIconName': ('s', ''), 'AttentionIconPixmap': ('a(iiay)', []), 'AttentionMovieName': ('s', ''),
            'IconThemePath': ('s', ''), 'ToolTip': ('(sa(iiay)ss)', ('', [], self.name, text)),
        }

    def entries(self):
        """The menu: (id, label, enabled, what it does). A label of None is a dividing line."""
        on = bool(self.info())
        return [
            (1, f'{self.name} is running · port {self.info()["port"]}' if on else self.problem or f'{self.name} is stopped', False, None),
            (2, None, True, None),
            (3, f'Set up {self.name}…' if hosting.awaiting_setup() else 'Open map', on, lambda: webbrowser.open(self.to_open())),
            (4, 'Server settings', on, lambda: webbrowser.open(self.url('settings/server/'))),
            (5, None, True, None),
            (6, 'Restart', on, lambda: self.tell('restart')),
            (7, 'Shut down', True, lambda: self.tell('stop')) if on else (7, f'Start {self.name}', True, self.start),
        ] + ([] if on else [(8, None, True, None), (9, 'Quit', True, lambda: sys.exit(0))])

    def node(self, entry):
        ident, label, enabled, _ = entry
        props = {'type': ('s', 'separator')} if label is None else {'label': ('s', label), 'enabled': ('b', enabled)}
        return (ident, props, [])

    def layout(self):
        children = [('(ia{sv}av)', self.node(e)) for e in self.entries()]
        return (self.revision, (0, {'children-display': ('s', 'submenu')}, children))

    def click(self, ident):
        for entry in self.entries():
            if entry[0] == ident and entry[2] and entry[3]:
                entry[3]()

    def answer(self, msg):
        f = msg.header.fields
        path, iface, member = f.get(HeaderFields.path), f.get(HeaderFields.interface), f.get(HeaderFields.member)
        reply = lambda sig=None, body=(): self.bus.send(new_method_return(msg, sig, body))
        if iface == PROPS:
            props = self.item_properties() if path == ITEM else {
                'Version': ('u', 3), 'TextDirection': ('s', 'ltr'), 'Status': ('s', 'normal'), 'IconThemePath': ('as', [])}
            if member == 'GetAll':
                return reply('a{sv}', (props,))
            if member == 'Get' and msg.body[1] in props:
                return reply('v', (props[msg.body[1]],))
        elif iface == SNI and member in ('Activate', 'SecondaryActivate'):
            if self.info():
                webbrowser.open(self.to_open())
            return reply()
        elif iface == SNI and member in ('ContextMenu', 'Scroll'):
            return reply()
        elif iface == DBUSMENU:
            if member == 'GetLayout':
                return reply('u(ia{sv}av)', self.layout())
            if member == 'GetGroupProperties':
                wanted = msg.body[0]
                nodes = [self.node(e) for e in self.entries() if not wanted or e[0] in wanted]
                return reply('a(ia{sv})', ([(n[0], n[1]) for n in nodes],))
            if member == 'GetProperty':
                props = next((self.node(e)[1] for e in self.entries() if e[0] == msg.body[0]), {})
                return reply('v', (props.get(msg.body[1], ('s', '')),))
            if member == 'Event':
                reply()
                if msg.body[1] == 'clicked':
                    self.click(msg.body[0])
                return None
            if member == 'EventGroup':
                reply('ai', ([],))
                for ident, event, _, _ in msg.body[0]:
                    if event == 'clicked':
                        self.click(ident)
                return None
            if member == 'AboutToShow':
                return reply('b', (False,))
            if member == 'AboutToShowGroup':
                return reply('aiai', ([], []))
        elif iface == 'org.freedesktop.DBus.Peer' and member == 'Ping':
            return reply()
        elif iface == 'org.freedesktop.DBus.Introspectable':
            return reply('s', ('<node/>',))
        return self.bus.send(new_error(msg, 'org.freedesktop.DBus.Error.UnknownMethod'))

    def refresh(self):
        """Tell the desktop when the server has started or stopped, so the icon and menu follow."""
        now = (self.info() or {}).get('pid')
        if not now and self.started and not self.problem and time.time() - self.started > 6:
            # Asked to start and it has not: the server's log says why (usually the port is taken).
            try:
                last = (hosting.DATA / 'geneseeer.log').read_text(errors='replace').splitlines()[-1]
            except (OSError, IndexError):
                last = ''
            self.problem = 'Could not start' + (': ' + last.split('Could not start: ', 1)[1].split(' (')[0] if 'Could not start: ' in last else '')
            now = -1
        if now == self.was and not self.dress():
            return
        if now and now > 0:
            # A new copy, started from this icon (the program was double-clicked): its setup page is opened, since
            # an icon in the tray says nothing of what to do next.
            if self.started and hosting.awaiting_setup():
                webbrowser.open(self.to_open())
            self.started, self.problem = 0, ''
            if self.looked and program_changed() != self.program:
                self.start_afresh()             # the server has come back from an update: so does its icon
        self.was, self.looked = now, True
        self.revision += 1
        item = DBusAddress(ITEM, interface=SNI)
        for name in ('NewIcon', 'NewToolTip'):
            self.bus.send(new_signal(item, name))
        self.bus.send(new_signal(DBusAddress(MENU, interface=DBUSMENU), 'LayoutUpdated', 'ui', (self.revision, 0)))

    def start_afresh(self):
        """The program on disk has been replaced by a newer one: this icon gives way to one started from it."""
        self.bus.close()                        # lets go of the icon's name, so the new one can take it
        if hosting.FROZEN:
            hosting.launch(['tray'])            # (the binary cannot start over in place: see cli.start_again)
            sys.exit(0)
        os.execv(sys.executable, [sys.executable] + sys.argv)

    def run(self):
        if self.bus.send_and_get_reply(message_bus.RequestName('org.geneseeer.Tray', 4)).body[0] not in (1, 4):
            return 'already'                    # one icon is enough
        name = f'org.kde.StatusNotifierItem-{os.getpid()}-1'
        self.bus.send_and_get_reply(message_bus.RequestName(name))
        reply = self.bus.send_and_get_reply(new_method_call(WATCHER, 'RegisterStatusNotifierItem', 's', (name,)))
        if reply.header.message_type == MessageType.error:
            return 'no tray'
        if not self.info():
            self.start()
        while True:
            try:
                msg = self.bus.receive(timeout=2)
            except TimeoutError:
                msg = None
            if msg is not None and msg.header.message_type == MessageType.method_call:
                self.answer(msg)
            self.refresh()


def program_changed():
    """When the program was last replaced on disk: the binary, or from source this file."""
    try:
        return os.path.getmtime(sys.executable if hosting.FROZEN else __file__)
    except OSError:
        return 0


def main():
    try:
        icon = Tray()
    except (OSError, KeyError) as e:            # no desktop session to talk to
        result = f'no desktop ({e})'
    else:
        try:
            result = icon.run()
        except (ConnectionError, EOFError):     # the desktop session ended (logging out): so does the icon
            return
    if result == 'already':
        print('The Geneseeer icon is already in the tray.')
        return
    # No tray on this desktop: make sure the server is running and open the Server page, which does it all.
    if not hosting.running():
        hosting.launch()
        for _ in range(40):                     # give it a moment to come up before opening the page
            if hosting.running():
                break
            time.sleep(0.25)
    info = hosting.running()
    if not info:
        print(f'This desktop does not support tray icons ({result}), and Geneseeer did not start: see geneseeer.log in {hosting.DATA}.')
        return
    word = hosting.awaiting_setup()
    print(f'This desktop does not support tray icons ({result}). Geneseeer is running; opening its {"setup" if word else "Server"} page instead.')
    webbrowser.open(f'http{"s" if info.get("https") else ""}://localhost:{info["port"]}/{f"welcome/{word}/" if word else "settings/server/"}')
