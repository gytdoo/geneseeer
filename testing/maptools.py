"""The map, worked in a real browser: every tool pressed and every form of its panel used, once.

    python3 testing/maptools.py http://localhost:8000 NAME

NAME is an admin's login there (its password: GENESEEER_PASSWORD, or it is asked for). It looks first (a room and
a device picked with the pointer, a cable under it, the wheel, the panel's edge, the Layers box switch by switch,
what its markers are at each distance, measuring, printing, another building and floor (one of them deleted elsewhere as the map stands open), the search with
the keyboard, links from other pages and addresses typed by hand, a rack or a
stack opened onto its column), then edits: a device, a wall jack and a room are placed and deleted again, the room is
moved, reshaped, turned and slid by a wall where it stands, a second one is drawn corner by corner against it (a
corner more, a corner fewer, the wall they share with its neighbor and, with Alt held, without), a device is taken
out of its rack or stack and put back, a device and a wall jack moved here are moved and saved meanwhile from
"somewhere else" (Save refused, however the page met them since; and one saved there just where it was moved here, which
no Undo then puts back), devices are dragged into a rack and out of it (over the panel and back, onto
a holder's column, a band out onto the map, the map's edges, Esc), stacks made by a drop and merged, reordered on the
column and in the panel and taken apart again, a rack's column reordered, a cable's route is drawn and taken back, one switch
port's state is stepped round to where it stood, every form of the panel is typed into and let go of, and the floor of
a building added for it is drawn by hand, from its first room. Of each thing it says whether it went as it should; the
exit code says whether all of it did. Nothing it makes is left, but it makes and deletes for real: run it against a
copy for trying things, never one that is in use.

The copy needs a floor (the one the map opens on) with rooms, devices, wall jacks, a switch, a patch panel, a
camera with a view, a wired computer plugged into a wall jack a few feet from it, a room with someone in it, a
rack or a stack holding devices, and outdoor areas (without any of the last two, what is tried with them is left
out, and it says so); and a building with two floors. A browser must be listening first: see browser.py. In a Chromium the phone's
part is done with a finger; a Firefox has none, and that part is left out there.
"""
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import Browser, password_for         # noqa: E402  (found beside this file, however it was started)

# How things stand: the bar's Save and Undo, what the panel shows (and the floor its building's row marks), what is on the map, what the map says.
STATE = """JSON.stringify({ save: !document.getElementById('savebtn').disabled, undo: !document.getElementById('undobtn').disabled, undoes: document.getElementById('undobtn').title,
    dirty: document.querySelectorAll('form.dirty').length, head: document.querySelector('#panel .head h2')?.textContent || document.querySelector('#panel .head input')?.value || '',
    form: document.querySelector('#panel form[data-of]')?.dataset.of || '', layer: document.querySelector('#panel .head[data-layer]')?.dataset.layer || '',
    marked: document.querySelector('#panel .floors [aria-current]')?.dataset.floor || '',
    devices: document.querySelectorAll('#map .leaflet-marker-icon .dev').length, jacks: document.querySelectorAll('#map .leaflet-marker-icon .jack').length,
    cables: document.querySelectorAll('#map path.cable').length, rooms: document.querySelectorAll('#map path[role=button]').length, cards: document.querySelectorAll('#map .devlabel').length,
    says: document.getElementById('mapsay').hidden ? '' : document.getElementById('mapsay').textContent, hint: document.getElementById('toolhint').hidden ? '' : document.getElementById('toolhint').textContent,
    asks: document.getElementById('askbox').open ? document.querySelector('#askbox h2').textContent : '', leaving: document.getElementById('leaveask').open })"""
# A place inside the largest room that is wholly in view, clear of markers and of what floats over the map.
FREE = """(() => { const box = document.getElementById('map').getBoundingClientRect(); let best = null;
    for (const room of document.querySelectorAll('#map path[role=button]')) { const r = room.getBoundingClientRect();
      if (r.width < 90 || r.height < 70 || r.left < box.left + 80 || r.right > box.right - 80 || r.top < box.top + 130 || r.bottom > box.bottom - 60) continue;
      for (const [fx, fy] of [[0.5, 0.5], [0.3, 0.35], [0.7, 0.65], [0.3, 0.7], [0.7, 0.3]]) { const x = r.left + r.width * fx, y = r.top + r.height * fy;
        if (document.elementFromPoint(x, y) === room && (!best || r.width * r.height > best.area)) best = { x, y, area: r.width * r.height, name: room.getAttribute('aria-label') }; } }
    return JSON.stringify(best); })()"""
# The smallest room wholly in view that a click at its middle is on: one that is come in on when clicked from afar.
SMALL = """(() => { const box = document.getElementById('map').getBoundingClientRect(); let best = null;
    for (const room of document.querySelectorAll('#map path[role=button]')) { const r = room.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
      if (r.width < 24 || r.height < 18 || r.width > 160 || r.left < box.left + 80 || r.right > box.right - 80 || r.top < box.top + 130 || r.bottom > box.bottom - 60) continue;
      if (document.elementFromPoint(x, y) === room && (!best || r.width * r.height < best.area)) best = { x, y, area: r.width * r.height }; }
    return JSON.stringify(best); })()"""
# The largest room in view that is no hall (no more than three times as long as it is wide) and takes a click somewhere
# about its middle, and how much of the map's box the room of a name takes.
LARGE = """(() => { const box = document.getElementById('map').getBoundingClientRect(); let best = null;
    for (const room of document.querySelectorAll('#map path[role=button]')) { const r = room.getBoundingClientRect();
      if (r.width < 60 || r.height < 60 || r.width > 3 * r.height || r.height > 3 * r.width || r.left < box.left || r.right > box.right || r.top < box.top || r.bottom > box.bottom) continue;
      for (const [fx, fy] of [[0.5, 0.5], [0.35, 0.35], [0.65, 0.65], [0.35, 0.65], [0.65, 0.35]]) { const x = r.left + r.width * fx, y = r.top + r.height * fy;
        if (document.elementFromPoint(x, y) === room && (!best || r.width * r.height > best.area)) best = { x, y, area: r.width * r.height, name: room.getAttribute('aria-label') }; } }
    return JSON.stringify(best); })()"""
FILLS = """((name) => { const box = document.getElementById('map').getBoundingClientRect(); const r = [...document.querySelectorAll('#map path[role=button]')].find((p) => p.getAttribute('aria-label') === name)?.getBoundingClientRect();
    return r ? Math.max(r.width / box.width, r.height / box.height) : 0; })(%s)"""
# What stands in each room on paper, and what the list printed with it says: the rooms nothing is written in, the numbers alone and letters
# the list does not explain, a letter given twice, and the names that stand over one another.
ON_PAPER = """JSON.stringify((() => { const names = [...document.querySelectorAll('#map .roomlabel')]; const is = (e, as) => e.classList.contains(as);
    const written = (e) => (is(e, 'keyed') ? e.dataset.key : (is(e, 'short') ? e.firstElementChild : e).textContent);
    const list = [...document.querySelectorAll('#printkey li')].map((li) => [li.firstElementChild.textContent, li.lastElementChild.textContent]);
    const letters = names.filter((e) => is(e, 'keyed')).map(written); const whole = names.filter((e) => !is(e, 'keyed')).map((e) => [written(e), e.getBoundingClientRect()]);
    return { rooms: names.length, unnamed: names.filter((e) => getComputedStyle(e).visibility === 'hidden' || !written(e)).map((e) => e.textContent),
      unlisted: names.filter((e) => (is(e, 'keyed') || is(e, 'short')) && !list.some(([mark, name]) => mark === written(e) && name)).map((e) => e.textContent),
      twice: letters.filter((l, i) => letters.indexOf(l) !== i),
      over: whole.flatMap(([a, r], i) => whole.slice(0, i).filter(([, o]) => Math.min(r.right, o.right) - Math.max(r.left, o.left) > 2 && Math.min(r.bottom, o.bottom) - Math.max(r.top, o.top) > 2).map(([b]) => `${a} / ${b}`)) }; })())"""
NAMES_SEEN = """JSON.stringify([...document.querySelectorAll('#map .roomlabel')].map((e) => { const r = e.getBoundingClientRect(); return getComputedStyle(e).visibility === 'hidden' ? e.textContent : [e.textContent, [...e.classList].sort().join(' '), Math.round(r.x), Math.round(r.y)]; }))"""


def as_they_were(then, now):
    """Every room's name on the screen as it was (NAMES_SEEN, twice), give or take the pixel a place is rounded by."""
    then, now = json.loads(then), json.loads(now)
    return len(then) == len(now) and all(a == b or (type(a) is type(b) is list and a[:2] == b[:2] and abs(a[2] - b[2]) <= 1 and abs(a[3] - b[3]) <= 1) for a, b in zip(then, now))


# Where the map stands: how far in, and the place at its middle (as Leaflet keeps them for its zooming, in pixels of that zoom).
VIEW = """(() => { const m = getComputedStyle(document.querySelector('#map .leaflet-proxy')).transform.match(/matrix\\(([^)]+)\\)/); if (!m) return '[0, 0, 0]';
    const p = m[1].split(',').map(Number); return JSON.stringify([Number(p[0].toFixed(3)), Math.round(p[4]), Math.round(p[5])]); })()"""
# A device's marker (not a rack's, a cart's or a stack's, which spread out what they hold) clear in the middle of the map, but for the one that is open.
PLAIN = """(() => { const box = document.getElementById('map').getBoundingClientRect();
    const icon = [...document.querySelectorAll('#map .leaflet-marker-icon .dev:not(.chosen):not(.holder)')].map((d) => d.closest('.leaflet-marker-icon')).find((i) => { const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
      return x > box.left + 150 && x < box.right - 150 && y > box.top + 150 && y < box.bottom - 150 && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i; });
    if (!icon) return 'null'; const r = icon.getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2 }); })()"""
# A spot near x, y where a click is the map's own (a room, or the ground): nothing that would take it instead (a
# marker, a label, a cable, a holder's column, what floats over the map) within a marker's reach of it, and none of the
# points in `away` closer than `apart` pixels (a route's goal, onto which a click near it lands). A dense floor has
# few such spots by a marker; one is looked for further and further out. null if there is none.
SPOT_NEAR = """((x, y, away = [], apart = 0) => { const box = document.getElementById('map').getBoundingClientRect();
    const mapped = (px, py) => { const hit = document.elementFromPoint(px, py);
      return Boolean(hit?.closest('#map')) && !hit.closest('.leaflet-marker-icon, .leaflet-tooltip, .legend, .mapbars') && !hit.matches('path.cable'); };
    const clear = (px, py) => [[0, 0], [26, 0], [-26, 0], [0, 26], [0, -26], [18, 18], [-18, 18], [18, -18], [-18, -18]].every(([dx, dy]) => mapped(px + dx, py + dy));
    for (let r = 0; r <= 240; r += 12) for (let a = 0; a < (r ? 360 : 1); a += 30) { const px = x + r * Math.cos(a * Math.PI / 180), py = y + r * Math.sin(a * Math.PI / 180);
      if (px > box.left + 80 && px < box.right - 80 && py > box.top + 130 && py < box.bottom - 60 && away.every(([ax, ay]) => Math.hypot(px - ax, py - ay) >= apart) && clear(px, py))
        return JSON.stringify({ x: px, y: py }); }
    return 'null'; })"""
# Open ground: a patch outside every room, where two small rooms can be drawn side by side with room around them.
GROUND = """(() => { const box = document.getElementById('map').getBoundingClientRect();
    for (let y = box.top + 170; y < box.bottom - 150; y += 24) for (let x = box.left + 90; x < box.right - 260; x += 24) {
      if ([[-30, -30], [170, -30], [-30, 80], [170, 80], [0, 0], [70, 0], [0, 50], [70, 50], [35, 25], [140, 0], [140, 50], [105, 25]].every(([dx, dy]) => { const hit = document.elementFromPoint(x + dx, y + dy);
        return hit && !hit.closest('.leaflet-marker-icon, .legend, .mapbars') && !(hit.matches('path') && hit.getAttribute('role') === 'button'); })) return JSON.stringify({ x, y }); }
    return 'null'; })()"""
# An open holder's column: its places, top first (their names, where each is), whether it reads down the screen and
# from under its holder, whether it stands in the map's box clear of what floats over the map with nothing over any
# place, the words over the map, where its first place is from its holder (in pixels), its box; and the holder's
# marker: its count, its icon and its color.
FAN = """(() => { const box = document.getElementById('map').getBoundingClientRect();
    const holder = document.querySelector('#map .leaflet-marker-pane .dev.holder.chosen');
    const live = '#map .leaflet-fan-pane .leaflet-marker-icon:not(.closing)';
    const places = [...document.querySelectorAll(`${live} .fandev:not(.more)`)];
    if (!places.length || !holder) return JSON.stringify({ places: 0, names: [], first: null, stepped: document.getElementById('map').classList.contains('fanning') });
    const h = holder.getBoundingClientRect(); const hx = h.left + h.width / 2, hy = h.top + h.height / 2;
    const parts = [...document.querySelectorAll(`${live} :is(.fandev, .fanspine), ${live} .fandev > .name`)].map((e) => e.getBoundingClientRect());
    const c = { left: Math.min(...parts.map((r) => r.left)), top: Math.min(...parts.map((r) => r.top)), right: Math.max(...parts.map((r) => r.right)), bottom: Math.max(...parts.map((r) => r.bottom)) };
    const floats = [...document.querySelectorAll('.mapbars > *, #map .legend')].map((e) => e.getBoundingClientRect()).filter((r) => r.width && r.height);
    const covered = places.filter((p) => { const r = p.getBoundingClientRect(); return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.closest('.fandev') !== p; }).length;
    const at = (p) => { const r = p.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, name: p.querySelector('.name').firstChild.textContent, device: Number(p.dataset.device) }; };
    return JSON.stringify({ places: places.length, names: places.map((p) => at(p).name), more: Boolean(document.querySelector(`${live} .fandev.more`)),
      stepped: document.getElementById('map').classList.contains('fanning'), down: places.every((p, i) => !i || at(p).y > at(places[i - 1]).y), below: at(places[0]).y > hy,
      inside: c.left >= box.left && c.right <= box.right && c.top >= box.top && c.bottom <= box.bottom, covered,
      clear: !floats.some((f) => f.left < c.right && c.left < f.right && f.top < c.bottom && c.top < f.bottom),
      tips: document.querySelectorAll('#map .leaflet-tooltip.devtip').length, holder: [hx, hy], from: [Math.round(at(places[0]).x - hx), Math.round(at(places[0]).y - hy)], box: [c.left, c.top, c.right, c.bottom],
      first: at(places[0]), last: at(places[places.length - 1]), all: places.map(at),
      chosen: document.querySelector(`${live} .fandev.chosen .name`)?.firstChild.textContent || '',
      count: Number(holder.querySelector('.count')?.textContent || 0), icon: holder.querySelector('svg')?.innerHTML || '', tint: holder.style.getPropertyValue('--tint') }); })()"""
# The order the open panel lists what its device holds or its stack is: a rack's front from the top, then what has no
# position yet; a stack's list from its top.
LISTED = "JSON.stringify([...document.querySelectorAll('#panel .holds :is(.rack .band, .levels a.layer)[data-device] b')].map((b) => b.textContent))"
# The open device's stack as the panel shows it, as a wall plate's jacks: its rows and its heading in their order (the
# names), and each row's place.
LEVEL = """JSON.stringify((() => { const all = [...document.querySelectorAll('#panel .levels > :is(a.layer[data-stack], .head)')];
    return { names: all.map((e) => e.matches('.head') ? (e.querySelector('input.title')?.value || e.querySelector('h2')?.textContent) : e.querySelector('b').textContent),
      rows: all.filter((e) => e.matches('a')).map((e) => { const r = e.getBoundingClientRect(); return { name: e.querySelector('b').textContent, device: Number(e.dataset.device), x: r.left + r.width / 2, y: r.top + r.height / 2 }; }) }; })())"""
# The same, read once the panel stands still: nothing in it moving, and its rows where they were a frame before. The
# stack opens out a row that comes and closes up one that goes (stack.js), and the panel glides to what was pressed:
# a row read on the way stands higher or lower than it will be pressed, and a drag from there lands a row off.
LEVEL_AT_REST = """(async () => { const side = document.querySelector('.side') || document.body; const until = performance.now() + 3000;
    const frame = () => new Promise((done) => requestAnimationFrame(done));
    const moving = () => document.getAnimations().some((a) => a.playState === 'running' && side.contains(a.effect?.target));
    const where = () => JSON.stringify([...document.querySelectorAll('#panel .levels > :is(a.layer[data-stack], .head)')].map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height)]; }));
    let was = where();
    while (performance.now() < until) { await frame(); const now = where(); if (now === was && !moving()) break; was = now; }
    return """ + LEVEL + """; })()"""
# A device's marker on the map, by its id: whether it has one, and where; whether it is square, its count, icon and color.
MARK = """((id) => { const i = [...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')].find((e) => e.carries?.().device?.id === id);
    if (!i) return JSON.stringify({ shown: false }); const d = i.firstElementChild; const r = i.getBoundingClientRect();
    return JSON.stringify({ shown: true, x: r.left + r.width / 2, y: r.top + r.height / 2, square: d.classList.contains('holder'), count: Number(d.querySelector('.count')?.textContent || 0),
      icon: d.querySelector('svg')?.innerHTML || '', tint: d.style.getPropertyValue('--tint') }); })"""
# A point on a device's marker, as it is drawn, where a press lands on the marker itself (its middle, else near a corner:
# the handle of an open device's cable may stand on its middle), or null.
GRIP = """((id) => { const i = [...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')].find((e) => e.carries?.().device?.id === id); if (!i) return 'null';
    const r = i.firstElementChild.getBoundingClientRect();
    for (const [fx, fy] of [[0.5, 0.5], [0.25, 0.25], [0.75, 0.25], [0.25, 0.75], [0.75, 0.75]]) { const x = r.left + r.width * fx, y = r.top + r.height * fy;
      if (document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i) return JSON.stringify({ x, y }); }
    return 'null'; })"""
# Two (or three) devices standing on their own, clear in the middle of the map (room left to the right of them and
# under them for a column), a little apart from each other and from anything square, where a press lands on each.
LONERS = """((n, right = 240, bottom = 160) => { const box = document.getElementById('map').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
    const legend = document.querySelector('.legend')?.getBoundingClientRect(); const found = [];
    const squares = [...document.querySelectorAll('#map .leaflet-marker-pane .dev.holder')].map((d) => { const r = d.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
    for (const d of document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon .dev:not(.holder)')) {
      const i = d.closest('.leaflet-marker-icon'); const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
      if (!i.carries || x < box.left + 60 || x > box.right - right || y < Math.max(box.top, bars.bottom) + 50 || y > box.bottom - bottom) continue;
      if (legend && x > legend.left - 30 && x < legend.right + 30 && y > legend.top - 30 && y < legend.bottom + 30) continue;
      if (document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') !== i) continue;
      if (squares.some(([sx, sy]) => Math.hypot(sx - x, sy - y) < 60) || found.some((o) => Math.hypot(o.x - x, o.y - y) < 60)) continue;
      const dev = i.carries().device; found.push({ x, y, id: dev.id, name: dev.name });
      if (found.length === n) return JSON.stringify(found); }
    return 'null'; })"""
# Where the wall plate of a jack is on the map (called with the jack's id), where a press lands on it: {x, y, id}, or null.
PLATE = """((id) => { for (const i of document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')) { const plate = i.carries?.().plate;
      if (!plate?.some((j) => j.id === id)) continue; const r = i.firstElementChild.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
      return document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i ? JSON.stringify({ x, y, id }) : 'null'; }
    return 'null'; })"""
# Where a device or a wall jack stands as the page has it, [x, y] in feet, or null. (Called with 'devices' or 'jacks', and its id.)
PLACED = """((kind, id) => { for (const i of document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')) { const c = i.carries?.();
      const o = kind === 'devices' ? c?.device : c?.plate?.find((j) => j.id === id); if (o && o.id === id) return JSON.stringify([o.x, o.y]); }
    return 'null'; })"""
# What the floor on screen has to try things on (asked of the server as the map asks).
FLOOR = """(async () => { const url = performance.getEntriesByType('resource').map((r) => r.name).filter((n) => /\\/api\\/floors\\/\\d+\\/$/.test(n)).pop()
      || `/api/floors/${JSON.parse(document.getElementById('config').textContent).opens.id}/`;          // (the floor the page came with: not fetched)
    const f = await (await fetch(url)).json(); const id = Number(url.match(/floors\\/(\\d+)/)[1]); const types = new Map(f.types.map((t) => [t.id, t])); const jacks = new Map(f.jacks.map((j) => [j.id, j]));
    const pick = (test) => { const d = f.devices.find(test); return d ? { kind: 'device', id: d.id, floor: id, name: d.name } : null; };
    const role = (r) => (d) => (types.get(d.type) || {}).role === r;
    const computer = pick((d) => d.connection === 'wired' && /computer/i.test((types.get(d.type) || {}).name || ''));
    let routed = null;          // a wired device whose jack stands a little apart from it, with its cable drawn
    for (const d of f.devices) { if (d.connection !== 'wired' || !d.route || !d.route.length) continue;
      const j = jacks.get((await (await fetch(`/api/devices/${d.id}/`)).json()).wiring?.jack_id); const far = j ? Math.hypot(j.x - d.x, j.y - d.y) : 0;
      if (far > 3 && far < 60 && (!routed || far > routed.far)) routed = { kind: 'device', id: d.id, floor: id, name: d.name, far }; if (routed && routed.far > 5) break; }
    const room = f.rooms.find((r) => r.occupants.length && r.number);
    const holder = pick((d) => role('rack')(d) && f.devices.filter((x) => x.holder === d.id).length >= 2);          // (a rack: what has a column)
    return JSON.stringify({ id, switch: pick(role('switch')), panel: pick(role('panel')), camera: pick((d) => role('camera')(d) && d.aim != null), computer, routed, holder,
      room: room ? { kind: 'room', id: room.id, floor: id } : null, people: (f.people || []).slice(0, 2).map((p) => p.name), types: f.types.filter((t) => !t.role).map((t) => [String(t.id), t.name]) }); })()"""          # (types: those with no part of their own to play, plain devices)
# A rack on the floor with something placed in it: {rack: {kind, id, floor, name}}, or null. (Called with the floor's id.)
RACKED = """(async (id) => { const f = await (await fetch(`/api/floors/${id}/`)).json(); const types = new Map(f.types.map((t) => [t.id, t]));
    const rack = f.devices.find((d) => (types.get(d.type) || {}).role === 'rack' && f.devices.some((x) => x.holder === d.id && x.slot));
    return rack ? JSON.stringify({ rack: { kind: 'device', id: rack.id, floor: id, name: rack.name } }) : 'null'; })"""
# The types of device that hold others: a rack, a cart, a shelf. (A stack is drawn as a square as they are, but may be put on another.)
HOLDING = """(async (id) => JSON.stringify((await (await fetch(`/api/floors/${id}/`)).json()).types.filter((t) => ['rack', 'cart', 'storage'].includes(t.role)).map((t) => t.id)))"""
# A device's marker (or a square one: of the types given, or any) clear in the middle of the map, as a pointer would take it up: where, and what it is.
LOOSE = """((holder, types = null) => { const box = document.getElementById('map').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
    const icon = [...document.querySelectorAll(`#map .leaflet-marker-icon .dev${holder ? '.holder' : ':not(.holder)'}`)].map((d) => d.closest('.leaflet-marker-icon')).find((i) => { const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
      return x > box.left + 60 && x < box.right - 60 && y > Math.max(box.top, bars.bottom) + 40 && y < box.bottom - 60 && i.carries && (!types || types.includes(i.carries().device.type)) && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i; });
    if (!icon) return 'null'; const r = icon.getBoundingClientRect(); const d = icon.carries().device;
    return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2, id: d.id, name: d.name, pos: [Math.round(icon._leaflet_pos.x), Math.round(icon._leaflet_pos.y)] }); })"""
# A place on the map in sight (not under what floats over it, nor on an open holder's column), clear of every marker and
# well clear of every holder: where something let go stands on its own.
CLEAR = """(() => { const box = document.getElementById('map').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
    const near = [...document.querySelectorAll('#map .leaflet-marker-icon .dev.holder')].map((d) => { const r = d.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
    let best = null;          // (the place farthest from them all, if it is far enough: a phone's map is small)
    for (let y = Math.max(box.top, bars.bottom) + 40; y < box.bottom - 40; y += 12) for (let x = box.left + 40; x < box.right - 40; x += 12) {
      const hit = document.elementFromPoint(x, y);
      if (!hit?.closest('#map') || hit.closest('.leaflet-marker-icon, .leaflet-control, .leaflet-tooltip')) continue;
      const gap = Math.min(...near.map(([hx, hy]) => Math.hypot(hx - x, hy - y)));
      if (!best || gap > best.gap) best = { x, y, gap }; if (gap > 90) return JSON.stringify(best); }
    return best && best.gap > 60 ? JSON.stringify(best) : 'null'; })()"""
# What is being carried, if anything: whether the copy pales (nothing would take it), what is marked as taking it in the panel and on the map, and where the copy stands.
CARRY = """JSON.stringify({ carrying: Boolean(document.querySelector('.carrying:not(.done)')), nodrop: Boolean(document.querySelector('.carrying.nodrop')),
    over: [...document.querySelectorAll('#panel .over')].map((el) => (el.matches('.rack .u') ? `unit ${el.dataset.at}` : el.matches('a.layer') ? `row ${el.dataset.device}` : el.matches('form') ? `open ${el.dataset.of}` : el.className)),
    gap: Boolean(document.querySelector('#map .fangap')), lines: [...document.querySelectorAll('#panel .gapabove, #panel .gapbelow')].length,
    target: document.querySelectorAll('#map .dev.target').length,
    copy: (() => { const c = document.querySelector('.carrying:not(.done) .carried > *'); if (!c) return null; const r = c.getBoundingClientRect(); return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]; })() })"""

# The page's own fetches of a floor (or its asks of what a step would do: try) held back by `ms`, so that what is done
# meanwhile is done while one is on its way (window.fetch is what map.js calls, at the moment it calls it).
HOLD = """((ms, what) => { if (!window.__fetch) window.__fetch = window.fetch;
  window.fetch = (url, opts) => { const u = String(url); const held = what === 'try' ? /\\/try\\/$/.test(u) : (!opts || !opts.method || opts.method === 'GET') && /\\/api\\/floors\\/\\d+\\/$/.test(u);
    return held ? new Promise((r) => setTimeout(r, ms)).then(() => window.__fetch(url, opts)) : window.__fetch(url, opts); }; })"""
# Edit switched in the very moment the last floor's rooms are taken away for the next one's (its first frame drawn).
AT_SWAP = """(() => { const pane = document.querySelector('#map .leaflet-overlay-pane'); const was = document.querySelectorAll('#map path[role=button]').length;
  const seen = new MutationObserver(() => { if (document.querySelectorAll('#map path[role=button]').length !== was) { seen.disconnect(); document.getElementById('editmode').click(); } });
  seen.observe(pane, { childList: true, subtree: true }); })()"""
# A device's marker (not a holder's) in the open, clear of what floats over the map, where a press lands on it.
LONE = """(() => { const box = document.getElementById('map').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
  const legend = document.querySelector('.legend')?.getBoundingClientRect();
  for (const d of document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon .dev:not(.holder)')) { const r = d.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < box.left + 120 || x > box.right - 120 || y < bars.bottom + 60 || y > box.bottom - 80) continue;
    if (legend && x > legend.left - 20 && x < legend.right + 20 && y > legend.top - 20 && y < legend.bottom + 20) continue;
    if (document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') !== d.closest('.leaflet-marker-icon')) continue;
    return JSON.stringify({ x, y }); }
  return 'null'; })()"""
# A square handle on a stretch of the open device's cable, in the open, where a press lands on it.
STRETCH = """(() => { const box = document.getElementById('map').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
  for (const h of document.querySelectorAll('#map .seghandle')) { const r = h.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < box.left + 60 || x > box.right - 60 || y < bars.bottom + 40 || y > box.bottom - 60 || document.elementFromPoint(x, y) !== h) continue;
    return JSON.stringify({ x, y }); }
  return 'null'; })()"""


