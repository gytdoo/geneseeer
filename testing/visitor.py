"""Someone at a browser, as a script: opens a running copy's pages and sends what those pages send.

Nothing here reaches into a copy any other way than a browser does. walk.py uses it to walk a built binary
through what it does, and it serves as well for entering a whole installation's buildings, one form and
one click on the map at a time, the way a person would enter them.

    me = Visitor('http://127.0.0.1:8001')
    me.set_up(word, 'admin', password)          # a new copy: its setup link
    me.login('admin', password)
    me.save('/settings/buildings/', newbuilding='Main Office')            # a page's Save
    room = me.api('POST', '/api/rooms/', floor=1, points=[...]) # what the map sends
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.cookiejar import CookieJar


class Refused(Exception):
    """The copy said no to something: what it said."""


# What a map's Save sends of where each kind of thing stands and runs (map.js: SENT).
SENT = {'rooms': ['points'], 'devices': ['x', 'y', 'route', 'aim', 'reach', 'holder', 'slot', 'units', 'place'], 'jacks': ['x', 'y', 'route'], 'cables': ['route']}


def differing(saved, now):
    """What differs between a floor as it is saved and as the map has it after changes there: what the map's Save
    sends of where things stand and run."""
    out = {'rooms': {}, 'devices': {}, 'jacks': {}, 'cables': {}}
    for kind, fields in SENT.items():
        was = {o['id']: o for o in saved[kind]}
        for o in now[kind]:
            changed = {f: o[f] for f in fields if o['id'] in was and o[f] != was[o['id']][f]}
            if changed:
                out[kind][str(o['id'])] = changed['points'] if kind == 'rooms' else changed
    return out


def order(version):
    """A version as something to compare, as config/update.py orders them: 1.0.0-rc.1 < 1.0.0-rc.2 < 1.0.0 < 1.0.1. (A
    walk tells by it what a copy older than the walk has not got yet; written here, as a visitor knows nothing of the
    program's own code.)"""
    main, _, before = version.partition('-')
    numbers = tuple(int(n) for n in main.split('.'))
    return numbers + (0,) * (4 - len(numbers)), (1,) if not before else (0, *((0, int(part), '') if part.isdigit() else (1, 0, part) for part in before.split('.')))


class Visitor:
    def __init__(self, base):
        self.base = base.rstrip('/')
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.prefix = None              # what begins this copy's cookies' names, as its pages say (data-cookies)

    def cookie(self, name):
        """What one of the copy's cookies is called, by what it is (csrftoken, editing...): every copy names its own,
        and says how on each of its pages, the login page being asked for if none has been seen yet. (Pages that do
        not say leave the names as they are.)"""
        if self.prefix is None:
            self.ask('GET', '/accounts/login/')
            self.prefix = self.prefix or ''
        return self.prefix + name

    def token(self):
        return next((c.value for c in self.jar if c.name == self.cookie('csrftoken')), '')

    def ask(self, method, path, data=None, files=None, json_body=None, headers=None):
        """One request, as a browser makes it: (status, headers, body). data: a form's fields; files: {field:
        (file name, bytes, type)}, sent with them; json_body: what the map's script sends."""
        headers = dict(headers or {})
        body = None
        if json_body is not None:
            body = json.dumps(json_body).encode()
            headers.update({'Content-Type': 'application/json', 'X-CSRFToken': self.token()})
        elif files:
            mark = uuid.uuid4().hex
            parts = []
            for key, value in {**(data or {}), 'csrfmiddlewaretoken': self.token()}.items():
                parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
            for key, (name, content, kind) in files.items():
                parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="{key}"; filename="{name}"\r\nContent-Type: {kind}\r\n\r\n'.encode() + content + b'\r\n')
            body = b''.join(parts) + f'--{mark}--\r\n'.encode()
            headers.update({'Content-Type': f'multipart/form-data; boundary={mark}', 'X-CSRFToken': self.token()})
        elif data is not None or method in ('POST', 'DELETE', 'PATCH'):
            body = urllib.parse.urlencode({**(data or {}), 'csrfmiddlewaretoken': self.token()}, doseq=True).encode()
            headers.update({'X-CSRFToken': self.token()})
        request = urllib.request.Request(self.base + path, data=body, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=300) as answer:
                status, said, got = answer.status, answer.headers, answer.read()
        except urllib.error.HTTPError as e:
            status, said, got = e.code, e.headers, e.read()
        named = re.search(rb'<html[^>]*\sdata-cookies="([^"]*)"', got[:600])
        if named:
            self.prefix = named.group(1).decode()
        return status, said, got

    # ---------- getting in ----------

    def set_up(self, word, name, password):
        """A new copy's setup link: its first admin account is made, and this visitor is let in as it."""
        self.ask('GET', f'/welcome/{word}/')
        status, _, body = self.ask('POST', f'/welcome/{word}/', {'username': name, 'password1': password, 'password2': password})
        if b'id="map"' not in body:
            raise Refused(f'the setup link did not make the account ({status})')

    def login(self, name, password):
        self.ask('GET', '/accounts/login/')
        status, _, body = self.ask('POST', '/accounts/login/', {'username': name, 'password': password, 'next': '/'})
        if b'id="map"' not in body:
            raise Refused(f'{name} was not let in ({status})')

    def version(self):
        """Which version the copy says it is, on its Server page (to an admin): '' where it does not say."""
        said = re.search(rb'<span>Version</span> <b>([^<]+)</b>', self.ask('GET', '/settings/server/')[2])
        return said.group(1).decode() if said else ''

    # ---------- what the pages do ----------

    def page(self, path):
        """A page, as text. Refused if it does not open."""
        status, _, body = self.ask('GET', path)
        if status != 200:
            raise Refused(f'{path} answered {status}')
        return body.decode('utf-8', 'replace')

    def config(self):
        """What the map page is given to start with: the floors there are, the kinds of cable, and so on."""
        return json.loads(re.search(r'<script id="config" type="application/json">(.*?)</script>', self.page('/'), re.S).group(1))

    def save(self, path, files=None, **fields):
        """A page's Save (the header's): the fields that were changed, sent as its script sends them. Field names
        that are not Python names are given as save(path, **{'cable-phone': '#aa0000'}). Refused, with what the
        page would say, if the save is."""
        status, _, body = self.ask('POST', path, fields, files=files, headers={'X-Requested-With': 'fetch'})
        try:
            said = json.loads(body)
        except ValueError:
            raise Refused(f'{path} answered {status}: {body[:200]!r}') from None
        if not said.get('ok'):
            raise Refused(f'{path}: {said.get("message") or said}')
        return said

    def on_the_map(self, floor, then=None, **places):
        """A change on the map, the way the map makes it: nothing there is saved until Save. then: something the
        server works out (a device or jack moved, rooms reshaped, routes drawn automatically: see api_try), looked
        at first and then saved with whatever it led to. places: where things are put by hand (devices={id:
        {route: ...}} and so on), saved as they are. Returns what the look ahead said besides the floor."""
        told = {}
        if then:
            saved = self.api('GET', f'/api/floors/{floor}/')
            told = self.api('POST', f'/api/floors/{floor}/try/', pending=places, then=then)
            places = differing(saved, told.pop('floor'))
            told.pop('mine', None)              # (which things of that floor are this visit's own changes: the map's to know, with a page left open)
        self.api('POST', f'/api/floors/{floor}/changes/', **places)
        return told

    def api(self, method, path, **body):
        """What the map's script sends (JSON), and what it is told. Refused, with the message the map would show."""
        status, _, answer = self.ask(method, path, json_body=body if method != 'GET' else None)
        try:
            told = json.loads(answer)
        except ValueError:
            raise Refused(f'{method} {path} answered {status}: {answer[:200]!r}') from None
        if status >= 400:
            raise Refused(f'{method} {path}: {told.get("error") or told}')
        return told
