"""Walk a running copy of Geneseeer: its pages, each kind of change on the map, the lists' exports, files and
pictures uploaded, looked at and downloaded, map and catalog files, and a backup taken, downloaded, uploaded and restored.

    python3 testing/walk.py http://127.0.0.1:8785 NAME PASSWORD [--setup WORD] [--releases FOLDER] [--all]

NAME and PASSWORD are an admin login there; or, with --setup and the end of a new copy's setup link, the admin
account to make with that link first. An empty copy is given a building, rooms and devices to walk through;
one that has a building is walked as it stands. It is for a scratch copy, never the real one: it adds and deletes
things, loads a map file over the building and restores a backup. Each step is checked (the answer, what kind of
thing came back, what is in it); the steps that went wrong are printed, or every step with --all, and the exit
code says whether any did. A copy of a version older than the walk is not held to what came after it: what it
has not got is said in the last line, and not counted. (Not walked: People as contacts, exported and imported; an
account set up from the login page; a backup restored on the setup page, which would take a second new copy (a
file that is no backup is sent there, and refused); Downloads' folders and who their links let in; racks and
stacks. The automated tests and the checks in a browser have those.)

deploy/build.sh runs it against the binary it has just built, so nothing is called built that cannot do all of
this: what the binary leaves out to stay small (deploy/geneseeer.spec) was chosen by what this never loads.
"""
import hashlib
import html
import io
import json
import re
import secrets
import sys
import wave
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from visitor import Visitor, order  # noqa: E402  (found beside this file, however it was started)

BASE, USER, PASSWORD = sys.argv[1:4]
ALL = '--all' in sys.argv
SETUP = sys.argv[sys.argv.index('--setup') + 1] if '--setup' in sys.argv else ''
# A folder of releases (deploy/release.py) whose newest is signed, but not by this program's publisher: asking
# for updates there must end in its being refused, by the signature check inside the copy that is walked.
RELEASES = sys.argv[sys.argv.index('--releases') + 1] if '--releases' in sys.argv else ''
me = Visitor(BASE)
ask = me.ask                        # one request, as a browser makes it
wrong = []
later = []                          # steps of what came in a later version than the copy may be, gone wrong before it has said its version
version_walked, missing = '', {}    # what it says, and what came after that, which it has not got (step's since)


def step(name, got, want=200, has=None, kind=None, since=None):
    """since: (version, what) for a step of what came in that version. Gone wrong, it waits until the copy has said its
    version: one older than that has not got it, which is said plainly and not counted (distros.py walks the release
    before the newest with the newest walk); in any other, it is wrong."""
    status, headers, body = got
    ok = status == want and (has is None or (has if isinstance(has, bytes) else has.encode()) in body) and (kind is None or kind in headers.get('Content-Type', ''))
    line = f'{"ok  " if ok else "FAIL"} {name}: {status} {headers.get("Content-Type", "")[:40]} {len(body)} bytes' + ('' if ok else f'  <<< {body[:300]!r}')
    if not ok and since and not version_walked:
        later.append((name, line, since))
    elif not ok and since:
        judge(name, line, since)
    elif ALL or not ok:
        print(line)
    if not ok and not since:
        wrong.append(name)
    return body


def judge(name, line, since):
    """A step gone wrong of what came in a version (step's since): not counted in a copy older than that."""
    since, what = since
    try:
        older = order(version_walked) < order(since)
    except ValueError:                          # (a version not written as releases are: nothing is taken for older)
        older = False
    if older:
        missing[what] = since
    else:
        print(line)
        wrong.append(name)


def said(got):
    return json.loads(got) if got[:1] in (b'{', b'[') else {}


def picture(fmt, **more):
    from PIL import Image
    out = io.BytesIO()
    im = Image.new('RGB', (640, 480), (30, 120, 90))
    if fmt == 'GIF':
        im = im.convert('P')
    im.save(out, fmt, **more)
    return out.getvalue()