def main():
    base, name = sys.argv[1:3]
    wrong = []

    def check(what, got, want=True):
        good = got == want
        if not good:
            wrong.append(what)
        print(('  ok  ' if good else 'WRONG ') + what + ('' if good else f'  (got {got!r}, wanted {want!r})'))

    with Browser(base) as page:
        page.login(name, password_for(name))
        page.size(1500, 900)
        q = page.js
        q('localStorage.clear(); sessionStorage.clear()')         # (the map as a new visitor's: nothing switched, nothing remembered)
        state = lambda: json.loads(q(STATE))
        press = lambda selector: q(f"(() => {{ const el = document.querySelector({json.dumps(selector)}); if (el) el.click(); return Boolean(el); }})()")
        keyed = lambda selector: q(f"(() => {{ const el = document.querySelector({json.dumps(selector)}); if (el) {{ el.focus(); el.click(); }} return Boolean(el); }})()")       # (as a hand presses it: the keyboard goes there)
        center = lambda selector: json.loads(q(f"(() => {{ const el = document.querySelector({json.dumps(selector)}); if (!el) return 'null'; const r = el.getBoundingClientRect(); return JSON.stringify({{ x: r.left + r.width / 2, y: r.top + r.height / 2 }}); }})()"))
        open_ = lambda hit: (q("document.dispatchEvent(new CustomEvent('found', {cancelable: true, detail: " + json.dumps({k: hit[k] for k in ('kind', 'id', 'floor')}) + '}))'), page.wait(2.2))
        to_floor = lambda: (press('#panel .trail .layer[data-home]'), page.wait(1.2))

        def afar():
            """The whole floor back in view. (What is clicked on the map from afar is come in on, as what is opened from the
            panel is: a step that needs the floor whole asks for it again.)"""
            for _ in range(24):
                if q("document.getElementById('zoomout').disabled"):
                    break
                press('#zoomout')
                page.wait(0.45)
            page.wait(0.6)
        # A box of one of the panel's forms: set as typing and leaving it would (the form takes a step for Undo at "change").
        box = lambda form, field: f"document.getElementById({json.dumps(form)})?.elements[{json.dumps(field)}]"
        fset = lambda form, field, value: (q(f"(() => {{ const b = {box(form, field)}; if (!b) return; if (b.type === 'checkbox') b.checked = {json.dumps(value)}; else b.value = {json.dumps(value)}; "
                                             "b.dispatchEvent(new Event('input', {bubbles: true})); b.dispatchEvent(new Event('change', {bubbles: true})); })()"), page.wait(0.4))
        fget = lambda form, field: q(f"(() => {{ const b = {box(form, field)}; return b ? (b.type === 'checkbox' ? b.checked : b.value) : null; }})()")
        shown = lambda form: json.loads(q(f"JSON.stringify([...document.getElementById({json.dumps(form)}).querySelectorAll('[name]')].filter((b) => b.offsetParent && b.type !== 'hidden').map((b) => b.name))"))
        answer = lambda what: (q(f"document.querySelector('#askbox [data-do={what}]')?.click()"), page.wait(0.5))
        undo = lambda: (press('#undobtn'), page.wait(0.8))

        def until(said, seconds=5.0):
            """Whether something comes true within a few seconds: asked again and again, for what a busy machine takes its time over."""
            for _ in range(int(seconds / 0.25)):
                if said():
                    return True
                page.wait(0.25)
            return bool(said())

        def carry(x, y, to, held=None, finger=False, rest=0.08, steps=8):
            """Taken up at a point (by the mouse; or by a finger that rests there first), carried to another and let go
            of there, with `held` done while it is still held over it."""
            if finger:
                page._touch('touchStart', [(x, y)])
                time.sleep(rest)
            else:
                page.move(x, y)
                page._mouse('mousePressed', x, y, button='left', buttons=1, clickCount=1)
            try:
                for step in range(1, steps + 1):
                    at = (x + (to[0] - x) * step / steps, y + (to[1] - y) * step / steps)
                    if finger:
                        page._touch('touchMove', [at])
                    else:
                        page._mouse('mouseMoved', *at, button='left', buttons=1)
                    time.sleep(0.04)
                page.wait(0.25)
                if held:
                    held()
            finally:                # (whatever went wrong on the way, nothing is left pressed for what follows)
                if finger:
                    page._touch('touchEnd', [])
                else:
                    page._mouse('mouseReleased', to[0], to[1], button='left', clickCount=1)
            page.wait(0.4)

        loose = lambda holder=False, types=None: json.loads(q(f'{LOOSE}({json.dumps(holder)}, {json.dumps(types)})'))
        carrying = lambda: json.loads(q(CARRY))
        # Something in the panel that is in sight (not under the sheet's grip or the foot of a form): where, and what it says.
        in_sight = lambda selector: json.loads(q(f"""(() => {{ const side = document.querySelector('.side').getBoundingClientRect(); const foot = document.querySelector('#panel .savebar')?.getBoundingClientRect();
            const el = [...document.querySelectorAll({json.dumps(selector)})].find((e) => {{ const r = e.getBoundingClientRect(); return r.height && r.top > side.top + 50 && r.bottom < Math.min(side.bottom, foot ? foot.top : side.bottom) - 30; }});
            if (!el) return 'null'; const r = el.getBoundingClientRect(); return JSON.stringify({{ x: r.left + r.width / 2, y: r.top + r.height / 2, at: el.dataset.at || '', device: el.dataset.device || '', name: el.querySelector('b')?.textContent || '' }}); }})()"""))
        # Whether a device's marker stands where it stood when it was found (on the floor: the map may have moved since).
        stands = lambda m: q(f"[...document.querySelectorAll('#map .leaflet-marker-icon')].some((i) => i.carries?.().device?.id === {m['id']} && Math.round(i._leaflet_pos.x) === {m['pos'][0]} && Math.round(i._leaflet_pos.y) === {m['pos'][1]} && !i.firstElementChild.classList.contains('lifted'))")
        pane = lambda: q("document.querySelector('#map .leaflet-map-pane').style.transform")

        def let_go():
            """Whatever is typed or changed and not saved is taken back, step by step, without deleting anything."""
            for _ in range(12):
                now = state()
                if now['asks']:
                    answer('cancel')
                    break
                if not now['undo']:
                    break
                undo()

        # ================= looking =================
        page.editing(False)
        page.go('/', settle=3.0)
        check('the map draws', q("document.querySelectorAll('#map .leaflet-interactive').length > 10"))
        # ---- the outdoor areas start off: the floor is the building alone, until Layers puts them on (and it remembers)
        if q("Boolean(document.getElementById('groundstoggle'))"):
            alone = state()['rooms']
            check('the outdoor areas start off', (q("document.getElementById('groundstoggle').getAttribute('aria-pressed')"), q("localStorage.getItem('showGrounds')")), ('false', None))
            press('#groundstoggle')
            page.wait(1.2)
            check('...and Outdoor areas in Layers puts them on the map', (q("document.getElementById('groundstoggle').getAttribute('aria-pressed')"), state()['rooms'] > alone), ('true', True))
            page.go('/', settle=3.0)
            check('...where they stay, the page opened again', (q("document.getElementById('groundstoggle').getAttribute('aria-pressed')"), state()['rooms'] > alone), ('true', True))
        else:
            print('  --  (no outdoor areas on this floor: how they start is not seen)')
        # (what follows is with them on, as anyone who has put them on sees it)
        # ---- the whole floor in view: nothing of it under what floats over the map
        under = """(() => { const over = [...document.querySelectorAll('.mapbars > *, #map .legend')].map((el) => el.getBoundingClientRect()).filter((r) => r.width && r.height);
            return [...document.querySelectorAll('#map path[role=button]')].filter((room) => { const r = room.getBoundingClientRect();
              return over.some((o) => Math.min(r.right, o.right) - Math.max(r.left, o.left) > 1 && Math.min(r.bottom, o.bottom) - Math.max(r.top, o.top) > 1); }).length; })()"""
        check('with the whole floor in view, no room lies under the legend or the buttons along the top', (int(q(under)), q("document.querySelector('#map .legend') !== null")), (0, True))
        # ---- the legend: a pill that says what it is, until it is pressed; it stays as it was left
        key = lambda: json.loads(q("""(() => { const d = document.querySelector('#map .legend details'); if (!d) return 'null'; const seen = (e) => e.getClientRects().length > 0;
            return JSON.stringify({ open: d.open, says: [...d.querySelectorAll('summary > b, summary > .way')].filter(seen).map((e) => e.textContent).join('|'), rows: d.querySelectorAll(':scope > div').length,
              tall: Math.round(d.getBoundingClientRect().height), kept: localStorage.getItem('legendOpen') }); })()"""))
        folded = key()
        if folded:
            press('#map .legend summary')
            page.wait(1.0)
            opened = key()
            check('the legend begins folded to a pill that says what it is; pressed, it opens: which way north is, over a row for each kind of room and cable shown',
                  (folded['open'], folded['says'], folded['kept'], opened['open'], opened['says'], opened['rows'] > 1, opened['tall'] > folded['tall'] + 12 * opened['rows']), (False, 'Legend', None, True, 'North up', True, True))
            check('...and the whole floor is fitted beside it: no room lies under the legend open either', int(q(under)), 0)
            page.go('/', settle=3.0)
            check('...where it stays, the page opened again', (key()['open'], key()['kept']), (True, 'true'))
            press('#map .legend summary')
            page.wait(1.0)
            check('...and folded again, it is a pill again', (key()['open'], key()['says'], key()['kept']), (False, 'Legend', 'false'))
        else:
            print('  --  (the legend is left off: how it folds is not seen)')
        # ---- the rooms' names stand clear of the devices' markers: under, over or beside one at a room's middle, wherever
        # the room has a clear place for it, or for its number alone (bare; where it has none, the name stands over the
        # marker, and the map says so on it: crowded). And each is written inside its room, never on the wall
        names_over = """JSON.stringify((() => { const discs = [...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')].filter((i) => i.carries?.().device && i.firstElementChild && getComputedStyle(i).visibility !== 'hidden')
              .map((i) => i.firstElementChild.getBoundingClientRect()).filter((r) => r.width);
            const hit = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2;
            const shown = [...document.querySelectorAll('#map .roomlabel')].filter((n) => n.getClientRects().length && getComputedStyle(n).visibility !== 'hidden');
            const alone = (n) => n.classList.contains('bare') || n.classList.contains('short'); const read = (n) => (alone(n) ? n.firstElementChild : n).getBoundingClientRect();
            const over = shown.filter((n) => discs.some((d) => hit(read(n), d)));
            const wall = (n) => { const r = read(n); const x = r.left + r.width / 2, y = r.top + r.height / 2; const room = document.elementsFromPoint(x, y).find((e) => e.matches('#map path[role=button]'))?.getBoundingClientRect();
              return room && (r.left < room.left - 1 || r.right > room.right + 1 || r.top < room.top - 1 || r.bottom > room.bottom + 1); };
            return { shown: shown.length, bare: shown.filter((n) => n.classList.contains('bare')).length, crowded: over.filter((n) => n.crowded).length, over: over.filter((n) => !n.crowded).map((n) => n.textContent.trim()), walls: shown.filter(wall).map((n) => n.textContent.trim()) }; })())"""
        for how in ('whole floor', 'zoomed in a step'):
            said = json.loads(q(names_over))
            check(f"{how}: no room's name stands over a marker where its room has a clear place for it ({said['shown']} shown, {said['bare']} by its number alone, {said['crowded']} over a marker for want of one)", said['over'], [])
            check(f"{how}: every room's name is written inside its room, not on its walls", said['walls'], [])
            if how == 'whole floor':
                press('#zoomin')
                page.wait(1.2)
        press('#zoomout')
        page.wait(1.2)
        check('the panel says where this is', q("document.querySelector('#panel .head h2') !== null"))
        check('every layer of the map has room to be drawn in (rooms, cables, what the cameras see)',
              q("[...document.querySelectorAll('#map .leaflet-pane > svg')].every((drawing) => drawing.getBoundingClientRect().width > 0)"))
        there = json.loads(q(FLOOR))
        holds = lambda: json.loads(q("fetch('/api/floors/%d/').then((r) => r.json()).then((f) => JSON.stringify({ devices: f.devices.length, jacks: f.jacks.length, rooms: f.rooms.length }))" % there['id']))
        held = holds()
        for need, said in (('switch', 'a switch'), ('panel', 'a patch panel'), ('camera', 'a camera with a view'), ('computer', 'a wired computer'), ('routed', 'a wired device with its cable drawn to a jack a few feet away'), ('room', 'a room with someone in it')):
            check(f'the floor has {said} to try things on', bool(there[need]))

        # ---- picked with the pointer: a room, a device, and letting go
        free = json.loads(q(FREE))
        check('a room with a clear place in it is in view', bool(free))
        page.click(free['x'], free['y'])
        page.wait(1.5)
        # (A window with no display, as a Firefox started that way has, never has the keyboard, and a page in it is
        # told nothing of where the keyboard goes: there, where it stays cannot be tried.)
        stays = q("document.activeElement === document.getElementById('map')") if q('document.hasFocus()') else True
        check('a room clicked opens in the panel, and the keyboard stays the map\'s (its arrow keys go on moving it)', (state()['layer'][:1], stays), ('r', True))
        page.key('Escape')
        page.wait(0.8)
        check('...and Esc goes back to the floor', q("document.querySelector('#panel .tiles') !== null"))
        # ---- clicked from afar, what is clicked is come in on, as what is opened from the panel is; a double-click is
        # that one click; and as close already, the map stays where it is
        view = lambda: json.loads(q(VIEW))
        alike = lambda a, b: abs(a[0] - b[0]) < 0.005 and abs(a[1] - b[1]) <= 3 and abs(a[2] - b[2]) <= 3
        afar()
        least, small = view(), json.loads(q(SMALL))
        check('a small room stands clear, to be clicked from afar', bool(small))
        if small:
            page.click(small['x'], small['y'])
            page.wait(1.8)
            roomkey, came = state()['layer'], view()
            afar()
            back = view()
            open_({'kind': 'room', 'id': int(roomkey[1:] or 0), 'floor': there['id']})
            check('a room clicked from afar is come in on: the map goes where it goes when the room is opened from the panel', (roomkey[:1], came[0] > least[0], alike(view(), came)), ('r', True, True))
            check('(...and zoomed all the way out, the whole floor lay where it had lain)', alike(back, least))
            to_floor()
            afar()
            noted = len(page.problems)
            page.click(small['x'], small['y'])
            page.click(small['x'], small['y'], times=2)
            page.wait(1.8)
            check('...and a double-click on it from afar is that one click: the room is open, and the map where one click brings it',
                  (state()['layer'], alike(view(), came), page.problems[noted:]), (roomkey, True, []))
            to_floor()
            afar()
            # (Where a browser counts a finger's taps one at a time, as a phone's Safari does, a double tap is two clicks
            # that each say they are the first, and Leaflet makes the double-click of them itself: made here as such.)
            q("""(async () => { const tap = () => document.elementFromPoint(%f, %f).dispatchEvent(new PointerEvent('click', { bubbles: true, cancelable: true, composed: true, view: window, detail: 1, pointerType: 'touch', clientX: %f, clientY: %f }));
                tap(); await new Promise((done) => setTimeout(done, 120)); tap(); return true; })()""" % (small['x'], small['y'], small['x'], small['y']))
            page.wait(1.8)
            check('...and so is a double tap whose taps the browser counts one at a time', (state()['layer'], alike(view(), came), page.problems[noted:]), (roomkey, True, []))
            to_floor()
            afar()
        # ---- a large room as well (a gym may be a quarter of its floor): it comes to fill about half of the view
        large = json.loads(q(LARGE))
        if large:
            was = q(FILLS % json.dumps(large['name']))
            page.click(large['x'], large['y'])
            page.wait(1.8)
            fills = q(FILLS % json.dumps(large['name']))
            check(f"the largest room clicked from afar is come in on too, until it fills about half of the view or more ({was:.0%} of it before, {fills:.0%} after)", (state()['layer'][:1], fills > 0.4, fills < 1), ('r', True, True))
            to_floor()
            afar()
        else:
            print('  --  (no large room stands clear on this floor: how it is come in on is not tried)')
        marker = json.loads(q("""(() => { const box = document.getElementById('map').getBoundingClientRect();
            const icon = [...document.querySelectorAll('#map .leaflet-marker-icon .dev')].map((d) => d.closest('.leaflet-marker-icon')).find((i) => { const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
              return x > box.left + 150 && x < box.right - 150 && y > box.top + 150 && y < box.bottom - 150 && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i; });
            if (!icon) return 'null'; const r = icon.getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2 }); })()"""))
        check('a device stands clear in the middle of the map', bool(marker))
        page.move(marker['x'] - 2, marker['y'])
        page.move(marker['x'], marker['y'])
        page.wait(0.5)
        tip = json.loads(q("(() => { const t = document.querySelector('.leaflet-tooltip.devtip'); if (!t) return 'null'; const r = t.getBoundingClientRect(); return JSON.stringify({ middle: (r.left + r.right) / 2, bottom: r.bottom }); })()"))
        check('a device under the pointer says what it is, over its marker', bool(tip) and abs(tip['middle'] - marker['x']) < 3 and tip['bottom'] <= marker['y'])
        page.click(marker['x'], marker['y'])
        page.wait(1.8)
        now = state()
        check('a device clicked opens under its layers, and is ringed on the map', now['layer'].startswith('d') and q("document.querySelectorAll('#panel .trail .layer').length >= 1 && document.querySelectorAll('#map .dev.chosen').length") == 1)
        close, first, another = view(), now['layer'], json.loads(q(PLAIN))
        check('...and clicked from afar, it is come in on', close[0] > least[0])
        if another:
            page.click(another['x'], another['y'])
            page.wait(1.5)
            now = state()
            check('another device clicked at that closeness opens with the map left where it stands: a click never takes what is clicked from under the pointer',
                  (now['layer'][:1], now['layer'] != first, alike(view(), close)), ('d', True, True))
        else:
            print('  --  (no other device stands clear by the one opened: a click at that closeness is not tried)')
        opened = now['head']
        press('#layersmenu > summary')
        page.wait(0.3)
        page.key('Escape')
        page.wait(0.4)
        check('Esc closes the Layers box and nothing else: what was open stays open', q("!document.getElementById('layersmenu').open") and state()['head'] == opened)
        press('#panel .trail .layer:last-child')
        page.wait(1.2)
        check('a layer leads back up', state()['head'] != opened)
        to_floor()
        check('...all the way to the floor', q("document.querySelector('#panel .tiles') !== null"))
        # ---- what the floor holds, listed: each count opens its rooms or its devices by type, a type what there is of it
        # (ringed on the map as it opens), and what is opened from a list has that list's line over it
        listed = lambda: json.loads(q("JSON.stringify([...document.querySelectorAll('#panel a.pick[data-listed]')].map((a) => [a.dataset.listed, Number(a.querySelector('.n')?.textContent || 0)]))"))
        for which, row in (('devices', 'data-device'), ('rooms', 'data-room')):
            press(f'#panel .tiles button[data-listed={which}]')
            page.wait(1.0)
            kinds = [k for k in listed() if k[0].startswith('k-')]
            count = sum(n for key, n in kinds if key != 'k-plates')          # (the wall plates, an editor's, are no devices)
            check(f'the count of {which} opens them by type, each type with how many: together, all the floor has', (state()['layer'], count), (which, held[which]))
            if not kinds:
                to_floor()
                continue
            kind, said = kinds[0]
            press(f'#panel a.pick[data-listed="{kind}"]')
            page.wait(0.35)
            ringed = q("document.querySelectorAll('#map .pulsering, #map .pulseline').length")
            page.wait(0.9)
            check('...a type opens what there is of it, as many rows as it said, each ringed on the map as it does',
                  (state()['layer'], q(f"document.querySelectorAll('#panel .levels a.pick[{row}]').length"), ringed > 0), (kind, said, True))
            first_row = q(f"document.querySelector('#panel .levels a.pick[{row}]').dataset.layer")
            press(f'#panel .levels a.pick[{row}]')
            page.wait(1.8)
            check("...and what is opened from the list is its first row, with the list's line over it",
                  (state()['layer'], q("document.querySelector('#panel .trail .layer[data-listed]')?.dataset.listed || ''")), (first_row, kind))
            press('#panel .trail .layer[data-listed]')
            page.wait(1.2)
            check('...which leads back to the list', state()['layer'], kind)
            page.key('Escape')
            page.wait(0.8)
            check('...and Esc there goes to the floor', q("document.querySelector('#panel .tiles') !== null"))
        afar()                                    # (the device and the room opened from their lists were come in on)
        # ---- the tip that follows the pointer along a cable stands beside the pointer
        cable = json.loads(q("""(() => { const box = document.getElementById('map').getBoundingClientRect();
            for (const path of document.querySelectorAll('#map path.cable')) { const long = path.getTotalLength(); if (long < 40) continue;
              for (const share of [0.5, 0.3, 0.7]) { const at = path.getPointAtLength(long * share); const m = path.getScreenCTM(); const x = at.x * m.a + at.y * m.c + m.e; const y = at.x * m.b + at.y * m.d + m.f;
                if (x > box.left + 60 && x < box.right - 60 && y > box.top + 80 && y < box.bottom - 80 && document.elementFromPoint(x, y) === path) return JSON.stringify({ x, y }); } }
            return 'null'; })()"""))
        check('a cable lies clear on the map', bool(cable))
        if cable:
            for nudge in (-2, 0):
                page.move(cable['x'] + nudge, cable['y'])
                page.wait(0.3)
            tip = json.loads(q("""(() => { const tip = [...document.querySelectorAll('.leaflet-tooltip')].find((t) => !t.matches('.roomlabel, .devlabel, .devtip, .measure')); if (!tip) return 'null';
                const r = tip.getBoundingClientRect(); return JSON.stringify({ left: r.left, right: r.right, middle: (r.top + r.bottom) / 2 }); })()"""))
            check('a cable under the pointer says what it is, beside the pointer',
                  bool(tip) and abs(tip['middle'] - cable['y']) < 4 and min(abs(tip['left'] - cable['x']), abs(tip['right'] - cable['x'])) < 16)
            # ---- clicked from afar it is come in on, as a room or a device is: what it belongs to opens, or the cables there are listed
            how_close = lambda: q("(() => { const m = getComputedStyle(document.querySelector('#map .leaflet-proxy')).transform.match(/matrix\\(([^,]+)/); return m ? Number(m[1]) : 0; })()")
            was = how_close()
            page.click(cable['x'], cable['y'])
            page.wait(1.8)
            check('...and clicked from afar it is come in on, and what it belongs to is open', (how_close() > was * 1.2, q("document.querySelector('#panel .tiles') === null")), (True, True))
            to_floor()
            afar()
            page.move(5, 5)
        # ---- a room is a stop for the keyboard like a marker, says what it is, and Enter opens it
        q("document.querySelector('#map path[role=button]')?.focus()")
        named = q("document.activeElement.getAttribute('aria-label') || ''")
        page.key('Enter')
        page.wait(1.5)
        check('a room on the map can be reached with the keyboard, says its name, and Enter opens it',
              bool(named) and state()['layer'].startswith('r') and q("document.getElementById('panel').contains(document.activeElement)"))
        check('...and cables are not stops on the way (there are hundreds)', q("document.querySelectorAll('#map path.cable:not([tabindex=\"-1\"])').length"), 0)
        to_floor()
        q("document.querySelector('#map .leaflet-marker-icon[tabindex=\"0\"]')?.focus()")
        page.key('Enter')
        page.wait(1.5)
        check('Enter on a marker opens it, and the keyboard is in the panel', state()['layer'][:1] in ('d', 'j') and q("document.getElementById('panel').contains(document.activeElement)"))
        to_floor()
        # ---- the wheel, dragging, and the least zoom
        afar()                                    # (the room and the markers opened above were come in on)
        mid = json.loads(q(FREE))                 # (a clear place in a room: the room there says where on the floor the pointer is)
        scale = lambda: q("(() => { const m = getComputedStyle(document.querySelector('#map .leaflet-proxy')).transform.match(/matrix\\(([^,]+)/); return m ? Number(Number(m[1]).toFixed(2)) : 0; })()")
        # (the room there, whatever is drawn over it: zoomed in, a cable that passed near the point may pass over it)
        under = lambda: q(f"document.elementsFromPoint({mid['x']}, {mid['y']}).find((e) => e.matches('#map path[role=button]'))?.getAttribute('aria-label') || ''")
        first, was_under = scale(), under()
        for _ in range(3):
            page.wheel(mid['x'], mid['y'], -240)
        page.wait(1.2)
        nearer = scale()
        check('the wheel zooms in, and the same room stays under the pointer', (nearer > first, under()), (True, was_under))
        for _ in range(3):
            page.wheel(mid['x'], mid['y'], 240)
        page.wait(1.2)
        for _ in range(4):                        # (a busy machine may hand the browser two turns of the wheel as one: a turn more, until it is back)
            if scale() <= first:
                break
            page.wheel(mid['x'], mid['y'], 240)
            page.wait(0.8)
        check('...and back out to where it was, every room name in sight in its place', until(lambda: scale() <= first and q("document.querySelectorAll('#map .roomlabel:not(.fitted):not(.tiny)').length") == 0))       # (one too small to show is fitted as it shows)
        pane = lambda: q("getComputedStyle(document.querySelector('#map .leaflet-map-pane')).transform")
        page.wheel(mid['x'], mid['y'], -240)       # (a notch in: a whole floor that fits its window is held where it is, and has nowhere to be dragged)
        page.wait(1.2)
        before = pane()
        page.drag(mid['x'], mid['y'], 120, 70)
        page.wait(0.6)
        check('the map is dragged about, and nothing is picked by it', pane() != before and q("document.querySelector('#panel .tiles') !== null"))
        for _ in range(8):
            press('#zoomout')
            page.wait(0.35)
        check('zoomed all the way out, the minus button is off', q("document.getElementById('zoomout').disabled"))
        # ---- how far out the map is: close up a marker is whole; farther out it shrinks with its room, but more slowly; a
        # small one loses its icon and is a dot of its color, the wall jacks left off and the network's own places still
        # markers with their icons; each stands on its place by its middle, whatever its size; a dot is pressed where it
        # is drawn, and beside it the press is the room's
        def by_distance():
            marks = """JSON.stringify((() => { const map = document.getElementById('map'); const m = getComputedStyle(document.querySelector('#map .leaflet-proxy')).transform.match(/matrix\\(([^,]+)/);
                const root = getComputedStyle(document.documentElement); const rem = parseFloat(root.fontSize); const token = (name) => parseFloat(root.getPropertyValue(name));
                const wide = (list) => { const w = list.map((d) => d.getBoundingClientRect().width).filter(Boolean); return w.length ? [Math.min(...w), Math.max(...w)] : null; };
                const all = [...document.querySelectorAll('#map .leaflet-marker-icon .dev:not(.chosen)')]; const plain = all.filter((d) => !d.classList.contains('gear')); const gear = all.filter((d) => d.classList.contains('gear'));
                const drawn = (list) => list.filter((d) => d.querySelector('svg')?.getClientRects().length).length; const jacks = [...document.querySelectorAll('#map .leaflet-marker-icon .jack')];
                const pane = document.querySelector('#map .leaflet-marker-pane').getBoundingClientRect(); const off = all.map((d) => { const r = d.getBoundingClientRect(), at = d.parentElement._leaflet_pos; return Math.max(Math.abs(r.left + r.width / 2 - pane.left - at.x), Math.abs(r.top + r.height / 2 - pane.top - at.y)); });
                return { feet: m ? Number(m[1]) * 2 : 0, marked: ['far', 'dots'].filter((c) => map.classList.contains(c)).join(' '), off: Math.max(...off),
                  sizes: { disc: token('--marker') * rem, square: token('--marker-holder') * rem, jack: token('--marker-sm') * rem, least: token('--marker-least') * rem, gear: token('--marker-gear') * rem },
                  discs: wide(plain.filter((d) => !d.classList.contains('holder'))), squares: wide(plain.filter((d) => d.classList.contains('holder'))), icons: [drawn(plain), plain.length],
                  gear: wide(gear), gearIcons: [drawn(gear), gear.length], jack: wide(jacks), jacks: [jacks.filter((j) => j.getClientRects().length).length, jacks.length] }; })())"""
            beside = """(() => { const box = document.getElementById('map').getBoundingClientRect();
                for (const d of document.querySelectorAll('#map .leaflet-marker-icon .dev:not(.gear):not(.chosen)')) { const r = d.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
                  if (x < box.left + 150 || x > box.right - 150 || y < box.top + 150 || y > box.bottom - 150) continue;
                  for (const dx of [12, -12]) if (document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === d.parentElement && document.elementFromPoint(x + dx, y)?.matches('#map path[role=button]')) return JSON.stringify({ x, y, by: x + dx }); }
                return 'null'; })()"""
            afar()
            near = lambda a, b: a is None or all(abs(v - b) < 0.6 for v in a)
            passed = []
            for _ in range(10):
                m = json.loads(q(marks))
                z = m['sizes']
                share = min(1, (m['feet'] / 5) ** 0.6)                # (as map.js reckons it)
                level = 'dots' if share < 0.535 else 'far' if share < 0.8 else 'near' if share < 1 else 'whole'
                size = max(share, z['least'] / z['disc'])
                at = f"at {m['feet']:.2f} pixels to the foot a device is {'a dot' if level == 'dots' else 'a marker'} {z['disc'] * size:.0f}px wide"
                right = (m['marked'], near(m['discs'], z['disc'] * size), near(m['squares'], z['square'] * size), m['off'] < 1)
                if level == 'dots':
                    check(f"{at}, without its icon, and no wall jack is drawn", (*right, m['icons'][0], m['jacks'][0]), ('far dots', True, True, True, 0, 0))
                else:
                    check(f"{at} with its icon, and every wall jack is drawn", (*right, m['icons'][0] == m['icons'][1], m['jacks'][0] == m['jacks'][1], near(m['jack'], z['jack'] * size)),
                          ('far' if level == 'far' else '', True, True, True, True, True, True))
                if level not in passed:
                    passed.append(level)
                    if level == 'dots':
                        if m['gear']:
                            least = z['gear'] / z['disc']
                            check('...but the network\'s own places are small markers still, each with its icon', (all(abs(v - z['disc'] * least) < 0.6 or abs(v - z['square'] * least) < 0.6 for v in m['gear']), m['gearIcons'][0]), (True, m['gearIcons'][1]))
                        else:
                            print('  --  (no rack, switch or patch panel stands by itself on this floor: what stays a marker far out is not seen)')
                        if 'labeled' not in passed:       # (once: Labels far out)
                            passed.append('labeled')
                            press('#labeltoggle')
                            page.wait(1.0)
                            cards = json.loads(q("JSON.stringify([document.querySelectorAll('#map .devlabel:not(.ofjack)').length, [...document.querySelectorAll('#map .devlabel.ofjack')].filter((c) => c.getClientRects().length).length])"))
                            press('#labeltoggle')
                            page.wait(0.8)
                            check("...and with Labels on a dot has its card as a marker has, where there is room for one; no wall jack's card is drawn, its jack left off", (cards[0] > 0, cards[1], q("document.querySelectorAll('#map .devlabel').length")), (True, 0, 0))
                        spot = json.loads(q(beside))
                        if spot:
                            page.click(spot['by'], spot['y'])
                            page.wait(1.8)
                            room = state()['layer'][:1]
                            to_floor()
                            for _ in range(24):       # (back out to where the dot was pressed beside)
                                if abs(json.loads(q(marks))['feet'] - m['feet']) < 0.01 or q("document.getElementById('zoomout').disabled"):
                                    break
                                press('#zoomout')
                                page.wait(0.45)
                            page.wait(0.6)
                            spot = json.loads(q(beside)) or spot
                            page.click(spot['x'], spot['y'])
                            page.wait(1.8)
                            check('...a press a dot\'s width beside a dot opens the room there, and one on the dot its device', (room, state()['layer'][:1]), ('r', 'd'))
                            to_floor()
                            for _ in range(24):
                                if abs(json.loads(q(marks))['feet'] - m['feet']) < 0.01 or q("document.getElementById('zoomout').disabled"):
                                    break
                                press('#zoomout')
                                page.wait(0.45)
                            page.wait(0.6)
                        else:
                            print('  --  (no dot stands clear with its room beside it: where a dot is pressed is not tried)')
                if level == 'whole' or q("document.getElementById('zoomin').disabled"):
                    break
                press('#zoomin')
                page.wait(1.0)
            check('zoomed in from the whole floor, the markers come to their whole size', [p for p in passed if p != 'labeled'][-1], 'whole')
            if 'dots' not in passed:
                print('  --  (the whole floor is never far enough out in this window for its devices to be dots: not seen)')
            afar()
        by_distance()
        page.go('/', settle=3.0)
        # ---- the panel's edge: dragged, moved with the keys, put back with a double-click; one width for every page
        width = lambda: q("Math.round(document.querySelector('.side').getBoundingClientRect().width)")
        edge = lambda: center('.frame > .sizer')
        # (a marker well inside the map, and then that same marker, wherever it stands: the map's box moves with the edge)
        spot = """(() => { const box = document.getElementById('map').getBoundingClientRect(); const i = document.querySelector('#map .leaflet-marker-icon[data-watched]')
            || [...document.querySelectorAll('#map .leaflet-marker-icon')].find((e) => { const r = e.getBoundingClientRect(); return r.width && r.left > box.left + 200 && r.right < box.right - 40 && r.top > box.top + 80 && r.bottom < box.bottom - 40; });
            if (!i) return 'null'; i.dataset.watched = ''; const m = i.getBoundingClientRect(); return JSON.stringify([Math.round(m.left), Math.round(m.top)]); })()"""
        start = width()
        # (as wide as a page starts it with no width kept: what a double-click puts back. The run may begin with the panel's
        # edge already dragged in or out, and then it is not where it started.)
        own = q("(() => { const root = document.documentElement.style; const kept = root.getPropertyValue('--side'); root.removeProperty('--side'); const w = Math.round(document.querySelector('.side').getBoundingClientRect().width); if (kept) root.setProperty('--side', kept); return w; })()")
        for _ in range(5):                        # (well in from the whole floor, which is then larger than the map every way: let go, nothing is fitted or centered again)
            press('#zoomin')
            page.wait(0.5)
        page.wait(0.6)
        at, before, during = edge(), q(spot), {}
        page.drag(at['x'], at['y'], 120, 0, steps=12, midway=lambda: during.update(width=width(), spot=q(spot), held=q("document.querySelector('.mapstage').classList.contains('holding')")))
        page.wait(0.8)
        check("the panel's edge dragged: the panel follows it, the map holds still under it, what is on the map stays where it stands on the page, and the width is kept",
              (before != 'null', during.get('width', 0) > start, during.get('held'), during.get('spot'), width(), q(spot), q("localStorage.getItem('side')")), (True, True, True, before, start + 120, before, str(start + 120)))
        q("document.querySelector('.frame > .sizer').focus()")
        page.key('ArrowLeft')
        page.key('ArrowLeft')
        stepped = width()
        page.key('Home')
        least = width()
        page.key('End')
        check('...and from the keyboard: the arrow keys move it, Home and End make the panel as narrow and as wide as it goes (half the window, and no more than 640), and it says so',
              (stepped, least, width(), q("document.querySelector('.frame > .sizer').getAttribute('aria-valuenow')")), (start + 120 - 32, 280, 640, '640'))
        page.size(700, 900)                        # (the same page, its window then made as narrow as a phone's)
        page.wait(0.6)
        check("...and the window then made as narrow as a phone's, the panel is a sheet as wide as the screen: nothing the drag set stays on it",
              (width(), q("document.documentElement.scrollWidth"), q("document.querySelector('.side').style.inlineSize")), (700, 700, ''))
        page.size(1500, 900)
        page.wait(0.6)
        page.go('/settings/buildings/')
        check('...and every page has the panel as wide, from when it is first drawn', (width(), q("document.documentElement.style.getPropertyValue('--side')")), (640, '640px'))
        page.go('/', settle=3.0)
        mid = json.loads(q(FREE))
        at = edge()
        if mid:
            page.drag(mid['x'], mid['y'], at['x'] - mid['x'] - 40, 0, steps=8)          # (the map dragged across the edge and let go over the panel)
            page.wait(0.6)
            check('the map dragged across the panel\'s edge leaves the panel as it was', width(), 640)
        page.click(at['x'], at['y'])
        page.click(at['x'], at['y'], times=2)
        page.wait(0.9)
        check('a press on the edge moves nothing, and a double-click puts the panel back as it starts', (width(), q("localStorage.getItem('side')")), (own, None))
        # ---- the edge taken while the map is still moving (a fling's glide, or the map settling from the last time the edge
        # was let go): the movement stops where it is, and the map holds still under the panel
        for _ in range(4):
            press('#zoomin')
            page.wait(0.4)
        page.wait(0.6)
        at, mouse = edge(), page._mouse
        gliding = False
        for way in (-1, 1, -1, 1, -1, 1):          # (a fling: quick, over a few frames, and let go of as it goes; again the other way, should the floor's edge
                                                   # stop one, or a busy machine let it go too slowly to glide: about one in six here)
            mouse('mouseMoved', 900, 500)
            mouse('mousePressed', 900, 500, button='left', buttons=1, clickCount=1)
            for step in range(1, 6):
                mouse('mouseMoved', 900 + way * step * 40, 500, button='left', buttons=1)
                time.sleep(0.012)
            mouse('mouseReleased', 900 + way * 200, 500, button='left', buttons=0, clickCount=1)
            gliding = q("Boolean(document.querySelector('#map .leaflet-pan-anim'))")
            if gliding:
                break
        mouse('mouseMoved', at['x'], at['y'])
        mouse('mousePressed', at['x'], at['y'], button='left', buttons=1, clickCount=1)
        mouse('mouseMoved', at['x'] + 10, at['y'], button='left', buttons=1)
        seen = []
        for step in range(2, 8):
            page.wait(0.05)
            mouse('mouseMoved', at['x'] + step * 10, at['y'], button='left', buttons=1)
            seen.append(pane())
        mouse('mouseReleased', at['x'] + 70, at['y'], button='left', buttons=0, clickCount=1)
        page.wait(0.8)
        if gliding:
            check('the edge taken while the map still glides from a fling: the glide stops where it is, and the map holds still under the panel', len(set(seen)), 1)
        else:               # (a floor that fits the map at this zoom has nowhere to glide to: the map held still all the same)
            print('  --  (no fling glided on this floor: the edge taken mid-glide is left out)')
            check('the edge taken after a fling: the map holds still under the panel', len(set(seen)), 1)
        q("localStorage.removeItem('side')")
        page.go('/', settle=3.0)
        # ---- the Layers box: every switch takes away what it says, and gives it back
        press('#layersmenu > summary')
        page.wait(0.5)
        switches = json.loads(q("JSON.stringify([...document.querySelectorAll('#layers input[type=checkbox], #layers .shows button')].map((c) => c.id ? '#' + c.id : c.dataset.type ? `#layers input[data-type=\"${c.dataset.type}\"]` : `#layers input[data-cable=\"${c.dataset.cable}\"]`))"))
        check('the Layers box has a switch for each type, wall jacks, camera views and each kind of cable, and a button for each part of the map itself',
              (len(switches) >= 8, int(q("document.querySelectorAll('#layers .shows button[aria-pressed]').length")) >= 3), (True, True))
        counts = lambda: {k: v for k, v in state().items() if k in ('devices', 'jacks', 'cables', 'rooms', 'cards')} | {'legend': q("Boolean(document.querySelector('.legend')?.offsetParent)"),
                                                                                                                           'views': q("document.querySelectorAll('#map .leaflet-views-pane path').length"),
                                                                                                                           'sizes': q("[...document.querySelectorAll('#map .roomlabel')].filter((l) => / × /.test(l.textContent)).length"),
                                                                                                                           'counted': q("[...document.querySelectorAll('#map .leaflet-marker-icon .dev .count')].map((c) => c.textContent).join()"),         # (a type only ever under a stack's top: its counts)
                                                                                                                           'tracing': q("document.querySelectorAll('#map .leaflet-image-layer').length")}
        whole, stuck, idle = counts(), [], []
        for switch in switches:
            keyed(switch)
            page.wait(0.6)
            if counts() == whole:
                idle.append(switch)
            keyed(switch)
            page.wait(0.6)
            if counts() != whole:
                stuck.append(switch)
        check('every switch in Layers changes what the map shows', idle, [])
        check('...and switched back, the map is as it was', stuck, [])
        check('...with the keyboard left on the switch that was pressed', q("document.activeElement?.closest?.('#layers') !== null"))
        buttons = int(q("document.querySelectorAll('#layers button.all').length"))
        q("document.querySelector('#layers button.all').click()")
        page.wait(0.8)
        check('Hide all, at the head of Devices, takes every device and wall jack off the map', (state()['devices'], state()['jacks'], q("document.querySelector('#layers button.all').textContent")), (0, 0, 'Show all'))
        counted = q("document.querySelector('#panel .tiles [data-listed=devices] b')?.textContent || ''")
        if counted:
            check('...and the panel counts none as shown, what is in a rack off the map with it', counted, '0')
        q("document.querySelector('#layers button.all').click()")
        page.wait(0.8)
        check('...and Show all puts them back', counts(), whole)
        check('Devices and Cables each have their Hide all, and the map\'s own buttons none', buttons, 2)
        press('#labeltoggle')
        page.wait(0.8)
        check('Labels puts a card beside each marker that has room for one: some here, and with the whole floor in view not all',
              (0 < state()['cards'] < state()['devices'] + state()['jacks'], q("document.querySelectorAll('#layers button.aa').length > 0")), (True, True))
        check('...and none lies over another: where markers crowd, cards are left off', int(q("""(() => { const cards = [...document.querySelectorAll('#map .devlabel')].map((c) => c.getBoundingClientRect()); let over = 0;
            for (let i = 0; i < cards.length; i += 1) for (let j = i + 1; j < cards.length; j += 1) { const a = cards[i], b = cards[j];
              const w = Math.min(a.right, b.right) - Math.max(a.left, b.left), h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
              if (w > 2 && h > 2 && w * h > 0.4 * Math.min(a.width * a.height, b.width * b.height)) over += 1; }
            return over; })()""")), 0)
        keyed('#layers button.aa')
        page.wait(0.6)
        check('...and an Aa leaves one type unlabeled, the keyboard still on it', q("document.querySelector('#layers button.aa').getAttribute('aria-pressed') === 'false' && document.activeElement?.matches?.('button.aa')"))
        q("document.querySelector('#layers button.aa').click()")
        page.wait(0.4)
        press('#labeltoggle')
        page.wait(0.6)
        page.key('Escape')
        page.wait(0.4)
        check('Esc closes the box, and the map is as it was', (q("document.getElementById('layersmenu').open"), counts()), (False, whole))
        # ---- rooms taken off the map (Outdoor areas switched off) keep their names for when they are back
        if q("Boolean(document.getElementById('groundstoggle'))"):
            before = len(page.problems)
            press('#groundstoggle')
            page.wait(0.8)
            for button in ('#zoomin', '#zoomout'):
                press(button)
                page.wait(1.0)
            check('with Outdoor areas switched off, the map still zooms', page.problems[before:], [])
            press('#groundstoggle')
            page.wait(0.8)
            # (a name too small to show is not measured, and is fitted as it shows: map.js, fitLabels)
            check('...and switched back on, every room name in sight is in its place again', q("document.querySelectorAll('#map .roomlabel:not(.tiny)').length > 0 && !document.querySelector('#map .roomlabel:not(.fitted):not(.tiny)')"))
        # ---- measuring
        press('#measurebtn')
        page.wait(0.3)
        check('Measure is pressed in, and says how', q("document.getElementById('measurebtn').getAttribute('aria-pressed') === 'true' && !document.getElementById('measurehint').hidden"))
        free = json.loads(q(FREE))
        page.click(free['x'] - 30, free['y'])
        page.click(free['x'] + 40, free['y'] + 20)
        page.wait(0.5)
        check('two points clicked are measured, and nothing is opened by the clicks', bool(q("/^[\\d.]+ ft/.test(document.querySelector('.leaflet-tooltip.measure')?.textContent || '')")) and not state()['layer'].startswith('r'))
        drawn = lambda: json.loads(q("JSON.stringify([...new Set([...document.querySelectorAll('#map .measureline, #map .measuredot')].map((p) => getComputedStyle(p).stroke))])"))
        by_day = drawn()
        q("document.querySelector('input[name=theme][value=dark]').click()")
        page.wait(0.4)
        by_night = drawn()
        q("document.querySelector('input[name=theme][value=\"\"]').click()")
        page.wait(0.4)
        check('...and a theme chosen meanwhile has the line and its ends in its own color', (len(by_day), len(by_night), by_day != by_night, drawn()), (1, 1, True, by_day))
        page.key('Escape')
        page.wait(0.4)
        check('Esc puts the tool away', q("document.getElementById('measurebtn').getAttribute('aria-pressed') === 'false' && !document.querySelector('.leaflet-tooltip.measure') && document.getElementById('measurehint').hidden"))
        # ---- turning, and printing (the browser's own print is watched, not shown)
        press('#turnbtn')
        page.wait(0.8)
        check('turning the map turns the compass in the legend too (the one that is printed)', q("getComputedStyle(document.querySelector('.legend svg.compass')).rotate"), '90deg')
        for _ in range(3):
            press('#turnbtn')
            page.wait(0.5)
        q("window.print = () => { window.dispatchEvent(new Event('beforeprint')); window.printedAs = JSON.stringify([document.body.classList.contains('printing'), document.getElementById('printtitle').textContent.length > 10, document.querySelector('.legend details')?.open !== false]); window.namedAs = %s; window.dispatchEvent(new Event('afterprint')); }" % ON_PAPER)
        as_seen = q(NAMES_SEEN)
        press('#printbtn')
        page.wait(0.4)
        check('Print asks first what goes on the page, with the tracing image left off', json.loads(q("""JSON.stringify([document.getElementById('printbox').open, window.printedAs === undefined,
            ...['legend', 'list', 'picture'].map((name) => Boolean(document.querySelector(`#printbox [name=${name}]`)?.checked))])""")), [True, True, True, True, False])
        press('#printbox [data-go]')
        page.wait(0.8)
        check('Print gives the page its title and its whole legend while it prints', json.loads(q('window.printedAs || "[]"')), [True, True, True])
        named = json.loads(q('window.namedAs || "{}"'))
        check('...every room has its name on it, or a number or a letter that the list with it explains, and no two are over one another',
              (named['rooms'] > 5, named['unnamed'], named['unlisted'], named['twice'], named['over']), (True, [], [], [], []))
        check('...and afterward the map is as it was', not q("document.body.classList.contains('printing')") and counts() == whole)
        check('...its names too, and the list is gone', (as_they_were(as_seen, q(NAMES_SEEN)), q("document.getElementById('printkey').textContent")), (True, ''))
        kept = "JSON.stringify(Object.entries(localStorage).filter(([key]) => !key.endsWith('print')).sort())"
        was_kept = q(kept)
        q("""window.print = () => { window.dispatchEvent(new Event('beforeprint'));
            window.drawnAs = document.querySelectorAll('#map .leaflet-marker-pane :is(.dev, .jack), #map path.cable, #map .legend').length; window.dispatchEvent(new Event('afterprint')); }""")
        press('#printbtn')
        page.wait(0.4)
        for part in ('legend', 'devices', 'jacks', 'cables'):
            press(f'#printbox [name={part}]:checked')
        press('#printbox [data-go]')
        page.wait(0.8)
        check('what is unticked there is left off the paper alone, and the map is as it was', (q('window.drawnAs'), counts() == whole, q(kept) == was_kept, as_they_were(as_seen, q(NAMES_SEEN))), (0, True, True, True))
        press('#printbtn')
        page.wait(0.4)
        check('...and it is as it was left the next time, until Esc puts it away', json.loads(q("JSON.stringify(['legend', 'list'].map((name) => document.querySelector(`#printbox [name=${name}]`).checked))")), [False, True])
        page.key('Escape')
        page.wait(0.3)
        check('...which prints nothing', q("!document.querySelector('dialog[open]')"))
        # ---- another building, another floor: the buildings are the panel's top level, the one open its heading among them
        # as small rows (a few) or with them folded away behind it (many); a building's floors, where it has several, a row
        # of buttons under its name in the heading, the floor shown marked: another pressed there is drawn with the stack
        # standing as it stood, only the mark moving; and a building chosen opens on the floor last looked at there
        row = '#panel .floors a[data-floor]'
        picks = '#panel .levels a.pick[data-layer^="b"]'
        if q(f"document.querySelector('{picks}') !== null"):
            here = state()['head']
            folded = q("document.querySelector('#panel details.folds > summary.head') !== null")
            if folded:
                check('many buildings fold away behind the heading', q("document.querySelector('#panel details.folds').open"), False)
                press('#panel details.folds > summary.head')
                page.wait(0.5)
                check('...which unfolds them under it when pressed, under its floors where it has several', (q("document.querySelector('#panel details.folds').open"), q(f"[...document.querySelectorAll('{picks}')].some((a) => a.offsetParent)"),
                      q("(() => { const floors = document.querySelector('#panel .floors'), list = document.querySelector('#panel .place > .picks'); return !floors || floors.getBoundingClientRect().bottom <= list.getBoundingClientRect().top + 1; })()")), (True, True, True))
                if q("Boolean(document.querySelector('#panel .place > .picks > .pickfind'))"):
                    check('...its box to find one in has the keyboard', q("document.activeElement?.matches?.('#panel .pickfind')"))
                    q("(() => { const b = document.querySelector('#panel .pickfind'); b.value = 'zzzz'; b.dispatchEvent(new Event('input', {bubbles: true})); })()")
                    page.wait(0.3)
                    check('...narrowed as its box is typed in', q(f"[...document.querySelectorAll('{picks}')].filter((a) => a.offsetParent).length"), 0)
                    q("(() => { const b = document.querySelector('#panel .pickfind'); b.value = ''; b.dispatchEvent(new Event('input', {bubbles: true})); })()")
                    page.wait(0.3)
                    q("document.querySelector('#panel .pickfind').focus()")
                    page.key('Escape')
                    page.wait(0.4)
                    check('...and Esc there folds them again, the keyboard back on the heading', (q("document.querySelector('#panel details.folds').open"), q("document.activeElement?.matches?.('#panel summary.head')")), (False, True))
                    # (One of them picked from the keyboard: Enter on the heading unfolds them, Tab goes on to the first,
                    # Enter opens it. Its heading has the keyboard, and stays where Tab reaches it: the way to the others.)
                    page.key('Enter')
                    page.wait(0.5)
                    page.key('Tab')
                    page.wait(0.2)
                    target = q("document.activeElement?.dataset?.layer || ''")
                    page.key('Enter')
                    page.wait(3.0)
                    check("a building picked from the keyboard opens, its heading with the keyboard, still where Tab reaches it",
                          (target[:1], state()['layer'] == target, q("document.activeElement?.matches?.('#panel summary.head') && document.activeElement.tabIndex === 0")), ('b', True, True))
                    here = state()['head']
            q(f"document.querySelector('{picks}').click()")
            page.wait(3.0)
            check('another building chosen is loaded' + (', and the others fold away behind it again' if folded else ''),
                  (state()['head'] not in ('', here), state()['rooms'] > 0, bool(q("document.querySelector('#panel details.folds')?.open"))), (True, True, False))
            for n in range(min(int(q(f"document.querySelectorAll('{picks}').length")), 14)):
                if q(f"document.querySelector('{row}') !== null"):
                    break
                q(f"document.querySelectorAll('{picks}')[{n}].click()")
                page.wait(2.2)
            building, key = state()['head'], state()['layer']
            check("a building with several floors heads the panel, its floors a row of buttons under its name, the floor shown marked",
                  (key[:1], q(f"document.querySelectorAll('{row}').length >= 2"), bool(state()['marked'])), ('b', True, True))
            if page.touch:          # (a Chromium, which can be told that less movement is asked for)
                page.cmd('Emulation.setEmulatedMedia', features=[{'name': 'prefers-reduced-motion', 'value': 'reduce'}])
                try:
                    noted, free = len(page.problems), json.loads(q(FREE))
                    if free:
                        page.click(free['x'], free['y'])
                        page.wait(1.5)
                        check('with less movement asked for, a room of such a building opens as any does (the mark of its floor has no move to make)',
                              (state()['layer'][:1], page.problems[noted:]), ('r', []))
                        to_floor()
                finally:
                    page.cmd('Emulation.setEmulatedMedia', features=[])
                afar()
            was = state()['marked']
            q(f"document.querySelector('{row}[aria-current]').focus()")
            page.key('ArrowRight')
            on = q("document.activeElement?.dataset?.floor || ''")
            check('...the arrow keys move along the row (one stop of Tab, where the keyboard is)', (on not in ('', was), q("[...document.querySelectorAll('#panel .floors a')].filter((a) => a.tabIndex === 0).map((a) => a.dataset.floor)")), (True, [on]))
            # (Watched a frame at a time as Enter is pressed: the rows and the heading at the top of the panel, which grow,
            # shrink, come or go if anything there moves; and the floor marked.)
            q("""(() => { const top = () => document.querySelector('#panel > .levels'); const keys = () => [...(top()?.querySelectorAll('[data-layer]') || [])].map((el) => el.dataset.layer).join(' ');
                const w = window.__still = { keys: keys(), moved: 0, ghosts: 0 }; const until = performance.now() + 2500;
                const look = () => { w.moved = Math.max(w.moved, document.getAnimations().filter((a) => top()?.contains(a.effect?.target) && a.effect.getKeyframes().some((k) => k.height || k.transform)).length);
                  w.ghosts = Math.max(w.ghosts, top()?.querySelectorAll('.ghost').length || 0); w.now = keys(); if (performance.now() < until) requestAnimationFrame(look); };
                requestAnimationFrame(look); })()""")
            page.key('Enter')
            page.wait(2.8)
            still = json.loads(q('JSON.stringify(window.__still)'))
            check('...and Enter opens that floor with the stack standing as it stood: the building its heading, nothing at the top moving but the mark, the keyboard on it',
                  ((still['now'] == still['keys'], still['moved'], still['ghosts']), state()['marked'] == on, state()['head'] == building, state()['rooms'] > 0, q("document.activeElement?.dataset?.floor || ''") == on),
                  ((True, 0, 0), True, True, True, True))
            q(f"document.querySelector('{picks}').click()")
            page.wait(2.5)
            q(f"document.querySelector('#panel .levels a.pick[data-layer=\"{key}\"]')?.click()")
            page.wait(2.5)
            check('...another building chosen, and this one again: it opens on the floor last looked at there', (state()['head'], state()['marked']), (building, on))
            page.go(f"/?building={key[1:]}", settle=3.0)
            check('...and so does a link to the building from another page (the server picks the same floor: the page comes with it)',
                  (state()['marked'], q("String(JSON.parse(document.getElementById('config').textContent).opens.id)")), (on, on))
            dev = json.loads(q(f"fetch('/api/floors/{was}/').then((r) => r.json()).then((f) => JSON.stringify(f.devices.find((d) => !d.holder) || null))"))
            if dev:
                q("document.dispatchEvent(new CustomEvent('found', {cancelable: true, detail: " + json.dumps({'kind': 'device', 'id': dev['id'], 'floor': int(was)}) + '}))')
                page.wait(2.5)
                name = q(f"document.querySelector('#panel .floors a[data-floor=\"{was}\"]')?.textContent || JSON.parse(document.getElementById('config').textContent).floors.find((f) => f.id === {was}).name")
                check("a device found on the building's other floor opens with its floor, under one line for the place: the building and that floor",
                      (state()['layer'], q("[...document.querySelectorAll('#panel .trail > .layer')].map((a) => a.textContent.replace(/\\s+/g, ' ').trim())[0] || ''")), (f"d{dev['id']}", f"{building} · {name}"))
                to_floor()
                check("...and the place's line leads back to that floor's summary, its floors' row marked there", (state()['layer'], state()['marked'], q("document.querySelector('#panel .tiles') !== null")), (key, was, True))
            # ---- a floor deleted elsewhere while the map is open (in Settings, here from the page itself, which is told
            # nothing of it), the floor its building last opened on: the building chosen opens on another of its floors, the
            # map saying why, nothing asked, and nothing on the page leads to it any more
            bid = int(key[1:])
            settings = lambda fields: json.loads(q("(async () => { const body = new FormData(); body.set('csrfmiddlewaretoken', window.UI.csrf());"
                                                   + ''.join(f' body.set({json.dumps(k)}, {json.dumps(v)});' for k, v in fields.items())
                                                   + " const r = await fetch('/settings/buildings/', { method: 'POST', body, headers: { 'X-Requested-With': 'fetch' } }); return JSON.stringify(await r.json().catch(() => ({}))); })()"))
            settings({f'b{bid}-newfloor': 'Check floor'})
            page.go(f'/?building={bid}', settle=3.0)
            probe = q("JSON.parse(document.getElementById('config').textContent).floors.find((f) => f.name === 'Check floor')?.id || 0")
            try:
                if probe:
                    press(f'#panel .floors a[data-floor="{probe}"]')
                    page.wait(2.5)
                    opened = state()['marked']
                    deleted = settings({f'floor{probe}-remove': 'on'}).get('ok')
                    q(f"document.querySelector('{picks}').click()")
                    page.wait(2.5)
                    noted = len(page.problems)
                    q(f"document.querySelector('#panel .levels a.pick[data-layer=\"b{bid}\"]').click()")
                    page.wait(3.5)
                    page.problems[noted:] = [said for said in page.problems[noted:] if f'/api/floors/{probe}/' not in said]          # (the browser's own note of the floor that is no longer there)
                    check('a floor deleted elsewhere as the map stands open: its building chosen opens on another of its floors, the map saying why, nothing asked, nothing leading to it',
                          (opened, deleted, state()['layer'], state()['marked'] not in ('', str(probe)), state()['asks'], 'no longer there' in state()['says'], q(f"document.querySelector('#panel [data-floor=\"{probe}\"]') === null")),
                          (str(probe), True, key, True, '', True, True))
                else:
                    print('  --  (no floor could be added to a building: a floor deleted elsewhere is left out)')
            finally:                          # (whatever went wrong on the way, the floor added is not left)
                if probe:
                    settings({f'floor{probe}-remove': 'on'})
            # ---- an address typed by hand, read as the server reads it (the last of a name given twice, digits alone): the
            # page comes with the floor the map opens on, never fetching it after
            elsewhere = json.loads(q(f"JSON.stringify(JSON.parse(document.getElementById('config').textContent).floors.filter((f) => f.building_id !== {bid}).slice(0, 2).map((f) => [f.id, f.building_id]))"))
            if len(elsewhere) == 2:
                (fa, ba), (fb, _) = elsewhere
                for odd in (f'/?building={ba}&building={bid}', f'/?building={bid}.0', f'/?floor={fa}&floor={fb}', f'/?floor={fb}.0'):
                    page.go(odd, settle=2.5)
                    check(f'an address typed by hand ({odd}) is read as the server reads it: the page comes with the floor the map opens on, nothing fetched after',
                          q("(() => { const opens = JSON.parse(document.getElementById('config').textContent).opens; return String(opens.id) === localStorage.getItem('floor') && !performance.getEntriesByType('resource').some((r) => /\\/api\\/floors\\/\\d+\\/$/.test(r.name)); })()"))
        # ---- a floor on its way, and the person's last choice: what is chosen while a floor is still coming (the server held
        # back) is what is shown; and a floor being drawn is drawn whole, though a floor chosen after it cannot be fetched
        if page.touch and state()['marked']:          # (a Chromium, whose network can be held back; a building with several floors on screen)
            page.cmd('Network.enable')
            slow = lambda by: page.cmd('Network.emulateNetworkConditions', offline=False, latency=by, downloadThroughput=-1, uploadThroughput=-1)
            cur = int(state()['marked'])
            page.go(f'/?floor={cur}', settle=3.0)             # (afresh: no floor fetched early by the steps before, as a pointer or the keyboard on its button has it)
            rooms_here = state()['rooms']
            other = q("Number(document.querySelector('#panel .floors a[data-floor]:not([aria-current])')?.dataset.floor) || 0")
            slow(900)
            try:
                press(f'#panel .floors a[data-floor="{other}"]')
                page.wait(0.45)
                ahead = (state()['marked'], state()['rooms'])
                press(f'#panel .floors a[data-floor="{cur}"]')
                page.wait(2.5)
                check('a floor slow to come has the stack (its mark) move ahead of it, the map still the floor on screen; that floor chosen again meanwhile is the one shown',
                      (ahead, state()['marked'], state()['rooms']), ((str(other), rooms_here), str(cur), rooms_here))
                press(f'#panel .floors a[data-floor="{other}"]')
                page.wait(0.45)
                page.key('Escape')
                page.wait(2.5)
                check("...and so is Esc meanwhile: the summary of the floor on screen, marked again, the map unchanged",
                      (state()['marked'], state()['rooms'], q("document.querySelector('#panel .tiles') !== null")), (str(cur), rooms_here, True))
            finally:
                slow(0)
            page.go(f'/?floor={cur}', settle=3.0)
            page.cmd('Network.setBlockedURLs', urls=[f'*/api/floors/{cur}/'])
            # (The other floor chosen, and as soon as the panel shows it and the map is drawing it, while its devices are still
            # to be drawn, this one again. Not as soon as the panel shows it alone: where the floor takes longer than a row takes
            # to open, the panel moves ahead of it, the map still this floor, and this one chosen again then is simply the floor
            # on screen. The map drawing a floor is the floor kept for next time: loadFloor's cookie.)
            try:
                midway = q(f"""(async () => {{ document.querySelector('#panel .floors a[data-floor="{other}"]').click();
                    const drawing = () => document.querySelector('#panel .floors [aria-current]')?.dataset.floor === '{other}' && UI.cookie('mapfloor') === '{other}';
                    for (let i = 0; i < 300 && !drawing(); i++) await new Promise((r) => requestAnimationFrame(r));
                    document.querySelector('#panel .floors a[data-floor="{cur}"]')?.click();
                    return document.querySelectorAll('#map .leaflet-marker-icon .dev').length; }})()""")
                page.wait(2.5)
                said = state()['asks']
                answer('ok')
            finally:
                page.cmd('Network.setBlockedURLs', urls=[])
            drawn = (state()['marked'], state()['devices'], state()['jacks'], state()['rooms'])
            page.go(f'/?floor={other}', settle=3.0)
            whole = (str(other), state()['devices'], state()['jacks'], state()['rooms'])
            check('a floor being drawn when a floor chosen after it cannot be fetched is drawn whole all the same, and the failure is said',
                  (midway < whole[1], drawn, bool(said)), (True, whole, True))
        # ---- while a floor is on its way (the page holds it back): what is only drawn again meanwhile is no choice, and the
        # floor still comes with what it was asked for; a step still on its way when the floor is left is waited for and
        # asked about; and a handle held as the next floor comes leaves nothing of the last floor on it
        known = json.loads(q("JSON.stringify(JSON.parse(document.getElementById('config').textContent).floors)"))
        mates = [f['id'] for f in known if f['building_id'] == next((g['building_id'] for g in known if g['id'] == there['id']), None) and f['id'] != there['id']]
        if page.touch and mates:          # (a Chromium, whose pointer can be held down; the floor's building has another floor)
            a, b = there['id'], mates[0]
            hold = lambda ms, what='floor': q(HOLD + f'({ms}, {json.dumps(what)})')
            fresh = lambda on, editing=False: (page.editing(editing), page.go(f'/?floor={on}', settle=2.5), q('document.activeElement?.blur()'))
            switch_edit = lambda: q("document.getElementById('editmode').click()")
            found = lambda kind, i, fl: q("document.dispatchEvent(new CustomEvent('found', {cancelable: true, detail: " + json.dumps({'kind': kind, 'id': i, 'floor': fl}) + '}))')
            came = lambda: (q("localStorage.getItem('floor')"), state()['marked'])
            fresh(a)
            hold(1500)
            press(f'#panel .floors a[data-floor="{b}"]')
            page.wait(0.06)
            switch_edit()
            page.wait(3.0)
            check('Edit switched while a floor is on its way, before its stack has moved ahead, is no choice: the floor still comes', came(), (str(b), str(b)))
            fresh(a)
            hold(1500)
            press(f'#panel .floors a[data-floor="{b}"]')
            page.wait(0.5)
            switch_edit()
            page.wait(3.0)
            check("...nor once it has (the floor's mark moved ahead of it)", came(), (str(b), str(b)))
            other_floor = json.loads(q(f"fetch('/api/floors/{b}/').then((r) => r.json()).then((f) => JSON.stringify({{ d: f.devices.find((d) => !d.holder), j: f.jacks[0] || null, r: f.rooms[0] }}))"))
            dev = other_floor['d']
            fresh(a)
            hold(1500)
            found('device', dev['id'], b)
            page.wait(0.3)
            switch_edit()
            page.wait(3.5)
            check('...and a device found on another floor comes with its floor', (q("localStorage.getItem('floor')"), state()['form']), (str(b), f"d{dev['id']}"))
            fresh(a)
            q("localStorage.removeItem('hiddenTypes')")
            hold(1500)
            press(f'#panel .floors a[data-floor="{b}"]')
            page.wait(0.05)
            q("(() => { const box = document.querySelector('#layersmenu input[data-type]'); box.checked = !box.checked; box.dispatchEvent(new Event('change', { bubbles: true })); })()")
            page.wait(3.0)
            check('...nor is a type of device hidden in Layers meanwhile: the floor comes, without them', came(), (str(b), str(b)))
            q("(() => { const box = document.querySelector('#layersmenu input[data-type]'); if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); } })()")
            q("localStorage.removeItem('hiddenTypes')")
            here_dev = json.loads(q(f"fetch('/api/floors/{a}/').then((r) => r.json()).then((f) => JSON.stringify(f.devices.find((d) => !d.holder)))"))
            for kind, what in (('device', dev), ('jack', other_floor['j']), ('room', other_floor['r'])):
                if not what:
                    continue
                fresh(a)
                found('device', here_dev['id'], a)          # (something of this floor open first)
                page.wait(2.0)
                q(AT_SWAP)
                found(kind, what['id'], b)
                page.wait(4.0)
                check(f'Edit switched as the floor of a {kind} found there is first drawn: the {kind} is opened there, editable',
                      (q("localStorage.getItem('floor')"), state()['layer'], state()['form']), (str(b), f"{kind[0]}{what['id']}", f"{kind[0]}{what['id']}"))
            # a device moved, and the other floor chosen before the server has answered the move
            fresh(a, True)
            for _ in range(2):
                press('#zoomin')
                page.wait(0.5)
            lone = json.loads(q(LONE))
            if lone:
                for reply in ('stay', 'discard'):
                    fresh(a, True)
                    for _ in range(2):
                        press('#zoomin')
                        page.wait(0.5)
                    hold(1500, 'try')
                    page.drag(lone['x'], lone['y'], 40, 25, steps=6)
                    press(f'#panel .floors a[data-floor="{b}"]')
                    page.wait(2.5)
                    asked = state()['leaving']
                    q(f"document.querySelector('#leaveask [data-do={reply}]')?.click()")
                    page.wait(2.5)
                    landed = (asked, q("localStorage.getItem('floor')"), state()['undoes'].startswith('Undo moving'))
                    if reply == 'stay':
                        check('a move still on its way when another floor is chosen is waited for, then asked about: Stay keeps it, on its floor', landed, (True, str(a), True))
                    else:
                        check('...and Discard lets it go, the other floor drawn', landed, (True, str(b), False))
                    q("document.dispatchEvent(new Event('discarded'))")
            else:
                print('  --  (no device stands clear on this floor: a move on its way as the floor is left is left out)')
            # a stretch of a cable held, as another floor (found, and held back a moment) comes
            fresh(a, True)
            found('device', there['routed']['id'], a)
            page.wait(2.0)
            grip = json.loads(q(STRETCH))
            for _ in range(4):              # (a short stretch has its square only zoomed in enough for it to stand clear of the markers at its ends)
                if grip:
                    break
                press('#zoomin')
                page.wait(0.8)
                grip = json.loads(q(STRETCH))
            if grip:
                hold(1200)
                found('device', dev['id'], b)
                page._mouse('mouseMoved', grip['x'], grip['y'])
                page._mouse('mousePressed', grip['x'], grip['y'], button='left', buttons=1, clickCount=1)
                for step in range(1, 40):           # (held and moved for some 2 s: the other floor comes meanwhile)
                    page._mouse('mouseMoved', grip['x'] + step, grip['y'] + step / 2, button='left', buttons=1)
                    page.wait(0.05)
                page._mouse('mouseReleased', grip['x'] + 40, grip['y'] + 20, button='left', buttons=0, clickCount=1)
                page.wait(2.5)
                came_on = (q("localStorage.getItem('floor')"), state()['cables'])
                fresh(b, True)
                check('a stretch of a cable held as another floor comes leaves nothing of the last floor on it', came_on, (str(b), state()['cables']))
            else:
                print("  --  (no stretch of its cable stands clear: a handle held as another floor comes is left out)")
            page.editing(False)
        # ---- the search, with the keyboard
        page.go(f"/?floor={there['id']}", settle=3.0)
        q('document.activeElement?.blur()')
        page.key('/')
        page.wait(0.3)
        check('"/" goes to the search', q("document.activeElement === document.querySelector('.topbar .find input')"))
        page.type(there['computer']['name'][:4])
        page.wait(1.3)
        check('typing lists what is found, and says so', q("document.querySelectorAll('#findresults a').length > 0 && document.querySelector('.topbar .find input').getAttribute('aria-expanded') === 'true'"))
        page.key('ArrowUp')
        check('from the box, the Up arrow goes to the last line', q("document.querySelector('#findresults [aria-selected=true]') === [...document.querySelectorAll('#findresults [role=option]:not([hidden])')].pop()"))            # (a thing found, or the button that shows the rest of its kind)
        page.key('ArrowDown')
        check('...and Down from there comes round to the first, which the box names for a screen reader', (q("document.querySelector('#findresults a[aria-selected=true]') === document.querySelector('#findresults a')"), q("document.querySelector('.topbar .find input').getAttribute('aria-activedescendant')")), (True, 'found0'))
        page.key('Enter')
        page.wait(3.0)
        check('...and Enter opens it on the map, closing the list', state()['layer'][:1] in ('d', 'r', 'j') and q("document.getElementById('findresults').hidden"))
        page.key('Escape')
        page.wait(0.6)
        to_floor()
        # ---- links from other pages into the map
        page.go(f"/?floor={there['id']}&device={there['computer']['id']}", settle=3.0)
        check('a link to a device opens the map on it', state()['head'], there['computer']['name'])
        page.go(f"/?floor={there['id']}&room={there['room']['id']}", settle=3.0)
        check('a link to a room opens the map on it', state()['layer'], f"r{there['room']['id']}")
        # ---- a rack or a stack opened: what it holds is spread out of its marker as a column, in the panel's order, in sight, with nothing over it
        fan = lambda: json.loads(q(FAN))
        if not there['holder']:
            print('  --  (no rack or stack holding devices on this floor: its column is left out)')
        else:
            page.go(f"/?floor={there['id']}&device={there['holder']['id']}", settle=3.0)
            opened = fan()
            check("a rack or a stack opened: its devices are spread out of its marker as a column, reading down from under it, and the rest of the map steps back",
                  (opened['places'] >= 2 or opened['more'], opened['down'], opened['below'] or not opened['inside'], opened['stepped']), (True, True, True, True))
            check("...in the panel's order (a stack's top first, a rack's from its top unit down)", opened['names'], json.loads(q(LISTED))[:len(opened['names'])])
            check('...the column stands inside the map, clear of what floats over it, and nothing stands over any of its places', (opened['inside'], opened['clear'], opened['covered']), (True, True, 0))
            listed = json.loads(q(LISTED))
            check("...and its marker counts every device: a stack's top too, a rack's what it holds", opened['count'],
                  len(listed))
            page.move(*opened['holder'])
            page.wait(0.8)
            check('...the holder pointed at has no words of its own over the column', fan()['tips'], 0)
            page.wheel(opened['holder'][0] + 120, opened['holder'][1] - 80, -100)
            page.wait(1.2)
            check('...and zoomed, the column stays under its holder as it was', fan()['from'], opened['from'])
            second = fan()['all'][1]
            page.click(second['x'], second['y'])
            page.wait(1.8)
            check('a device on the column opens, its holder the line over it, and the column stays, the device marked on it',
                  (state()['head'], q("[...document.querySelectorAll('#panel .trail .layer b')].pop()?.textContent"), fan()['chosen']), (second['name'], there['holder']['name'], second['name']))
            second = fan()['all'][1]
            stack = q(f"Boolean(document.querySelector('#map .fandev[data-device=\"{there['holder']['id']}\"]'))")          # (a stack's top is its column's first: a rack is not in its own)
            page.click(second['x'], second['y'])
            page.wait(1.8)
            check('...clicked again, it is let go of: the panel goes up to the rack or the stack it is in, the column staying open',
                  (state()['head'], fan()['chosen'], fan()['places']), (there['holder']['name'], fan()['first']['name'] if stack else '', opened['places']))
            mark = json.loads(q(f"{MARK}({there['holder']['id']})"))
            page.click(mark['x'], mark['y'])
            page.wait(1.2)
            check('...and its marker clicked again lets go of it too: the panel goes up to its room (or the floor), and the column goes back into the marker',
                  (state()['layer'][:1] in ('r', 'b') or state()['form'] == '', fan()['places'], fan()['stepped']), (True, 0, False))
        # ---- a wall jack clicked again is let go of: the panel goes up to its room (or the floor), its mark gone
        jack = json.loads(q("""(() => { const box = document.getElementById('map').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
            const legend = document.querySelector('.legend')?.getBoundingClientRect();
            for (const j of document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon .jack')) { const r = j.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
              if (x < box.left + 60 || x > box.right - 60 || y < bars.bottom + 40 || y > box.bottom - 60) continue;
              if (legend && x > legend.left - 20 && x < legend.right + 20 && y > legend.top - 20 && y < legend.bottom + 20) continue;
              if (document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === j.closest('.leaflet-marker-icon')) return JSON.stringify({ x, y }); }
            return 'null'; })()"""))
        if not jack:
            print('  --  (no wall jack clear on the map: a jack clicked again is left out)')
        else:
            page.click(jack['x'], jack['y'])
            page.wait(1.5)
            was = state()['layer']
            page.click(jack['x'], jack['y'])
            page.wait(1.2)
            check('a wall jack clicked opens; clicked again, it is let go of: the panel goes up to its room (or the floor), its mark gone',
                  (was[:1], state()['layer'][:1] in ('r', 'b'), q("document.querySelectorAll('#map .jack.chosen').length")), ('j', True, 0))
        # ---- a switch's ports: all of them or those in use, sorted by their heading
        open_(there['switch'])
        ports = lambda: json.loads(q("JSON.stringify([...document.querySelectorAll('#panel table.ports tbody tr')].filter((r) => r.offsetParent).map((r) => r.cells[0].textContent.trim()))"))
        some = len(ports())
        if press('#panel button[data-allports]'):
            page.wait(0.5)
            check('Show all ports shows the free ones too, and the button says how to go back', (len(ports()) > some, q("document.querySelector('#panel button[data-allports]').textContent")), (True, 'Hide free ports'))
        q("document.querySelector('#panel table.ports thead a.sort').click()")
        page.wait(0.4)
        up = ports()[:3]
        q("document.querySelector('#panel table.ports thead a.sort').click()")
        page.wait(0.4)
        check('the Port heading sorts the ports, one way and then the other', up != ports()[:3] and q("document.querySelector('#panel table.ports thead th').getAttribute('aria-sort')") == 'descending')
        q("document.querySelector('#panel table.ports thead a.sort').click()")
        if 'in use' in (q("document.querySelector('#panel button[data-allports]')?.textContent") or ''):
            press('#panel button[data-allports]')
        to_floor()

        # ================= editing =================
        wide = width()
        press('#editmode')
        page.wait(1.5)
        check('Edit on the map: the tools appear, and the panel keeps its width', (q("!document.getElementById('edittools').hidden && document.body.classList.contains('editing')"), width()), (True, wide))
        check('...and the bar says so: Undo and Save are out, the switch in its color (it says Edit on and off, and does not change width)',
              q("document.querySelector('.topbar').classList.contains('out') && document.getElementById('editmode').checked && document.querySelector('.editswitch').lastElementChild.textContent === 'Edit'"))
        whole = state()
        # ---- a device placed, named, saved, given a photo, and deleted
        free = json.loads(q(FREE))
        kind = there['types'][0]
        press('#addmenu > summary')
        page.wait(0.4)
        check('the button that places shows a marker, and the menu beside it a model to pick and the markers there are, each with its name',
              (q("document.querySelector('#addbtn .dev, #addbtn .jack') !== null"), q("[...document.querySelectorAll('#addtypes button[data-add]')].every((b) => b.querySelector('.dev, .jack, .minidev') && b.textContent.trim()) && document.querySelector('#addtypes button').dataset.add === 'model'"),
               int(q("document.querySelectorAll('#addtypes button[data-add]').length")) >= 2), (True, True, True))
        press(f'#addtypes button[data-add="{kind[0]}"]')
        page.wait(0.5)
        check('a marker chosen there is in hand at once: the map says where to click, and how to stop',
              (state()['hint'].startswith(f'Click where the {kind[1]} should go') and state()['hint'].endswith('Press Esc to stop.'), q("document.getElementById('map').classList.contains('placing')"),
               q("document.getElementById('addbtn').getAttribute('aria-pressed')"), q("document.getElementById('addmenu').open"), q("document.getElementById('addbtn').title").startswith(f'Place: {kind[1]}')),
              (True, True, 'true', False, True))
        page.click(free['x'], free['y'])
        page.wait(2.0)
        now = state()
        check('a click places it there and opens its form', (now['devices'] - whole['devices'], now['form'][:1], now['undoes']), (1, 'd', 'Undo placing something new'))
        made = now['form']
        fset('deviceform', 'name', 'CHECK-DEVICE-1')
        fset('deviceform', 'notes', 'Placed by the check')
        now = state()
        check('what is typed in its form takes the highlight, and wakes Save', (q("document.querySelectorAll('#deviceform [data-changed]').length"), now['save'], now['dirty']), (2, True, 1))
        press('#savebtn')
        page.wait(2.5)
        now = state()
        check('Save saves it where it stands', (now['save'], now['dirty'], fget('deviceform', 'name'), q("document.querySelectorAll('#deviceform [data-changed]').length")), (False, 0, 'CHECK-DEVICE-1', 0))
        # ---- its type is its mark, at the head of the form: pressed, it opens the types; and who has it is asked under its model
        types_open = lambda: q("document.getElementById('typepop').matches(':popover-open')")
        was_type = fget('deviceform', 'type')
        other_type = q("(() => { const now = document.getElementById('deviceform').type.value; return [...document.querySelectorAll('#typepop button[data-type]')].find((b) => b.dataset.type !== now && !/rack|cart|storage/i.test(b.textContent))?.dataset.type || ''; })()")
        mark = center('#typemark')
        check("a device's form has its type at its mark, and the floor another type to change it to", (bool(mark), bool(other_type)), (True, True))
        if mark and other_type:
            page.click(mark['x'], mark['y'])
            page.wait(0.5)
            check("the mark at the head of a device's form opens its types, the one it is marked among them", (types_open(), q("document.querySelector('#typepop [aria-current]')?.dataset.type")), (True, was_type))
            page.key('Escape')
            page.wait(0.6)
            check('...and Esc closes them and nothing else: the device stays open, with the keyboard on its mark', (types_open(), state()['form'][:1], q("document.activeElement?.id")), (False, 'd', 'typemark'))
            page.click(mark['x'], mark['y'])
            page.wait(0.5)
            chosen = center(f'#typepop button[data-type="{other_type}"]')
            page.click(chosen['x'], chosen['y'])
            page.wait(0.6)
            check('a type chosen there is the form\'s: it wakes Save, the types are put away, and the mark takes the highlight',
                  (fget('deviceform', 'type'), state()['save'], types_open(), q("document.getElementById('typemark').hasAttribute('data-changed')")), (other_type, True, False, True))
            undo()
            check('...and Undo puts it back, its mark too', (fget('deviceform', 'type'), state()['save'], q("document.getElementById('typemark').hasAttribute('data-changed')")), (was_type, False, False))
        check('who it is assigned to is asked at the head of the form, under its model', q("document.querySelector('#deviceform .head select[name=person]') !== null"))
        q("""(() => { const c = document.createElement('canvas'); c.width = 80; c.height = 60; c.getContext('2d').fillRect(0, 0, 80, 60);
            return new Promise((done) => c.toBlob((blob) => { const made = new DataTransfer(); made.items.add(new File([blob], 'photo.png', {type: 'image/png'}));
              const box = document.querySelector('#panel label.filepick input[type=file]'); box.files = made.files; box.dispatchEvent(new Event('change', {bubbles: true})); done(1); }, 'image/png')); })()""")
        page.wait(2.5)
        check('a photo chosen is kept at once, and shown', q("document.querySelector('#panel label.pic.photo img')?.getAttribute('src')?.startsWith('/media/')"))
        press('#panel [data-nophoto]')
        page.wait(0.6)
        check('its x asks before taking it off', state()['asks'], 'Remove the photo?')
        answer('ok')
        page.wait(1.5)
        check('...and then it is gone', q("!document.querySelector('#panel label.pic.photo') && Boolean(document.querySelector('#panel label.filepick'))"))
        lines = q("document.getElementById('linkrows').children.length")
        q("(() => { const at = document.getElementById('linkrows').lastElementChild.querySelector('[name=w_at]'); at.value = ':8443/ui'; at.dispatchEvent(new Event('input', {bubbles: true})); at.dispatchEvent(new Event('change', {bubbles: true})); })()")
        page.wait(0.5)
        check('a web link typed into the empty line is followed by another empty line', q("document.getElementById('linkrows').children.length"), lines + 1)
        press('#addcable')
        page.wait(0.6)
        check('Add a cable gives a line to say what kind and where to', (q("document.getElementById('cablerows').children.length"), state()['undoes']), (1, 'Undo adding a cable'))
        press('#savebtn')
        page.wait(1.5)
        check('Save refuses a cable that goes nowhere, and says so', (state()['asks'], state()['save']), ('Not saved', True))
        answer('ok')
        undo()
        check('Undo takes the cable back', (q("document.getElementById('cablerows').children.length"), state()['undoes']), (0, 'Undo changing link address'))
        undo()
        check('...and then the link, leaving nothing to save and one empty line, as there was',
              (q("document.getElementById('linkrows').lastElementChild.querySelector('[name=w_at]').value"), state()['save'], q("document.getElementById('linkrows').children.length")), ('', False, lines))
        press('#deldevice')
        page.wait(0.6)
        check('Delete asks first, by name', state()['asks'], 'Delete CHECK-DEVICE-1?')
        answer('ok')
        page.wait(2.2)
        now = state()
        check('...and then it is gone from the map, with the floor in the panel', (now['devices'], now['form'], q("document.querySelector('#panel .tiles') !== null")), (whole['devices'], '', True))
        check('(it was the one that was placed)', made.startswith('d'))
        # ---- a model is picked by its number: kept so by the place tool (renamed meanwhile, it is placed as the same model,
        # under its new name, and a page opened later shows that name); picked so in a device's form, and saved so; and
        # merged into another while a device of it is open, whose form is then told it is out of date
        sent = lambda url, fields: json.loads(q(f"""(() => {{ const body = new FormData(); for (const [k, v] of {json.dumps(list(fields))}) body.append(k, v);
            return fetch({json.dumps(url)}, {{ method: 'POST', body, headers: {{ 'X-CSRFToken': UI.csrf(), 'X-Requested-With': 'fetch' }} }})
              .then((r) => r.text()); }})()"""))
        model_of = lambda pk: json.loads(q(f"fetch('/api/models/{pk}/').then((r) => r.text())"))
        press('#addmenu > summary')
        page.wait(0.4)
        press('#addtypes button[data-add="model"]')
        page.wait(1.2)
        first = json.loads(q("JSON.stringify((() => { const b = document.querySelector('dialog.picker[open] .model'); return b ? Number(b.dataset.use) : null; })())"))
        check('Select a model opens the pictures of the models', bool(first))
        q("document.querySelector('dialog.picker[open] .model').click()")
        page.wait(0.6)
        q("document.getElementById('addmenu').open = false")
        was = model_of(first)
        check('a model picked in the place tool is in hand by its number', (q("localStorage.getItem('addType')"), q("document.getElementById('map').classList.contains('placing')")),
              (json.dumps(f'm:{first}'), True))
        said = sent(f'/inventory/models/{first}/', [(f'm{first}-name', was['name'] + ' (checked)')])
        page.click(free['x'], free['y'])
        page.wait(2.0)
        renamed = f"{was['label']} (checked)"
        check('...renamed meanwhile, it is placed as that model under its new name, and no other is made',
              (said, fget('deviceform', 'model'), fget('deviceform', 'model_id'), fget('deviceform', 'name')), ({'ok': True}, renamed, str(first), renamed))
        placed = int(state()['form'][1:])
        page.go(f'/?floor={there["id"]}', settle=2.5)
        page.wait(1.0)
        check('...and a page opened later shows the model in hand under its new name', q("document.getElementById('addbtn').title"), f'Place: {renamed}. Click the map where it goes.')
        # A model picked in a device's form: its number goes with it, and Save saves that model.
        q(f"document.dispatchEvent(new CustomEvent('found', {{cancelable: true, detail: {{kind: 'device', id: {placed}, floor: {there['id']}}}}}))")
        page.wait(2.0)
        two = [sent('/inventory/', [('new-maker', 'Check'), ('new-name', f'Merge {n} {placed}'), ('new-kind', was['kind'])]) for n in ('One', 'Two')]
        listed = json.loads(q("fetch('/api/models/').then((r) => r.text())"))['models']
        one_id, two_id = (next(row[0] for row in listed if row[2] == f'Merge {n} {placed}') for n in ('One', 'Two'))
        check('(two models added to merge)', [said['ok'] for said in two], [True, True])
        def pick_into(selector, text):
            """The model of this name picked into the box, as a pointer picks it: the box pressed, the name searched for, the first found chosen."""
            press(selector)
            page.wait(1.0)
            q(f"(() => {{ const box = document.querySelector('dialog.picker[open] input[type=search]'); box.value = {json.dumps(text)}; box.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
            page.wait(0.6)
            q("document.querySelector('dialog.picker[open] .model')?.click()")
            page.wait(0.6)
        pick_into('#deviceform [name=model]', f'Merge Two {placed}')
        check('a model picked in a device\'s form puts its number beside its name', (fget('deviceform', 'model'), fget('deviceform', 'model_id'), state()['save']),
              (f'Check Merge Two {placed}', str(two_id), True))
        press('#savebtn')
        page.wait(2.5)
        check('...and Save saves that model', json.loads(q(f"fetch('/api/devices/{placed}/').then((r) => r.text())"))['model_id'], two_id)
        pick_into('#deviceform [name=model]', f'Merge One {placed}')
        check('(another model picked in its form)', fget('deviceform', 'model_id'), str(one_id))
        undo()
        check('...and Undo takes it back, its number with its name: nothing is left to save', (fget('deviceform', 'model'), fget('deviceform', 'model_id'), state()['save']),
              (f'Check Merge Two {placed}', str(two_id), False))
        fset('deviceform', 'notes', 'Typed before the merge')
        said = sent(f'/inventory/models/{two_id}/', [(f'm{two_id}-name', f'Merge Two {placed}'), (f'm{two_id}-merge', f'Check Merge One {placed}'), (f'm{two_id}-merge', str(one_id))])
        check('Merge into: one model merged into another goes on to the one kept', said, {'ok': True, 'go': f'/inventory/models/{one_id}/'})
        noted = len(page.problems)
        press('#savebtn')
        page.wait(2.0)
        page.problems[noted:] = [said for said in page.problems[noted:] if '409' not in said]          # (the browser's own note of the refusal that was asked for)
        check('...and the form of a device of it, open meanwhile, is told it is out of date when it is saved', state()['asks'], 'Not saved')
        answer('ok')
        let_go()
        q(f"document.dispatchEvent(new CustomEvent('found', {{cancelable: true, detail: {{kind: 'device', id: {placed}, floor: {there['id']}}}}}))")
        page.wait(2.0)
        check('...opened again, it is of the model it was merged into', (fget('deviceform', 'model'), fget('deviceform', 'model_id')), (f'Check Merge One {placed}', str(one_id)))
        press('#deldevice')
        page.wait(0.6)
        answer('ok')
        page.wait(2.0)
        sent(f'/inventory/models/{one_id}/', [(f'm{one_id}-name', f'Merge One {placed}'), (f'm{one_id}-remove', 'on')])
        sent(f'/inventory/models/{first}/', [(f'm{first}-name', was['name'])])
        check('(what was made is gone again, and the model renamed has its name back)', (model_of(first)['label'], state()['form']), (was['label'], ''))
        # ---- a cart's lines: a model picked into a line and taken back with Undo takes its number back with it, and one
        # picked into the empty last line and taken back adds no line; a Save then saves the lines as they show
        carts = json.loads(q(f"fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => JSON.stringify(f.types.filter((t) => t.role === 'cart').map((t) => t.id)))"))
        check('(the floor has a type of cart, to try its lines)', bool(carts))
        if carts:
            two = [sent('/inventory/', [('new-maker', 'Check'), ('new-name', f'Line {n} {placed}'), ('new-kind', was['kind'])]) for n in ('A', 'B')]
            listed = json.loads(q("fetch('/api/models/').then((r) => r.text())"))['models']
            a_id, b_id = (next(row[0] for row in listed if row[2] == f'Line {n} {placed}') for n in ('A', 'B'))
            a_label, b_label = f'Check Line A {placed}', f'Check Line B {placed}'
            cart = json.loads(q(f"""(async () => {{ const headers = {{ 'Content-Type': 'application/json', 'X-CSRFToken': window.UI.csrf() }};
                const near = await (await fetch('/api/devices/{there['computer']['id']}/')).json();
                const made = await (await fetch('/api/devices/', {{ method: 'POST', headers, body: JSON.stringify({{ floor: {there['id']}, type: {carts[0]}, x: near.x + 1, y: near.y + 1, name: 'CHECK-CART' }}) }})).json();
                const filled = await fetch('/api/floors/{there['id']}/changes/', {{ method: 'POST', headers, body: JSON.stringify({{ typed: {{ kind: 'devices', id: made.id, data: {{ contents: [{{ quantity: 2, name: {json.dumps(a_label)}, model_id: {a_id} }}] }} }} }}) }});
                return JSON.stringify({{ id: made.id, filled: filled.status }}); }})()"""))
            check('(two models and a cart of one line of them, made to try)', ([said['ok'] for said in two], cart['filled']), ([True, True], 200))
            page.go(f'/?floor={there["id"]}', settle=2.5)
            open_({'kind': 'device', 'id': cart['id'], 'floor': there['id']})
            lines = lambda: json.loads(q("JSON.stringify([...document.querySelectorAll('#holds .held')].filter((row) => !row.hidden).map((row) => [row.querySelector('[name=c_what]').value, row.querySelector('[name=c_model]').value]))"))
            check('(the cart open: its line, and the empty one for the next)', lines(), [[a_label, str(a_id)], ['', '']])
            pick_into('#holds .held:first-child [name=c_what]', b_label)
            check('another model picked into a line of a cart: its number goes with its name', (lines(), state()['save']), ([[b_label, str(b_id)], ['', '']], True))
            undo()
            check('...and Undo takes both back: nothing is left to save', (lines(), state()['save']), ([[a_label, str(a_id)], ['', '']], False))
            pick_into('#holds .held:last-child [name=c_what]', b_label)
            check('a model picked into the empty last line is added as a line, with the next empty one under it', (lines(), state()['save']),
                  ([[a_label, str(a_id)], [b_label, str(b_id)], ['', '']], True))
            undo()
            check('...and Undo takes it back out: no line is added, and nothing is left to save', (lines(), state()['save']), ([[a_label, str(a_id)], ['', '']], False))
            # (a model with a picture: drawn in the line's own size, and the boxes beside it where they were)
            pictured = next((row for row in listed if row[5]), None)
            if pictured:
                room_for = lambda: json.loads(q("""(() => { const row = document.querySelector('#holds .held'), panel = document.getElementById('panel').getBoundingClientRect(); const box = row.querySelector('[name=c_qty]').getBoundingClientRect();
                    return JSON.stringify([Math.round(row.firstElementChild.getBoundingClientRect().width), Math.round(box.width), box.width > 0 && box.right <= panel.right && row.getBoundingClientRect().right <= panel.right]); })()"""))
                before = room_for()
                pick_into('#holds .held:first-child [name=c_what]', f'{pictured[1]} {pictured[2]}'.strip())
                page.wait(0.8)
                check('a model with a picture picked into a line: the picture is the size the line has for it, and the quantity stays in sight',
                      (q("Boolean(document.querySelector('#holds .held img'))"), room_for()), (True, before))
                undo()
            fset('deviceform', 'notes', 'Lines checked')
            press('#savebtn')
            page.wait(2.5)
            check('...and a Save then saves the lines as they show', json.loads(q(f"fetch('/api/devices/{cart['id']}/').then((r) => r.json()).then((d) => JSON.stringify(d.contents.map((i) => [i.name, i.model_id, i.quantity])))")),
                  [[a_label, a_id, 2]])
            gone = q(f"fetch('/api/devices/{cart['id']}/', {{ method: 'DELETE', headers: {{ 'X-CSRFToken': window.UI.csrf() }} }}).then((r) => r.status)")
            for n, pk in (('A', a_id), ('B', b_id)):
                sent(f'/inventory/models/{pk}/', [(f'm{pk}-name', f'Line {n} {placed}'), (f'm{pk}-remove', 'on')])
            check('(the cart and its models made to try are gone again)', (gone in (200, 204), [row for row in json.loads(q("fetch('/api/models/').then((r) => r.text())"))['models'] if row[0] in (a_id, b_id)]), (True, []))
            page.go(f'/?floor={there["id"]}', settle=2.5)
        # ---- a device's connection follows its type while it is the type's own, and stays once it is chosen by hand
        kinds = json.loads(q(f"fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => JSON.stringify(f.types.filter((t) => !t.role).map((t) => [t.id, t.connection, t.dhcp])))"))
        one = kinds[0] if kinds else None
        two = next((k for k in kinds if k[1] != one[1]), None) if one else None
        check('(the floor has two types that start with different connections)', bool(two))
        if two:
            made = json.loads(q(f"""(async () => {{ const headers = {{ 'Content-Type': 'application/json', 'X-CSRFToken': window.UI.csrf() }};
                const near = await (await fetch('/api/devices/{there['computer']['id']}/')).json();
                return (await fetch('/api/devices/', {{ method: 'POST', headers, body: JSON.stringify({{ floor: {there['id']}, type: {one[0]}, x: near.x + 1, y: near.y + 1, name: 'CHECK-CONNECTION' }}) }})).text(); }})()"""))
            page.go(f'/?floor={there["id"]}', settle=2.5)
            open_({'kind': 'device', 'id': made['id'], 'floor': there['id']})
            retype = lambda pk: (q(f"document.querySelector('#typepop button[data-type=\"{pk}\"]').click()"), page.wait(0.4))
            drawn = lambda: (fget('deviceform', 'type'), fget('deviceform', 'connection'), q("document.getElementById('wiredfields').hidden"))
            leased = lambda: q("document.getElementById('deviceform').dhcp.checked")
            check('a new device starts with the connection of its type', (drawn(), leased()), ((str(one[0]), one[1], one[1] != 'wired'), one[2]))
            retype(two[0])
            check('...another type chosen brings its own', (drawn(), leased()), ((str(two[0]), two[1], two[1] != 'wired'), two[2]))
            undo()
            check('...and Undo puts both back, with nothing left to save', (drawn(), leased(), state()['save']), ((str(one[0]), one[1], one[1] != 'wired'), one[2], False))
            other = next(c for c in ('wired', 'wifi', 'none') if c not in (one[1], two[1]))
            fset('deviceform', 'connection', other)
            retype(two[0])
            check('...but one chosen by hand stays as it was chosen', drawn(), (str(two[0]), other, other != 'wired'))
            q(f"fetch('/api/devices/{made['id']}/', {{ method: 'DELETE', headers: {{ 'X-CSRFToken': window.UI.csrf() }} }}).then((r) => r.status)")
            undo()
            undo()
            page.go(f'/?floor={there["id"]}', settle=2.5)
        # ---- a wall jack, another on its plate, and both deleted: placed where nothing else stands (on a dense floor a
        # click beside a marker is the marker's), and deleted by what was made, so that nothing else is, and nothing made
        # here is left should a step of it go wrong
        jacks_now = lambda: set(json.loads(q("fetch('/api/floors/%d/').then((r) => r.json()).then((f) => JSON.stringify(f.jacks.map((j) => j.id)))" % there['id'])))
        had = jacks_now()
        spot = json.loads(q(f"{SPOT_NEAR}({free['x'] - 20}, {free['y'] - 15})")) or {'x': free['x'] - 20, 'y': free['y'] - 15}
        q("document.querySelector('#addtypes button[data-add=jack]').click()")
        page.wait(0.5)
        page.click(spot['x'], spot['y'])
        page.wait(2.0)
        now = state()
        check('a wall jack is placed the same way, and opens, a jack more for its plate offered in its stack', (now['jacks'] - whole['jacks'], now['form'][:1], q("Boolean(document.querySelector('#panel .levels #addtoplate'))")), (1, 'j', True))
        fset('jackform', 'route_notes', 'Typed by the check')
        check('...and what is typed into its form is a step for Undo and a box in the highlight, as in a device\'s', (state()['undoes'], q("document.querySelectorAll('#jackform [data-changed]').length")), ('Undo changing route notes', 1))
        undo()
        check('...which Undo takes back', (fget('jackform', 'route_notes'), q("document.querySelectorAll('#jackform [data-changed]').length")), ('', 0))
        press('#addtoplate')
        page.wait(1.5)
        check('Add puts a second jack on its plate, the first standing beside it in the stack', (q("document.querySelectorAll('#panel .levels a.layer.pick[data-jack]').length"), state()['undoes']), (1, 'Undo adding a jack to a wall plate'))
        second = state()['form']
        q("document.querySelector('#panel .levels a.layer.pick[data-jack]').focus()")
        page.key('Enter')
        page.wait(0.9)
        check('the other jack, pressed from the keyboard, is opened, the keyboard on its heading', state()['form'] != second and q("document.activeElement?.matches?.('.head[data-layer]')"))
        for pk in sorted(jacks_now() - had):
            if state()['form'] != f'j{pk}':
                open_({'kind': 'jack', 'id': pk, 'floor': there['id']})
            press('#deljack')
            page.wait(0.6)
            answer('ok')
            page.wait(2.0)
        check('both are deleted again', state()['jacks'], whole['jacks'])
        left = sorted(jacks_now() - had)
        for pk in left:                           # (a step above went wrong, and said so: what it made goes all the same)
            q(f"fetch('/api/jacks/{pk}/', {{ method: 'DELETE', headers: {{ 'X-CSRFToken': UI.csrf() }} }}).then((r) => r.status)")
        if left:
            page.go(f'/?floor={there["id"]}', settle=2.5)
        let_go()
        # ---- a room drawn on open ground, named and saved; then changed where it stands, and deleted
        afar()                                    # (what was opened above was shown close up)
        room_ids = lambda: set(json.loads(q("fetch('/api/floors/%d/').then((r) => r.json()).then((f) => JSON.stringify(f.rooms.map((r) => r.id)))" % there['id'])))
        there_were = room_ids()                   # whatever goes wrong on the way, no room drawn here is left on the floor: see the sweep below
        made = []                                 # the rooms it draws, as they are drawn: the first, then the one beside it

        def rooms_in_hand():
            ground = json.loads(q(GROUND))
            check('there is open ground in view to draw a room on', bool(ground))
            check('(no room of an earlier run that was cut short stands on the floor: Z99 and the room beside it are to be deleted there first)',
                  q("[...document.querySelectorAll('#map .roomlabel')].some((l) => l.textContent.includes('Z99'))"), False)
            drawn = lambda: made.append(int(state()['form'][1:])) if state()['form'][:1] == 'r' else None
            press('#roommenu > summary')
            page.wait(0.4)
            press('#roomshapes button[data-draw=Polygon]')
            page.wait(0.5)
            check('the button that draws a room has a choice of how beside it, and one chosen there is in hand at once',
                  (q("document.getElementById('roombtn').getAttribute('aria-pressed')"), state()['hint'].startswith('Draw a room corner by corner'), q("document.getElementById('roommenu').open")), ('true', True, False))
            page.key('Escape')
            page.wait(0.5)
            check('...and Esc puts it away', (q("document.getElementById('roombtn').getAttribute('aria-pressed')"), state()['hint']), ('false', ''))
            press('#roomshapes button[data-draw=Rectangle]')
            page.wait(0.5)
            check('drawing a rectangle says how to finish', q("document.getElementById('roombtn').getAttribute('aria-pressed') === 'true'") and state()['hint'].startswith('Draw a rectangular room'))
            page.click(ground['x'], ground['y'])
            page.move(ground['x'] + 35, ground['y'] + 25)
            page.click(ground['x'] + 70, ground['y'] + 50)
            page.wait(2.0)
            now = state()
            drawn()
            check('two corners clicked make a room, open in the panel, and the drawing is put away', (now['rooms'] - whole['rooms'], now['form'][:1], q("document.getElementById('roombtn').getAttribute('aria-pressed')"), now['undoes']), (1, 'r', 'false', 'Undo drawing a room'))
            fset('roomform', 'number', 'Z99')
            fset('roomform', 'name', 'Check Room')
            press('#savebtn')
            page.wait(2.5)
            check('its number and name, saved, are written on the map', q("[...document.querySelectorAll('#map .roomlabel')].some((l) => l.textContent.includes('Z99'))") and not state()['save'])
            # ---- the room is in hand: moved, reshaped, slid by a wall and turned where it stands, each a step for Undo.
            # (What is asked of the map answers with nothing in hand too: zeros, and the check that reads them says so.)
            outline = lambda: json.loads(q("(() => { const r = document.querySelector('#map path.inhand')?.getBoundingClientRect(); return JSON.stringify(r ? [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)] : [0, 0, 0, 0]); })()"))
            marks = lambda selector: json.loads(q(f"JSON.stringify([...document.querySelectorAll({json.dumps(selector)})].map((el) => {{ const r = el.getBoundingClientRect(); return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]; }}))"))
            walls, corners, adds, turners = (lambda: marks('#map .wallhandle')), (lambda: marks('#map .marker-icon:not(.marker-icon-middle)')), (lambda: marks('#map .marker-icon-middle')), (lambda: marks('#map .turnhandle'))
            in_hand = lambda: (len(walls()), len(turners()), len(corners()), len(adds()))
            farthest = lambda points, way: max(points, key=way, default=[0, 0])
            right_wall = lambda: farthest(walls(), lambda at: at[0])
            near = lambda a, b, by=2: all(abs(x - y) <= by for x, y in zip(a, b))
            steps_back = lambda label: [undo() for _ in range(8) if state()['undoes'] != label]
            check('with Edit on, the room that is open is in hand: a handle on each wall, its corners, and one to turn it by', in_hand(), (4, 1, 4, 0))
            check('...and the foot of the map says what each does, and the key that leaves the rooms beside it out of it',
                  all(word in state()['hint'] for word in ('move it', 'corner', 'wall handle', 'rotate it', 'snapping', "only this room's side")) and (' Alt ' in state()['hint'] or ' Option ' in state()['hint']))
            stood, rest = outline(), state()['undoes']
            page.drag(stood[0] + stood[2] / 2, stood[1] + stood[3] / 2, 24, 18)
            page.wait(2.0)
            moved = outline()
            check('dragged, the room moves, and stays in hand', (abs(moved[0] - stood[0] - 24) <= 6, abs(moved[1] - stood[1] - 18) <= 6, abs(moved[2] - stood[2]) <= 2, state()['undoes'], in_hand(), state()['asks']),
                  (True, True, True, 'Undo moving Z99 – Check Room', (4, 1, 4, 0), ''))
            undo()
            page.wait(1.2)
            check('...and Undo puts it back', near(outline(), stood), True)
            wall = right_wall()
            page.drag(wall[0], wall[1], 22, 0)
            page.wait(2.0)
            wider = outline()
            check('a wall dragged by its handle slides, and the room is that much wider', (abs(wider[2] - stood[2] - 22) <= 6, abs(wider[0] - stood[0]) <= 2, state()['undoes']), (True, True, 'Undo moving a wall'))
            undo()
            page.wait(1.2)
            wall = right_wall()
            page.drag(wall[0], wall[1], 22, 14)                     # (the pointer wanders along the wall: the handle does not follow it there)
            page.wait(2.0)
            check('let go of off its handle, that is still no click on what lies there: the wall has moved and the room is in hand',
                  (abs(outline()[2] - stood[2] - 22) <= 6, in_hand(), state()['form'][:1], state()['undoes']), (True, (4, 1, 4, 0), 'r', 'Undo moving a wall'))
            undo()
            page.wait(1.2)
            if page.touch:                              # (a Chromium: its network can be slowed, so that a second drag comes before the first has landed)
                page.cmd('Network.enable')
                slow = lambda by: page.cmd('Network.emulateNetworkConditions', offline=False, latency=by, downloadThroughput=-1, uploadThroughput=-1)
                slow(2000)
                try:
                    wall = right_wall()
                    page.drag(wall[0], wall[1], 22, 0)
                    wall = right_wall()                    # (where it was let go of: the one handle left on the room meanwhile)
                    page.drag(wall[0], wall[1], 22, 0)
                finally:
                    slow(0)
                page.wait(3.5)
                check('while what was just done to a room is being worked out, a press on it does nothing: a second drag begun before the first has landed moves no wall, and the room is in hand',
                      (abs(outline()[2] - stood[2] - 22) <= 6, state()['undoes'], in_hand(), state()['form'][:1]), (True, 'Undo moving a wall', (4, 1, 4, 0), 'r'))
                undo()
                page.wait(1.2)
                check('...so there is the one step to take back', (near(outline(), stood), state()['undoes']), (True, rest))
                # ---- Save pressed before the last change has landed waits for it, and saves it with the rest
                wall = right_wall()
                page.drag(wall[0], wall[1], 22, 0)             # (one change, landed and not saved)
                page.wait(2.0)
                slow(2000)
                try:
                    wall = right_wall()
                    page.drag(wall[0], wall[1], 22, 0)         # (another, still out when Save is pressed)
                    press('#savebtn')
                finally:
                    slow(0)
                page.wait(4.5)
                check('Save pressed before the last change has landed waits for it and saves it with the rest: both are there, and nothing is left to save or to undo',
                      (abs(outline()[2] - stood[2] - 44) <= 8, state()['save'], state()['undoes']), (True, False, rest))
                wall = right_wall()
                page.drag(wall[0], wall[1], stood[2] - outline()[2], 0)
                page.wait(2.0)
                press('#savebtn')
                page.wait(2.5)
                check('(the room is put back as it was drawn, and saved so)', (near(outline(), stood, 3), state()['save'], in_hand()), (True, False, (4, 1, 4, 0)))
                stood = outline()
            wall = right_wall()
            page.drag(wall[0], wall[1], 22, 0, steps=8, midway=lambda: page.wheel(wall[0] + 11, wall[1], -240))
            page.wait(2.0)
            now = outline()
            check('the wheel turned in the middle of a drag does not zoom the map out from under it', (abs(now[2] - stood[2] - 22) <= 6, abs(now[3] - stood[3]) <= 2, state()['undoes']), (True, True, 'Undo moving a wall'))
            undo()
            page.wait(1.2)
            corner = farthest(corners(), lambda at: at[0] + at[1])            # (the one at the bottom right)
            page.drag(corner[0], corner[1], 16, 12)
            page.wait(2.0)
            shaped = outline()
            check('a corner dragged takes its two walls with it, and the corner across from it stays', (near(shaped[:2], stood[:2]), abs(shaped[2] - stood[2] - 16) <= 5, abs(shaped[3] - stood[3] - 12) <= 5, state()['undoes']),
                  (True, True, True, 'Undo reshaping Z99 – Check Room'))
            undo()
            page.wait(1.2)
            turn = farthest(turners(), lambda at: at[0])
            page.drag(turn[0], turn[1], 60, 40)
            page.wait(2.0)
            turned = outline()
            check('the round handle turns it', (abs(turned[2] - stood[2]) > 4 or abs(turned[3] - stood[3]) > 4, state()['undoes']), (True, 'Undo rotating Z99 – Check Room'))
            undo()
            page.wait(1.2)
            turn, middle = farthest(turners(), lambda at: at[0]), (stood[0] + stood[2] / 2, stood[1] + stood[3] / 2)
            page.drag(turn[0], turn[1], middle[1] - turn[1], middle[1] - turn[1], steps=10)        # (round to the room's side: a quarter of the way round)
            page.wait(2.0)
            turned = outline()
            check('a quarter turn leaves it upright, on its side: it still has a handle on each wall', (near(turned[2:], [stood[3], stood[2]], 3), in_hand(), state()['undoes']), (True, (4, 1, 4, 0), 'Undo rotating Z99 – Check Room'))
            undo()
            page.wait(1.2)
            check('...and each is taken back by Undo: the room is as it was drawn, and nothing waits to be saved', (near(outline(), stood), state()['save'], state()['undoes']), (True, False, rest))
            # ---- let go of, it has nothing on it; a drag stopped half way leaves it as it was, and still in hand
            page.key('Escape')
            page.wait(1.0)
            check('Esc lets go of it: nothing is left on it, and the foot of the map says no more', (in_hand(), state()['hint'], state()['form']), ((0, 0, 0, 0), '', ''))
            page.click(stood[0] + stood[2] / 2, stood[1] + stood[3] / 2)
            page.wait(1.5)
            check('...and a click on it takes it in hand again', (in_hand(), state()['form'][:1]), ((4, 1, 4, 0), 'r'))
            afar()                                    # (clicked from afar, it was come in on)
            check('(...and with the whole floor back in view it lies where it lay, in hand)', (near(outline(), stood, 3), in_hand()), (True, (4, 1, 4, 0)))
            # ---- the view turned: its handles stand on it as it now lies (closer in first: nothing is fitted again then, and nothing zooms)
            page.wheel(stood[0] + stood[2] / 2, stood[1] + stood[3] / 2, -120)
            page.wait(1.2)
            press('#turnbtn')
            page.wait(1.8)
            lies, grips_now = outline(), walls()
            off_edge = lambda at: min(abs(at[0] - lies[0]), abs(at[0] - lies[0] - lies[2]), abs(at[1] - lies[1]), abs(at[1] - lies[1] - lies[3]))
            check('with the view turned a quarter, its handles stand on it as it now lies', (len(grips_now), all(off_edge(at) <= 3 for at in grips_now), (turners() or [[0, 9999]])[0][1] < lies[1]), (4, True, True))
            for _ in range(3):
                press('#turnbtn')
                page.wait(1.2)
            afar()
            check('(the view turned all the way round and the whole floor back in view, the room is in hand)', in_hand(), (4, 1, 4, 0))
            stood = outline()
            turn = farthest(turners(), lambda at: at[0])
            page.drag(turn[0], turn[1], 60, 40, steps=8, midway=lambda: page.key('Escape'))
            page.wait(1.5)
            check('Esc half way through a drag stops the drag and no more: the room is as it was, in hand, and there is no step to undo',
                  (near(outline(), stood), in_hand(), state()['form'][:1], state()['undoes']), (True, (4, 1, 4, 0), 'r', rest))
            for what, at, by in (('the room itself', (stood[0] + stood[2] / 2, stood[1] + stood[3] / 2), (24, 18)), ('a wall', right_wall(), (22, 0)), ('a corner', farthest(corners(), lambda at: at[0] + at[1]), (16, 12))):
                page.drag(at[0], at[1], by[0], by[1], steps=8, midway=lambda: page.key('Escape'))
                page.wait(1.5)
                check(f'...and so it is with {what}', (near(outline(), stood), in_hand(), state()['form'][:1], state()['undoes']), (True, (4, 1, 4, 0), 'r', rest))
            # ---- with the outdoor areas left off in Layers, the first press brings them back and does no more
            if q("Boolean(document.getElementById('groundstoggle'))"):
                press('#groundstoggle')
                page.wait(1.2)
                wall = right_wall()
                page.drag(wall[0], wall[1], 22, 0)
                page.wait(1.5)
                check('with Outdoor areas switched off, the first press on a handle brings them back and does no more: there is no step, the room is in hand, and the map says why',
                      (q("document.getElementById('groundstoggle').getAttribute('aria-pressed')"), in_hand(), state()['undoes'], state()['save'], state()['says'][:29]),
                      ('true', (4, 1, 4, 0), rest, False, 'Outdoor areas are shown again'))
                check('...for this page only: switched off in Layers is what the map opens with again', q("localStorage.getItem('showGrounds')"), 'false')
                q("localStorage.setItem('showGrounds', 'true')")       # (as they show now: what follows opens the map with them, as before)
                before, wall = outline(), right_wall()
                page.drag(wall[0], wall[1], 22, 0)
                page.wait(2.0)
                check('...and the next one slides the wall', (abs(outline()[2] - before[2] - 22) <= 6, state()['undoes']), (True, 'Undo moving a wall'))
                undo()
                page.wait(1.2)
                stood = outline()                      # (the whole floor may have been fitted again, with them in view)
            else:
                print('  --  (no outdoor areas on this floor: what is tried with them switched off is left out)')
            if not any(stood):                         # (let go of: what follows would be done to nothing)
                check('(the room is still in hand for what follows)', False)
                return
            # ---- a second room, drawn corner by corner against the first: the marks that give it one corner more
            edge, top, tall = stood[0] + stood[2], stood[1], stood[3]
            press('#roommenu > summary')
            page.wait(0.4)
            press('#roomshapes button[data-draw=Polygon]')
            page.wait(0.5)
            # (From the first room's wall, round, and back to it: the pointer catches on that wall, clear of its corners,
            # so the wall they share is exactly one line; and the rest are level or upright by being clicked on one line.)
            for dx, dy in ((0, 14), (95, 14), (95, tall + 20), (40, tall + 20), (40, tall - 14), (0, tall - 14), (0, 14)):
                page.move(edge + dx, top + dy)
                page.wait(0.15)
                page.click(edge + dx, top + dy)
                page.wait(0.25)
            page.wait(2.0)
            drawn()
            check('a second room is drawn against the first, corner by corner', (state()['rooms'] - whole['rooms'], state()['form'][:1], state()['undoes']), (2, 'r', 'Undo drawing a room'))
            check('...and has, between its corners, the marks that give it one corner more; and a handle on each wall long enough to hold one between its corners (three of the six)', in_hand(), (3, 1, 6, 6))
            titles = lambda selector: json.loads(q(f"JSON.stringify([...document.querySelectorAll({json.dumps(selector)})].map((mark) => mark.closest('.leaflet-marker-icon').title))"))
            check('...and each mark says what it is for when the pointer rests on it: a corner, that a right-click removes it',
                  (all('add a corner' in title for title in titles('#map .marker-icon-middle')), all('Right-click to remove' in title for title in titles('#map .marker-icon:not(.marker-icon-middle)'))), (True, True))
            add = farthest(adds(), lambda at: -at[1])                           # (the one on its top wall, the longest)
            apart = lambda at, points: min((abs(at[0] - x) + abs(at[1] - y) for x, y in points), default=99)
            check('on a wall long enough for both, the handle stands beside that mark and not on it', 14 <= apart(add, walls()) <= 26)
            page.drag(add[0], add[1], 0, -14, steps=8)
            page.wait(2.0)
            check('the mark dragged pulls a new corner out of the wall, and takes it along', (len(corners()), apart([add[0], add[1] - 14], corners()) <= 5, state()['undoes']), (7, True, 'Undo reshaping New room'))
            undo()
            page.wait(1.2)
            add = farthest(adds(), lambda at: -at[1])
            page.click(add[0], add[1])
            page.wait(2.0)
            check('clicked, it puts the corner where it stands', (len(corners()), apart(add, corners()) <= 3), (7, True))
            page.click(add[0], add[1], button='right')
            page.wait(2.0)
            check('...and a right-click on a corner takes it away', (len(corners()), state()['undoes']), (6, 'Undo reshaping New room'))
            steps_back('Undo drawing a room')
            # ---- a corner dragged near a neighbor's corner snaps onto it; with Alt held it stays where it is let go of
            lay, corner = outline(), farthest(corners(), lambda at: -at[0] - at[1])       # (its top left one: on the first room's wall, a little under that room's corner)
            page.drag(corner[0], corner[1], 0, -9, steps=8)
            page.wait(2.0)
            snapped = outline()
            check('a corner dragged near the corner of the room beside it snaps onto that corner', (abs(snapped[1] - stood[1]) <= 1, state()['undoes']), (True, 'Undo reshaping New room'))
            steps_back('Undo drawing a room')
            corner = farthest(corners(), lambda at: -at[0] - at[1])
            # (and 2 px into its own side: unsnapped, a corner lands where it is let go, on the half-foot grid, and straight
            # along the wall it shares that can be half a foot into the neighbor, which is refused as an overlap)
            page.drag(corner[0], corner[1], 2, -9, steps=8, alt=True)
            page.wait(2.0)
            free = outline()
            check('...and with Alt held it does not: it stays where it is let go of, short of that corner', (2 <= free[1] - stood[1] <= 8, abs(free[1] - lay[1] + 9) <= 2, state()['undoes']), (True, True, 'Undo reshaping New room'))
            steps_back('Undo drawing a room')
            corner = farthest(corners(), lambda at: at[0] - at[1])              # (the top right one: clear ground above it)
            page.drag(corner[0], corner[1], 0, -12, steps=8, midway=lambda: page.click(corner[0], corner[1] - 6, button='right', held=True))
            page.wait(2.0)
            check('the other button pressed while a corner is dragged takes no corner out from under the drag: all six are there, the drag is a step, and the room is in hand',
                  (len(corners()), state()['undoes'], len(turners()), state()['form'][:1]), (6, 'Undo reshaping New room', 1, 'r'))
            steps_back('Undo drawing a room')
            beside = outline()
            # ---- a wall that two rooms share takes both along; with Alt held, only the room in hand
            page.click(stood[0] + stood[2] / 2, stood[1] + stood[3] / 2)       # the first room again
            page.wait(1.5)
            if state()['leaving']:
                press('#leaveask [data-do=discard]')
                page.wait(1.0)
            afar()                                    # (it was come in on)
            other = lambda: json.loads(q(f"(() => {{ const r = document.elementFromPoint({edge + 15}, {top + tall / 2})?.getBoundingClientRect(); return JSON.stringify(r ? [Math.round(r.left), Math.round(r.width)] : [0, 0]); }})()"))
            theirs, shared = other(), right_wall()
            check('the wall between them says in its title who moves with it, and by which key they are left where they are',
                  (lambda title: 'move too' in title and ('Alt' in title or 'Option' in title))(q(f"document.elementFromPoint({shared[0]}, {shared[1]})?.closest('.leaflet-marker-icon')?.title || ''")))
            page.drag(shared[0], shared[1], -16, 0)
            page.wait(2.0)
            now, they = outline(), other()
            check('dragged, the wall they share moves for both: one room narrower, the other wider by as much', (abs(now[2] - stood[2] + 16) <= 5, abs(they[1] - theirs[1] - 16) <= 5, abs(they[0] - theirs[0] + 16) <= 5), (True, True, True))
            undo()
            page.wait(1.2)
            shared, said = right_wall(), []
            page.drag(shared[0], shared[1], -16, 0, steps=8, alt='late', midway=lambda: said.append(state()['says']))
            page.wait(2.0)
            now, they = outline(), other()
            check('with Alt pressed once the wall is held, only the room in hand gives way, the other stays as it was, and the map says so while it is dragged',
                  (abs(now[2] - stood[2] + 16) <= 5, near(they, theirs), said[:1]), (True, True, ["Only this room's side of the wall is moving."]))
            undo()
            page.wait(1.2)
            # ---- let go of within reach of where it stood, a room is pulled back flush: nothing was done. With Alt held it is not.
            rest = state()['undoes']
            page.drag(stood[0] + stood[2] / 2, stood[1] + stood[3] / 2, -8, 0)
            page.wait(2.0)
            check('a room moved a little off the one beside it is pulled back flush: it is drawn where it is, and there is no step', (near(outline(), stood), state()['undoes'], state()['save'], in_hand()), (True, rest, False, (4, 1, 4, 0)))
            page.drag(stood[0] + stood[2] / 2, stood[1] + stood[3] / 2, -8, 0, alt=True)
            page.wait(2.0)
            now = outline()
            check('...and with Alt held it stays where it is let go of, a little apart', (abs(now[0] - stood[0] + 8) <= 3, abs(now[2] - stood[2]) <= 2, near(other(), theirs), state()['undoes']), (True, True, True, 'Undo moving Z99 – Check Room'))
            undo()
            page.wait(1.2)
            page.click(edge + 60, top + tall)                 # the second room, to delete it
            page.wait(1.5)
            if state()['leaving']:
                press('#leaveask [data-do=discard]')
                page.wait(1.0)
            afar()                                    # (it was come in on)
            mine = lambda n: len(made) == 2 and made[n] not in there_were and state()['form'] == f'r{made[n]}'          # (nothing is deleted but what was drawn here)
            check('(the second room is open)', (mine(1), near(outline(), beside)), (True, True))
            if mine(1):
                press('#delroom')
                page.wait(0.6)
                answer('ok')
                page.wait(2.5)
            check('deleted, it is gone, and nothing of it is left on the map', (state()['rooms'] - whole['rooms'], in_hand()), (1, (0, 0, 0, 0)))
            # ---- something else opened in the middle of a drag takes the panel; the room is left as it was
            page.click(stood[0] + stood[2] / 2, stood[1] + stood[3] / 2)
            page.wait(1.5)
            afar()                                    # (it was come in on)
            check('(the first room is in hand again)', in_hand(), (4, 1, 4, 0))
            turn, rest, under = farthest(turners(), lambda at: at[0]), state()['undoes'], []
            page.drag(turn[0], turn[1], 60, 40, steps=8, midway=lambda: (under.append(in_hand()), open_(there['computer'])))       # (under the drag only the round handle is left on the room)
            page.wait(1.0)
            check('something else opened in the middle of a drag takes the panel, and the drag comes to nothing: no step, and nothing to save',
                  (under[:1], state()['form'][:1], state()['undoes'], state()['save']), ([(0, 1, 0, 0)], 'd', rest, False))
            open_({'kind': 'room', 'id': made[0] if made else 0, 'floor': there['id']})
            check('(the first room is open again)', mine(0))
            if mine(0):
                press('#delroom')
                page.wait(0.6)
                check('deleting the room asks first, by name', state()['asks'], 'Delete Z99 – Check Room?')
                answer('ok')
                page.wait(2.5)
            check('...and then it is gone', len(room_ids() - there_were), 0)

        try:
            rooms_in_hand()
        finally:                                  # (the sweep: whatever room the floor has that it did not have. Deleted above, there is none.)
            left = room_ids() - there_were
            for room in left:
                q(f"fetch('/api/rooms/{room}/', {{ method: 'DELETE', headers: {{ 'X-CSRFToken': window.UI.csrf() }} }}).then((answer) => answer.status)")
            if left:
                page.go(f"/?floor={there['id']}", settle=3.0)
        # ---- what is typed in the panel is the bar's to undo, a box at a time, and to save
        open_(there['computer'])
        had = {field: fget('deviceform', field) for field in ('notes', 'memory', 'serial')}
        fset('deviceform', 'notes', 'Typed by the check')
        check('typing in the map\'s panel wakes Save and Undo, and the box takes the highlight', (state()['save'], state()['undo'], q("document.querySelectorAll('#deviceform [data-changed]').length")), (True, True, 1))
        fset('deviceform', 'memory', '16 GB' if had['memory'] != '16 GB' else '8 GB')
        fset('deviceform', 'serial', 'SER-CHECK')
        steps = []
        for _ in range(3):
            steps.append(state()['undoes'])
            undo()
        check('each box changed is a step of its own for Undo, newest first', steps, ['Undo changing serial', 'Undo changing memory', 'Undo changing notes'])
        check('...and with all three taken back there is nothing left to save', ({f: fget('deviceform', f) for f in had}, state()['save']), (had, False))
        fset('deviceform', 'notes', 'Typed by the check')
        press('#savebtn')
        page.wait(2.5)
        check('Save saves what is typed where it stands, without leaving the map', (q("location.pathname"), state()['save'], fget('deviceform', 'notes')), ('/', False, 'Typed by the check'))
        fset('deviceform', 'notes', had['notes'])
        press('#savebtn')
        page.wait(2.5)
        check('(what was there is put back)', fget('deviceform', 'notes'), had['notes'])
        fset('deviceform', 'notes', 'Not saved')
        press('#panel .trail .layer:last-child')
        page.wait(0.8)
        check('going elsewhere on the map with something typed asks first', state()['leaving'])
        press('#leaveask [data-do=discard]')
        page.wait(1.2)
        check('...Discard lets go of it and goes on', (state()['dirty'], state()['form'] != f"d{there['computer']['id']}"), (0, True))
        open_(there['computer'])
        fset('deviceform', 'notes', 'Saved on the way out')
        press('#panel .trail .layer:last-child')
        page.wait(0.8)
        press('#leaveask [data-do=save]')
        page.wait(2.5)
        check('...Save and leave saves it, and goes on once it is saved', (state()['dirty'], state()['leaving'], state()['form'] != f"d{there['computer']['id']}"), (0, False, True))
        open_(there['computer'])
        check('(it was saved)', fget('deviceform', 'notes'), 'Saved on the way out')
        fset('deviceform', 'notes', had['notes'])
        press('#savebtn')
        page.wait(2.5)
        # ---- what a device is plugged into: each answer shows its own boxes; clearing a connection is asked about
        was = {field: fget('deviceform', field) for field in ('connection', 'into')}
        fset('deviceform', 'into', 'switch')
        direct = shown('deviceform')
        fset('deviceform', 'into', 'panel')
        through = shown('deviceform')
        fset('deviceform', 'into', 'jack')
        fset('deviceform', 'jack_id', 'new')
        check('Connected to shows the boxes of what is chosen: a switch and its port, a panel and its port, a new jack',
              ('switch' in direct and 'panel' not in direct, 'panel' in through and 'panel_port' in through, bool(q("document.getElementById('newjack')?.offsetParent !== null"))), (True, True, True))
        fset('deviceform', 'connection', 'wifi')
        check('Wi-Fi puts the wiring away', 'into' not in shown('deviceform'))
        press('#savebtn')
        page.wait(1.2)
        check('...and Save asks before a recorded connection is cleared', state()['asks'], 'Clear the connection?')
        answer('cancel')
        let_go()
        check('let go of, the form is as it was', ({field: fget('deviceform', field) for field in was}, state()['save']), (was, False))
        # ---- something dragged on the map wakes Save and Undo by itself: nothing else is pressed, and the bar is told
        to_floor()
        marker = json.loads(q("""(() => { const box = document.getElementById('map').getBoundingClientRect();
            const found = [...document.querySelectorAll('#map .leaflet-marker-icon .dev')].map((dev) => dev.closest('.leaflet-marker-icon')).find((icon) => { const r = icon.getBoundingClientRect(); const x = r.left + r.width / 2; const y = r.top + r.height / 2;
              return x > box.left + 150 && x < box.right - 150 && y > box.top + 150 && y < box.bottom - 150 && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === icon; });
            if (!found) return 'null'; const r = found.getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2 }); })()"""))
        check('a device to drag stands clear in the middle of the map', bool(marker))
        if marker:
            page.drag(marker['x'], marker['y'], 12, 4)
            for _ in range(20):                   # (the server is asked where it may stand: a moment)
                if state()['save']:
                    break
                page.wait(0.1)
            check('a device dragged on the map wakes Save and Undo', (state()['save'], state()['undoes'].startswith('Undo moving')), (True, True))
            undo()
            for _ in range(20):
                if not state()['save']:
                    break
                page.wait(0.1)
            check('...and Undo takes the move back, leaving nothing to save', (state()['save'], state()['dirty']), (False, 0))
        # ---- moved here while someone else moves the same thing and saves: Save is refused, saying so, and the map shows
        # their place, however this page has met the thing since (dragged again, its panel opened by the search or by a
        # click). What a Save says it moved from is the floor as the page last took it as saved, never what its panel
        # asked for since. (Someone else's Save is made from the page itself, which is told nothing of it. The last one
        # puts the thing back where it stood.)
        fid = there['id']
        kept = lambda kind, pk: json.loads(q(f"fetch('/api/floors/{fid}/').then((r) => r.json()).then((f) => JSON.stringify(f.{kind}.filter((o) => o.id === {pk}).map((o) => [o.x, o.y])[0] || null))"))
        elsewhere = lambda kind, pk, at: q(f"fetch('/api/floors/{fid}/changes/', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': UI.csrf() }}, "
                                           f"body: JSON.stringify({{ {kind}: {{ {pk}: {{ x: {at[0]}, y: {at[1]} }} }} }}) }}).then((r) => r.status)")
        to_floor()
        # ---- moved here (away and back near where it stood), then saved by someone else just as it stands here (its place and
        # the route its cable took along), so that what this page would send of it is so already: their place is taken in as
        # the next thing is moved, and no Undo brings back an older place of this page's to be saved over theirs.
        two = json.loads(q(f'{LONERS}(2)')) or []
        if len(two) < 2:
            print('  --  (no two devices standing clear on the map: a move that someone else saves to the same place is left out)')
        else:
            (z, other), at_other = two, lambda: json.loads(q(f'{PLACED}("devices", {two[1]["id"]})'))
            stood = lambda: json.loads(q(f"fetch('/api/floors/{fid}/').then((r) => r.json()).then((f) => JSON.stringify(f.devices.filter((o) => o.id === {z['id']}).map((o) => ({{ x: o.x, y: o.y, route: o.route }}))[0]))"))
            shown = lambda: json.loads(q(f"JSON.stringify([...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')].map((i) => i.carries?.().device).filter((d) => d?.id === {z['id']}).map((d) => ({{ x: d.x, y: d.y, route: d.route }}))[0])"))
            put = lambda at: q(f"fetch('/api/floors/{fid}/changes/', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': UI.csrf() }}, "
                               f"body: JSON.stringify({{ devices: {{ {z['id']}: {json.dumps(at)} }} }}) }}).then((r) => r.status)")
            first = stood()
            for dx in (40, -28):                  # (back short of where it stood: moved here all the same, whatever the grid makes of it)
                for _ in range(2):                # (a press the map took for something else, as it settled, is made again)
                    before, at = shown(), json.loads(q(f'{GRIP}({z["id"]})'))
                    page.drag(at['x'], at['y'], dx, 0)
                    if until(lambda: shown() != before and state()['save']):
                        break
            here = shown() != first and state()['save']
            check('(a device moved here away and back, to near where it stood)', here)
            if not here:
                let_go()
            else:
                moved = put(shown())              # (someone else saves it just as it stands here)
                theirs, before, at = stood(), at_other(), json.loads(q(f'{GRIP}({other["id"]})'))
                page.drag(at['x'], at['y'], 25, 15)
                until(lambda: at_other() != before)
                for _ in range(3):
                    undo()
                    if state()['asks']:
                        answer('cancel')
                if state()['save']:
                    press('#savebtn')
                    until(lambda: not state()['save'] or state()['asks'], 6.0)
                    if state()['asks']:
                        answer('ok')
                check('a device moved here and then saved by someone else just where it was moved: after Undo, nothing of it is saved over their place',
                      (moved, stood(), shown(), state()['save']), (200, theirs, theirs, False))
                # (Back where it stood: moved here once more, and by someone else to where it stood, whose Save this page takes in as its own is refused.)
                at = json.loads(q(f'{GRIP}({z["id"]})'))
                page.drag(at['x'], at['y'], 10, 4)
                until(lambda: state()['save'])
                put(first)
                noted = len(page.problems)
                press('#savebtn')
                until(lambda: state()['asks'] or not state()['save'], 6.0)
                if state()['asks']:
                    answer('ok')
                until(lambda: shown() == first, 6.0)
                page.problems[noted:] = [said for said in page.problems[noted:] if '409' not in said]          # (the browser's own note of the refusal that was asked for)
                let_go()
                back = (stood(), shown(), state()['save'])
                if back[0] != first:              # (whatever went wrong on the way, it is not left where it was moved)
                    put(first)
                check('...and the device is back where it stood', back, (first, first, False))
        for kind, named in (('devices', 'a device'), ('jacks', 'a wall jack')):
            if kind == 'devices':
                found = (json.loads(q(f'{LONERS}(1)')) or [None])[0]
            else:                                 # (a wall plate of one jack, brought into reach as the search brings one: opened, then let go of)
                singles = json.loads(q("JSON.stringify([...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')].map((i) => i.carries?.()?.plate).filter((p) => p?.length === 1).map((p) => p[0].id))"))
                if singles:
                    open_({'kind': 'jack', 'id': singles[0], 'floor': fid})
                    to_floor()
                found = json.loads(q(f'{PLATE}({singles[0]})')) if singles else None
            if not found:
                print(f'  --  (no {named[2:]} standing clear on the map: {named} moved here and by someone else is left out)')
                continue
            pk, first = found['id'], kept(kind, found['id'])
            grip = lambda: json.loads(q(f'{GRIP}({pk})' if kind == 'devices' else f'{PLATE}({pk})'))
            shown = lambda: json.loads(q(f'{PLACED}({json.dumps(kind)}, {pk})'))

            def reach():
                """Where it can be taken up: where it stands, or brought into view as the search brings it (opened, then let
                go of), and, while something else is drawn over it there, the map zoomed in on it."""
                for turn in range(3):
                    at = grip()
                    if at:
                        return at
                    open_({'kind': kind[:-1], 'id': pk, 'floor': fid})
                    to_floor()
                    if turn:
                        mid = center('#map')
                        page.wheel(mid['x'], mid['y'], -240)
                        page.wait(0.8)
                return grip()

            if kind == 'devices':                 # (what else they save of it is no move: a note of theirs refuses nothing)
                elsewhere_note = lambda notes: q(f"fetch('/api/floors/{fid}/changes/', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': UI.csrf() }}, "
                                        f"body: JSON.stringify({{ typed: {{ kind: 'devices', id: {pk}, data: {{ notes: {json.dumps(notes)} }} }} }}) }}).then((r) => r.status)")
                notes = lambda: q(f"fetch('/api/devices/{pk}/').then((r) => r.json()).then((d) => d.notes)")
                had, at = notes(), reach()
                if at:
                    page.drag(at['x'], at['y'], 10, 4)
                    until(lambda: state()['save'])
                    theirs, mine = elsewhere_note('Checked from somewhere else'), shown()
                    press('#savebtn')
                    until(lambda: not state()['save'], 6.0)
                    check('a device moved here while someone else writes a note on it and saves: Save goes through, their note kept beside the move',
                          (theirs, state()['asks'], kept(kind, pk), notes()), (200, '', mine, 'Checked from somewhere else'))
                    elsewhere_note(had)           # (their note taken back)
            for n, how in enumerate(('dragged again', 'its panel opened by the search', 'its panel opened by a click')):
                at = reach()
                if not at:
                    check(f'{named} moved here and by someone else: it can be taken up on the map ({how})', False)
                    break
                page.drag(at['x'], at['y'], 10, 4)
                until(lambda: state()['save'])
                moved = elsewhere(kind, pk, first if n == 2 else [first[0] + (3 if n else -3), first[1] + 2])
                theirs, opened = kept(kind, pk), ()
                if n == 0:
                    before = shown()
                    at = reach() or at
                    page.drag(at['x'], at['y'], 6, 3)
                    until(lambda: shown() != before)
                else:
                    to_floor()
                    if n == 1:
                        open_({'kind': kind[:-1], 'id': pk, 'floor': fid})
                    else:
                        at = reach() or at
                        page.click(at['x'], at['y'])
                        page.wait(2.0)
                    opened = (state()['form'],)
                noted = len(page.problems)
                press('#savebtn')
                until(lambda: state()['asks'], 6.0)
                refused = (state()['asks'], 'changed by someone else' in q("document.getElementById('askbox').textContent"))
                answer('ok')
                until(lambda: shown() == theirs, 6.0)
                page.problems[noted:] = [said for said in page.problems[noted:] if '409' not in said]          # (the browser's own note of the refusal that was asked for)
                check(f'{named} moved here and meanwhile by someone else, who saved it: Save is refused, saying so, and the map shows their place ({how})',
                      (moved, *opened, *refused, shown(), kept(kind, pk)), (200, *(f'{kind[0]}{pk}',) * len(opened), 'Not saved', True, theirs, theirs))
                let_go()                          # (what else the move here took along, a cable that followed it, is let go of too)
                to_floor()
            back = (kept(kind, pk), shown(), state()['save'])
            if back[0] != first:                  # (whatever went wrong on the way, it is not left where someone else put it)
                elsewhere(kind, pk, first)
            check(f'...and {named} is back where it stood, with nothing left to save', back, (first, first, False))
        # ---- what is dragged is carried wherever the pointer goes: over the panel and into the rack open there, out of the rack onto the map, back
        racked = json.loads(q(f"{RACKED}({there['id']})"))
        if not racked:
            print('  --  (no rack with something placed in it on this floor: dragging into a rack and out of it is left out)')
        else:
            rack = racked['rack']
            open_(rack)
            rest = state()['undoes']
            saw = {}
            m, unit = loose(), in_sight('#panel .rack .u.free[data-at]')
            check('a device stands clear on the map, and the rack open in the panel has an empty unit in sight', (bool(m), bool(unit)), (True, True))
            if m and unit:
                carry(m['x'], m['y'], (unit['x'], unit['y']), lambda: saw.update(carrying()))
                check('a device dragged off the map over the panel follows the pointer there, and the empty unit under it is marked',
                      (saw['carrying'], bool(saw['copy']) and abs(saw['copy'][0] - unit['x']) < 30 and abs(saw['copy'][1] - unit['y']) < 30, saw['over'], saw['nodrop']), (True, True, [f"unit {unit['at']}"], False))
                until(lambda: state()['save'])
                check('...let go there, it goes into the rack at that unit, as a step, with the rack open', (state()['undoes'], state()['head'], q(f"document.querySelector('#panel .rack .band[data-device=\"{m['id']}\"] > small')?.textContent")),
                      (f"Undo putting {m['name']} in {rack['name']}", rack['name'], f"U{unit['at']}"))
                undo()
                check('...and Undo takes it back out: its marker stands where it stood', (until(lambda: stands(m)), state()['save']), (True, False))
                trail = center('#panel .trail .layer')
                carry(m['x'], m['y'], (trail['x'], trail['y']), lambda: saw.update(carrying()))
                page.wait(0.4)
                check('over the rest of the panel nothing would take it: the copy pales and nothing is marked; let go there, it goes back and nothing is done',
                      (saw['nodrop'], saw['over'], state()['save'], state()['undoes'], stands(m)), (True, [], False, rest, True))
                band = in_sight('#panel .rack .band[data-device]')
                carry(m['x'], m['y'], (band['x'] - 60, band['y']), lambda: saw.update(carrying()))
                until(lambda: state()['save'])
                check('over the rest of the rack open in the panel, the rack is marked; let go there, it goes in with no position yet',
                      (saw['over'], state()['undoes'], q(f"Boolean(document.querySelector('#panel .levels a.layer[data-device=\"{m['id']}\"]'))")), ([f"open d{rack['id']}"], f"Undo putting {m['name']} in {rack['name']}", True))
                undo()
                until(lambda: stands(m))
                band, spot = in_sight('#panel .rack .band[data-device]'), json.loads(q(CLEAR))
                carry(band['x'], band['y'], (spot['x'], spot['y']), lambda: saw.update(carrying()))
                until(lambda: state()['save'] and state()['head'] == band['name'])          # (the step lands first; the panel follows it)
                check("a band of the rack's front dragged out onto the map is taken out of the rack, and opens", (saw['carrying'], state()['undoes'], state()['head']),
                      (True, f"Undo taking {band['name']} out of {rack['name']}", band['name']))
                undo()
                open_(rack)
                band, unit = in_sight('#panel .rack .band[data-device]'), in_sight('#panel .rack .u.free[data-at]')
                was = [int(u[1:]) for u in (q(f"document.querySelector('#panel .rack .band[data-device=\"{band['device']}\"] > small')?.textContent || ''") or '').split('–') if u[1:].isdigit()]
                carry(band['x'], band['y'], (unit['x'], unit['y']))
                until(lambda: state()['save'])
                check('a band dragged onto an empty unit moves there, its top at that unit', (state()['undoes'], q(f"Number(document.querySelector('#panel .rack .band[data-device=\"{band['device']}\"] > small').textContent.split('–').pop().slice(1))")),
                      (f"Undo moving {band['name']} in {rack['name']}", int(unit['at'])))
                # (a device added at a unit that move freed, before Save: made there at once, as the map has the rack)
                tall = was[-1] - was[0] + 1 if was else 0
                freed = max((u for u in range(was[0], was[-1] + 1) if not int(unit['at']) - tall < u <= int(unit['at'])), default=None) if was else None
                if freed and q(f"Boolean(document.querySelector('#panel .rack .u.free [data-addheld][data-at=\"{freed}\"]'))"):
                    q(f"(() => {{ const b = document.querySelector('#panel .rack .u.free [data-addheld][data-at=\"{freed}\"]'); b.value = 'Review Probe 2'; b.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()")
                    until(lambda: state()['undoes'] == f"Undo adding Review Probe 2 to {rack['name']}", 6.0)
                    page.wait(0.6)
                    check('...and a device added at the unit that move freed, before Save, is made there at once',
                          (state()['undoes'], q("[...document.querySelectorAll('#panel .rack .band')].find((b) => b.textContent.includes('Review Probe 2'))?.querySelector(':scope > small')?.textContent || ''")),
                          (f"Undo adding Review Probe 2 to {rack['name']}", f"U{freed}"))
                    undo()
                    answer('ok')
                    page.wait(2.0)
                undo()
                head = state()['head']
                m = loose()
                carry(m['x'], m['y'], (m['x'] + 90, m['y'] + 50), lambda: (saw.update(carrying()), page.key('Escape'), saw.update(after=carrying())))
                page.wait(0.5)
                check('Esc in the middle of a drag puts it back, and letting go after does nothing: no step, the panel as it was',
                      (saw['carrying'], saw['after']['carrying'], state()['save'], state()['head'], stands(m)), (True, False, False, head, True))
                # ---- another floor put on the map in the middle of a drag (from the keyboard: the search, another building found): the drag is cut short there
                elsewhere = q(f"(() => {{ const all = JSON.parse(document.getElementById('config').textContent).floors; const here = all.find((f) => f.id === {there['id']});"
                              " return all.find((f) => f.building_id !== here.building_id).building_id; })()")
                m = loose()
                def switched():
                    saw.update(carrying())
                    q(f"document.dispatchEvent(new CustomEvent('found', {{ cancelable: true, detail: {{ kind: 'building', id: {elsewhere} }} }}))")
                    page.wait(2.0)
                    page._mouse('mouseMoved', m['x'] + 100, m['y'] + 56, button='left', buttons=1)
                    page.wait(0.3)
                    saw.update(after=carrying(), copies=q("document.querySelectorAll('.carrying').length"))
                carry(m['x'], m['y'], (m['x'] + 90, m['y'] + 50), switched)
                page.wait(0.5)
                check('a drag going on as another floor is put on the map is cut short: nothing of it is left, and letting go does nothing',
                      (saw['carrying'], saw['after']['carrying'], saw['copies'], state()['save']), (True, False, 0, False))
                open_(rack)
                kinds, h, second = json.loads(q(f"{HOLDING}({rack['floor']})")), None, None
                for _ in range(5):          # (seen from further out until two stand clear)
                    h = loose(True, kinds)
                    second = h and json.loads(q(f"""(() => {{ const box = document.getElementById('map').getBoundingClientRect();
                        const i = [...document.querySelectorAll('#map .leaflet-marker-icon .dev.holder')].map((d) => d.closest('.leaflet-marker-icon')).find((i) => {{ const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
                          return {json.dumps(kinds)}.includes(i.carries().device.type) && i.carries().device.id !== {h['id']} && x > box.left + 50 && x < box.right - 50 && y > box.top + 50 && y < box.bottom - 50 && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i; }});
                        if (!i) return 'null'; const r = i.getBoundingClientRect(); return JSON.stringify({{ x: r.left + r.width / 2, y: r.top + r.height / 2, name: i.carries().device.name }}); }})()"""))          # (further in than the edges where the map would move along)
                    if second:
                        break
                    press('#zoomout')
                    page.wait(0.6)
                if not second:
                    print('  --  (no two holders stand clear on the map: a holder dragged onto another is left out)')
                else:
                    carry(h['x'], h['y'], (second['x'] + 8, second['y'] + 5), lambda: saw.update(carrying()))
                    until(lambda: state()['save'])
                    check("a holder let go by another holder's marker stands there, as racks in one closet do: nothing is marked or refused, and it is a step",
                          (saw['nodrop'], saw['target'], state()['says'], state()['undoes']), (False, 0, '', f"Undo moving {h['name']}"))
                    let_go()
                m = loose()
                carry(m['x'], m['y'], (m['x'] - 150, 20), lambda: saw.update(carrying()))
                page.wait(0.5)
                check('let go over the bar at the top, off the map, it goes back where it was', (saw['nodrop'], state()['save'], until(lambda: stands(m))), (True, False, True))
                # ---- near the map's edges the map moves along with what is carried, but not at the edge beside the panel
                mapbox = json.loads(q("JSON.stringify(document.getElementById('map').getBoundingClientRect())"))
                for edge, x, moves in (('far', mapbox['right'] - 6, True), ('panel', mapbox['left'] + 6, False)):
                    m = loose()
                    if not m:
                        break
                    view, y = pane(), min(m['y'], mapbox['top'] + mapbox['height'] * 0.45)          # (clear of the legend, low on the left)
                    carry(m['x'], m['y'], (x, y), lambda: (page.wait(0.7), saw.update(moved=pane() != view)), steps=12)
                    check(f"held near the map's {'far edge' if moves else 'edge beside the panel'}, the map {'moves along' if moves else 'keeps still'}; let go there, it lands there",
                          (saw['moved'], until(lambda: state()['save'])), (moves, True))
                    let_go()
                # ---- an open rack's column takes what is dragged onto it, at the free units of the spot it is let go at; and a device's place on the column pales while its band is carried
                open_(rack)
                opened, m = fan(), loose()
                room = json.loads(q("""(() => { let k = 0; for (const r of document.querySelectorAll('#panel .rack > *')) { if (r.matches('.band')) k += 1; else if (r.matches('.u.free')) return JSON.stringify({ k, at: Number(r.dataset.at) }); } return 'null'; })()"""))
                if not (opened['places'] and m and room) or room['k'] > opened['places']:
                    print('  --  (no column open, no device clear of it on the map, or no free unit in sight on the column: what a column takes is left out)')
                else:
                    ys = [p['y'] for p in opened['all']]
                    y = ys[0] - 15 if room['k'] == 0 else ys[-1] + 15 if room['k'] >= len(ys) else (ys[room['k'] - 1] + ys[room['k']]) / 2
                    carry(m['x'], m['y'], (opened['first']['x'], y), lambda: saw.update(carrying()))
                    until(lambda: state()['save'])
                    check("a device dragged onto an open rack's column, between two of its devices, goes into the rack at the free units there, a bar across the column showing where",
                          (saw['gap'], state()['undoes'], q(f"document.querySelector('#panel .rack .band[data-device=\"{m['id']}\"] > small')?.textContent")),
                          (True, f"Undo putting {m['name']} in {rack['name']}", f"U{room['at']}"))
                    undo()
                    open_(rack)
                    band = json.loads(q("""(() => { const side = document.querySelector('.side').getBoundingClientRect(); const foot = document.querySelector('#panel .savebar')?.getBoundingClientRect();
                        const b = [...document.querySelectorAll('#panel .rack .band[data-device]')].find((e) => { const r = e.getBoundingClientRect();
                          return r.top > side.top + 50 && r.bottom < (foot ? foot.top : side.bottom) - 30 && document.querySelector(`#map .fandev[data-device="${e.dataset.device}"]`); });
                        if (!b) return 'null'; const r = b.getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2, device: b.dataset.device }); })()"""))
                    if band:
                        lit = lambda: q(f"Boolean(document.querySelector('#map .fandev.lifted[data-device=\"{band['device']}\"]'))")
                        carry(band['x'], band['y'], (band['x'] + 40, band['y'] + 6), lambda: (saw.update(pale=lit()), page.key('Escape')))
                        page.wait(0.4)
                        check("...while a band is carried, its device's place on the column pales with it, and shows again when the drag is let go of",
                              (saw['pale'], lit(), state()['save']), (True, False, False))
                    # (a holder let go on another's open column: there nothing but "put it in" is meant, so it is refused, and said)
                    opened = fan()
                    other = json.loads(q(f"""(() => {{ const box = document.getElementById('map').getBoundingClientRect(); const c = {json.dumps(opened['box'])};
                        const i = [...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon .dev.holder')].map((d) => d.closest('.leaflet-marker-icon')).find((i) => {{ const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
                          return i.carries().device.id !== {rack['id']} && x > box.left + 50 && x < box.right - 50 && y > box.top + 50 && y < box.bottom - 50 && !(x > c[0] - 20 && x < c[2] + 20 && y > c[1] - 20 && y < c[3] + 20)
                            && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i; }});
                        if (!i) return 'null'; const r = i.getBoundingClientRect(); const d = i.carries().device; return JSON.stringify({{ x: r.left + r.width / 2, y: r.top + r.height / 2, name: d.name }}); }})()"""))
                    if not (opened['places'] and other):
                        print("  --  (no other holder stands clear of the column: a holder let go on a column is left out)")
                    else:
                        carry(other['x'], other['y'], (opened['first']['x'], opened['first']['y'] + 15), lambda: saw.update(carrying()))
                        page.wait(0.5)
                        said = state()['says']
                        check("a rack, a cart, a shelf or a stack let go on an open rack's column is refused, and the map says why; nothing is done",
                              (saw['nodrop'], said.startswith(f"{other['name']} ") and rack['name'] in said, state()['save']), (True, True, False))
                # ---- with a tool in hand, an open holder's column steps aside: the map under it takes the tool's clicks; the holder's marker takes what is placed
                open_(rack)
                opened = fan()
                if not opened['first']:
                    print('  --  (no column open: a tool used where it stood is left out)')
                else:
                    spot = opened['first']
                    head = state()['head']
                    press('#measurebtn')
                    page.wait(0.4)
                    aside = fan()['places'] == 0
                    page.click(spot['x'], spot['y'])
                    page.wait(0.4)
                    check('measuring, an open holder\'s column steps aside, and a click where a device of it stood is a point measured, opening nothing',
                          (aside, state()['head'], q("document.getElementById('measurebtn').getAttribute('aria-pressed')")), (True, head, 'true'))
                    page.key('Escape')
                    page.wait(0.5)
                    check('...and it is back when measuring stops', fan()['places'] > 0, True)
                    rk = json.loads(q(f"""(() => {{ const i = [...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')].find((e) => e.carries?.().device?.id === {rack['id']});
                        const r = i.getBoundingClientRect(); return JSON.stringify({{ x: r.left + r.width / 2, y: r.top + r.height / 2 }}); }})()"""))
                    kind = there['types'][0]
                    press(f'#addtypes button[data-add="{kind[0]}"]')
                    page.wait(0.5)
                    aside = fan()['places'] == 0
                    page.click(rk['x'], rk['y'])
                    page.wait(2.2)
                    check('placing, the column steps aside too, and a click on the holder\'s own marker makes the new device in it',
                          (aside, state()['undoes'], q("[...document.querySelectorAll('#panel .trail .layer b')].pop()?.textContent"), fan()['places'] > 0), (True, 'Undo placing something new', rack['name'], True))
                    undo()
                    answer('ok')
                    page.wait(2.0)
                    check('...and Undo deletes it again, as it asks', state()['undoes'] != 'Undo placing something new', True)
                    # (a cable's route drawn from a device on the column: the column steps aside, and the map takes the route's corners where it stood)
                    open_(rack)
                    first = fan()['first']
                    page.click(first['x'], first['y'])
                    page.wait(1.8)
                    draw = center('#panel button[data-route="draw"]')
                    if not draw:
                        print('  --  (the device on the column has no cable to draw: a route drawn where the column stood is left out)')
                    else:
                        q("document.querySelector('#panel button[data-route=\"draw\"]').click()")
                        page.wait(0.6)
                        aside = fan()['places'] == 0
                        page.click(first['x'], first['y'])
                        page.wait(0.5)
                        check('drawing a cable\'s route from a device on the column, the column steps aside, and a click where it stood is a corner of the route, the drawing still going on',
                              (aside, q("document.getElementById('panel').classList.contains('drawing')"), q("document.getElementById('routecount')?.textContent || ''").startswith('0 points')), (True, True, False))
                        page.key('Escape')
                        page.wait(1.0)
                        check('...and Esc lets go of the route, and the column is back', (q("document.getElementById('panel').classList.contains('drawing')"), fan()['places'] > 0, state()['save']), (False, True, False))
                to_floor()
        # ---- a device dragged on an open holder's column, let go at its own place, stays as it was; dragged off it onto the map, it is taken out there, and Undo puts it back
        if there['holder']:
            open_(there['holder'])
            opened = fan()
            stack = q(f"Boolean(document.querySelector('#map .fandev[data-device=\"{there['holder']['id']}\"]'))")          # (a stack's top is its column's first: a rack is not in its own)
            if opened['first']:
                page.drag(opened['first']['x'], opened['first']['y'], 18, 8)
                page.wait(1.0)
                check('a device dragged a little and let go at its own place on its holder\'s column stays as it was: nothing to save', (state()['save'], fan()['places']), (False, opened['places']))
                first = fan()['first']
                left, top, right, bottom = fan()['box']
                across = json.loads(q("JSON.stringify((() => { const r = document.getElementById('map').getBoundingClientRect(); return [r.left, r.right]; })())"))
                to = left - 70 if left - 70 > across[0] + 40 else right + 70          # (beside the column, on the map)
                page.drag(first['x'], first['y'], to - first['x'], 0, steps=10)
                until(lambda: state()['save'], 3.0)
                until(lambda: state()['head'] == first['name'], 3.0)         # (it opens once the server has said where it now stands: a moment)
                check('...dragged off the column onto the map, it is taken out, a step for Undo, and opens where it now stands',
                      (state()['undoes'], state()['head']), (f"Undo taking {first['name']} out of {'its stack' if stack else there['holder']['name']}", first['name']))
                undo()
                until(lambda: not state()['save'], 3.0)
                open_(there['holder'])
                check('...and Undo puts it back in: the column has it again, and there is nothing to save', (fan()['places'], state()['save']), (opened['places'], False))
            to_floor()
        # ---- stacks: a device let go right on another's marker is stacked under it, and near it simply moves; a stack's
        # top let go on a device takes its stack with it; the order is one in the column and in the panel, a device moved
        # to the top the top; taken apart again, a stack of one is a round marker once more
        to_floor()
        saw = {}
        trio = json.loads(q(f"{LONERS}(3)"))
        if not trio:
            print('  --  (no three devices stand on their own clear in the middle of the map: making stacks is left out)')
        else:
            a, b, c = trio
            mark = lambda d: json.loads(q(f"{MARK}({d['id']})"))
            looks = {d['id']: mark(d) for d in trio}
            at = mark(b)
            carry(a['x'], a['y'], (at['x'] + 30, at['y'] + 8), lambda: saw.update(carrying()))         # (near it, not on it)
            until(lambda: state()['save'])
            check("a device let go near another device's marker, not on it, simply moves there: nothing ringed, a move", (saw['target'], state()['undoes']), (0, f"Undo moving {a['name']}"))
            let_go()
            a = {**a, **{k: mark(a)[k] for k in ('x', 'y')}}
            at = mark(b)
            page.move(a['x'], a['y'])                     # (let go as it comes onto it: no rest there)
            page._mouse('mousePressed', a['x'], a['y'], button='left', buttons=1, clickCount=1)
            for step in range(1, 7):
                page._mouse('mouseMoved', a['x'] + (at['x'] - a['x']) * step / 6, a['y'] + (at['y'] - a['y']) * step / 6, button='left', buttons=1)
                time.sleep(0.03)
            saw.update(carrying())
            page._mouse('mouseReleased', at['x'], at['y'], button='left', clickCount=1)
            until(lambda: state()['save'])
            check("a device let go on another device's marker the moment it comes onto it, without resting there, is moved there: nothing ringed, no stack",
                  (saw['target'], state()['undoes']), (0, f"Undo moving {a['name']}"))
            let_go()
            a = {**a, **{k: mark(a)[k] for k in ('x', 'y')}}
            at = mark(b)
            carry(a['x'], a['y'], (at['x'], at['y']), lambda: (page.wait(0.5), saw.update(carrying())))         # (held there a moment)
            until(lambda: state()['save'])
            mb = mark(b)
            check("a device held a moment on another device's marker, until it is ringed, and let go there is stacked under it: one step",
                  (saw['target'], state()['undoes']), (1, f"Undo stacking {a['name']} on {b['name']}"))
            check("...the one it was let go on is the stack's top: its marker a square in its own icon and color, counting both; the other has no marker of its own",
                  (mb.get('square'), mb.get('count'), mb.get('icon') == looks[b['id']]['icon'], mb.get('tint') == looks[b['id']]['tint'], mark(a)['shown']), (True, 2, True, True, False))
            level = lambda: json.loads(q(LEVEL_AT_REST))
            until(lambda: level()['names'] == [b['name'], a['name']], 3.0)
            check("...and it opens on its top, the stack's devices the rows about its heading, as a wall plate's jacks: the top, then what went under it; no column on the map",
                  (level()['names'], fan()['places']), ([b['name'], a['name']], 0))
            at, to = json.loads(q(f"{GRIP}({b['id']})")), mark(c)
            carry(at['x'], at['y'], (to['x'], to['y']), lambda: (page.wait(0.5), saw.update(carrying())))
            until(lambda: state()['undoes'] != f"Undo stacking {a['name']} on {b['name']}")
            mc = mark(c)
            check("a stack's top let go on another device takes its whole stack with it, in its order: one stack of three, one step",
                  (saw['target'], state()['undoes'], mc.get('square'), mc.get('count'), mark(b)['shown']), (1, f"Undo stacking {b['name']} and its stack on {c['name']}", True, 3, False))
            until(lambda: level()['names'] == [c['name'], b['name'], a['name']], 3.0)
            check("...its rows: the top, then the stack that came, in its order", level()['names'], [c['name'], b['name'], a['name']])
        if trio and len(level()['names']) != 3:
            print('  --  (no stack of three was made: its order and taking it apart are left out)')
            let_go()
        elif trio:
            # (a row dragged onto another: the two trade places, the other marked while it would)
            rows = level()['rows']
            carry(rows[1]['x'], rows[1]['y'], (rows[0]['x'], rows[0]['y']), lambda: saw.update(carrying()))
            until(lambda: state()['undoes'] == f"Undo trading {a['name']} and {b['name']} in the stack")
            check("a row of a stack dragged onto another, marked while it would take it, trades places with it: one step, the panel on what it showed",
                  (saw['over'], state()['undoes'], level()['names']), ([f"row {b['id']}"], f"Undo trading {a['name']} and {b['name']} in the stack", [c['name'], a['name'], b['name']]))
            # (a row let go on its own stack's square trades places with the top: the top's icon and color are its now)
            row = next(r for r in level()['rows'] if r['device'] == a['id'])
            at = mark(c)                          # (let go on its middle: what takes it goes by where markers' middles are)
            carry(row['x'], row['y'], (at['x'], at['y']), lambda: (page.wait(0.5), saw.update(carrying())))
            until(lambda: state()['undoes'] == f"Undo trading {a['name']} and {c['name']} in the stack")
            ma = mark(a)
            check("a row let go on its own stack's square trades places with the top: it is the top, the square in its icon and color",
                  (state()['undoes'], ma.get('square'), ma.get('count'), ma.get('icon') == looks[a['id']]['icon'], ma.get('tint') == looks[a['id']]['tint'], mark(c)['shown']),
                  (f"Undo trading {a['name']} and {c['name']} in the stack", True, 3, True, True, False))
            # (Alt+Down on a row the keyboard is on: down the stack, the rows following, the keyboard staying on it)
            open_({'kind': 'device', 'id': c['id'], 'floor': there['id']})
            if q(f"(() => {{ const r = document.querySelector('#panel .levels a.layer[data-device=\"{a['id']}\"]'); r?.focus(); return document.activeElement === r; }})()"):
                page.key('ArrowDown', alt=True)
                until(lambda: state()['undoes'] == f"Undo moving {a['name']} in the stack")
                check("Alt+Down on a row of a stack moves it down: one step, the rows follow, the panel stays on what it showed and the keyboard on the row",
                      (level()['names'], state()['head'], q("document.activeElement?.querySelector?.('b')?.textContent")), ([c['name'], a['name'], b['name']], c['name'], a['name']))
            # (taken apart: a row dragged out onto open map, then the next; a stack of one is round again)
            for n, d in ((2, b), (1, a)):
                open_({'kind': 'device', 'id': c['id'], 'floor': there['id']})
                row, spot = next((r for r in level()['rows'] if r['device'] == d['id']), None), json.loads(q(CLEAR))
                if not (row and spot):
                    print('  --  (no row, or no place clear on the map: a device taken out of a stack is left out)')
                    break
                carry(row['x'], row['y'], (spot['x'], spot['y']))
                until(lambda: state()['undoes'] == f"Undo taking {d['name']} out of its stack")
                mc = mark(c)
                check(f"a stack's row dragged out onto open map is taken out, standing where it was let go: {'two left' if n == 2 else 'a stack of one is a round marker again'}",
                      (state()['undoes'], mark(d)['shown'], mc.get('square'), mc.get('count')), (f"Undo taking {d['name']} out of its stack", True, n > 1, n if n > 1 else 0))
            let_go()
            check('...and Undo takes each of these back, one at a time: the three stand on their own, round, where they stood',
                  [(mark(d)['shown'], mark(d).get('square')) for d in trio], [(True, False)] * 3)
        # ---- a rack's column: in its front's order; a device moved up or down it goes to the free units at that spot, or the map says there are none
        racked = json.loads(q(f"{RACKED}({there['id']})"))
        if racked:
            rack = racked['rack']
            open_(rack)
            col = fan()
            check("a rack's column is in its front's order, from the top unit down", col['names'], json.loads(q(LISTED))[:len(col['names'])])
            spots = json.loads(q("""(() => { const out = { gap: null, tight: null }; let k = 0; const rows = [...document.querySelectorAll('#panel .rack > *')];
                rows.forEach((r, i) => { if (r.matches('.band')) { if (!out.tight && i && rows[i - 1].matches('.band')) out.tight = k; k += 1; }
                  else if (r.matches('.u.free') && !out.gap) out.gap = { k, at: Number(r.dataset.at) }; });
                const ones = [...document.querySelectorAll('#panel .rack .band')].map((b, i) => ({ i, id: Number(b.dataset.device), one: b.style.getPropertyValue('--units') === '1' })).filter((b) => b.one);
                return JSON.stringify({ ...out, ones }); })()"""))
            mover = next((o for o in spots['ones'] if spots['gap'] and o['i'] not in (spots['gap']['k'] - 1, spots['gap']['k'])), None)
            if not (spots['gap'] and mover and spots['gap']['k'] < len(col['all'])):
                print("  --  (no device a unit high stands apart from a free unit in sight on the rack's column: a move in it is left out)")
            else:
                d = next(p for p in col['all'] if p['device'] == mover['id'])
                ys = [p['y'] for p in col['all']]
                y = ys[0] - 14 if spots['gap']['k'] == 0 else (ys[spots['gap']['k'] - 1] + ys[spots['gap']['k']]) / 2
                carry(d['x'], d['y'], (d['x'], y), lambda: saw.update(carrying()))
                until(lambda: state()['save'])
                check("a device dragged up or down a rack's column goes to the free units at that spot, under the device above: one step",
                      (saw['gap'], state()['undoes'], q(f"document.querySelector('#panel .rack .band[data-device=\"{d['device']}\"] > small')?.textContent")),
                      (True, f"Undo moving {d['name']} in {rack['name']}", f"U{spots['gap']['at']}"))
                let_go()
                open_(rack)
            col = fan()
            if spots['tight'] is not None and spots['tight'] < len(col['all']) and len(col['all']) > 2:
                k = spots['tight']
                d = col['all'][-1] if k < len(col['all']) - 2 else col['all'][0]
                ys = [p['y'] for p in col['all']]
                carry(d['x'], d['y'], (d['x'], (ys[k - 1] + ys[k]) / 2), lambda: saw.update(carrying()))
                page.wait(0.4)
                check("...and between two devices with no free unit between them it is refused: the map says there are none, nothing is done",
                      (saw['nodrop'], state()['says'].startswith('No free units there'), state()['save']), (True, True, False))
            to_floor()
        # ---- stacks and racks at their edges: a nudge, a press that barely moves, a square dragged, a row let go on its
        # own square, a click up a level, a device added to an order not saved yet
        to_floor()
        mark = lambda d: json.loads(q(f"{MARK}({d['id']})"))
        grip = lambda id: json.loads(q(f"{GRIP}({id})"))
        holder = json.loads(q(f"""fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => {{ const n = new Map(); f.devices.forEach((d) => {{ if (d.place != null) n.set(d.holder, (n.get(d.holder) || 0) + 1); }});
            return JSON.stringify(f.devices.find((d) => (n.get(d.id) || 0) >= 2) || null); }})"""))          # (a stack's top with two or more under it)
        # (a device nudged a few pixels, less than its own marker, moves by that much: its own marker takes nothing. The
        # nudge is 1.6 ft at least, as the map is drawn now: less can land where it was, on the half-foot grid, lined up
        # with what stands within a foot of it. Zoomed in too far for that in under a marker's width, the map is zoomed out.)
        nudge, step = None, 8
        for _ in range(5):
            two = json.loads(q(f"{LONERS}(2)"))
            if not two:
                break
            feet = json.loads(q(f"""JSON.stringify([{two[0]['id']}, {two[1]['id']}].map((id) => [...document.querySelectorAll('#map .leaflet-marker-icon')]
              .find((m) => m.carries?.().device?.id === id).carries().device).map((dev) => [dev.x, dev.y]))"""))
            apart = math.dist(feet[0], feet[1])
            per_foot = math.dist((two[0]['x'], two[0]['y']), (two[1]['x'], two[1]['y'])) / apart if apart else 0
            if per_foot and 1.6 * per_foot <= 26:
                nudge, step = two[:1], max(8, math.ceil(1.6 * per_foot))
                break
            press('#zoomout')
            page.wait(0.6)
        if nudge:
            d = nudge[0]
            page.drag(d['x'], d['y'], step, 0, steps=4)
            until(lambda: state()['save'])
            check('a device dragged a few pixels, less than its own marker is wide, is moved by that much: a step', state()['undoes'], f"Undo moving {d['name']}")
            let_go()
        # (a device let go of within a foot of the line of one just the other side of a wall lines up with it; with Alt
        # pressed once it is held, it stays exactly where it is let go of. Two that stand a few feet apart in two rooms,
        # with nothing else near the line they share.)
        pair = json.loads(q(f"""fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => {{
            const loose = f.devices.filter((d) => d.holder == null && d.room != null);
            for (const a of loose) for (const b of loose) {{
              const apart = Math.hypot(a.x - b.x, a.y - b.y), axis = Math.abs(a.y - b.y) <= Math.abs(a.x - b.x) ? 'y' : 'x';
              if (a.room === b.room || apart < 2 || apart > 5) continue;
              if (loose.some((c) => c !== a && c !== b && Math.abs(c[axis] - b[axis]) <= 2.5 && (c.room === a.room || Math.hypot(c.x - a.x, c.y - a.y) <= 9))) continue;
              return JSON.stringify({{ a: a.id, b: b.id, axis, name: a.name }});
            }}
            return 'null'; }})"""))
        if pair:
            spot = lambda id: json.loads(q(f"""JSON.stringify((() => {{ const m = [...document.querySelectorAll('#map .leaflet-marker-icon')].find((m) => m.carries?.().device?.id === {id});
              const r = m.getBoundingClientRect(), d = m.carries().device; return {{ x: r.left + r.width / 2, y: r.top + r.height / 2, fx: d.x, fy: d.y, room: d.room }}; }})())"""))
            for alt in (False, 'late'):
                a, b = spot(pair['a']), spot(pair['b'])
                per_foot = math.dist((a['x'], a['y']), (b['x'], b['y'])) / math.dist((a['fx'], a['fy']), (b['fx'], b['fy']))
                k = pair['axis']                                    # ('y': side by side, so a's height is moved to 0.7 ft off b's)
                to = {'x': a['x'], 'y': b['y'] + 0.7 * per_foot} if k == 'y' else {'x': b['x'] + 0.7 * per_foot, 'y': a['y']}
                # (carried out and back: a fraction of a foot can be less than the few pixels that make a press a drag)
                page.move(a['x'], a['y'])
                page._mouse('mousePressed', a['x'], a['y'], button='left', buttons=1, clickCount=1)
                with_key = {}           # (what goes with the button: Alt, once it is pressed)
                try:
                    for i in range(1, 5):
                        page._mouse('mouseMoved', a['x'] + 8 * i, a['y'] + 8 * i, button='left', buttons=1)
                        time.sleep(0.04)
                    if alt:
                        page._alt(True)
                        with_key = {'modifiers': 1}
                    for i in range(1, 5):
                        page._mouse('mouseMoved', a['x'] + 32 + (to['x'] - a['x'] - 32) * i / 4, a['y'] + 32 + (to['y'] - a['y'] - 32) * i / 4, button='left', buttons=1, **with_key)
                        time.sleep(0.04)
                finally:
                    page._mouse('mouseReleased', to['x'], to['y'], button='left', clickCount=1, **with_key)
                    if alt:
                        page._alt(False)
                until(lambda: state()['save'])
                now = spot(pair['a'])
                check(f"a device let go of {'with Alt held' if alt else ''} 0.7 ft off the line of one across a wall "
                      f"{'stays where it is let go of' if alt else 'lines up with it'}, in its own room", (now['f' + k] == spot(pair['b'])['f' + k], now['room']), (not alt, a['room']))
                let_go()
        # (Delete asks, saying what becomes of what it holds: for a stack's top, and for a rack; answered Cancel)
        for h, said in ((holder, 'will be its top'), (racked and racked['rack'], 'will stay where it stands')):
            if not h:
                continue
            open_({'kind': 'device', 'id': h['id'], 'floor': there['id']})
            press('#deldevice')
            page.wait(0.5)
            check(f"Delete on {'a stack' if said == 'will be its top' else 'a rack'} holding devices asks first, saying what becomes of them", (state()['asks'], said in (q("document.querySelector('#askbox p')?.textContent") or '')), (f"Delete {h['name']}?", True))
            answer('cancel')
        # (a rack's device pressed on its column and moved a few pixels, let go at its own place: as it was, and it opens, as a click)
        if racked:
            open_(racked['rack'])
            col = fan()
            if col['places']:
                d = col['last']
                page.drag(d['x'], d['y'], 0, 6, steps=3)
                page.wait(1.5)
                check("a rack's device pressed on its column, moved a few pixels and let go at its own place stays as it was, and opens, as a click", (state()['save'], state()['head']), (False, d['name']))
        level = lambda: json.loads(q(LEVEL_AT_REST))
        if holder:
            # (the open stack's square dragged a little: the stack is moved, whole)
            open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
            at = grip(holder['id'])
            if at:
                page.drag(at['x'], at['y'], 0, 70, steps=8)
                until(lambda: state()['save'])
                check("the open stack's square dragged is moved there, the stack whole: a move, not a new order", (state()['undoes'], mark(holder)['square']), (f"Undo moving {holder['name']}", True))
                let_go()
            # (with one of its devices open, the top's row let go on its own square: back in its place, still the top)
            open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
            second = level()['rows'][0]
            open_({'kind': 'device', 'id': second['device'], 'floor': there['id']})
            row, at = next((r for r in level()['rows'] if r['device'] == holder['id']), None), grip(holder['id'])
            if row and at:
                carry(row['x'], row['y'], (at['x'], at['y']))
                page.wait(0.6)
                check("the top's row let go on its own square stays where it was, the top: nothing to save", (state()['save'], mark(holder)['square']), (False, True))
            # (with any of its devices open, a click on the square goes up a level: to the top, then to the room)
            at = grip(holder['id'])
            if at:
                page.click(at['x'], at['y'])
                page.wait(1.5)
                went = state()['head']
                at = grip(holder['id'])
                page.click(at['x'], at['y'])
                page.wait(1.5)
                check("with a device of a stack open, a click on the stack's square goes up to its top, and a second to the room", (went, state()['layer'][:1]), (holder['name'], 'r'))
            # (a device added to a stack whose order is changed and not saved: at the bottom of the stack the map shows, at once)
            open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
            rows = level()['rows']
            if len(rows) >= 2:
                carry(rows[1]['x'], rows[1]['y'], (rows[0]['x'], rows[0]['y']))
                until(lambda: state()['undoes'].startswith(f"Undo trading {rows[1]['name']} and"))
                count = len(level()['names'])
                q("(() => { const b = document.querySelector('#panel [data-addheld]'); b.value = 'Review Probe 1'; b.dispatchEvent(new Event('change', { bubbles: true })); })()")
                until(lambda: (level()['names'] or [''])[-1] == 'Review Probe 1', 6.0)
                check("a device added to a stack whose order is not saved yet goes at its bottom as the map shows it, at once: the last row, counted on the square",
                      (level()['names'][-1], mark(holder).get('count'), state()['undoes']), ('Review Probe 1', count + 1, f"Undo adding Review Probe 1 to {holder['name']}"))
                undo()
                answer('ok')
                page.wait(2.0)
                let_go()
                open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
                check('...and Undo deletes it again (it asks), and then puts the order back', (state()['save'], len(level()['names'])), (False, count))
        # (a stack's heading takes a row, the rows follow what is typed, Layers knows stacked types,
        # the Add row has its ring, the square follows its face's type)
        if holder:
            heading = lambda: json.loads(q("(() => { const r = document.querySelector('#panel .levels > .head').getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2 }); })()"))
            to_floor()
            check("Layers has a switch for the type of every device in a stack (one may be its face)",
                  q(f"""fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => f.devices.filter((d) => d.place != null).every((d) => document.querySelector(`#layers input[data-type="${{d.type}}"]`)))"""), True)
            open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
            first, top_at = level()['rows'][0], heading()
            carry(first['x'], first['y'], (top_at['x'], top_at['y']), lambda: saw.update(carrying()))
            until(lambda: state()['undoes'].startswith('Undo trading'))
            check("a row dropped on the open device's heading, marked while it would take it, trades places with the open one",
                  (len(saw['over']), state()['undoes'], level()['names'][0]), (1, f"Undo trading {first['name']} and {holder['name']} in the stack", first['name']))
            let_go()
            open_({'kind': 'device', 'id': first['device'], 'floor': there['id']})
            row = next(r for r in level()['rows'] if r['device'] == holder['id'])
            fset('deviceform', 'notes', 'typed, not saved')
            carry(row['x'], row['y'], (heading()['x'], heading()['y']))
            until(lambda: state()['undoes'].startswith('Undo trading'))
            check("...from either side; and with something typed waiting in the panel, the rows follow the new order and what was typed stays",
                  (state()['undoes'], level()['names'][0], fget('deviceform', 'notes')), (f"Undo trading {holder['name']} and {first['name']} in the stack", first['name'], 'typed, not saved'))
            let_go()
            open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
            ring = q("""(() => { const rows = [...document.querySelectorAll('#panel .levels a.layer[data-stack]')]; rows.pop()?.focus(); return Boolean(document.querySelector('#panel .levels .addrow')); })()""")
            if ring:
                page.key('Tab')
                check("the stack's Add a device row, reached with Tab, shows the keyboard's ring",
                      q("(() => { const l = document.querySelector('#panel .levels .addrow'); return l.contains(document.activeElement) && getComputedStyle(l).outlineStyle !== 'none'; })()"), True)
        # (Layers hiding a stack's top: its square stands for its first device shown, which a click opens; all hidden, none)
        if holder:
            to_floor()
            info = json.loads(q(f"""fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => {{ const under = f.devices.filter((d) => d.holder === {holder['id']}).sort((a, b) => a.place - b.place);
                const top = f.devices.find((d) => d.id === {holder['id']}); return JSON.stringify({{ top: top.type, next: under.find((d) => d.type !== top.type) || null }}); }})"""))
            if not info['next']:
                print("  --  (the stack's devices are all of its top's type: a hidden top is left out)")
            else:
                q(f"document.querySelector('#layers input[data-type=\"{info['top']}\"]').click()")
                page.wait(1.0)
                m, at = mark(holder), grip(holder['id'])
                if at:
                    page.click(at['x'], at['y'])
                    page.wait(1.5)
                check("with its top's type hidden in Layers, a stack's marker stands for its next device shown, which a click opens",
                      (m['shown'], state()['head']), (True, info['next']['name']))
                # (that device given another type and saved: the square takes that type's look; and back again)
                other = json.loads(q(f"""fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => JSON.stringify(f.types.find((t) => !t.role && t.id !== {info['top']} && t.id !== {info['next']['type']} && t.color.toLowerCase() !== (f.types.find((x) => x.id === {info['next']['type']}) || {{}}).color?.toLowerCase())))"""))
                if other and state()['form'] == f"d{info['next']['id']}":
                    fset('deviceform', 'type', str(other['id']))
                    press('#savebtn')
                    until(lambda: not state()['save'], 4.0)
                    page.wait(0.8)
                    looks_now = mark(holder).get('tint', '').lower()
                    fset('deviceform', 'type', str(info['next']['type']))
                    press('#savebtn')
                    until(lambda: not state()['save'], 4.0)
                    check("...and that device given another type and saved, the square takes that type's color (and is given its own back after)",
                          (looks_now, mark(holder).get('shown')), (other['color'].lower(), True))
                q(f"document.querySelector('#layers input[data-type=\"{info['top']}\"]').click()")
                page.wait(0.6)
                to_floor()
            # (a stack's device taken out onto the map where Layers hides its type: the type is turned back on, the Layers
            # button blinking in the highlight color, and the map says so)
            open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
            row, spot = (level()['rows'] or [None])[-1], json.loads(q(CLEAR))
            if row and spot:
                kind_of = q(f"fetch('/api/floors/{there['id']}/').then((r) => r.json()).then((f) => f.devices.find((d) => d.id === {row['device']}).type)")
                q(f"document.querySelector('#layers input[data-type=\"{kind_of}\"]').click()")
                page.wait(0.6)
                row = (level()['rows'] or [None])[-1]
                carry(row['x'], row['y'], (spot['x'], spot['y']))
                until(lambda: state()['save'])
                lit = q("document.querySelector('#layersmenu > summary').classList.contains('changed')")
                check("a stack's device taken out onto the map where Layers hides its type turns the type back on: it is seen where it was put, the Layers button blinks, and the map says so",
                      (q(f"document.querySelector('#layers input[data-type=\"{kind_of}\"]').checked"), mark({'id': row['device']})['shown'], lit, state()['says'].endswith('turned back on in Layers.')), (True, True, True, True))
                let_go()
            # (with something typed waiting in the panel for a device of the stack, its top taken out: its In box says the
            # stack it is in now, by its new top, and what was typed stays)
            open_({'kind': 'device', 'id': holder['id'], 'floor': there['id']})
            bottom = (level()['rows'] or [None])[-1]
            if bottom:
                open_({'kind': 'device', 'id': bottom['device'], 'floor': there['id']})
                fset('deviceform', 'notes', 'typed, not saved')
                top_row, spot = next((r for r in level()['rows'] if r['device'] == holder['id']), None), json.loads(q(CLEAR))
                if top_row and spot:
                    carry(top_row['x'], top_row['y'], (spot['x'], spot['y']))
                    until(lambda: state()['undoes'].startswith(f"Undo taking {holder['name']} out"))
                    page.wait(0.4)
                    rows = level()['rows']
                    check("with something typed waiting, its stack's top taken out: the In box says the stack by its new top, and what was typed stays",
                          (q("document.querySelector('#deviceform [data-putin]')?.value"), fget('deviceform', 'notes')), (str(rows[0]['device']) if rows else '', 'typed, not saved'))
                let_go()
        # (a double-click on a device's marker opens it and leaves it open; a click on it later lets go of it)
        page.editing(False)
        page.go(f"/?floor={there['id']}", settle=2.5)
        page.wait(1.0)                    # (the view settled into its room)
        lone = json.loads(q(f"{LONERS}(1)"))
        if lone and page.touch:          # (a Chromium, which can be told that a press a moment later, where the marker has got to, is the second of two)
            d = lone[0]
            page.click(d['x'], d['y'])
            page.wait(0.3)
            d = {**d, **{k: mark(d)[k] for k in ('x', 'y')}}
            page._mouse('mousePressed', d['x'], d['y'], button='left', buttons=1, clickCount=2)
            page._mouse('mouseReleased', d['x'], d['y'], button='left', clickCount=2)
            page.wait(1.5)
            check('a double-click on a device opens it and leaves it open (its second click is no click again)', state()['layer'], f"d{d['id']}")
            page.wait(0.6)
            d = {**d, **{k: mark(d)[k] for k in ('x', 'y')}}
            page.click(d['x'], d['y'])
            page.wait(1.2)
            check('...and a click on it after that lets go of it, up to its room (or the floor)', state()['layer'][:1] in ('r', 'b'), True)
        page.editing(True)
        page.go(f"/?floor={there['id']}", settle=2.5)
        # (placing onto a device whose drawn middle lies under a neighbor's marker's box (zoomed far out, most do): the pointer
        # there rings it, and a click makes the new device in its stack, whichever marker the click came to)
        kind = there['types'][0]
        press(f'#addtypes button[data-add="{kind[0]}"]')
        page.wait(0.5)
        covered = json.loads(q("""(() => { const map = document.getElementById('map').getBoundingClientRect(); for (const i of document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')) { const d = i.carries?.().device;
            if (!d || i.firstElementChild.classList.contains('holder')) continue; const r = i.firstElementChild.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
            if (x < map.left + 200 || x > map.right - 100 || y < map.top + 120 || y > map.bottom - 100) continue;
            const hit = document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon'); if (hit && hit !== i && hit.carries?.().device) return JSON.stringify({ id: d.id, name: d.name, x, y }); } return 'null'; })()"""))
        if not covered:
            print("  --  (no device's drawn middle lies under another marker here: placing onto a covered marker is left out)")
            page.key('Escape')
        else:
            page.move(covered['x'], covered['y'])
            page.wait(0.3)
            rung = q("[...document.querySelectorAll('#map .dev.target')].map((e) => e.closest('.leaflet-marker-icon').carries().device.id).join(',')")
            page.click(covered['x'], covered['y'])
            page.wait(2.2)
            check("placing, a device whose drawn middle lies under a neighbor's marker is ringed with the pointer on it, and a click there makes the new one in its stack",
                  (rung, state()['undoes'], covered['id'] in [r['device'] for r in json.loads(q(LEVEL_AT_REST))['rows']]), (str(covered['id']), 'Undo placing something new', True))
            undo()
            answer('ok')
            page.wait(2.0)
        # (a rest on a device begins again whenever the pointer leaves it: on it a moment, out into the panel, back on it and
        # let go at once is a move, not a stack)
        pair = json.loads(q(f"{LONERS}(2)"))
        if pair:
            a, b = pair
            page.move(a['x'], a['y'])
            page._mouse('mousePressed', a['x'], a['y'], button='left', buttons=1, clickCount=1)
            for step in range(1, 7):
                page._mouse('mouseMoved', a['x'] + (b['x'] - a['x']) * step / 6, a['y'] + (b['y'] - a['y']) * step / 6, button='left', buttons=1)
                time.sleep(0.02)
            time.sleep(0.1)
            inside = center('#panel .head[data-layer]') or {'x': 150, 'y': 300}
            page._mouse('mouseMoved', inside['x'], inside['y'], button='left', buttons=1)
            time.sleep(0.6)
            page._mouse('mouseMoved', b['x'], b['y'], button='left', buttons=1)
            time.sleep(0.05)
            page._mouse('mouseReleased', b['x'], b['y'], button='left', clickCount=1)
            until(lambda: state()['save'])
            check("a device carried onto another a moment, out into the panel and back on it, let go at once, is moved: the rest begins again each time it comes back", state()['undoes'], f"Undo moving {a['name']}")
            let_go()
        # (placing: no ring beside a device's marker as drawn, and a click there places what is in hand on its own; on the marker, a ring)
        kind = there['types'][0]
        press(f'#addtypes button[data-add="{kind[0]}"]')
        page.wait(0.5)
        spot = json.loads(q("""(() => { for (const i of document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon')) { const d = i.carries?.().device; if (!d || i.firstElementChild.classList.contains('holder')) continue;
            const r = i.firstElementChild.getBoundingClientRect(); const box = i.getBoundingClientRect(); const map = document.getElementById('map').getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
            if (x < map.left + 200 || x > map.right - 120 || y < map.top + 120 || y > map.bottom - 120) continue; const bx = Math.ceil(x + r.width / 2) + 1;          // (a whole pixel, as a mouse is told of, just off the dot: within what the dot takes once it is ringed)
            if (document.elementFromPoint(bx, y)?.closest('.leaflet-marker-icon') === i && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i) return JSON.stringify({ x, y, bx, wide: r.width }); } return 'null'; })()"""))
        if not spot:
            print("  --  (no device's marker stands clear with room beside it inside its box: placing beside one is left out)")
            page.key('Escape')
        else:
            ringed = "(() => { const t = [...document.querySelectorAll('#map .dev.target')]; return JSON.stringify([t.length, t.length ? Math.round(t[0].getBoundingClientRect().width) : 0]); })()"
            dot = q("document.getElementById('map').classList.contains('dots')")
            page.move(spot['bx'], spot['y'])
            page.wait(0.3)
            beside = q("document.querySelectorAll('#map .dev.target').length")
            page.move(spot['x'], spot['y'])
            page.wait(0.3)
            on, grown = json.loads(q(ringed))
            page.move(spot['bx'], spot['y'])
            page.wait(0.3)
            if dot:
                # (far out, a dot that is ringed is drawn as a small marker, to be seen under the pointer: it is ringed for
                # as long as the pointer is on that, and a pointer come to the same place from outside is beside a dot)
                check('...far out, the dot that would take what is in hand is drawn as a small marker while it is ringed, and is ringed as far as that reaches',
                      (grown > spot['wide'], q("document.querySelectorAll('#map .dev.target').length")), (True, 1))
                page.move(spot['bx'] + 40, spot['y'])
                page.wait(0.3)
                page.move(spot['bx'], spot['y'])
                page.wait(0.3)
            page.click(spot['bx'], spot['y'])
            page.wait(2.2)
            check("placing, a device's marker is ringed only with the pointer on it as drawn; a click just beside it places what is in hand",
                  (beside, on, state()['undoes']), (0, 1, 'Undo placing something new'))
            check('...standing by itself: its panel has no stack about it', json.loads(q(LEVEL_AT_REST))['rows'], [])
            undo()
            answer('ok')
            page.wait(2.0)
        to_floor()
        # ---- what a camera sees is drawn faintly, and whole for the camera that is open or pointed at
        seen = lambda camera: json.loads(q(f"""(() => {{ const all = [...document.querySelectorAll('#map .leaflet-views-pane path')]; const own = all.find((p) => p.getAttribute('fill') === 'url(#view{camera})');
            const others = all.filter((p) => p !== own).map((p) => Number(getComputedStyle(p).opacity));
            return JSON.stringify({{ own: own ? Number(getComputedStyle(own).opacity) : null, others: others.length ? [Math.min(...others), Math.max(...others)] : null,
              rest: Number(getComputedStyle(document.documentElement).getPropertyValue('--view-rest')) }}); }})()"""))
        # (a camera with a view whose marker the pointer can be put on: not under another's, and well inside the map)
        mark = json.loads(q("""(() => { const box = document.getElementById('map').getBoundingClientRect(); for (const i of document.querySelectorAll('#map .leaflet-marker-icon')) { const d = i.carries?.().device; if (!d || d.aim == null) continue;
            if (!document.querySelector(`#map .leaflet-views-pane path[fill="url(#view${d.id})"]`)) continue; const r = i.firstElementChild.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
            if (x > box.left + 40 && x < box.right - 40 && y > box.top + 80 && y < box.bottom - 40 && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i) return JSON.stringify({ x, y, id: d.id }); } return 'null'; })()"""))
        page.move(5, 5)
        page.wait(0.5)
        own = there['camera']['id']
        at_rest = seen(own)
        check("a camera's view is drawn faintly while its camera is neither open nor pointed at", (at_rest['own'], 0 < at_rest['rest'] < 1), (at_rest['rest'], True))
        if mark:
            before = seen(mark['id'])
            page.move(mark['x'], mark['y'])
            page.wait(0.6)
            pointed = seen(mark['id'])
            page.move(5, 5)
            page.wait(0.6)
            check('...with the pointer on a camera its view is drawn whole, the others as they were, and faintly again with the pointer gone', (pointed['own'], pointed['others'], seen(mark['id'])['own']), (1, before['others'], at_rest['rest']))
        else:
            print("  --  (no camera's marker can have the pointer put on it here: a view with the pointer on its camera is not seen)")
        open_(there['camera'])
        page.move(5, 5)
        page.wait(0.6)
        check('...and whole for as long as its camera is open', seen(own)['own'], 1)
        to_floor()
        page.wait(0.4)
        check('...and faint again once it is let go of', seen(own)['own'], at_rest['rest'])
        # ---- a camera's view: typed, and dragged by its handle
        open_(there['camera'])
        aim = fget('deviceform', 'aim')
        fset('deviceform', 'aim', '90' if aim != '90' else '180')
        check('a camera\'s aim typed is a change like any other', state()['undoes'], 'Undo changing aim (°)')
        handle = center('#map .aimhandle')
        check('the camera that is open has a handle at the end of its view', bool(handle))
        if handle:
            page.drag(handle['x'], handle['y'], -30, 40)
            page.wait(1.0)
            check('dragging the handle aims it, and the boxes follow', (state()['undoes'].startswith('Undo aiming'), fget('deviceform', 'aim') not in (aim, '90', '180')), (True, True))
        let_go()
        check('taken back, it looks where it did', (fget('deviceform', 'aim'), state()['save']), (aim, False))
        # ---- under a handle's drag the map keeps still; a handle drawn again under the pointer (a step taken back from the keys) leaves nothing of its drag behind
        handle = center('#map .aimhandle')
        if handle:
            view = pane()
            page.drag(handle['x'], handle['y'], -30, 40, steps=8, midway=lambda: page.wheel(handle['x'] - 15, handle['y'] + 20, -240))
            page.wait(1.0)
            check("the wheel turned in the middle of a handle's drag does not zoom the map from under it, and the drag is a step", (pane() == view, state()['undoes'].startswith('Undo aiming')), (True, True))
            let_go()
            m = loose()
            if m:
                page.drag(m['x'], m['y'], 18, 10)
                until(lambda: state()['save'])
                rest = state()['undoes']
                open_(there['camera'])
                handle = center('#map .aimhandle')
                def ctrl_z():               # (as a hand presses it: the bar's Undo hears it, from wherever the keyboard is)
                    page.key('z', ctrl=True)
                    page.wait(1.0)
                page.drag(handle['x'], handle['y'], -30, 40, steps=8, midway=ctrl_z)
                page.wait(1.0)
                check("Ctrl+Z in the middle of a handle's drag takes back the step before it, and the handle, drawn again, leaves the drag with nothing done",
                      (rest.startswith('Undo moving'), state()['undoes'], state()['save']), (True, 'Nothing to undo', False))
                open_(there['computer'])
                page.key('Escape')
                page.wait(0.8)
                check("...and nothing of that drag is left listening: Esc on what is opened next steps back, and no camera's handle is left on the map",
                      (state()['form'], q("document.querySelectorAll('#map .aimhandle').length")), ('', 0))
        # ---- a room's occupants
        open_(there['room'])
        people = int(q("document.querySelectorAll('#who .whorow').length"))
        q(f"(() => {{ const b = document.getElementById('whoadd'); b.value = {json.dumps((there['people'] or ['Someone New'])[0])}; b.dispatchEvent(new Event('input', {{bubbles: true}})); b.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")
        page.wait(0.5)
        check('a name chosen in Add a person joins the room', (int(q("document.querySelectorAll('#who .whorow').length")), state()['undoes']), (people + 1, 'Undo adding someone to the room'))
        q("(() => { const b = document.getElementById('whoadd'); b.focus(); b.value = 'Pat Newperson'; b.dispatchEvent(new Event('input', {bubbles: true})); })()")
        page.key('Enter')
        page.wait(0.6)
        check('a new name and Enter adds someone the list did not have, marked as new, and does not save the form', (int(q("document.querySelectorAll('#who .whorow').length")), 'new person' in q("document.querySelector('#who .whorow:last-child').textContent"), state()['save']), (people + 2, True, True))
        q("document.querySelector('#who .whorow [data-remove]').click()")
        page.wait(0.5)
        check('the x takes someone out', (int(q("document.querySelectorAll('#who .whorow').length")), state()['undoes']), (people + 1, 'Undo taking someone out of the room'))
        let_go()
        check('taken back, the room has who it had', (int(q("document.querySelectorAll('#who .whorow').length")), state()['save']), (people, False))
        # Someone based in another building, put in the room and saved, moves to its building, and the map says so (a
        # person is based in one building). They are put back as they were after, by the room they came from.
        away = json.loads(q(f"""(async (here) => {{ const c = JSON.parse(document.getElementById('config').textContent); const mine = c.floors.find((f) => f.id === here).building_id;
            const names = new Set(), twice = new Set(); for (const p of (await (await fetch(`/api/floors/${{here}}/`)).json()).people) {{ (names.has(p.name) ? twice : names).add(p.name); }}
            for (const f of c.floors.filter((f) => f.building_id !== mine)) {{ const fl = await (await fetch(`/api/floors/${{f.id}}/`)).json();
              const r = fl.rooms.find((r) => r.occupants.some((o) => !twice.has(o.name))); if (r) {{ const o = r.occupants.find((o) => !twice.has(o.name));
                return JSON.stringify({{ id: o.id, name: o.name, room: r.id, floor: f.id, with: r.occupants.map((x) => x.id), building: c.floors.find((x) => x.id === here).building }}); }} }}
            return 'null'; }})({there['id']})"""))
        if away:
            q(f"(() => {{ const b = document.getElementById('whoadd'); b.value = {json.dumps(away['name'])}; b.dispatchEvent(new Event('input', {{bubbles: true}})); b.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")
            page.wait(0.5)
            page.key('s', ctrl=True)
            check('someone of another building saved into a room moves to its building, and the map says so',
                  until(lambda: state()['says'] == f"{away['name']} moved to {away['building']}.", 8.0), True)
            back = q(f"fetch('/api/floors/{away['floor']}/changes/', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': window.UI.csrf() }}, "
                     f"body: JSON.stringify({{ typed: {{ kind: 'rooms', id: {away['room']}, data: {{ occupants: {json.dumps([{'id': pk} for pk in away['with']])} }} }} }}) }}).then((r) => r.status)")
            page.go(f"/?floor={there['id']}&room={there['room']['id']}", settle=3.0)
            check('...and is put back where they were', (back, int(q("document.querySelectorAll('#who .whorow').length")) if q("document.getElementById('who') !== null") else people), (200, people))
        else:
            print('  --  no one in a room of another building: moving someone by a room is not tried')
        # ---- a switch port's state is stepped by pressing its tag (kept at once); the keyboard stays on it
        open_(there['switch'])
        seen = []
        for _ in range(3):
            q("(() => { const b = document.querySelector('#panel table.ports button[data-port]'); b.focus(); b.click(); })()")
            page.wait(1.6)
            seen.append((q("document.querySelector('#panel table.ports button[data-port]').dataset.state"), q("document.activeElement?.matches?.('button[data-port]')")))
        check('a port\'s tag steps through its three states and back, the keyboard staying on it', (sorted(s for s, _ in seen), all(on for _, on in seen)), (['disabled', 'enabled', 'unknown'], True))
        # ---- a patch panel: a port number loads the form under the table; a port typed is asked about on leaving
        open_(there['panel'])
        q("document.querySelector('#panelports button[data-row]').click()")
        page.wait(0.6)
        check('a port number pressed loads that port into the form, and the keyboard goes there', (q("document.getElementById('ppform').port.value !== ''"), q("document.activeElement?.form?.id")), (True, 'ppform'))
        q("(() => { const b = document.getElementById('ppform').port; b.value = '47'; b.dispatchEvent(new Event('input', {bubbles: true})); })()")
        page.wait(0.3)
        press('#panel .trail .layer:last-child')
        page.wait(0.7)
        check('leaving with a port typed asks first', state()['leaving'])
        press('#leaveask [data-do=discard]')
        page.wait(1.2)
        # ---- the panel changed from somewhere else while a port is typed here: Save is refused, and Undo shows how it now stands
        open_(there['panel'])
        of = f"/api/devices/{there['panel']['id']}/"
        ports = lambda: q(f"fetch('{of}').then((r) => r.json()).then((d) => JSON.stringify(d.panel_ports))")
        elsewhere = lambda notes: q(f"fetch('/api/floors/{there['id']}/changes/', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': UI.csrf() }}, "
                                    f"body: JSON.stringify({{ typed: {{ kind: 'devices', id: {there['panel']['id']}, data: {{ notes: {json.dumps(notes)} }} }} }}) }}).then((r) => r.status)")         # (as another browser's Save would: this page is told nothing of it)
        had, stood = fget('deviceform', 'notes'), ports()
        traced = next((n for n, row in enumerate(json.loads(stood)) if row['state'] != 'unknown'), None)
        check('the panel has a port that is recorded as on or off, to record again as it stands', traced is not None)
        if traced is not None:
            load = lambda: (q(f"(() => {{ document.querySelectorAll('#panelports button[data-row]')[{traced}].click(); const f = document.getElementById('ppform'); f.port.dispatchEvent(new Event('input', {{bubbles: true}})); }})()"), page.wait(0.5))
            for by, record in (('the bar\'s Save', '#savebtn'), ('its own button', '#ppform button[type=submit]')):
                check(f'(someone else changes the panel meanwhile: {by})', elsewhere('Changed from somewhere else'), 200)
                load()
                noted = len(page.problems)
                press(record)
                page.wait(2.0)
                page.problems[noted:] = [said for said in page.problems[noted:] if '409' not in said]          # (the browser's own note of the refusal that was asked for)
                check(f'a port recorded with {by} on a panel that someone else has changed since is refused, saying how to see their version',
                      (state()['asks'], 'Press Undo' in q("document.getElementById('askbox').textContent"), state()['dirty']), ('Not saved', True, 1))
                answer('ok')
                undo()
                if state()['asks']:                 # (several boxes of the small form were filled: letting go of them all is asked about)
                    answer('ok')
                page.wait(2.5)
                check('...and Undo lets go of the port, the panel then showing their version', (state()['dirty'], fget('deviceform', 'notes')), (0, 'Changed from somewhere else'))
                load()
                press(record)
                page.wait(2.5)
                check('...to which the port, typed again, is recorded', (state()['asks'], state()['save'], state()['dirty']), ('', False, 0))
                check('(the panel is given back its notes, and its ports are as they were)', (elsewhere(had), ports() == stood), (200, True))
                open_(there['panel'])
            to_floor()
        # ---- a cable's route drawn by hand to what it connects to, and taken back
        open_(there['routed'])
        bar = lambda: q("document.querySelector('#panel .routebar')?.textContent.replace(/\\s+/g, ' ').trim().slice(0, 30) || ''")
        drawn = bar()
        for _ in range(3):
            press('#zoomin')
            page.wait(0.6)
        press('#panel .routebar [data-route=draw]')
        page.wait(0.8)
        check('Redraw puts the panel aside for how to draw, and rings what the cable runs to', (q("document.getElementById('panel').classList.contains('drawing')"), q("document.querySelectorAll('#map .routegoal').length")), (True, 1))
        goal, device = center('#map .routegoal'), center('#map .dev.chosen')
        # (The way: a spot between the two where a click is the map's, clear of every marker, and far enough from what
        # the cable runs to that it is not taken for a click on it.)
        mid = ((goal['x'] + device['x']) / 2, device['y'])
        way = json.loads(q(f"{SPOT_NEAR}({mid[0]}, {mid[1]}, {json.dumps([[goal['x'], goal['y']], [device['x'], device['y']]])}, 48)")) or {'x': mid[0], 'y': mid[1]}
        page.click(way['x'], way['y'])
        page.wait(0.4)
        check('a click on the way is a point, and the bar\'s Undo would take it back', (q("document.getElementById('routecount').textContent"), state()['undoes']), ('1 point placed.', 'Undo the last point of the route'))
        page.key('Backspace')
        page.wait(0.3)
        check('...as Backspace does', q("document.getElementById('routecount').textContent"), '0 points placed.')
        page.click(way['x'], way['y'])
        page.click(goal['x'], goal['y'])
        page.wait(2.0)
        now = state()
        check('a click on what it runs to finishes the route, and the form is back', (q("document.getElementById('panel').classList.contains('drawing')"), now['undoes'].startswith('Undo drawing the cable'), now['save'], bar().startswith('Drawn on the map')), (False, True, True, True))
        press('#panel .routebar [data-route=draw]')
        page.wait(0.8)
        press('#routecancel')
        page.wait(0.8)
        check('Cancel lets go of a route being drawn, and of nothing else', (q("document.getElementById('panel').classList.contains('drawing')"), state()['save']), (False, True))
        if q("document.getElementById('panel').classList.contains('drawing')"):          # (a step above went wrong: the drawing is let go of first, so that nothing of it is left)
            page.key('Escape')
            page.wait(0.5)
        let_go()
        check('taken back, the cable is drawn as it was, with nothing to save', (bar(), state()['save']), (drawn, False))
        press('#editmode')
        page.wait(1.2)
        # ---- a list's "move on the map" link, followed while Edit is off: Edit comes on, the device opens, and it waits to be put down
        page.go(f"/?floor={there['id']}&device={there['computer']['id']}&move=1", settle=3.5)
        now = state()
        check('a move link turns Edit on, opens the device and waits for where it should go', (q("document.body.classList.contains('editing')"), now['form'], now['hint'].startswith(f"Click where {there['computer']['name']} should go")), (True, f"d{there['computer']['id']}", True))
        page.key('Escape')
        page.wait(0.5)
        check('...and Esc lets go of the move, leaving the device open', (state()['hint'], state()['form']), ('', f"d{there['computer']['id']}"))
        press('#editmode')
        page.wait(1.2)

        # ================= a phone, with a finger =================
        if page.touch:
            page.size(390, 800)
            page.go(f"/?floor={there['id']}", settle=3.0)
            sheet = lambda: q("Math.round(document.querySelector('.side').getBoundingClientRect().height)")
            tap = lambda selector: (lambda at: at and page.tap(at['x'], at['y']))(center(selector))
            # ---- a phone has the legend's pill at the foot of the map; it lies over the plan, folded or open, and nothing is fitted about it
            pill = lambda: json.loads(q("""(() => { const l = document.querySelector('#map .legend'); if (!l || !l.getClientRects().length) return 'null'; const r = l.getBoundingClientRect();
                const bars = [...document.querySelectorAll('.mapbars > *')].map((b) => b.getBoundingClientRect()).filter((b) => b.width && b.height); const side = document.querySelector('.side').getBoundingClientRect();
                return JSON.stringify({ open: l.querySelector('details').open, top: Math.round(r.top), bottom: Math.round(r.bottom), wide: Math.round(r.width), under: Math.round(Math.max(...bars.map((b) => b.bottom))), sheet: Math.round(side.top) }); })()"""))
            was = pill()
            if was:
                view = q(VIEW)
                tap('#map .legend summary')
                page.wait(1.0)
                now = pill()
                check("on a phone the legend is a pill at the foot of the map, over the sheet; tapped, it opens over the plan, which stays as it was, under the map's buttons and no lower than the sheet",
                      (was['open'], was['bottom'] <= was['sheet'], was['wide'] < 200, now['open'], q(VIEW), now['top'] >= now['under'], now['bottom'] <= now['sheet']), (False, True, True, True, view, True, True))
                tap('#map .legend summary')
                page.wait(0.8)
                check('...and tapped again it is the pill again, the plan where it was', (pill()['open'], q("localStorage.getItem('legendOpen')"), q(VIEW)), (False, 'false', view))
                # (Close up, with the floor's corner drawn as far out from under the pill as it goes: where a legend that counted for less, open, would let the plan slip back.)
                mid = center('#map')
                for _ in range(3):
                    page.wheel(mid['x'], mid['y'], -240)
                    page.wait(0.8)
                for _ in range(6):
                    page.swipe(mid['x'] - 60, mid['y'] + 60, 160, -160, steps=8)
                    page.wait(0.5)
                view = q(VIEW)
                tap('#map .legend summary')
                page.wait(1.0)
                opened = q(VIEW)
                tap('#map .legend summary')
                page.wait(0.8)
                check("...and close up, the floor's corner drawn out from under the pill: opened and folded, the plan stays there", (opened, q(VIEW)), (view, view))
                page.go(f"/?floor={there['id']}", settle=3.0)
            else:
                print('  --  (the legend is left off: a phone\'s pill is not seen)')
            # ---- a phone's line for Undo and Save comes down over the top of the map and goes back up: what is on the map stands where it stands
            mid = center('#map')
            for _ in range(3):
                page.wheel(mid['x'], mid['y'], -240)
                page.wait(0.8)
            # (One of the floor's marks, near the middle of the map: where it stands on the page, the map's box, and the farthest it was seen from where it stood, frame by frame, while watched.)
            q("""(() => { const box = document.getElementById('map').getBoundingClientRect(); const mid = [box.left + box.width / 2, box.top + box.height / 2];
                const far = (el) => { const r = el.getBoundingClientRect(); return Math.hypot(r.left + r.width / 2 - mid[0], r.top + r.height / 2 - mid[1]); };
                window.__mark = [...document.querySelectorAll('#map .leaflet-marker-icon')].filter((el) => { const r = el.getBoundingClientRect(); return el.carries?.().device && r.width && r.top > box.top + 130 && r.bottom < box.bottom - 70 && r.left > 30 && r.right < box.right - 30; })
                  .sort((a, b) => far(a) - far(b))[0] || null; })()""")
            stands = lambda: json.loads(q("""(() => { const m = window.__mark; if (!m || !m.isConnected) return 'null'; const r = m.getBoundingClientRect(), box = document.getElementById('map').getBoundingClientRect();
                return JSON.stringify({ at: [Math.round(r.left), Math.round(r.top)], top: Math.round(box.top), tall: Math.round(box.height) }); })()"""))
            watch = lambda: q("""(() => { const m = window.__mark; const seen = window.__seen = { from: m.getBoundingClientRect().top, most: 0, on: true };
                const look = () => { if (!seen.on) return; seen.most = Math.max(seen.most, Math.abs(m.getBoundingClientRect().top - seen.from)); requestAnimationFrame(look); }; requestAnimationFrame(look); })()""")
            watched = lambda: q("(() => { const seen = window.__seen; seen.on = false; return Math.round(seen.most); })()")
            again = lambda: [(tap('#map .legend summary'), page.wait(0.8)) for _ in range(2)]          # (the legend opened and folded: the map is measured again)
            was = stands()
            if was:
                watch()
                tap('.editswitch')
                page.wait(1.4)
                moved, on = watched(), stands() or {}
                check("on a phone, close up, Edit switched on: the line for Undo and Save comes down over the top of the map, which has that much less room, and what is on the map stands where it stood throughout",
                      (on.get('at'), moved <= 1, on.get('top', 0) > was['top'], on.get('tall', 0) + on.get('top', 0)), (was['at'], True, True, was['tall'] + was['top']))
                again()
                check('...and stands there still once the map is measured again', (stands() or {}).get('at'), was['at'])
                watch()
                tap('.editswitch')
                page.wait(1.4)
                moved, off = watched(), stands() or {}
                check('...and switched off, the line goes back up and uncovers it: the map has its room back, and nothing on it has moved', (off.get('at'), moved <= 1, off.get('top'), off.get('tall')), (was['at'], True, was['top'], was['tall']))
                again()
                check('...nor does it once the map is measured again', (stands() or {}).get('at'), was['at'])
            else:
                print('  --  (no mark of the floor stands clear near the middle of a phone\'s map: the line for Undo and Save is not watched)')
            # (...and with the whole floor in view the map settles into the room the line leaves it, and back.)
            page.go(f"/?floor={there['id']}", settle=3.0)
            fits = lambda: json.loads(q("""(() => { const box = document.getElementById('map').getBoundingClientRect(); const plan = [...document.querySelectorAll('#map .leaflet-overlay-pane path')].map((el) => el.getBoundingClientRect()).filter((r) => r.width && r.height);
                const round = (n) => Math.round(n); const all = (side, most) => round(most(...plan.map((r) => r[side])));
                return JSON.stringify(plan.length ? { inside: plan.every((r) => r.top >= box.top - 2 && r.bottom <= box.bottom + 2 && r.left >= box.left - 2 && r.right <= box.right + 2), top: round(box.top),
                  plan: [all('left', Math.min), all('top', Math.min), all('right', Math.max), all('bottom', Math.max)] } : null); })()"""))
            had = fits()
            tap('.editswitch')
            page.wait(1.6)
            has = fits()
            tap('.editswitch')
            page.wait(1.6)
            if had and has:
                check('...with the whole floor in view, the plan is fitted again into the room the line leaves, and stands as it did once the line has gone', (had['inside'], has['inside'], has['top'] > had['top'], fits()['plan']), (True, True, True, had['plan']))
            # ---- the whole floor in view, its devices dots: a finger on a cable presses the room it crosses, which is come in on
            crossed = json.loads(q("""(() => { const map = document.getElementById('map'), box = map.getBoundingClientRect(); if (!map.classList.contains('dots')) return 'null';
                for (const path of document.querySelectorAll('#map path.cable')) { const long = path.getTotalLength(), m = path.getScreenCTM(); if (long < 20) continue;
                  for (const share of [0.5, 0.3, 0.7]) { const at = path.getPointAtLength(long * share); const x = at.x * m.a + at.y * m.c + m.e, y = at.x * m.b + at.y * m.d + m.f;
                    const there = document.elementsFromPoint(x, y); const room = there.find((e) => e.matches('#map path[role=button]'));
                    if (room && there.every((e) => e === room || e.matches('path.cable') || e.contains(room)) && y > box.top + 70 && y < box.bottom - 120) return JSON.stringify({ x, y }); } }
                return 'null'; })()"""))
            if crossed:
                was = how_close()
                page.tap(crossed['x'], crossed['y'])
                page.wait(1.6)
                check('...and a finger on a cable presses the room it crosses, which is come in on', (state()['layer'][:1], how_close() > was * 1.2), ('r', True))
            else:
                print("  --  (no cable crosses a room in the open where this floor's devices are dots: a finger on one is not tried)")
            page.go(f"/?floor={there['id']}", settle=3.0)
            half = sheet()
            q("localStorage.removeItem('sheet')")
            grip = center('#grip')
            page.swipe(grip['x'], grip['y'], 0, -150, steps=10)
            page.wait(0.7)
            up = sheet()
            check("on a phone the sheet follows a finger from its grip to the height it is let go at, and the map takes the room it leaves",
                  (up > half + 100, q("Math.round(document.getElementById('map').getBoundingClientRect().bottom - document.querySelector('.side').getBoundingClientRect().top)"), q("JSON.parse(localStorage.getItem('sheet') || '{}').low")), (True, 0, False))
            if state()['marked']:
                check("the sheet's heading has its building's floors, every one of them whole and in sight across the sheet",
                      q("(() => { const side = document.querySelector('.side').getBoundingClientRect(); const row = document.querySelector('#panel .floors');"
                        " return row.scrollWidth <= row.clientWidth && [...row.querySelectorAll('a')].every((a) => { const r = a.getBoundingClientRect(); return r.left >= side.left && r.right <= side.right && a.scrollWidth <= a.clientWidth; }); })()"))
                at = center('#panel .floors a[data-floor]:not([aria-current])')
                page.swipe(at['x'], at['y'], 0, 80, steps=8)
                page.wait(0.7)
                check("...and a finger on them draws the sheet, as on the heading, choosing no floor", (sheet() < up - 40, state()['marked']), (True, q("String(JSON.parse(document.getElementById('config').textContent).opens.id)")))
                page.swipe(at['x'], at['y'] + 80, 0, -80, steps=8)
                page.wait(0.7)
            head = center('#panel .head[data-layer]')
            page.swipe(head['x'], head['y'], 0, 80, steps=8)
            page.wait(0.7)
            was = sheet()
            check('...and from its heading', was < up - 40)
            scrolled = q("document.querySelector('.side').scrollTop")
            tiles = center('#panel .tiles')
            if tiles:
                page.swipe(tiles['x'], tiles['y'], 0, -60, steps=6)
                page.wait(0.7)
                check('a finger on what is under the heading scrolls the sheet, and leaves its height as it was', (sheet(), q("document.querySelector('.side').scrollTop") >= scrolled), (was, True))
                q("document.querySelector('.side').scrollTop = 0")
            grip = center('#grip')
            page.swipe(grip['x'], grip['y'], 0, 700, steps=10)
            page.wait(0.8)
            check('let go near the bottom, it folds to one line: the name of what is open', (sheet() < 120, q("document.body.classList.contains('sheet-low')"), q("document.getElementById('grip').getAttribute('aria-expanded')")), (True, True, 'false'))
            tap('#panel .head')
            page.wait(0.8)
            check('...and a tap on that line opens it again to where it was', abs(sheet() - was) <= 2)
            tap('#grip')
            page.wait(0.8)
            folded = sheet()
            tap('#grip')
            page.wait(0.8)
            check('the grip tapped folds the sheet, and tapped again opens it to where it was', (folded < 120, abs(sheet() - was) <= 2), (True, True))
            grip = center('#grip')
            page.swipe(grip['x'], grip['y'], 0, -900, steps=10)
            page.wait(0.8)
            check('drawn up all the way, it leaves the map\'s tools and a strip of the map under them', q("Math.round(document.querySelector('.side').getBoundingClientRect().top - document.querySelector('.mapbars').getBoundingClientRect().bottom)") >= 80)
            page.go(f"/?floor={there['id']}", settle=3.0)
            check('the sheet is as it was left on the next visit', sheet() > was + 40)
            grip = center('#grip')
            page.swipe(grip['x'], grip['y'], 0, 60, steps=6)
            page.wait(0.1)                       # (a tap of the next thing, 0.4 s after the finger is lifted)
            heading = q("document.querySelector('#panel .head')?.textContent.trim()")
            marked = state()['marked']
            # (Another floor of the building, else another building: whichever there is to tap.)
            one = '#panel .floors a[data-floor]:not([aria-current])' if marked else '#panel .levels a.pick[data-floor]'
            q(f"document.querySelector('{one}')?.scrollIntoView({{ block: 'nearest', behavior: 'instant' }})")
            other = center(one)
            if other:
                page.tap(other['x'], other['y'])
                page.wait(2.5)
                check('a tap just after the sheet is drawn down is a tap: the other floor opens', (q("document.querySelector('#panel .head')?.textContent.trim()"), state()['marked']) != (heading, marked))
            q("localStorage.removeItem('sheet')")
            page.go(f"/?floor={there['id']}", settle=3.0)
            clear_marker = lambda: json.loads(q("""(() => { const box = document.getElementById('map').getBoundingClientRect(); const side = document.querySelector('.side').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
                const icon = [...document.querySelectorAll('#map .leaflet-marker-icon .dev')].map((d) => d.closest('.leaflet-marker-icon')).find((i) => { const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
                  return x > 50 && x < box.right - 50 && y > bars.bottom + 30 && y < side.top - 40 && document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === i; });
                if (!icon) return 'null'; const r = icon.getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2 }); })()"""))
            marker = clear_marker()
            check('a device stands clear on the phone\'s map', bool(marker))
            if marker:
                page.tap(marker['x'], marker['y'])
                page.wait(2.0)
                check('a marker tapped opens in the sheet', state()['layer'].startswith('d'))
                to_floor()
                tap('.editswitch')
                page.wait(1.5)
                check('Edit tapped: Undo and Save stand on a line of their own, a finger high', json.loads(q("JSON.stringify(['undobtn', 'savebtn'].map((id) => { const r = document.getElementById(id).getBoundingClientRect(); return r.width > 100 && r.height >= 40; }))")), [True, True])
                check('...and the edit tools share the one line of the map\'s tools (the zoom buttons and Print step aside)',
                      q("new Set([...document.querySelectorAll('.mapbars button, .mapbars summary')].filter((b) => b.checkVisibility()).map((b) => Math.round(b.getBoundingClientRect().top))).size"), 1)
                marker = clear_marker() or marker             # (the edit tools have come in over the map, and the whole floor has been fitted under them)
                page.swipe(marker['x'], marker['y'], 14, 6)
                for _ in range(25):
                    if state()['save']:
                        break
                    page.wait(0.1)
                check('a marker dragged with a finger wakes Save, with no press anywhere to tell the bar', state()['save'])
                undo()
                page.wait(0.6)
                check('...and Undo takes it back', (state()['save'], state()['dirty']), (False, 0))
                # ---- the rack's front under a finger: a swipe scrolls the sheet; pressed and held, a band is taken up
                if racked:
                    open_(racked['rack'])
                    q("document.querySelector('#panel .rack .u.free').scrollIntoView({ block: 'center' })")
                    page.wait(0.4)
                    band, top = in_sight('#panel .rack .band[data-device]'), q("document.querySelector('.side').scrollTop")
                    page.swipe(band['x'], band['y'], 0, -90)
                    check('on a phone a finger swiped over a band scrolls the sheet, and takes nothing up', (q("document.querySelector('.side').scrollTop") != top, state()['save']), (True, False))
                    band, spot = in_sight('#panel .rack .band[data-device]'), json.loads(q(CLEAR))
                    if not spot:
                        print('  --  (no place on the phone\'s map stands clear of the rack and its fan: a band taken out by finger is left out)')
                    else:
                        carry(band['x'], band['y'], (spot['x'], spot['y']), lambda: saw.update(carrying()), finger=True, rest=0.7, steps=10)
                        until(lambda: state()['save'])
                        check('...pressed and held a moment, then dragged up onto the map, it is taken out of the rack', (saw['carrying'], saw['nodrop'], state()['undoes']), (True, False, f"Undo taking {band['name']} out of {racked['rack']['name']}"))
                        undo()
                    open_(racked['rack'])
                    q("document.querySelector('#panel .rack .u.free').scrollIntoView({ block: 'center' })")
                    page.wait(0.4)
                    unit, m = in_sight('#panel .rack .u.free[data-at]'), loose()
                    if m and unit:
                        carry(m['x'], m['y'], (unit['x'], unit['y']), lambda: saw.update(carrying()), finger=True, steps=12)
                        until(lambda: state()['save'])
                        check('a marker dragged by finger down into the sheet, onto an empty unit of the rack open there, goes in at that unit',
                              (saw['over'], state()['undoes']), ([f"unit {unit['at']}"], f"Undo putting {m['name']} in {racked['rack']['name']}"))
                        undo()
                    # ---- measuring by finger: the open rack's column steps aside, and a tap where it stood measures, opening nothing
                    open_(racked['rack'])
                    first, head = fan()['first'], state()['head']
                    if first:
                        tap('#measurebtn')
                        page.wait(0.4)
                        aside = fan()['places'] == 0
                        page.tap(first['x'], first['y'])
                        page.wait(0.4)
                        check('on a phone, measuring, the column steps aside and a tap where it stood opens nothing', (aside, state()['head']), (True, head))
                        tap('#measurebtn')
                        page.wait(0.5)
                        check('...and it is back when measuring stops', fan()['places'] > 0, True)
                    # ---- by finger, a tool's line at the foot of the map says "tap", and how to stop: its button again (no key)
                    tap('#measurebtn')
                    page.wait(0.4)
                    check('on a phone, the foot of the map says how to measure by finger, and how to stop, in the color of work in hand',
                          (q("document.getElementById('measurehint').textContent"), q("document.getElementById('measurehint').classList.contains('toolhint')")),
                          ('Tap two points to measure. Taps snap to room corners. Tap the button again to stop.', True))
                    tap('#measurebtn')
                    page.wait(0.4)
                    tap('#addbtn')
                    page.wait(0.5)
                    said = state()['hint']
                    tap('#addbtn')
                    page.wait(0.5)
                    check('...and so it does placing, and the line goes once the button is pressed again',
                          (said.startswith('Tap where the '), said.endswith(' should go. Tap the button again to stop.'), state()['hint']), (True, True, ''))
                    # ---- a device on the rack's column tapped with a finger that wobbles a few pixels: a tap, which opens it, and nothing moved
                    # ---- the sheet drawn up and back down under an open rack's column: the column is set out again in the room the map
                    # then has (where its rack now stands: the map is not moved for it), each time in sight and clear of the sheet
                    open_(racked['rack'])
                    page.wait(1.0)
                    whole = fan()['places']
                    grip = center('#grip')
                    page.swipe(grip['x'], grip['y'], 0, -120, steps=10)
                    page.wait(1.2)
                    up = fan()
                    grip = center('#grip')
                    page.swipe(grip['x'], grip['y'], 0, 120, steps=10)
                    page.wait(1.2)
                    down = fan()
                    check("on a phone, an open rack's column stays in sight and clear of the sheet as the sheet is drawn up, and takes the room back once it is drawn down",
                          (up['places'] > 0, up.get('inside'), up.get('covered'), down.get('inside'), down.get('covered'), up['places'] <= down['places'] <= whole), (True, True, 0, True, 0, True))
                    # ---- a device on the rack's column tapped with a finger that wobbles a few pixels: a tap, which opens it, and nothing moved
                    open_(racked['rack'])
                    page.wait(1.0)                    # (its column settled where it stands: the map may have moved to make room for it)
                    col = fan()
                    d = col.get('last')
                    check("on a phone, the open rack's column stands in sight, clear of the sheet: nothing covers any of its places", (bool(d), col.get('inside'), col.get('covered')), (True, True, 0))
                    if d:
                        page.swipe(d['x'], d['y'], 0, 6, steps=3)
                        page.wait(1.5)
                        check("on a phone, a device on a rack's column tapped by a finger that wobbles a few pixels opens it, and nothing moves", (state()['head'], state()['save']), (d['name'], False))
                    # ---- a holder swiped by finger to stand by another holder's marker stands there (the floor open, with no card over
                    # them, and seen from further out until one stands clear to be pressed and another in sight)
                    to_floor()
                    kinds, h, second = json.loads(q(f"{HOLDING}({racked['rack']['floor']})")), None, None
                    for _ in range(5):
                        h = loose(True, kinds)
                        second = h and json.loads(q(f"""(() => {{ const box = document.getElementById('map').getBoundingClientRect(); const bars = document.querySelector('.mapbars').getBoundingClientRect();
                            const i = [...document.querySelectorAll('#map .leaflet-marker-pane .leaflet-marker-icon .dev.holder')].map((d) => d.closest('.leaflet-marker-icon')).find((i) => {{ const r = i.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
                              return {json.dumps(kinds)}.includes(i.carries().device.type) && i.carries().device.id !== {h['id']} && x > box.left + 50 && x < box.right - 50 && y > Math.max(box.top, bars.bottom) + 50 && y < box.bottom - 50; }});
                            if (!i) return 'null'; const r = i.getBoundingClientRect(); return JSON.stringify({{ x: r.left + r.width / 2, y: r.top + r.height / 2 }}); }})()"""))
                        if second:
                            break
                        press('#zoomout')
                        page.wait(0.5)
                    if not second:
                        print("  --  (no two holders stand clear on the phone's map: a holder swiped by another is left out)")
                    else:
                        carry(h['x'], h['y'], (second['x'] + 8, second['y'] + 5), finger=True, steps=10)
                        until(lambda: state()['save'])
                        check("on a phone, a holder swiped to stand by another holder's marker stands there: a step, nothing refused", (state()['undoes'], state()['says']), (f"Undo moving {h['name']}", ''))
                        undo()
                    to_floor()
                # ---- stacks by finger: a device swiped right onto another's marker is stacked under it; the column's last swiped up to its top is the top
                to_floor()
                pair = None
                for _ in range(4):          # (zoomed in until two stand apart: a phone's whole floor has them close)
                    pair = json.loads(q(f"{LONERS}(2, 120, 120)"))
                    if pair:
                        break
                    press('#zoomin')
                    page.wait(0.6)
                if not pair:
                    print("  --  (no two devices stand on their own clear on the phone's map: stacks by finger are left out)")
                else:
                    a, b = pair
                    at = json.loads(q(f"{MARK}({b['id']})"))
                    carry(a['x'], a['y'], (at['x'], at['y']), lambda: page.wait(0.5), finger=True, steps=10)
                    until(lambda: state()['save'])
                    check("on a phone, a device swiped right onto another's marker is stacked under it", state()['undoes'], f"Undo stacking {a['name']} on {b['name']}")
                    page.wait(1.0)
                    q("document.querySelector('#panel .levels a.layer[data-stack]')?.scrollIntoView({ block: 'center' })")          # (the sheet shows the top of the panel: the row brought into sight)
                    page.wait(0.4)
                    row = (json.loads(q(LEVEL_AT_REST))['rows'] or [None])[0]
                    at = json.loads(q(f"{MARK}({b['id']})"))           # (let go on its middle)
                    if row and at.get('shown'):
                        carry(row['x'], row['y'], (at['x'], at['y']), lambda: page.wait(0.5), finger=True, rest=0.7, steps=12)
                        until(lambda: state()['undoes'] == f"Undo trading {a['name']} and {b['name']} in the stack")
                        check("...and its row, pressed and held by a finger, then let go on the stack's square, trades places with the top: the square is its", (state()['undoes'], json.loads(q(f"{MARK}({a['id']})")).get('square')),
                              (f"Undo trading {a['name']} and {b['name']} in the stack", True))
                    let_go()
                    to_floor()
                open_(there['computer'])
                check('no box of a form in the sheet has writing a phone would zoom in on (under 16px)',
                      q("[...document.querySelectorAll('#panel input:not([type=hidden], [type=checkbox], [type=file]), #panel select, #panel textarea')].filter((b) => b.getClientRects().length && parseFloat(getComputedStyle(b).fontSize) < 16).map((b) => b.name).join(' ')"), '')
                check('...and nothing reaches out of the sheet sideways', q("document.querySelector('.side').scrollWidth - document.querySelector('.side').clientWidth <= 1"))
                to_floor()
                # ---- a room in hand, under a finger
                open_(there['room'])
                grips = lambda: json.loads(q("""JSON.stringify((() => { const room = document.querySelector('#map path.inhand')?.getBoundingClientRect(); if (!room) return { walls: 0 };
                    const clear = (el) => { const r = el.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2; return document.elementFromPoint(x, y)?.closest('.leaflet-marker-icon') === el.closest('.leaflet-marker-icon') ? { x, y } : null; };
                    const wall = [...document.querySelectorAll('#map .wallhandle')].map(clear).find(Boolean);
                    let body = null;
                    for (let fy = 0.3; fy < 0.8 && !body; fy += 0.1) for (let fx = 0.3; fx < 0.8 && !body; fx += 0.1) { const x = room.left + room.width * fx, y = room.top + room.height * fy;
                      if (document.elementFromPoint(x, y) === document.querySelector('#map path.inhand')) body = { x, y }; }
                    const beside = body && [[90, 100], [90, -70], [-90, 70], [-90, -70], [0, 110]].map(([dx, dy]) => ({ x: body.x + dx, y: body.y + dy })).find((at) => document.elementFromPoint(at.x, at.y)?.closest('#map'));     // where a second finger lands on the map
                    return { walls: document.querySelectorAll('#map .wallhandle').length, wall: wall && { ...wall, upright: Math.min(Math.abs(wall.x - room.left), Math.abs(wall.x - room.right)) < 4 }, body, beside,
                      room: [Math.round(room.left), Math.round(room.top), Math.round(room.width), Math.round(room.height)] }; })())"""))
                grip = grips()
                if not grip.get('wall'):
                    print('  --  (no wall handle of that room stands clear on the phone: what a finger does with one is left out)')
                check('on a phone a room opened with Edit on is in hand, and the foot of the map names no key to hold', (grip['walls'] > 0, bool(state()['hint']), any(key in state()['hint'] for key in ('Alt', 'Option'))), (True, True, False))
                if grip.get('wall'):
                    for way in (24, -24):                 # (one way or the other there is room for it to go; and far enough to be a drag: a finger that barely moves has tapped)
                        wall = grips().get('wall') or grip['wall']
                        page.swipe(wall['x'], wall['y'], way if wall['upright'] else 0, 0 if wall['upright'] else way)
                        if until(lambda: state()['save'], 2.5):
                            break
                    check('a wall dragged by its handle with a finger slides: Save wakes, and the step is the wall\'s', (state()['save'], state()['undoes']), (True, 'Undo moving a wall'))
                    undo()
                    page.wait(1.0)
                if q("Boolean(document.getElementById('groundstoggle'))") and grips().get('wall'):
                    press('#groundstoggle')
                    page.wait(1.2)
                    wall, rest = grips().get('wall'), state()['undoes']
                    if wall:
                        page.swipe(wall['x'], wall['y'], 24 if wall['upright'] else 0, 0 if wall['upright'] else 24)
                        page.wait(1.5)
                    check('with Outdoor areas switched off, the first press of a finger brings them back and does no more',
                          (q("document.getElementById('groundstoggle').getAttribute('aria-pressed')"), state()['undoes'], state()['save'], grips()['walls'] > 0, state()['says'][:29]), ('true', rest, False, True, 'Outdoor areas are shown again'))
                    if q("document.getElementById('groundstoggle').getAttribute('aria-pressed')") != 'true':        # (whatever came of it, what follows starts from how things were)
                        press('#groundstoggle')
                    for _ in range(4):
                        if state()['undoes'] != rest:
                            undo()
                    page.wait(1.0)
                grip = grips()
                if not (grip.get('body') and grip.get('beside')):
                    print('  --  (no clear place on that room, or beside it, on the phone: the second finger is left out)')
                else:
                    rest, lay = state()['undoes'], grip['room']
                    page.swipe(grip['body']['x'], grip['body']['y'], 60, 40, second=(grip['beside']['x'], grip['beside']['y']))
                    page.wait(1.5)
                    check('a second finger put down while the room is dragged makes it a pinch, the map\'s: the room is where it was, in hand, and there is no step', (state()['save'], state()['undoes'], grips().get('room')), (False, rest, lay))
                    q("document.getElementById('mapsay').hidden = true; document.getElementById('mapsay').textContent = ''")          # (nothing said earlier is taken for the answer to this)
                    page.swipe(grip['body']['x'], grip['body']['y'], 60, 40)
                    page.wait(2.0)
                    check('...where the same drag by one finger is a drag of the room: it moves, or is told why it cannot go there', state()['save'] or bool(state()['says']))
                    for _ in range(3):
                        if state()['undoes'] != rest:
                            undo()
                    page.wait(0.8)
                    q("document.getElementById('mapsay').hidden = true; document.getElementById('mapsay').textContent = ''")
                    asleep = not state()['save']
                    page.swipe(grip['body']['x'], grip['body']['y'], 60, 40, hold=0.7,          # (what a long press brings, sent as the browser would send it)
                               rested=lambda: q("document.querySelector('#map path.inhand').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))"))
                    page.wait(2.0)
                    check('...and so is one begun after the finger has rested on the room, a long press, which brings a menu\'s event with it', (asleep, state()['save'] or bool(state()['says'])), (True, True))
                    for _ in range(3):
                        if state()['undoes'] != rest:
                            undo()
                    page.wait(0.8)
                to_floor()
                tap('.editswitch')
                page.wait(1.2)
            # ---- Layers on a phone: a sheet from the foot of the screen, over the panel's, the map in sight over it
            tap('#layersmenu > summary')
            page.wait(0.7)
            sheet = json.loads(q("""JSON.stringify((() => { const b = document.getElementById('layers').getBoundingClientRect(); const stage = document.querySelector('.mapstage').getBoundingClientRect();
                return { across: [Math.round(b.left), Math.round(b.right - innerWidth)], foot: Math.round(b.bottom - innerHeight), seen: (Math.min(b.top, stage.bottom) - stage.top) / innerHeight,
                  over: Boolean(document.elementFromPoint(innerWidth / 2, (b.top + b.bottom) / 2)?.closest('#layers')), tall: b.height / innerHeight }; })())"""))
            check('on a phone Layers is a sheet from the foot of the screen, as wide, over the panel\'s; the map stands in sight over it', (sheet['across'], sheet['foot'], sheet['over'], sheet['tall'] >= 0.35, sheet['seen'] > 0.3), ([0, 0], 0, True, True, True))
            before = state()['devices']
            q("document.querySelector('#layers input[data-type]').click()")
            page.wait(0.4)
            gone = state()['devices']
            q("document.querySelector('#layers input[data-type]').click()")
            page.wait(0.4)
            check('...a type switched off in it goes from the map, the sheet staying up, and comes back', (gone < before, state()['devices'], q("document.getElementById('layers').matches(':popover-open')")), (True, before, True))
            q("document.querySelector('#layers [data-close]').click()")
            page.wait(0.4)
            check('...and Close puts it away, the keyboard back on its button', (q("document.getElementById('layersmenu').open"), q("document.getElementById('layers').matches(':popover-open')"), q("document.activeElement?.parentElement?.id")), (False, False, 'layersmenu'))
            page.size(1500, 900)
        page.editing(False)
        # ---- a floor that opens as dots has no wall jacks on it: those that come as it is zoomed in say what they are,
        # and have no card left from before when Labels was switched off meanwhile
        as_dots = lambda: q("document.getElementById('map').classList.contains('dots')")
        for size in ((1200, 520), (1000, 360), (390, 560)):          # (a window small enough that the whole of it is dots)
            page.size(*size)
            page.go(f'/?floor={there["id"]}', settle=2.0)
            if as_dots():
                break
        says = "document.querySelector('#map .leaflet-tooltip.devtip')?.textContent || ''"          # (asked by the keyboard: a finger has no pointer to rest on one)
        a_jack = "document.querySelector('#map .leaflet-marker-icon:has(> .jack)')"

        def zoomed(button, until):
            for _ in range(16):
                if until() or q(f"document.querySelector('{button}').disabled"):
                    break
                press(button)
                page.wait(0.5)
            page.wait(0.5)
        if as_dots():
            zoomed('#zoomin', lambda: not as_dots())
            q(a_jack + '.focus()')
            page.wait(0.4)
            check('a wall jack of a floor that opened as dots says what it is once it has come', bool(q(says)))
            q('document.activeElement.blur()')
            press('#labeltoggle')
            page.wait(0.9)
            cards = q("document.querySelectorAll('#map .devlabel').length")
            zoomed('#zoomout', as_dots)
            press('#labeltoggle')
            page.wait(0.6)
            zoomed('#zoomin', lambda: not as_dots())
            check('...and with Labels switched off while the floor was dots, no card is left as it is zoomed in again', (cards > 0, as_dots(), q("document.querySelectorAll('#map .devlabel').length")), (True, False, 0))
        else:
            print('  --  (this floor is no dots even whole: what comes back from dots is not tried)')
        # ---- a floor drawn by hand, from nothing: there is ground about it for the next room, and nothing moves by itself
        page.size(1500, 900)
        page.editing(True)
        page.go('/settings/buildings/', settle=0.8)
        OURS = """fetch('/settings/buildings/').then((r) => r.text()).then((text) => { const page = new DOMParser().parseFromString(text, 'text/html'); const number = (box) => box?.name.match(/[0-9]+/)[0];
            return JSON.stringify([...page.querySelectorAll('textarea[name^=b][name$=-name]')].filter((box) => box.value === 'Map check').map(number).map((b) => [b, number(page.querySelector(`#floors${b} [name^=floor]`))])); })"""
        ours_now = lambda: json.loads(q(OURS))          # (each building of that name, and its floor)
        sent = lambda field, value: (q("(() => { const body = new FormData(); body.append('csrfmiddlewaretoken', UI.csrf()); " + f"body.append({json.dumps(field)}, {json.dumps(value)}); "
                                       "return fetch('/settings/buildings/', { method: 'POST', body, headers: { 'X-Requested-With': 'fetch' } }).then((r) => r.status); })()"), page.wait(0.5))
        boxes = lambda: json.loads(q("JSON.stringify([...document.querySelectorAll('#map path[role=button]')].map((p) => p.getBoundingClientRect()).map((r) => [r.left, r.top, r.width, r.height]))"))
        still = lambda a, b, by=1.5: len(a) == len(b) and all(abs(x - y) <= by for one, other in zip(a, b) for x, y in zip(one, other))

        def rectangle(left, top, right, foot):
            press('#roomshapes button[data-draw=Rectangle]')          # (chosen, and in hand at once: the tool is as it was last used, above, corner by corner)
            page.click(left, top)
            page.move((left + right) / 2, (top + foot) / 2)
            page.move(right, foot)
            page.click(right, foot)
            page.wait(1.8)
            return boxes()
        sent('newbuilding', 'Map check')
        ours = ours_now()
        check('a building is added, to draw its floor by hand', len(ours), 1)
        try:
            page.go(f'/?building={ours[0][0]}', settle=2.0)
            left, top, wide, high = json.loads(q("(() => { const r = document.getElementById('map').getBoundingClientRect(); return JSON.stringify([r.left, r.top, r.width, r.height]); })()"))
            one = rectangle(left + 120, top + high * 0.6, left + 180, top + high * 0.6 + 60)
            page.wait(0.8)
            check('its first room is drawn, and nothing moves once it is', (len(one), still(one, boxes())), (1, True))
            for _ in range(2):
                press('.legend summary')
                page.wait(0.8)
            check('...nor for the legend opened and folded again', still(one, boxes()))
            x, y, w, h = one[0]
            two = rectangle(x + w, y, x + w + 70, y + h)
            check('the second is drawn beside it, and the first stays where it was', (len(two), still(one, two[:1])), (2, True))
            page.go(f'/?building={ours[0][0]}', settle=2.0)
            check('opened again, the two fill the map, and it can still be zoomed out', (len(boxes()), boxes()[0][2] > 200, q("document.getElementById('zoomout').disabled")), (2, True, False))
            afar()
            out = boxes()
            check('...to ground enough on either side of them to draw on', min(r[0] for r in out) - left > 150 and left + wide - max(r[0] + r[2] for r in out) > 150)
            page.drag(left + wide / 2, top + high - 120, 260, 0)
            page.wait(0.6)
            check('...where the map is moved aside, the rooms going along', abs(boxes()[0][0] - out[0][0] - 260) <= 3)
            press('#editmode')
            page.wait(1.8)
            out = boxes()
            check('with Edit off the whole floor is in view again, and nothing farther', (min(r[0] for r in out) > left, max(r[0] + r[2] for r in out) < left + wide, q("document.getElementById('zoomout').disabled")), (True, True, True))
            press('#editmode')
            page.wait(1.2)
        finally:                                  # (a building with rooms is not deleted: they go first)
            for building, floor in ours:
                q(f"fetch('/api/floors/{floor}/').then((r) => r.json()).then((f) => Promise.all(f.rooms.map((room) => fetch(`/api/rooms/${{room.id}}/`, {{ method: 'DELETE', headers: {{ 'X-CSRFToken': window.UI.csrf() }} }})))).then((all) => all.length)")
            page.go('/settings/buildings/', settle=0.8)
            for building, floor in ours:
                sent(f'b{building}-remove', 'on')
        check('...and the building is deleted again with them', ours_now(), [])
        page.editing(False)
        # ---- the keyboard on Help, in the panel's foot, which is drawn again with the panel
        page.size(1500, 900)
        page.go(f"/?floor={there['id']}", settle=2.0)          # (from the Settings page, where that building went)
        to_floor()
        q("document.querySelector('#panel .rowlist a, #panel a[data-device], #panel a.layer.pick[data-type]').click()")
        page.wait(1.0)
        level = state()['layer']
        q("document.querySelector('#help > summary').focus()")
        page.key('Escape')
        page.wait(1.0)
        check('Esc with the keyboard on Help goes a level up, and the keyboard stays on Help', (state()['layer'] != level, q("document.activeElement?.matches?.('#help > summary')")), (True, True))
        check('nothing made by this is left: the floor has the devices, wall jacks and rooms it had', holds(), held)
        # (The devices it added under a name typed for them, Review Probe 1 and 2, put that name in the catalog as a model of
        # its own, as typing a new name does; Undo took the devices back, and the models are deleted here as Inventory
        # deletes one, those of them that nothing records.)
        probes = lambda: json.loads(q("fetch('/api/models/?q=Review%20Probe').then((r) => r.json()).then((d) => JSON.stringify(d.models"
                                      ".filter((m) => !m[1] && /^Review Probe \\d+$/.test(m[2]) && !m[m.length - 1]).map((m) => m[0])))"))
        typed = probes()
        if typed:
            q("(() => { const body = new FormData(); " + ''.join(f"body.append('m{pk}-remove', 'on'); " for pk in typed)
              + "body.append('csrfmiddlewaretoken', UI.csrf()); return fetch('/inventory/', { method: 'POST', body, headers: { 'X-Requested-With': 'fetch' } }).then((r) => r.status); })()")
        check('...nor in the catalog: the models typed for the devices it added are deleted with them', probes(), [])
        for problem in page.problems:
            print('WRONG the page said:', problem)
        wrong += page.problems
    print('Everything went as it should.' if not wrong else f'{len(wrong)} things went wrong.')
    sys.exit(1 if wrong else 0)


if __name__ == '__main__':
    main()