# ---------- a new copy: its setup link ----------
if SETUP:
    step('login page of a new copy', ask('GET', '/accounts/login/'), has='has not been set up yet')
    step('setup link, wrong', ask('GET', '/welcome/not-the-word/'), want=404, has='This setup link is not valid')
    step('setup link', ask('GET', f'/welcome/{SETUP}/'), has='name="password1"')
    restore = ('1.0.0-rc.2', 'the restore on the setup page')
    step('...or a backup restored there instead', ask('GET', f'/welcome/{SETUP}/'), has='name="backup"', since=restore)
    notes = {'backup': ('notes.zip', b'not a backup', 'application/zip')}
    step('setup link, a file that is no backup not restored', ask('POST', f'/welcome/{SETUP}/', {'step': 'restore'}, files=notes, headers={'X-Requested-With': 'fetch'}),
         has='This file is not a Geneseeer backup.', since=restore)
    step('...and the link still works', ask('GET', f'/welcome/{SETUP}/'), has='name="password1"')
    step('setup link, weak password', ask('POST', f'/welcome/{SETUP}/', {'username': USER, 'password1': 'short', 'password2': 'short'}), has='name="password1"')
    step('setup link makes the admin', ask('POST', f'/welcome/{SETUP}/', {'username': USER, 'password1': PASSWORD, 'password2': PASSWORD}), has='id="map"')
    step('setup link, spent', ask('GET', f'/welcome/{SETUP}/'), want=404, has='no longer valid')
    step('...and takes no backup', ask('POST', f'/welcome/{SETUP}/', {'step': 'restore'}, files=notes), want=404, has='no longer valid')
    step('welcome on the empty map', ask('GET', '/'), has='id="map"')
    ask('POST', '/accounts/logout/')

# ---------- logging in ----------
step('login page', ask('GET', '/accounts/login/'), has='name="username"')
step('wrong password', ask('POST', '/accounts/login/', {'username': USER, 'password': 'not it', 'next': '/'}), has='loginform')
status, headers, body = ask('POST', '/accounts/login/', {'username': USER, 'password': PASSWORD, 'next': '/'})
step('logged in', (status, headers, body), has='id="map"')
version_walked = me.version() or 'not said'
for waiting in later:
    judge(*waiting)
# Settings has seven sections since 1.3: it opens on Users & permissions, Buildings has an address of its own, and the
# map files are Buildings' (their page is gone; imports are still sent to its address). A copy from before is walked
# by the addresses it has: the release before the newest is, before it is updated (distros.py).
SEVEN = ask('GET', '/settings/buildings/')[0] == 200
USERS, BUILDINGS, ROOM_TYPES = ('/settings/', '/settings/buildings/', '/settings/types/rooms/') if SEVEN else ('/settings/users/', '/settings/', '/settings/roomtypes/')

# ---------- the map and its API ----------
config = lambda page: json.loads(re.search(rb'<script id="config" type="application/json">(.*?)</script>', page, re.S).group(1))
floors = config(body)['floors']
if not floors:                          # an empty copy: a building to walk through
    step('a building added', ask('POST', BUILDINGS, {'newbuilding': 'Walk School'}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
    floors = config(ask('GET', '/')[2])['floors']
fid = floors[0]['id']
floor = json.loads(step('floor', ask('GET', f'/api/floors/{fid}/'), kind='json'))
# What is typed into the map's panel for a room, a device or a wall jack of the floor, saved as the map's Save sends it.
typed = lambda kind, pk, **data: ask('POST', f'/api/floors/{fid}/changes/', json_body={'typed': {'kind': kind, 'id': pk, 'data': data}})
if not floor['rooms']:                  # ...with two rooms on a hall, a closet's worth of gear, and a few things plugged in
    of = lambda role, name='': next(t['id'] for t in floor['types'] if t['role'] == role and (not name or t['name'] == name))
    for number, name, kind, points in (('101', 'Lab', 'classroom', [[0, 0], [30, 0], [30, 20], [0, 20]]), ('102', 'Office', 'office', [[40, 0], [70, 0], [70, 20], [40, 20]]),
                                       ('', 'Hall', 'hallway', [[0, 20], [70, 20], [70, 28], [0, 28]])):
        step(f'room {name}', ask('POST', '/api/rooms/', json_body={'floor': fid, 'number': number, 'name': name, 'kind': kind, 'points': points}), want=201)
    put = lambda kind, name, x, y, **more: said(step(f'device {name}', ask('POST', '/api/devices/', json_body={'floor': fid, 'type': kind, 'name': name, 'x': x, 'y': y, **more}), want=201))
    switch, panel = put(of('switch'), 'Walk switch', 4, 4, port_count=24), put(of('panel'), 'Walk panel', 6, 4, port_count=24)
    ap, printer = put(of('', 'Access Point'), 'Walk AP', 55, 10, ip='10.9.9.9'), put(of('', 'Printer'), 'Walk printer', 60, 12, model='Walkmaker Printer 9000')
    put(of('camera'), 'Walk camera', 0, 24, aim=0, spread=70, reach=60)
    cart = put(of('cart'), 'Walk cart', 20, 10)
    step('a cart filled', typed('devices', cart['id'], contents=[{'quantity': 12, 'name': 'Walkmaker Tablet 5', 'notes': 'two cracked'}]), kind='json')
    step('wired through a jack and a panel', typed('devices', ap['id'], wiring={'jack': 'A', 'panel': panel['id'], 'panel_port': '3', 'switch': switch['id'], 'port': '7', 'vlan': '20'}), kind='json')
    step('...traced', ask('GET', f'/api/devices/{ap["id"]}/?edit=1'), has='"traced": true')
    step('a panel port recorded, by its own button', ask('PATCH', f'/api/devices/{panel["id"]}/', json_body={'panel_port': {'port': '9', 'state': 'on', 'switch': switch['id'], 'switch_port': '9'}}),
         kind='json')
    step('someone in a room', typed('rooms', said(ask('GET', f'/api/floors/{fid}/')[2])['rooms'][0]['id'], occupants=['Wanda Walker - Tester']), kind='json')
    step('every cable drawn, as a look ahead', ask('POST', f'/api/floors/{fid}/try/', json_body={'then': {'autoroute': {}}}), has='"drawn"')
    me.on_the_map(fid, {'autoroute': {}})           # ...and for good: looked at, then saved, as the map does it
    floor = json.loads(ask('GET', f'/api/floors/{fid}/')[2])
if ALL:
    print(f'     {len(floor["rooms"])} rooms, {len(floor["devices"])} devices, {len(floor["jacks"])} jacks, {len(floor["cables"])} cables')
for d in floor['devices'][:12]:
    step(f'device {d["id"]}', ask('GET', f'/api/devices/{d["id"]}/?edit=1'), kind='json')
roles = {t['id']: t['role'] for t in floor['types']}
for role in ('switch', 'panel', 'camera', 'cart'):
    d = next((d for d in floor['devices'] if roles.get(d['type']) == role), None)
    if d:
        step(f'a {role}', ask('GET', f'/api/devices/{d["id"]}/'), kind='json')
for j in floor['jacks'][:4]:
    step(f'jack {j["id"]}', ask('GET', f'/api/jacks/{j["id"]}/?edit=1'), kind='json')
step('models for the picker', ask('GET', '/api/models/'), kind='json')
step('search', ask('GET', '/api/search/?q=lab'), kind='json')
step('search for an address', ask('GET', '/api/search/?q=10.'), kind='json')
plain = next(d for d in floor['devices'] if not roles.get(d['type']))
other = next(d for d in floor['devices'] if not roles.get(d['type']) and d['id'] != plain['id'])
room = floor['rooms'][0]
step('a room saved', typed('rooms', room['id'], notes=room['notes']), kind='json')
step('a device renamed', typed('devices', plain['id'], name=plain['name'] + ' x'), kind='json')
step('...and back', typed('devices', plain['id'], name=plain['name']), kind='json')
step('a bad address refused', typed('devices', plain['id'], ip='not an address'), want=400)
step('links to the pages it serves', typed('devices', plain['id'], ip='10.9.9.9', links=[{'label': '', 'at': ':8443/ui'}, {'label': 'Console', 'at': 'console.example.org'}]), kind='json')
step('...linked at its address', ask('GET', f'/api/devices/{plain["id"]}/?edit=1'), has='"url": "https://10.9.9.9:8443/ui"')
step('a link no browser could open, refused', typed('devices', plain['id'], links=[{'at': 'javascript:alert(1)'}]), want=400, has='not an address a link can open')
step('...and back to what its type says', typed('devices', plain['id'], ip=plain['ip'], links=None), kind='json')
made = json.loads(step('a device placed', ask('POST', '/api/devices/', json_body={'floor': fid, 'type': plain['type'], 'name': 'Walk device', 'x': plain['x'] + 3, 'y': plain['y'] + 3}), want=201))
step('a cable to another device', typed('devices', made['id'], cables=[{'kind': 'hdmi', 'to_device': other['id']}, {'kind': 'phone', 'new_jack': 'WK'}]), kind='json')
now = json.loads(step('...listed with it', ask('GET', f'/api/devices/{made["id"]}/'), has='"kind": "hdmi"'))
cable = now['cables'][0]['id']
step('its route drawn and saved', ask('POST', f'/api/floors/{fid}/changes/', json_body={'cables': {cable: {'route': [[made['x'], made['y'] + 5], [other['x'], other['y']]]}}}), kind='json')
step('auto-routed, as a look ahead', ask('POST', f'/api/floors/{fid}/try/', json_body={'then': {'autoroute': {'cable': cable}}}), has='"drawn": 1')
step('moved, cables following, as a look ahead', ask('POST', f'/api/floors/{fid}/try/', json_body={'pending': {'cables': {cable: {'route': []}}}, 'then': {'device': made['id'], 'x': made['x'] + 1, 'y': made['y']}}), has='"floor"')
step('a save of what was typed and what was moved', ask('POST', f'/api/floors/{fid}/changes/', json_body={'devices': {made['id']: {'x': made['x'] + 1, 'y': made['y']}}, 'cables': {cable: {'route': []}},
                                                                                              'typed': {'kind': 'devices', 'id': made['id'], 'data': {'notes': 'walked'}}}), kind='json')
step('a room that would overlap, refused', ask('POST', f'/api/floors/{fid}/try/', json_body={'then': {'rooms': {floor['rooms'][0]['id']: floor['rooms'][1]['points']}}}), want=400, has='overlap')
jack = json.loads(step('a jack placed', ask('POST', '/api/jacks/', json_body={'floor': fid, 'x': plain['x'] + 6, 'y': plain['y'], 'kind': 'hdmi', 'wiring': {'panel': other['id'], 'panel_port': 'HDMI 2'}}), want=201))
step('auto-route for one device', ask('POST', f'/api/floors/{fid}/try/', json_body={'then': {'autoroute': {'device': plain['id']}}}), has='"drawn"')
for fmt, more in (('PNG', {}), ('JPEG', {}), ('GIF', {}), ('WEBP', {})):
    step(f'a photo as {fmt}', ask('POST', f'/api/photos/devices/{made["id"]}/', files={'photo': (f'p.{fmt.lower()}', picture(fmt, **more), f'image/{fmt.lower()}')}), has='"photo"')
from PIL import Image
turned = Image.Exif()
turned[0x0112] = 6                      # as a phone held upright writes it
shown = json.loads(step('a photo from a phone, turned', ask('POST', f'/api/photos/devices/{made["id"]}/', files={'photo': ('p.jpg', picture('JPEG', exif=turned), 'image/jpeg')}), has='"photo"'))
kept = step('the photo served', ask('GET', shown['photo']), kind='image/webp')
with Image.open(io.BytesIO(kept)) as im:
    step('...upright, as WebP', (200 if (im.format, im.size) == ('WEBP', (480, 640)) else 500, {}, repr((im.format, im.size)).encode()))
step('not a picture refused', ask('POST', f'/api/photos/devices/{made["id"]}/', files={'photo': ('p.png', b'<svg onload=alert(1)>', 'image/png')}), want=400)
step('the photo taken off', ask('DELETE', f'/api/photos/devices/{made["id"]}/'), kind='json')
step('the jack deleted', ask('DELETE', f'/api/jacks/{jack["id"]}/'), kind='json')
step('the device deleted', ask('DELETE', f'/api/devices/{made["id"]}/'), kind='json')
left = [j['id'] for j in json.loads(ask('GET', f'/api/floors/{fid}/')[2])['jacks'] if j['label'] == 'WK']
for j in left:
    step('its phone jack deleted', ask('DELETE', f'/api/jacks/{j}/'), kind='json')

# ---------- inventory and people ----------
for path in ('/inventory/', '/inventory/?view=list', '/inventory/?view=list&q=lab&sort=-name', '/inventory/?show=all', '/people/', '/people/?q=a'):
    step(path, ask('GET', path), has='</html>')
gear = next((d for d in floor['devices'] if roles.get(d['type']) == 'switch'), None)
if gear:
    step('what is on a switch', ask('GET', f'/inventory/?view=list&export=csv&switch={gear["id"]}'), kind='text/csv')
for kind, sure in (('csv', 'text/csv'), ('xlsx', 'spreadsheetml'), ('pdf', 'application/pdf')):
    body = step(f'inventory as {kind}', ask('GET', f'/inventory/?export={kind}'), kind=sure)
    step(f'people as {kind}', ask('GET', f'/people/?export={kind}'), kind=sure)
    if kind == 'pdf':
        step('...a real PDF', (200 if body[:5] == b'%PDF-' and b'%%EOF' in body[-64:] else 500, {}, body[:20]))
        step('...in its own typeface, carried inside it', (200 if b'+DejaVuSans' in body and b'/FontFile2' in body else 500, {}, body[:20]))          # (exports.typeface: packed with the program)
    if kind == 'xlsx':
        step('...a real workbook', (200 if 'xl/workbook.xml' in zipfile.ZipFile(io.BytesIO(body)).namelist() else 500, {}, b''))
page = ask('GET', '/inventory/')[2].decode()
model = re.search(r'/inventory/models/(\d+)/', page)
person = re.search(r'/people/(\d+)/', ask('GET', '/people/')[2].decode())
if model:
    step('a model page', ask('GET', model.group(0)), has='</html>')
if person:
    step('a person page', ask('GET', person.group(0)), has='</html>')

# ---------- downloads: a general file, a model's, and a device's own ----------
fetch = {'X-Requested-With': 'fetch'}
step('/downloads/', ask('GET', '/downloads/'), has='</html>')
driver = b'MZ walked driver ' * 4096
step('a file added', ask('POST', '/downloads/', {'new-tag': 'Drivers', 'new-notes': 'walked'},
                         files={'new-file': ('walk-driver.exe', driver, 'application/octet-stream')}, headers=fetch), has='"ok": true')
listed = ask('GET', '/downloads/?q=walk-driver')[2].decode()
taken = re.search(r'/downloads/walk-driver\.exe(?=")', listed)          # (its address: where it is downloaded)
known = re.search(r'href="([^"]+)" data-down>walk-driver(?:<wbr>)?\.exe<', listed)          # (its own page: what is known of it)
step('...listed, its checksum on its own page', ask('GET', html.unescape(known.group(1))) if known else (None, {}, listed[-300:].encode()), has=hashlib.sha256(driver).hexdigest())
step('...downloaded whole', ask('GET', taken.group(0) if taken else '/downloads/nothing'), has=driver, kind='octet-stream')
step('...found by the search', ask('GET', '/api/search/?q=walk-driver'), has='"kind": "file"')
# What a file shows before it is downloaded, a kind to each of what reads them, and a picture's copies: the binary has to have
# brought the libraries for it.
shown = ('1.2.0', "a file's preview")
photo, packed, tone = picture('JPEG'), io.BytesIO(), io.BytesIO()
with zipfile.ZipFile(packed, 'w') as z:
    z.writestr('Drivers/walk-setup.inf', 'walked')
with wave.open(tone, 'wb') as w:
    w.setparams((1, 1, 8000, 8000, 'NONE', ''))
    w.writeframes(bytes(range(256)) * 31)
for name, body, shows in (('walk-photo.jpg', photo, '<b>640 × 480</b> pixels'), ('walk-list.csv', b'Room,Seats\r\n101,24\r\n', '<td>24</td>'), ('walk-packed.zip', packed.getvalue(), 'walk-setup.inf'),
                          ('walk-notes.txt', 'Le café est là'.encode('cp1252'), 'Le café est là'), ('walk-tone.wav', tone.getvalue(), '<audio src="/downloads/walk-tone.wav?as=view"')):
    step(f'{name} added', ask('POST', '/downloads/', {}, files={'new-file': (name, body, 'application/octet-stream')}, headers=fetch), has='"ok": true')
    step('...shown on its own level', ask('GET', f'/downloads/?file={name}'), has=shows, since=shown)
for size in ('thumb', 'picture'):
    step(f"the photo's {size}", ask('GET', f'/downloads/walk-photo.jpg?as={size}'), has=b'WEBPVP8', kind='image/webp', since=shown)
step('the photo opened at its address', ask('GET', '/downloads/walk-photo.jpg'), has=photo, kind='image/jpeg', since=shown)
step('...saved', ask('GET', '/downloads/walk-photo.jpg?as=save'), has=photo, kind='octet-stream')
step('...on a card', ask('GET', '/downloads/?view=cards'), has='<img src="/downloads/walk-photo.jpg?as=thumb', since=shown)
step('a part of the recording, as a player asks', ask('GET', '/downloads/walk-tone.wav?as=view', headers={'Range': 'bytes=44-99'}), want=206, has=bytes(range(56)), kind='audio/wav', since=shown)
holder = next((d for d in floor['devices']), None)
taken_at = lambda f: f.get('take') or f.get('url') or '/downloads/nothing'          # (where a file of a device's panel is downloaded: up to 1.1, its address)
if holder:
    put = said(step('a file put on a device', ask('POST', '/api/files/', {'device': str(holder['id'])}, files={'file': ('walk-config.txt', b'hostname walked', 'text/plain')}), want=201, kind='json'))
    step('...in its panel', ask('GET', f'/api/devices/{holder["id"]}/'), has='walk-config.txt')
    step('...among the device files', ask('GET', '/downloads/models/'), has='walk-config.txt')
    step('...downloaded', ask('GET', taken_at((put.get('files') or [{}])[0])), has=b'hostname walked')
    other = said(step('another put on it', ask('POST', '/api/files/', {'device': str(holder['id'])}, files={'file': ('walk-other.txt', b'gone soon', 'text/plain')}), want=201, kind='json'))
    gone = next((f for f in other.get('files', []) if f['filename'] == 'walk-other.txt'), {'id': 0})
    step('...deleted', ask('DELETE', f'/api/files/{gone["id"]}/'), kind='json')
    step('...and gone', ask('GET', taken_at(gone)), want=404)
modeled = next((d for d in floor['devices'] if d.get('model')), None)
if modeled:
    step("a model's file added on Downloads", ask('POST', '/downloads/models/', {'new-for': 'model', 'new-model': modeled['model']},
                                                files={'new-file': ('walk-model.bin', b'firmware walked', 'application/octet-stream')}, headers=fetch), has='"ok": true')
    step('...in the panel of a device of it', ask('GET', f'/api/devices/{modeled["id"]}/'), has='walk-model.bin')
    every = said(step('a file put on a device for every device of its model', ask('POST', '/api/files/', {'device': str(modeled['id']), 'for': 'model'},
                                                                                files={'file': ('walk-every.bin', b'for all of them', 'application/octet-stream')}), want=201, kind='json'))
    gone = next((f for f in every.get('model_files', []) if f['filename'] == 'walk-every.bin'), {'id': 0})
    step('...deleted from its panel', ask('DELETE', f'/api/files/{gone["id"]}/?device={modeled["id"]}'), kind='json')
    step('...and gone', ask('GET', taken_at(gone)), want=404)
    step("a model's file added on its own page", ask('POST', f'/inventory/models/{modeled["model_id"]}/', {'new-for': 'model', 'new-model-id': str(modeled['model_id'])},
                                                   files={'new-file': ('walk-page.bin', b'from its page', 'application/octet-stream')}, headers=fetch), has='"ok": true')
    step("...on the model's page", ask('GET', f'/inventory/models/{modeled["model_id"]}/'), has='walk-page')
if person:
    step("a staff member's file added on their page", ask('POST', person.group(0), {'new-for': 'person', 'new-person-id': person.group(1)},
                                                       files={'new-file': ('walk-lesson.docx', b'lesson walked', 'application/octet-stream')}, headers=fetch), has='"ok": true')
    theirs = re.search(r'href="(/downloads/people/[^"?]+/)"', step('...on their page', ask('GET', person.group(0)), has='walk-lesson').decode())
    step("...in Users", ask('GET', theirs.group(1) if theirs else '/downloads/people/nobody/'), has='walk-lesson')

# ---------- settings ----------
for path in (BUILDINGS, ROOM_TYPES, '/settings/types/', '/settings/types/?sort=-used', USERS, '/settings/appearance/', *(() if SEVEN else ('/mapfiles/',)), '/settings/backups/', '/settings/server/', '/settings/activity/', '/settings/activity/?kind=login', '/design/'):
    step(path, ask('GET', path), has='</html>')
step('licenses', ask('GET', '/settings/server/?licenses'), has='MIT License', kind='text/plain')
step('the log', ask('GET', '/settings/activity/?download=1'), kind='zip')
step('a look saved', ask('POST', '/settings/appearance/', {'site_name': 'Walked copy', 'color_main': '#1d4ed8', 'cable-phone': '#aa0000'}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
step('a logo', ask('POST', '/settings/appearance/', {}, files={'logo': ('logo.png', picture('PNG'), 'image/png')}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
page = ask('GET', '/')[2].decode()
logo = re.search(r'/brand/logo-[0-9a-f]+\.png', page)
step('the name and colors on a page', (200 if 'Walked copy' in page and '--main:#1d4ed8' in page and logo else 500, {}, page[:300].encode()))
step('the logo served', ask('GET', logo.group(0) if logo else '/brand/none'), kind='image/png')
step('the look put back', ask('POST', '/settings/appearance/', {'site_name': 'Geneseeer', 'colors-reset': 'on', 'cables-reset': 'on', 'logo-remove': 'on'}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
mark = re.search(r'/brand/mark-[0-9a-f]+\.svg', ask('GET', '/')[2].decode())
step('the mark served', ask('GET', mark.group(0) if mark else '/brand/none'), kind='svg')
step('a login security setting, not saved without the password', ask('POST', USERS, {'throttle_tries': '9'}, headers={'X-Requested-With': 'fetch'}), has='"password": true')
step('...saved with it', ask('POST', USERS, {'throttle_tries': '9', 'confirm-password': PASSWORD}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
step('a type added', ask('POST', '/settings/types/', {'new-name': f'Walk type {secrets.token_hex(3)}', 'new-icon': 'other', 'new-color': '#123456', 'new-connection': 'none'}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
new_account = {'newlogin-username': 'walked', 'newlogin-role': 'email', 'newlogin-password1': 'Walk-Account-Pass-29', 'newlogin-password2': 'Walk-Account-Pass-29'}
step('an account, asked for the password before it is added', ask('POST', USERS, new_account, headers=fetch), has='"password": true')
step('an account added', ask('POST', USERS, {**new_account, 'confirm-password': PASSWORD}, headers=fetch), has='"ok": true')
users = ask('GET', USERS)[2].decode()
walked = re.search(r'aria-controls="perms(\d+)" title="Permissions of walked"', users)          # (its row opens onto its permissions)
w = f'user{walked.group(1) if walked else 0}-'
step('...its permissions in its row', (200, {}, users.encode()), has=f'name="{w}p-people"')
step('...given its own', ask('POST', USERS, {f'{w}role': 'custom', f'{w}p-people': 'edit', 'confirm-password': PASSWORD}, headers=fetch), has='"ok": true')
step('...as its row says', ask('GET', USERS), has=f'name="{w}p-people" value="edit" data-perm="people" checked')
step('...deleted', ask('POST', USERS, {f'{w}remove': 'on', 'confirm-password': PASSWORD}, headers=fetch), has='"ok": true')
step("the email logins' permissions changed", ask('POST', USERS, {'email-p-people_phone': 'on', 'confirm-password': PASSWORD}, headers=fetch), has='"ok": true')
step('...and put back', ask('POST', USERS, {'email-p-people_phone': '', 'confirm-password': PASSWORD}, headers=fetch), has='"ok": true')
# (Switched from however the copy has them, and back: a new copy has them off, a copy in use may have them on.)
was_on = b'people can log in' in ask('GET', USERS)[2]          # (said under the switch while they are on)
flip, back, now = ('', 'on', 'off') if was_on else ('on', '', 'on')
step(f'email logins, not turned {now} without the password', ask('POST', USERS, {'email_logins': flip}, headers=fetch), has='"ok": false')
step(f'email logins turned {now}', ask('POST', USERS, {'email_logins': flip, 'confirm-password': PASSWORD}, headers=fetch), has='"ok": true')
if not was_on:
    step('...counted on the Users page', ask('GET', USERS), has='people can log in')
step('...and back as they were', ask('POST', USERS, {'email_logins': back, 'confirm-password': PASSWORD}, headers=fetch), has='"ok": true')
if was_on:
    step('...counted on the Users page', ask('GET', USERS), has='people can log in')
step('choosing a password', ask('GET', '/accounts/password/'), has='Current password')

# ---------- files ----------
building = floors[0]['building_id']
saved = step('a map file', ask('GET', f'/mapfiles/{building}/export/'), kind='json')
step('...looked into', ask('POST', '/mapfiles/', {'look': '1'}, files={'file': ('map.json', saved, 'application/json')}), has='has not been imported')
step('...loaded over the building', ask('POST', '/mapfiles/', {'replace': 'on'}, files={'file': ('map.json', saved, 'application/json')}), has='Imported')
if holder:                          # the device's file came back with the building: the map file names it, and it is still here
    again = re.search(r'/downloads/devices/\d+/walk-config\.txt(?=")', ask('GET', '/downloads/models/?q=walk-config')[2].decode())
    step("...with the devices' files", ask('GET', again.group(0) if again else '/downloads/nothing'), has=b'hostname walked')
packed = step('the catalog', ask('GET', '/mapfiles/catalog/'), kind='zip')
step('...brought back in', ask('POST', '/mapfiles/', {'catalog': '1'}, files={'file': ('catalog.zip', packed, 'application/zip')}), has='Imported ')

# ---------- backups ----------
# (Since 1.3 the Backups page answers for them, Back up now with nothing changed keeps the newest as a manual one, and
# an upload is only added to the list, to be restored from its own page; in 1.2 the Server page did, and restored it.)
OWN = b'id="places"' in ask('GET', '/settings/backups/')[2]
AT = '/settings/backups/' if OWN else '/settings/server/'
newest = lambda kind='': (sorted(re.findall(r'geneseeer-\d{8}-\d{6}' + (f'-{kind}' if kind else r'(?:-[a-z]+)*'), ask('GET', '/settings/backups/')[2].decode())) or ['none'])[-1]
step('a backup taken', ask('POST', AT, {'action': 'backup_take'}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
name = newest()
whole = step('...downloaded', ask('POST', AT, {'action': f'backup_download:{name}', 'confirm-password': PASSWORD}), kind='zip')
step('...not without the password', ask('POST', AT, {'action': f'backup_download:{name}'}, headers={'X-Requested-With': 'fetch'}), has='"ok": false')
step('...restored', ask('POST', AT, {'action': f'backup_restore:{name}', 'confirm-password': PASSWORD}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
step('still logged in', ask('GET', '/settings/backups/'), has='</html>')
step('...uploaded' + ('' if OWN else ' and restored'), ask('POST', AT, {'action': 'backup_upload', 'confirm-password': PASSWORD}, files={'file': ('backup.zip', whole, 'application/zip')}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
if OWN:
    uploaded = newest('uploaded')
    step('...listed, with a page of its own', ask('GET', f'/settings/backups/{uploaded}/'), has='Restore')
    step('...and restored from it', ask('POST', AT, {'action': f'backup_restore:{uploaded}', 'confirm-password': PASSWORD}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
step('the database checked', ask('POST', '/settings/server/', {'action': 'db_check'}, headers={'X-Requested-With': 'fetch'}), has='"ok": true')
kept = re.search(r'/downloads/walk-driver\.exe(?=")', ask('GET', '/downloads/?q=walk-driver')[2].decode())
step('the files came through the restores', ask('GET', kept.group(0) if kept else '/downloads/nothing'), has=driver)

# ---------- updates ----------
if RELEASES:
    update = lambda action, **more: ask('POST', '/settings/server/', {'action': action, **more}, headers={'X-Requested-With': 'fetch'})
    step('an update address, not saved without the password', update('settings_save', update_source=RELEASES), has='"ok": false')
    saved = step('...saved with it', update('settings_save', update_source=RELEASES, **{'confirm-password': PASSWORD}), has='"ok": true')
    if b'"ok": true' in saved:          # (only then: a new copy's own address is GitHub's, which a walk never asks)
        step('a release signed by someone else, refused', update('update_check'), has='not signed by the publisher')
        step('...and not offered', ask('GET', '/settings/server/'), has='Not checked')
        step('...nor installed for the asking', update('update_install:999.0.0', **{'confirm-password': PASSWORD}), has='not signed by the publisher')

# ---------- what is served as it is, and what is not there ----------
for path, sure in (('/static/inventory/map.js', 'javascript'), ('/static/ui/core.css', 'css'), ('/static/ui/ui.js', 'javascript'), ('/static/inventory/vendor/leaflet.js', 'javascript'),
                   ('/static/inventory/vendor/fonts/ebgaramond.woff2', 'font')):
    step(path, ask('GET', path), kind=sure)
step('no such page', ask('GET', '/nothing-here/'), want=404, has='</html>')
step('no such thing', ask('GET', '/api/devices/999999/'), want=404, kind='json')
step('logged out', ask('POST', '/accounts/logout/'), has='loginform')
step('...and out means out', ask('GET', f'/api/floors/{fid}/'), want=401)
print(f'Walked through: {"every step as it should be" if not wrong else f"{len(wrong)} went wrong (" + ", ".join(wrong) + ")"}.'
      + ''.join(f' {version_walked} has not got {what}, which came in {since}: not walked.' for what, since in missing.items()))
sys.exit(1 if wrong else 0)
