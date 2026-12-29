/* The map page. Coordinates are feet; Leaflet's "lat" is y and "lng" is x.

   In this order (each part begins with a line of dashes and its name):
     small helpers                     talking to the server              state: what the page keeps in mind
     map: the map itself               the view: how far it goes          nothing is saved until Save (and Undo)
     rooms                             outdoor areas                      devices
     what a camera sees                a holder, spread out               where a dropped marker lands
     wall jacks                        labels                             cables and their routes
     the Layers box                    loading a floor                    side panel: its building blocks
     a photo of the real thing         a room                             pieces the device and jack panels share
     what a holder holds               a device, and its files            a wall jack
     walls                             a room in hand                     edit mode: drawing a room, placing
     measuring                         the phone's sheet                  the map's buttons
     search                            keys, and start
   Plain geometry is in geometry.js, the wheel and pinch in gestures.js, the model picker in picker.js. */
(() => {
  // ---------- small helpers ----------
  const cfg = JSON.parse(document.getElementById('config').textContent);
  const $ = (id) => document.getElementById(id);
  // What this login is shown, as its permissions say (the server decides what it is sent; these only tidy the page):
  // notes, photos and serial numbers; how things are wired; who has what; network addresses.
  const { details, wiring, equipment } = cfg;
  const editor = cfg.editor;                  // may edit the map; wiring progress and jack counts are an editor's business too
  document.body.classList.toggle('nojacks', !wiring);        // no jacks are sent to this login, so no switch for them either
  const { esc, csrf, cookie, setCookie, token, ms, calm, fitName, asDrawn } = window.UI;       // the design core's script (ui.js): what every script builds with
  // The colors the map draws in are the design core's (tokens.css), asked for by name: none is written here.
  // (Each is asked for once. Asking has the browser bring every style on the page up to date first, and a floor's
  // hundreds of markers each ask for theirs as they are made.)
  const tones = new Map();
  const tone = (name) => { if (!tones.has(name)) tones.set(name, token(`--${name}`)); return tones.get(name); };
  const inPx = (name) => parseFloat(tone(name)) * (tone(name).trim().endsWith('rem') ? parseFloat(getComputedStyle(document.documentElement).fontSize) : 1);          // (a length, as large as the reader's own text size makes it)
  // (When the page's theme changes, light to dark or back, they are asked for again as they are next needed. What
  // stays on the map is not drawn in them: it takes its colors from the stylesheets, and changes with the page.)
  document.addEventListener('themed', () => tones.clear());
  const ICONS = cfg.icons;          // one icon set for the whole app: inventory/icons.py
  const iconSvg = (name) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
    stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.other}</svg>`;
  const ui = (name) => `<span class="ico">${iconSvg(name)}</span>`;
  // The map's help, as {% help %} makes every page's: called Help, in the panel's foot whatever is open in the panel
  // (fill), and open on every page or on none (ui.js keeps which: it is drawn again with the panel, and Edit switched draws it again).
  const helpBlock = (body) => `<details class="fold" id="help" ${window.helpOpen?.() ? 'open data-kept' : ''}><summary>${ui('help')}<span>Help</span><span class="chev">${ui('chevron')}</span></summary>
    <div class="helpbody">${body}</div></details>`;
  // A device marker; devices on Wi-Fi carry a small wave badge on the corner.
  // A rack's, a cart's or a shelf's is square, wherever its type's mark is shown, and so is a stack's (square: in its
  // top's icon and color); each carries on its other corner how many devices it counts (see countOf).
  const badge = (t, extra = '', wifi = false, n = 0, square = HOLDERS.includes(t.role)) => `<div class="dev${extra}${square ? ' holder' : ''}" style="--tint:${safeColor(t.color, tone('of-device'))}"
    title="${esc(t.name || '')}">${iconSvg(t.icon)}${wifi ? `<span class="waves" title="On Wi-Fi">${iconSvg('wifi')}</span>` : ''}${n ? `<span class="count">${n}</span>` : ''}</div>`;

  const safeColor = (c, fallback) => (/^#[0-9a-f]{6}$/i.test(c || '') ? c : fallback);
  // The kinds of cable there are, each with its color and the way its line is broken while it is not picked out
  // (the server's list: cables.KINDS). Building wiring (network, phone) runs from a wall jack to a panel port;
  // a jack of any other kind runs straight to a device.
  const CABLES = new Map(cfg.cables.map(([key, label, color, dashes, toPanel]) => [key, { key, label, color: safeColor(color, tone('of-device')), dashes, toPanel }]));
  const kindOfCable = (key) => CABLES.get(key) || CABLES.get('other');
  const howMany = (n, one) => `${n.toLocaleString('en-US')} ${one}${n === 1 ? '' : 's'}`;        // "1 cable", "3 cables"
  const grouped = (n) => n.toLocaleString('en-US');           // a size likewise: "54,000 sq ft"
  const { round, area, inside, apart, reach, size, rectOf, labelBox, overlaps, pathLength, straight, shiftSegment } = window.geo;      // geometry.js

  const store = {
    get(key, fallback) {
      try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private window */ }
    },
  };

  // ---------- talking to the server ----------
  // Which saved version of each room, device and jack this page last saw, as its panel shows it. What is typed there
  // says which, so the server can refuse to overwrite a change someone else made in the meantime.
  const stamps = new Map();
  // And where each thing stood and ran as this page last took the floor as saved, which a Save sends with what it moves
  // (lastSeen). Taken only with the floor itself (loadFloor, adopt, takeIn), never from what a panel asks for: of
  // something moved here and not yet saved, it stays where it was moved from, whatever is seen of it since.
  const placeSeen = new Map();
  const justMade = new Set();       // what this page has asked the server to make: "devices12", "jacks7"
  const VIEW = cfg.view;            // a camera's view: what it starts as and what it may be set to (the server's: Device.VIEW)
  // quiet: a refusal is the caller's to deal with, not shown; gone: likewise, but only where what was asked for is no
  // longer there (404); title: what its message is headed. What is thrown says the answer's status.
  async function call(method, url, data, { quiet = false, gone = false, title = '' } = {}) {
    const thing = (url.match(/^\/api\/(devices)\/(\d+)\/$/) || []).slice(1).join('');          // (what is changed at its own address: a panel port recorded at once)
    if (method === 'PATCH' && thing && stamps.has(thing)) data = { ...data, seen: stamps.get(thing) };
    let res;
    try {
      res = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
        body: data ? JSON.stringify(data) : undefined,
      });
    } catch (e) {                       // no answer at all: the network, or the server itself
      if (!quiet) window.tell('The server did not respond. Check the connection and that the server is running.', title || (method === 'GET' ? 'Could not load' : 'Not saved'));
      throw e;
    }
    const out = await res.json().catch(() => ({ error: res.redirected ? 'You have been logged out. Log in again in another tab, then try again here.'
      : `The server answered with an error (${res.status}).` }));
    if (!res.ok || res.redirected) {
      const theirs = quiet || (gone && res.status === 404);          // (the caller's to deal with: nothing is said or done here)
      // Someone else's change (409), or the thing is no longer there (404): the map shows how things stand now.
      // With something typed and not saved, what was typed stays to be read (or copied) until Undo is pressed.
      const stale = [404, 409].includes(res.status) && floor && !theirs;
      const next = !stale || res.status === 404 ? '' : panelDirty() ? ' Press Undo to see their version, then make your change again if it is still needed.'
        : ' The map now shows their version. Make your change again if it is still needed.';
      if (!theirs) window.tell((out.error || `The server answered with an error (${res.status}).`) + next, title || (method === 'GET' ? 'Could not load' : 'Not saved'));
      if (stale && !panelDirty()) putRight(); else if (stale) behind = true;          // (see behind: shown once what is typed has been let go of)
      throw Object.assign(new Error(out.error), { status: res.status, met: out.theirs });          // (met: which things a Save moved that someone else has saved since: giveWay)
    }
    const kind = (url.match(/^\/api\/(rooms|devices|jacks)\//) || [])[1];
    if (kind && out.stamp) stamps.set(kind + out.id, out.stamp);
    Object.entries(out.stamps || {}).forEach(([key, stamp]) => stamps.set(key, stamp));        // (what else it marked as changed: what is on a switch port whose state was set)
    if (kind && method === 'POST' && out.id) justMade.add(kind + out.id);        // (see remember: a step that makes something knows which thing it made)
    return out;
  }

  // What the page keeps of a device and of a wall jack: what the map draws, labels and counts, plus a key ("d5",
  // "j3") by which its marker, its cable and the selection know it. Everything else about one is asked for
  // when its panel is opened.
  const pick = (d) => ({
    key: `d${d.id}`, kind: 'd',
    id: d.id, name: d.name, type: d.type, x: d.x, y: d.y, room: d.room,
    ip: d.ip, dhcp: d.dhcp, connection: d.connection, route: d.route, traced: d.traced,
    aim: d.aim, spread: d.spread, reach: d.reach, holder: d.holder ?? null, slot: d.slot ?? null, units: d.units ?? null,
    place: d.place ?? null,             // (its place in a stack, under its top: 1 just under it)
    taken: d.taken || [],               // (a rack's units that what this login is not shown takes: [[slot, units]])
    model: d.model || '',               // (said under its name where its holder lists it: whatIs)
  });

  const pickJack = (j) => ({
    key: `j${j.id}`, kind: 'j',
    id: j.id, label: j.label, cable: j.kind, x: j.x, y: j.y, room: j.room, state: j.state,
    panel: j.panel, panel_port: j.panel_port, switch: j.switch, port: j.port,
    route: j.route, route_notes: j.route_notes,
  });

  // One of a device's other cables (HDMI to a projector, a phone line to its jack). It has no place of its own:
  // it starts where its device stands and ends where what it runs to does, wherever those are moved.
  const pickCable = (c) => ({
    key: `c${c.id}`, kind: 'c',
    id: c.id, cable: c.kind, device: c.device, to_device: c.to_device, to_jack: c.to_jack, route: c.route,
    get from() { return floor.devices.find((d) => d.id === this.device); },
    get far() { return this.to_jack ? floor.jacks.find((j) => j.id === this.to_jack) : floor.devices.find((d) => d.id === this.to_device); },
    get x() { return this.from?.x; },
    get y() { return this.from?.y; },
  });

  // ---------- state ----------
  let floor = null;                 // data for the floor on screen
  let types = new Map();            // id -> device type
  let editing = editor && Boolean(document.getElementById('editmode')?.checked);         // the bar's Edit switch, remembered between pages
  // A role that manages device and model files adds them in a device's panel, Edit on or not (adding); and, with the
  // Edit switch on, deletes them (filing). One that does not edit the map has the switch for that alone.
  const adding = cfg.deviceFiles === 'edit';            // (Add files, Edit on or not: adding needs no Edit, which is for deleting them)
  let filing = adding && Boolean(document.getElementById('editmode')?.checked);
  let placing = false;
  let moving = null;                // the device the next click on the map will move (see startMoving)
  let measuring = false;
  let routing = null;               // set while a cable is being drawn: { owner, points, line }
  // The kinds of cable switched off in Layers: of those, only the cables of what is selected are drawn. (Every
  // kind is shown until it is switched off, a kind first met on some later floor included.)
  const hiddenCables = new Set(store.get('hiddenCables', []));
  let related = new Set();          // devices whose cables are lit up
  const routeLines = new Map();     // cable key ("d5" device, "j3" jack) -> line
  let selectedKey = null;           // what is open in the panel: "d5", "j3" or nothing
  const FRONT = 900;                // (over every marker, under a holder's fan: 1000)
  let raised = [];                  // [marker, its own zIndexOffset]: what was brought in front for what is open
  let wanted = 0;                   // counts what the panel was asked to show, so a slow answer never paints over a newer one
  let loading = 0;                  // likewise for floors
  let reopen = () => showFloorSummary();          // draws again whatever the panel is showing
  let came = null;                  // the list what is open was opened from (showKind), while it is one of that list: its line stands in the trail
  let aimHandle = null;             // the handle that aims the camera open in the panel (see showAimHandle)
  let previewed = null;             // the device whose cone is drawn from boxes not yet saved
  let aimFollow = null;             // draws that cone again from the boxes, when something under it has moved
  const jackMarkers = new Map();    // jack id -> marker (jacks on one wall plate share a marker)
  let showJacks = store.get('showJacks', true);
  const noLabel = new Set(store.get('noLabel', []));   // device types (and 'jack') left unlabeled when Labels is on
  let showLabels = store.get('showLabels', false);   // name and address beside every marker, on screen and on paper
  let freeform = store.get('freeform', false);        // cables at any angle, instead of the eight compass directions
  let showSizes = store.get('showSizes', false);
  let showViews = store.get('showViews', true);        // the cameras' view cones (the cone of the camera that is open is shown either way)
  let showGrounds = store.get('showGrounds', false);   // the outdoor areas, and what stands out on them (off, as they start: a plan of the building alone)
  const roomLayers = new Map();     // room id -> polygon
  const markers = new Map();        // device id -> marker
  const hidden = new Set(store.get('hiddenTypes', []));
  let underlayLayer = null;

  // ---------- map ----------
  // The map can be turned in quarter turns. Everything is stored north-up in feet; only the way feet become
  // screen positions changes, so nothing else in this file needs to know which way is up.
  const PROJECT = [(ll) => new L.Point(ll.lng, ll.lat), (ll) => new L.Point(ll.lat, -ll.lng),
    (ll) => new L.Point(-ll.lng, -ll.lat), (ll) => new L.Point(-ll.lat, ll.lng)];
  const UNPROJECT = [(p) => new L.LatLng(p.y, p.x), (p) => new L.LatLng(p.x, -p.y),
    (p) => new L.LatLng(-p.y, -p.x), (p) => new L.LatLng(-p.x, p.y)];
  const turnedCrs = (q) => L.extend({}, L.CRS.Simple, {
    projection: { project: PROJECT[q], unproject: UNPROJECT[q], bounds: L.bounds([-1e6, -1e6], [1e6, 1e6]) },
  });
  const turns = store.get('turns', {});        // floor id -> quarter turns clockwise (1 = north points right)
  let turn = 0;
  const sideways = () => turn % 2 === 1;
  // On a phone the panel is a sheet under the map: open as tall as it was left (a share of the room there is), or folded
  // to its top line. That is kept, and put so before the map is made: the map is first measured in the room it will
  // have. (How it is drawn up and down: the phone's sheet, under the map's buttons.)
  const side = document.querySelector('.side');            // (the panel: beside the map on a wider screen, under it on a phone)
  let sheet = (({ low, at } = {}) => ({ low: low === true, at: Number(at) > 0 ? Number(at) : null }))(Object(store.get('sheet', {})));
  // (Folded, it is its top line and does not scroll, whatever it was scrolled to: map.css. Opened again, it is read from
  // its top, not where it stood before: a browser would put it back there.)
  const folded = (low) => {
    const opens = !low && document.body.classList.contains('sheet-low');
    document.body.classList.toggle('sheet-low', low);
    if (opens) side.scrollTop = 0;
  };
  const setSheet = (low, at = sheet.at) => {
    sheet = { low, at };
    folded(low);
    $('grip').setAttribute('aria-expanded', !low);
    side.style.flexBasis = low || !at || !cfg.floors.length ? '' : `${at}%`;          // (a new installation's welcome takes the room it is given)
    store.set('sheet', sheet);
  };
  setSheet(sheet.low);
  // The rooms, cables and views are drawn a view's width and height beyond what is in sight on every side (the
  // library's own margin is a tenth of that): a drag, a swipe or a zoom out of up to that much has them there
  // already, rather than bare map until they are drawn again when it ends.
  L.SVG.mergeOptions({ padding: 1 });
  // A drag stops at the limits as every other move does (see the view). The library works out where it stops as
  // though its limits were wider than the view and stood the right way up: a view larger than them (the whole
  // floor) it would let be dragged about by the difference, and a turned map past them, to be put back after.
  const dragStart = L.Map.Drag.prototype._onDragStart;
  L.Map.Drag.include({
    _onDragStart() {
      dragStart.call(this);
      const b = this._map.options.maxBounds;
      if (!this._offsetLimit || !b) return;
      const size = this._map.getSize();
      const [p, q] = [b.getNorthWest(), b.getSouthEast()].map((ll) => this._map.latLngToContainerPoint(ll));
      const stops = (axis) => {
        const lo = Math.min(p[axis], q[axis]); const hi = Math.max(p[axis], q[axis]);
        return hi - lo < size[axis] ? [size[axis] / 2 - (lo + hi) / 2, size[axis] / 2 - (lo + hi) / 2] : [size[axis] - hi, -lo];
      };
      const [x, y] = [stops('x'), stops('y')];
      this._offsetLimit = L.bounds([x[0], y[0]], [x[1], y[1]]);
    },
  });
  // A pinch by finger is let go where the limits hold it (see the view), whether or not its last step was drawn, and
  // it is over as the fingers lift: its last step is drawn and the map laid out, at once. (The library ends one with
  // a zoom of a quarter second to the nearest level it snaps to; there is none here, zoomSnap is 0, and for that
  // quarter second the picture stood stretched as the pinch left it. Its own end, as the copy in vendor/ has it,
  // 1.9.4, but for that.)
  const touchEnd = L.Map.TouchZoom.prototype._onTouchEnd;
  L.Map.TouchZoom.include({
    _onTouchEnd() {
      const m = this._map;
      if (!this._moved || !this._zooming || !this._center) return touchEnd.call(this);
      if (m.options.maxBounds) this._center = m._limitCenter(this._center, m._limitZoom(this._zoom), m.options.maxBounds);
      this._zooming = false;
      L.Util.cancelAnimFrame(this._animRequest);
      L.DomEvent.off(document, 'touchmove', this._onTouchMove, this);
      L.DomEvent.off(document, 'touchend touchcancel', this._onTouchEnd, this);
      m._move(this._center, m._limitZoom(this._zoom), { pinch: true, round: false });
      m._moveEnd(true);
      return undefined;
    },
  });
  const map = L.map('map', {
    crs: turnedCrs(0), zoomControl: false, minZoom: -2, maxZoom: 5, zoomSnap: 0, zoomDelta: 0.5, attributionControl: false,
    scrollWheelZoom: false, maxBoundsViscosity: 1, bounceAtZoomLimits: false,
    trackResize: false,             // (the map's box is watched instead, whatever changes it: see the view)
    zoomAnimation: !calm.matches, fadeAnimation: !calm.matches, markerZoomAnimation: !calm.matches,         // (whoever has asked for less movement gets the new view at once)
  });

  window.mapGestures(map, store, () => Boolean(inHand?.held || carried || handleHeld));         // (the map keeps still while something of a room is dragged, anything carried, or a handle: see hand, takeUp, cutShort)
  map.setView([100, 100], 1);
  const roomGroup = L.featureGroup().addTo(map);
  const routeGroup = L.featureGroup().addTo(map);
  const handleGroup = L.layerGroup().addTo(map);     // drag squares on the selected cable, edit mode only
  const jackGroup = L.featureGroup().addTo(map);
  const deviceGroup = L.featureGroup().addTo(map);
  const SNAP = 12;                  // how near, in pixels, a corner being drawn or dragged catches on a corner or an edge
  // The drawing library is sent only to a login that may change the map (map.html): for anyone else there is no
  // map.pm, and nothing is ever being drawn.
  const drawingRoom = () => Boolean(map.pm?.globalDrawModeEnabled());
  map.pm?.setGlobalOptions({ snappable: true, snapDistance: SNAP, tooltips: false });         // (for what is drawn; a room in hand is told when it is taken in hand. No words of the library's own beside the pointer: the line at the map's foot says how, in the app's)

  // The map moved for the reader (to what was opened, to make room for a holder's column) takes as long as any
  // surface that moves (--t-3), where the library's own pans take a quarter of a second; and for whoever has asked
  // their system for less movement it is simply there. That is asked each time: the setting can change while the map
  // is open. more: the move's own options, as the library takes them.
  const moved = (more = {}) => { const t = ms('--t-3') / 1000; return { duration: t, pan: { duration: t }, ...more, ...(calm.matches ? { animate: false } : {}) }; };
  // The map's own zooming and fading stop then too. (They stay stopped until the page is asked for again, should the
  // setting be changed back: the library sets up what moves as each thing is put on the map, and not again.)
  calm.addEventListener('change', () => {
    if (!calm.matches) return;
    map._zoomAnimated = false;
    map._fadeAnimated = false;
  });

  map.on('mousemove', (e) => {
    $('coords').textContent = editing || measuring ? `${round(e.latlng.lng)} ft, ${round(e.latlng.lat)} ft` : '';
  });
  // Where a room's label goes: worked out once per outline, since it only changes when the outline does.
  function boxOf(room) {
    if (room.boxFor !== room.points) { room.box = labelBox(room.points); room.boxFor = room.points; }
    return room.box;
  }
  // A label stands at a set place: centered on its point, or to one side of it. The map library works that place
  // out by measuring the label, every time it puts one anywhere, and measuring one straight after moving another
  // has the browser lay the page out again for each: with a floor's hundred room names, hundreds of times as the
  // floor opens and again at every zoom. So nothing is measured as a label is placed. A room's name is centered
  // by the size it was last measured at, all the names in one pass (fitLabels); a label to one side of its point
  // is moved there by the stylesheet, by a share of its own size (map.css: .sided).
  // (A label left to pick its own side, as one that follows the pointer is, is still measured: it is alone.)
  const measuredPlace = L.Tooltip.prototype._setPosition;
  L.Tooltip.include({
    _setPosition(pos) {
      const side = this.options.direction;
      const el = this._container;
      const at = pos.add(L.point(this.options.offset)).add(this._getAnchor());
      if (side === 'center') L.DomUtil.setPosition(el, this._half ? at.subtract(this._half) : at);
      else if (['top', 'bottom', 'left', 'right'].includes(side)) {
        if (!el.classList.contains(`leaflet-tooltip-${side}`)) {
          el.classList.remove('leaflet-tooltip-top', 'leaflet-tooltip-bottom', 'leaflet-tooltip-left', 'leaflet-tooltip-right');
          el.classList.add('sided', `leaflet-tooltip-${side}`);          // (sided: map.css moves it to that side of its point, by its own size)
        }
        L.DomUtil.setPosition(el, at);
      } else measuredPlace.call(this, pos);
    },
  });
  // A step of a pinch puts each label in its place (the library's 'zoom'), but a room's name too small to show (tiny:
  // map.css hides it) is left where it is: zoomed out, that is most of a floor's names (some 250 of a large floor's 270),
  // and each one moved is one more for the browser to work out again in every frame the pinch lasts. It is put in its
  // place again as it shows (fitLabels).
  const placeLabel = L.Tooltip.prototype._updatePosition;
  L.Tooltip.include({ _updatePosition(e) { if (e?.pinch && this._container?.classList.contains('tiny')) return; placeLabel.call(this); } });
  // A marker whose words are taken off (an open holder's: its devices' names are on its column) keeps the library's
  // listener that shows them to the keyboard, and a press on it, which gives it the keyboard, would show words it no
  // longer has and fail: it shows nothing. (The library's own, 1.9.4: Layer's _addFocusListenersOnLayer, guarded.)
  L.Layer.include({
    _addFocusListenersOnLayer(layer) {
      const el = typeof layer.getElement === 'function' && layer.getElement();
      if (!el) return;
      L.DomEvent.on(el, 'focus', function () { if (!this._tooltip) return; this._tooltip._source = layer; this.openTooltip(); }, this);
      L.DomEvent.on(el, 'blur', this.closeTooltip, this);
    },
  });
  // Keep each room label inside its room: wrap to the room's width, drop the
  // second line when the room is short, and hide it when the room is tiny.
  // (A label already fitted to its room as the room now stands on the screen, with the words it now has, is left as
  // it is: when nothing of the rooms has changed, a device moved, nothing is measured.)
  // Measuring is what this costs: the first size asked for has the browser work out the map's styles and layout then
  // and there (at a zoom's end, all of what the library has just moved: hundreds of markers and names), and again as
  // the frame is drawn. So as little is measured as can be: nothing of a name too small to show; and nothing of a name
  // that fits whole, whose own size is kept from when it was last measured with room to spare (natural: for the words
  // it has, at the browser's zoom there is). Only a name that must fold onto more lines, be written smaller or lose its
  // second line is measured, in one pass; where none must, nothing is asked, and the frame is worked out once.
  // later: at the end of an animated zoom, where every marker and name has just been moved: a name that must be measured
  // keeps its fit two frames more, to be measured where nothing else is left to work out (and on paper, or at a pinch's
  // end, it is measured at once).
  // ahead: the zoom a step of a pinch on its way out is going to, fitted for before the step moves anything (see the
  // view): each name is then put in its place with the rest of the step, by the size given it here; otherwise each
  // is put in its place here.
  const said = (tip) => `${tip._content}|${window.devicePixelRatio}`;
  const firstLine = (el) => ({ w: el.firstElementChild.offsetWidth, h: el.firstElementChild.offsetHeight });          // (a room's number: what is left of a name that has no place for more, see dodgeNames)
  const DIGITS = 0.7;               // (so much of a line's height is what is written in it)
  let fitZoom = null;               // (the zoom the names were last fitted for)
  function fitLabels(views = true, ahead = null, later = false) {
    if (!floor || laying) return;
    const now = typeof ahead !== 'number';
    if (views && now) drawViews();         // (the same moments, a room changed or the zoom did, are when the cameras' cones need drawing again)
    if (onPaper) { namesOnPaper(); return; }
    fitZoom = now ? map.getZoom() : ahead;
    const pxPerFoot = map.getZoomScale(fitZoom, 0);
    const turned = sideways();
    // Every label is written, then every label is measured, a pass at a time: measuring one straight after
    // changing another makes the browser lay the whole map out again for each room.
    const labels = [];
    let waits = false;
    floor.rooms.forEach((room) => {
      const tip = roomLayers.get(room.id)?.getTooltip();
      const el = tip?.getElement();
      if (!el || !tip._map) return;             // (a room that is not on the map just now, an outdoor area switched off, keeps its label for when it is back)
      const box = boxOf(room);
      const w = (turned ? box.h : box.w) * pxPerFoot;
      const h = (turned ? box.w : box.h) * pxPerFoot;
      const to = `${w} ${h} ${tip._content}`;
      if (el.fittedTo === to) return;
      el.fittedTo = to;
      // (Nothing is written to a name that is to stay as it is: what is written has the browser lay it out again,
      // read or not, and a zoom's last frame would lay out every name of the floor for the few that changed.)
      const marks = el.classList;
      if (w < 30 || h < 14) {                   // too small a room to write in: out of sight, and not measured
        if (!marks.contains('tiny')) { marks.remove('small', 'short'); marks.add('tiny'); }
        return;
      }
      const most = Math.max(w - 8, 0);          // (its neighbor's name is as far from the wall: two never read as one)
      const high = h - 2;
      const own = el.natural?.said === said(tip) ? el.natural : null;
      if (own && own.wide <= most - 1 && own.h <= high) {          // it fits whole, as it did when it was measured: nothing to measure
        const wide = `${own.wide}px`; const half = L.point(own.w / 2, own.h / 2, true);
        if (el.style.width !== wide) el.style.width = wide;
        if (el.style.maxWidth) el.style.maxWidth = '';          // (its width is its own, and less than its room's)
        const unseen = marks.contains('tiny');       // (out of sight until now: a pinch may have left it where it stood, see placeLabel)
        if (marks.contains('small') || marks.contains('short') || unseen) marks.remove('small', 'short', 'tiny');
        if (!marks.contains('fitted')) marks.add('fitted');
        if (!tip._half || !tip._half.equals(half) || unseen) { tip._half = half; if (now) tip._updatePosition(); }
        return;
      }
      if (later) { el.fittedTo = ''; waits = true; return; }       // (as it stands until then: see later)
      // (As wide as the name and no wider than the room, map.css, as it is measured: a name that fits either way
      // comes out as it was, and nothing in it moves.)
      el.style.maxWidth = `${most}px`;
      el.style.width = '';
      marks.remove('small', 'short', 'tiny');
      labels.push({ tip, el, high, most });
    });
    // Each is centered on its place by its size as it now stands, whole, and keeps that width (a name that goes on
    // to lose its second line, or to be written smaller, keeps its first where it was: the room's number does not
    // jump as the map is zoomed).
    labels.forEach((label) => {
      const w = label.el.offsetWidth; const h = label.el.offsetHeight;
      label.half = L.point(w / 2, h / 2, true); label.wide = Math.ceil(label.el.getBoundingClientRect().width);
      label.el.first = firstLine(label.el);
      if (!w && !h) label.el.fittedTo = '';        // (not laid out just now: fitted again next time)
      else if (label.wide <= label.most - 1) label.el.natural = { said: said(label.tip), w, h, wide: label.wide };       // (not held in by its room: its own size, kept)
    });
    let open = labels;
    for (const step of ['small', 'short', 'tiny']) {
      open = open.filter(({ el, high }) => el.offsetHeight > high || el.scrollWidth > el.clientWidth + 1);       // those that still spill
      open.forEach(({ el, most }) => { el.classList.add(step); if (step === 'short') el.style.maxWidth = `${most + 4}px`; });          // (a number alone may come nearer the walls)
    }
    // (Each put in its place last: nothing is measured after, so the page is not laid out again for it here. One written
    // smaller, or left with its number alone, begins where the whole of it began: lower, where that is on the wall.)
    labels.forEach(({ tip, el, high, most, half, wide }) => {
      if (el.classList.contains('short')) wide = Math.max(wide, Math.min(el.first.w, most + 4));
      half = L.point(Math.round(wide / 2), Math.round(Math.max(el.first.h / 2, Math.min(half.y, high / 2))));
      el.style.width = `${wide}px`; tip._half = half; el.classList.add('fitted'); if (now) tip._updatePosition();
    });
    if (now) dodgeNames();
    if (!floor.learning) { floor.learning = true; idle(learnNames); }
    // (The frame after this one is drawn. A zoom begun meanwhile leaves them: its own end fits them, their fittedTo still clear.)
    if (waits) requestAnimationFrame(() => requestAnimationFrame(() => { if (!map._animatingZoom) fitLabels(false); }));
  }
  // On paper every room has its name: a page comes no closer. What has no place for it as the screen writes it is given
  // one: smaller than a screen shows well (fine), or up the room, where that is taller than it is wide (upright). A room
  // too small for all of it has its number alone, or a letter, and the rest is listed (keyed), under the plan or on a
  // page after it: see where it is printed.
  const WHOLE = [[], ['small'], ['upright'], ['small', 'upright'], ['fine'], ['fine', 'upright']];
  const ALONE = [['short'], ['short', 'small'], ['short', 'fine'], ['short', 'fine', 'upright']];
  const LETTERS = 'abcdefghjkmnpqrstuvwxyz';       // (none that is taken for a figure, or a figure for it)
  let keyed = [];                   // ([what stands in the room, what it stands for], as last written)
  function namesOnPaper() {
    const pxPerFoot = map.getZoomScale(map.getZoom(), 0);
    const turned = sideways();
    const names = floor.rooms.map((room) => {
      const tip = roomLayers.get(room.id)?.getTooltip();
      const el = tip?.getElement();
      if (!el || !tip._map || !el.textContent) return null;
      const box = boxOf(room);
      const number = Boolean(room.number);
      const words = [...el.children].map((part) => part.textContent).filter(Boolean);          // (what it says, its number first where it has one)
      return { tip, el, number, words, w: Math.floor((turned ? box.h : box.w) * pxPerFoot - 4), h: Math.floor((turned ? box.w : box.h) * pxPerFoot - 3) };
    }).filter(Boolean);
    const write = ({ el, w, h }, as) => {
      el.classList.remove('small', 'short', 'tiny', 'bare', 'fine', 'upright', 'keyed');
      el.classList.add('fitted', ...as);
      const up = as.includes('upright');
      Object.assign(el.style, { width: '', maxWidth: up ? '' : `${Math.max(w, 1)}px`, maxHeight: up ? `${Math.max(h, 1)}px` : '', translate: '' });
    };
    const spills = ({ el, w, h }) => el.offsetWidth > w || el.offsetHeight > h || el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1;
    // (One way after another, all the names that still spill at a time: written, then measured.)
    const without = (list, ways) => ways.reduce((open, as) => { open.forEach((name) => write(name, as)); return open.filter(spills); }, list);
    const left = without(names, WHOLE);
    const numbered = left.filter((name) => name.number);
    const unplaced = new Set([...without(numbered, ALONE), ...left.filter((name) => !name.number)]);
    if (printing && !printing.list) { unplaced.forEach((name) => write(name, ['tiny'])); unplaced.clear(); }          // (no list to say what a letter stands for: a room with no place for its number has nothing in it)
    keyed = numbered.filter((name) => !unplaced.has(name) && name.words.length > 1).map(({ words }) => [words[0], words.slice(1).join(' ')])
      .sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true }));
    if (printing && !printing.list) keyed = [];
    const at = new Map([...unplaced].map((name) => [name, map.latLngToContainerPoint(name.tip.getLatLng())]));
    const BAND = 60;                // (lettered as a page is read: across, a band of it at a time)
    [...unplaced].sort((a, b) => Math.floor(at.get(a).y / BAND) - Math.floor(at.get(b).y / BAND) || at.get(a).x - at.get(b).x).forEach((name, i) => {
      const letter = (LETTERS[Math.floor(i / LETTERS.length) - 1] || '') + LETTERS[i % LETTERS.length];
      write(name, ['keyed']);
      Object.assign(name.el.style, { maxWidth: '', maxHeight: '' });
      name.el.dataset.key = letter;
      keyed.push([letter, name.words.join(' ')]);
    });
    names.forEach((name) => { name.wide = name.el.offsetWidth; name.high = name.el.offsetHeight; });
    names.forEach(({ tip, el, wide, high }) => { tip._half = L.point(wide / 2, high / 2, true); el.first = { w: wide, h: high }; el.fittedTo = ''; el.natural = null; tip._updatePosition(); });
    // (Two letters side by side in rooms narrower than they are read as one: the one goes up its room, the other down.)
    const marks = [...unplaced].map((name) => ({ ...name, ...at.get(name), up: 0 })).sort((a, b) => a.x - b.x);
    marks.forEach((b, i) => marks.slice(0, i).forEach((a) => {
      if (b.x - a.x >= (a.wide + b.wide) / 2 + 3 || Math.abs(a.y + a.up - b.y - b.up) >= (a.high + b.high) / 2) return;
      const by = (mark) => Math.min(mark.high / 2 + 1, Math.max(0, (mark.h - mark.high) / 2));
      if (!a.up) a.up = -by(a);
      b.up = a.up > 0 ? -by(b) : by(b);
    }));
    marks.forEach(({ el, up }) => { el.style.translate = up ? `0 ${Math.round(up)}px` : ''; });
  }
  let easing = false;               // (an animated zoom is ending: gestures.js says so, zoomending)
  map.on('zoomending', () => { easing = true; });
  map.on('zoomend', () => { const later = easing; easing = false; fitLabels(true, null, later); });
  // A name's own size is kept from the first time it is measured with room to spare. Until then a name is measured
  // where it is first fitted, and the first zoom in on a floor would measure every name at once: so those whose size
  // is not known yet are measured in a quiet moment after the floor has come, still out of sight (too small to show
  // on the whole floor), in one pass.
  const LATER = 400;                // (where a browser has no quiet moment to offer: this long after, ms)
  const idle = window.requestIdleCallback ? (work) => window.requestIdleCallback(work, { timeout: 2000 }) : (work) => setTimeout(work, LATER);
  function learnNames() {
    if (!floor || laying) return;
    if (map._animatingZoom) { idle(learnNames); return; }
    const todo = [];
    floor.rooms.forEach((room) => {
      const tip = roomLayers.get(room.id)?.getTooltip();
      const el = tip?.getElement();
      if (el && tip._map && el.classList.contains('tiny') && el.natural?.said !== said(tip)) todo.push({ tip, el });
    });
    todo.forEach(({ el }) => { el.style.maxWidth = ''; el.style.width = ''; el.classList.remove('small', 'short'); });
    todo.forEach(({ tip, el }) => {
      const w = el.offsetWidth; const h = el.offsetHeight;
      if (w || h) { el.natural = { said: said(tip), w, h, wide: Math.ceil(el.getBoundingClientRect().width) }; el.first = firstLine(el); }
    });
  }
  // A room's name stands at the middle of its room, and so does many a marker (an access point on a classroom's
  // ceiling, a detector in a restroom). Where a marker stands under a name, the name goes to the nearest clear place
  // under, over or beside one of the room's markers (under its own, as its caption, as often as not): always inside its
  // room and clear of every device's marker. Where its room has no such place for the whole of it, the number goes
  // there alone, the words under it left out until the map is closer (bare: not on paper, which comes no closer; nor
  // where the words are the room's size, asked for in Layers; nor where the markers are dots, which a name can be read
  // over). Where there is none for that either (a restroom with the whole floor in view), it stands where it stood, at
  // the room's middle, over the marker (crowded: said on the name, for whoever asks what became of it,
  // testing/maptools.py). Nothing is measured for it (each name's size is known from
  // when it was fitted). Done once the names are fitted, and whenever the markers have changed (labelNow).
  function dodgeNames() { if (floor) atOnce(moveNames); }
  function moveNames() {
    const pxPerFoot = map.getZoomScale(map.getZoom(), 0);
    const turned = sideways();
    const marks = floor.devices.map((d) => [d, markers.get(d.id)]).filter(([, m]) => m && map.hasLayer(m)).map(([d, m]) => {
      const at = map.latLngToContainerPoint(m.getLatLng());
      at.r = drawnHalf(d) + 2;          // (each as large as it is drawn)
      return at;
    });
    floor.rooms.forEach((room) => {
      const tip = roomLayers.get(room.id)?.getTooltip();
      const el = tip?.getElement();
      if (!el || !tip._map || !tip._half) return;
      let at = [0, 0]; let bare = false;
      if (marks.length && !el.classList.contains('tiny')) {
        const c = map.latLngToContainerPoint(tip.getLatLng());
        const box = boxOf(room);            // (how far from its room's middle a name's edges may be, across and down)
        const most = [(turned ? box.h : box.w) * pxPerFoot / 2 - 1, (turned ? box.w : box.h) * pxPerFoot / 2 - 1];
        const near = [];
        for (const m of marks) {            // (every marker of the floor, asked of every room: nothing is made of one that is not near)
          const x = m.x - c.x; const y = m.y - c.y;
          if (Math.abs(x) < most[0] + m.r && Math.abs(y) < most[1] + m.r) near.push({ x, y, r: m.r });
        }
        // how far so much of the name is to be moved (half: half its size; up: how far its middle is over the whole name's;
        // tall: half its lines, which keep clear of the walls)
        const placed = (half, up = 0, tall = half.y) => {
          const clear = ([x, y]) => !near.some((m) => Math.abs(m.x - x) < half.x + m.r && Math.abs(m.y - y) < half.y + m.r);
          if (clear([0, -up])) return [0, 0];
          const [to] = near.flatMap((m) => [[0, Math.ceil(m.y + m.r + half.y)], [0, Math.floor(m.y - m.r - half.y)], [Math.floor(m.x - m.r - half.x), 0], [Math.ceil(m.x + m.r + half.x), 0]])
            .filter((place) => Math.abs(place[0]) + half.x <= most[0] && Math.abs(place[1]) + tall <= most[1] && clear(place)).sort((a, b) => Math.hypot(...a) - Math.hypot(...b));
          return to && [to[0], Math.round(to[1] + up)];
        };
        const number = () => placed(L.point(el.first.w / 2, el.first.h * DIGITS / 2), tip._half.y - el.first.h / 2, el.first.h / 2);
        const alone = el.first && el.classList.contains('short');
        at = alone ? number() : placed(tip._half);
        if (!at && el.first && !alone && !onPaper && !showSizes && !dotted() && el.childElementCount > 1) { bare = true; at = number(); }
      }
      el.crowded = !at;
      if (el.classList.contains('bare') !== bare) el.classList.toggle('bare', bare);
      const was = tip.options.offset ? L.point(tip.options.offset) : L.point(0, 0);
      const [x, y] = at || [0, 0];
      if (was.x !== x || was.y !== y) { tip.options.offset = L.point(x, y); tip._updatePosition(); }
    });
  }

  const toLatLngs = (points) => points.map(([x, y]) => [y, x]);
  const toPoints = (layer) => layer.getLatLngs()[0].map((ll) => [round(ll.lng), round(ll.lat)]);

  // ---------- the view: how far it zooms out and pans ----------
  // Zooming out stops once the whole floor is in view, and panning stops at its edge, so there is never a
  // screenful of nothing to wander into. On a floor that has a tracing picture, the picture's edges are the
  // floor's: panning stops exactly there, so no bare strip shows beside it. That is so whether the picture is
  // showing or switched off in Layers: switching it is a matter of what is seen, and the view, its size and its
  // limits stay as they are. With no picture, the rooms are the floor, with a thumb's width of margin around them.
  // Every move is held to the limits as it is made, at the zoom it is going to: a zoom, a pinch, a swipe, a drag,
  // the keys. Nothing goes past them to be brought back, and nothing moves again once it has stopped.
  // With Edit on there is somewhere to draw the next room. Zoomed in, a floor with no picture can be moved aside until no
  // more than its edge is in view (openGround). And one that is only begun, less than half of its picture drawn over or
  // with none less than PLOT across, can be at any zoom, and zooms out past the whole of what is drawn so far: to the
  // whole picture, or to PLOT (begun). As the first rooms are drawn nothing moves by itself: what was in view as the
  // limits were worked out is within them, at that zoom (stood).
  let floorBounds = null; let homeBounds = null; let limiting = true; let edgeMargin = 28;
  let openGround = false; let begun = false; let stood = null;
  let blank = false;                // (nothing was drawn yet, and the whole floor is its picture)
  const PLOT = 150;                 // (feet)
  // The view of the whole floor: {zoom, center}, and the center as the limits hold it (held: on a floor with a
  // picture, centered on the rooms but never past the picture's edge). And on which sides of the screen the floor
  // could be panned with all of it in view (a picture larger than the rooms, a small floor on a large screen): there
  // the limits close in on that view as the zoom comes down to it, so that the whole floor is always seen the same.
  let homeView = null; let roomy = { x: false, y: false };
  const HOLD = 0.5;                 // (how far above the whole floor the closing in begins: a notch of the wheel)
  // Whether the view is the whole floor's. (Zoomed out as far as it goes, it is: but for a floor only begun, which may be
  // seen from farther, or moved aside from as near. And a picture with its first room on it is no longer the whole floor:
  // that is the room now, and the map does not go from the one to the other by itself.)
  const atHome = () => Boolean(homeView) && Math.abs(map.getZoom() - homeView.zoom) <= 0.02
    && (!begun || map.project(map.getCenter()).distanceTo(map.project(homeView.center)) < 4)
    && !(blank && (floor.rooms.length || floor.devices.length));
  // What floats over the map is left clear by the view of the whole floor, wherever a room would lie under it:
  // the buttons along the top, and the legend in its corner (the plan is then fitted beside the legend or above
  // it, whichever leaves the plan larger). And however far the view is zoomed in, the floor's edge can be brought
  // out from under them: panning stops that much later.
  // clear: what the view of the whole floor keeps free at the top left and the bottom right of the map's box;
  // overhang: how far the legend comes in from the left and the buttons down from the top. In pixels.
  let clear = { tl: L.point(0, 0), br: L.point(0, 0) }; let overhang = { left: 0, top: 0 };
  let floatsOver = [];              // the boxes of what floats over the map, as last measured here: an open holder's column stands clear of them
  const CLEAR = 8;                  // the least there is between a room and what floats over the map
  const STANDS = CLEAR + 8;         // ...and as the whole floor is fitted: a marker on a wall stands over it by half of itself
  // (On a phone the legend lies over the plan, a pill in its corner or open: the map there is too small to stand a
  // plan beside it, so nothing is fitted about it, `over`. The floor's edge can still be brought out from under the
  // pill, and an open holder's column stands clear of it; open, the legend counts as the pill it folds to, so that
  // opening it and folding it move nothing.)
  let pill = null;                  // how large the legend stands folded
  function floating() {
    const box = map.getContainer().getBoundingClientRect();
    const within = (el) => { const r = el?.getBoundingClientRect(); return r && r.width && r.height ? L.bounds([r.left - box.left, r.top - box.top], [r.right - box.left, r.bottom - box.top]) : null; };
    let key = showLegend ? within(legend.getContainer()) : null;
    const over = Boolean(key) && window.UI.narrow.matches;
    const all = over && legend.getContainer().querySelector('details');
    if (all && !all.open) pill = key.getSize();
    else if (all) {
      if (!pill) { all.open = false; pill = within(legend.getContainer())?.getSize(); all.open = true; }          // (left open, and not yet seen folded on this page)
      key = pill ? L.bounds([key.min.x, key.max.y - pill.y], [key.min.x + pill.x, key.max.y]) : null;
    }
    return { bars: [...document.querySelectorAll('.mapbars > *')].map(within).filter(Boolean), key, over };
  }
  // Where the view of the whole floor stands for a given clearance: {zoom, center}.
  function wholeAt(tl, br) {
    const zoom = map.getBoundsZoom(homeBounds, false, tl.add(br));
    const middle = map.project(homeBounds.getSouthWest(), zoom).add(map.project(homeBounds.getNorthEast(), zoom)).divideBy(2).add(br.subtract(tl).divideBy(2));
    return { zoom, middle, center: map.unproject(middle, zoom) };
  }
  // (From the floor as it is told, not from what is drawn of it: the view is set before anything is drawn.)
  const roomBox = (room) => L.latLngBounds(toLatLngs(room.points));
  function clearance() {
    const size = map.getSize();
    const { bars, key, over } = floating();
    floatsOver = key ? [...bars, key] : bars;
    overhang = { left: key ? key.max.x + STANDS : 0, top: bars.length ? Math.max(...bars.map((bar) => bar.max.y)) + STANDS : 0 };
    const about = (over || !key ? bars : [...bars, key]).map((float) => L.bounds(float.min.subtract([STANDS, STANDS]), float.max.add([STANDS, STANDS])));          // (what the plan is fitted about: not a legend that lies over it)
    const rooms = floor.rooms.filter(roomShown).map(roomBox);
    const tries = [];
    for (const top of new Set([0, overhang.top])) {
      for (const [left, bottom] of key && !over ? [[0, 0], [overhang.left, 0], [0, size.y - key.min.y + STANDS]] : [[0, 0]]) {
        const tl = L.point(left, top); const br = L.point(0, bottom);
        if (size.x - left < 160 || size.y - top - bottom < 160) continue;          // (no room left worth fitting a floor into)
        const { zoom, middle } = wholeAt(tl, br);
        const at = (place) => map.project(place, zoom).subtract(middle).add(size.divideBy(2));
        const under = rooms.some((room) => { const drawn = L.bounds(at(room.getSouthWest()), at(room.getNorthEast())); return about.some((float) => float.overlaps(drawn)); });
        tries.push({ tl, br, zoom, under });
      }
    }
    // The largest plan that nothing lies over; where something must, the largest plan.
    const best = (tries.some((t) => !t.under) ? tries.filter((t) => !t.under) : tries).sort((a, b) => b.zoom - a.zoom)[0];
    clear = best ? { tl: best.tl, br: best.br } : { tl: L.point(0, 0), br: L.point(0, 0) };
  }
  // A zoom still under way is ended where it was going: one that ended later would take the view set meanwhile
  // back to where it was going. (The library's own end of it, not the one the wheel's notches defer: gestures.js.)
  const endZoom = () => { if (map._animatingZoom) L.Map.prototype._onZoomTransitionEnd.call(map); };
  // The view of the whole floor, at once. reset: everything is laid out afresh there (a floor just put on the map, or turned).
  function goHome(reset = false) {
    map.setView(homeView.center, homeView.zoom, { animate: false, reset });
  }
  // The least zoom there is. (Set here rather than by the library, which zooms in to a raised least zoom itself, a
  // frame later and animated, from wherever the view then is. So the view is taken there first, at once, unless
  // the caller is about to put the view somewhere itself: homing.)
  function leastZoom(zoom, homing = false) {
    if (!homing && map.getZoom() < zoom) map.setView(map.getCenter(), zoom, { animate: false });
    map.options.minZoom = zoom;
    zoomButtons();                  // (the limit has moved under a view that may not have: the − button is told)
  }
  // The tracing picture's place, as the floor tells it: known before the picture itself has come.
  const pictureBounds = () => {
    const u = floor?.underlay;
    return u?.height ? L.latLngBounds([u.y, u.x], [u.y + u.height, u.x + u.width]) : null;
  };
  // The floor's extent, its whole view and its limits, worked out afresh: for a floor just loaded, the map's box
  // resized, the floor turned, what floats over the map changed. homing: the caller puts the view somewhere itself.
  // stays: the view there is is of this floor, and stays as it is while the floor is only begun.
  function limitView(homing = false, stays = !homing) {
    const picture = pictureBounds();
    const drawn = L.latLngBounds([]);           // (the rooms and the devices that are shown)
    floor?.rooms.filter(roomShown).forEach((room) => drawn.extend(roomBox(room)));
    floor?.devices.filter(deviceShown).forEach((d) => drawn.extend([d.y, d.x]));
    blank = !drawn.isValid();
    const bounds = blank ? picture : drawn;                     // nothing drawn yet: the tracing picture, if there is one
    if (!bounds) {                                              // nothing at all: no limits, rather than the last floor's
      floorBounds = homeBounds = homeView = stood = null;
      begun = false;
      map.setMaxBounds(null);
      leastZoom(-2, homing);
      return;
    }
    floorBounds = picture ? L.latLngBounds(picture.getSouthWest(), picture.getNorthEast()).extend(bounds) : bounds;
    // Zoomed right out, the rooms just fit. Any of the picture around them fills the rest of the screen, so a
    // bare strip shows only where the picture itself runs out.
    homeBounds = picture ? bounds.pad(0.02) : bounds.pad(0.05);
    edgeMargin = picture ? 0 : 28;
    openGround = editing && !picture;
    map.options.minZoom = -5;                   // (the whole floor is measured at whatever zoom it takes)
    clearance();
    homeView = wholeAt(clear.tl, clear.br);
    const full = limitsAt(homeView.zoom);
    homeView.held = limitCenter.call(map, homeView.center, homeView.zoom, feet(full, homeView.zoom));
    roomy = { x: full.getSize().x > map.getSize().x + 1, y: full.getSize().y > map.getSize().y + 1 };
    const least = editing ? Math.min(homeView.zoom, map.getBoundsZoom(plotOf(bounds, picture), false, clear.tl.add(clear.br)), stays ? map.getZoom() : Infinity) : homeView.zoom;
    begun = least < homeView.zoom - 0.02;
    stood = begun && stays ? { zoom: map.getZoom(), box: map.getPixelBounds() } : null;
    leastZoom(least, homing);
    limitPan();
  }
  // What a floor being drawn zooms out to: what is drawn, PLOT across at least, or all of a picture it is less than half of.
  function plotOf(drawn, picture) {
    const across = (box) => [box.getEast() - box.getWest(), box.getNorth() - box.getSouth()];
    const [wide, high] = across(drawn);
    if (picture) return across(picture).every((side, n) => [wide, high][n] < side / 2) ? picture : homeBounds;
    const { lat, lng } = drawn.getCenter();
    return L.latLngBounds([lat - PLOT / 2, lng - PLOT / 2], [lat + PLOT / 2, lng + PLOT / 2]).extend(homeBounds);
  }
  // How far the view may go at a zoom, in pixels: the floor, its margin, and what floats over the map. (Reckoned on
  // the screen, where the margin and what floats over the map are: the map may be turned.) The floor's edge can be
  // brought out from under what overhangs it, and the same again is allowed on the far side: the library stands
  // a view that is larger than its limits at their middle, and the whole floor must stand where clearance judged
  // it, off the middle by exactly what is kept clear and no more.
  function limitsAt(zoom) {
    const drawn = L.bounds(map.project(floorBounds.getSouthWest(), zoom), map.project(floorBounds.getNorthEast(), zoom));
    if (openGround) {
      const aside = map.getSize().subtract([edgeMargin, edgeMargin]);
      return L.bounds(drawn.min.subtract(aside), drawn.max.add(aside).subtract([0, overhang.top]));
    }
    const more = L.point(Math.max(0, overhang.left - clear.tl.x), Math.max(0, overhang.top - clear.tl.y))
      .multiplyBy(begun ? Math.min(1, Math.max(0, (zoom - map.getMinZoom()) / HOLD)) : 1).add([edgeMargin, edgeMargin]);          // (a picture seen whole, from as far as there is to go, stands in the middle)
    return L.bounds(drawn.min.subtract(clear.tl).subtract(more), drawn.max.add(clear.br).add(more));
  }
  const feet = (box, zoom) => L.latLngBounds(map.unproject(box.min, zoom), map.unproject(box.max, zoom));
  // ...and as the view is held to them: near the whole floor's zoom, where the floor could be panned with all of it
  // in view, the room the view's middle has to move in closes in on the whole floor's view, there to hold it still.
  function boundsAt(zoom) {
    const box = limitsAt(zoom);
    if (stood && Math.abs(zoom - stood.zoom) < 0.001) box.extend(stood.box);
    const near = begun ? 1 : Math.max(0, (zoom - map.getMinZoom()) / HOLD);
    if (near < 1 && (roomy.x || roomy.y)) {
      const to = map.project(homeView.held, zoom); const half = map.getSize().divideBy(2);
      const pull = (axis) => {
        const from = box.min[axis] + half[axis]; const till = box.max[axis] - half[axis];          // where the view's middle may be
        if (!roomy[axis] || till < from) return [box.min[axis], box.max[axis]];
        const at = Math.min(till, Math.max(from, to[axis]));
        return [at + (from - at) * near - half[axis], at + (till - at) * near + half[axis]];
      };
      const [x, y] = [pull('x'), pull('y')];
      return feet(L.bounds(L.point(x[0], y[0]), L.point(x[1], y[1])), zoom);
    }
    return feet(box, zoom);
  }
  // The library's own ways of keeping the view inside its limits are held to the limits at the zoom the view is
  // going to (they are in pixels, so in feet they are other at every zoom): a zoom near the edge ends at the edge,
  // in the one motion, rather than past it and brought back. (These are Leaflet's inner workings, as the copy in
  // vendor/ has them, 1.9.4: _limitCenter, _limitOffset, _move, _panInsideMaxBounds, and the drag's _onDragStart
  // with the map. Check them if it is replaced.)
  const limitCenter = map._limitCenter;
  const limited = (bounds, zoom) => (bounds && floorBounds && limiting ? boundsAt(zoom) : bounds);
  map._limitCenter = function (center, zoom, bounds) { return limitCenter.call(this, center, zoom, limited(bounds, zoom)); };
  const limitOffset = map._limitOffset;
  map._limitOffset = function (offset, bounds) { return limitOffset.call(this, offset, limited(bounds, this.getZoom())); };
  // A pinch is held to them at every step: the trackpad's (gestures.js) and a finger's (the library's, which is
  // then let go where it was last held). And one that zooms out far enough to come near the edge of what is drawn
  // (a view beyond the screen on every side: see the map) has the rooms and cables drawn again as they now stand,
  // there and then, so that bare map never shows round them. (One that zooms in is left stretched until it ends: drawn
  // again on the way, each time it had grown 1.6 times, the fullest floor's pinch would drop frames, and so it would
  // with the rooms' names fitted again each half level of the way: they come as it ends, see fitLabels.)
  // On its way out the rooms' names are fitted again each half level, so that a name goes as its room grows too small
  // for it, not written across its neighbors until the pinch ends: for where the step is going, before anything of it
  // is moved (what is measured is then all the browser has to work out for it), and put in its place with the rest.
  const moveView = map._move;
  map._move = function (center, zoom, data, quiet) {
    if (data?.pinch && this.options.maxBounds) {
      center = this._limitCenter(center, zoom ?? this._zoom, this.options.maxBounds);
      if (this.touchZoom?._zooming) this.touchZoom._center = center;
    }
    const out = data?.pinch && floor && !laying && fitZoom !== null && (zoom ?? this._zoom) <= fitZoom - 0.5;
    if (out) fitLabels(false, zoom ?? this._zoom);
    const moved = moveView.call(this, center, zoom, data, quiet);
    if (out) dodgeNames();
    if (data?.pinch) {
      const again = [this._renderer, ...Object.values(this._paneRenderers || {})].filter((drawn) => drawn?._map && this.getZoomScale(this._zoom, drawn._zoom) < 0.45);
      again.forEach((drawn) => drawn._reset());
      if (again.length) cones.forEach(shade);         // (the cameras' shading is set out in what is drawn: see shade)
    }
    return moved;
  };
  // What ends up outside them all the same (the map's box made smaller, say) is put back at once, never slid back.
  // (Not from a zoom the limits have just been moved away from: putting it back would zoom too, and whatever moved
  // them is about to put the view somewhere itself. See leastZoom.)
  map._panInsideMaxBounds = function () {
    if (this._enforcingBounds || this._zoom < this.getMinZoom() || this._zoom > this.getMaxZoom()) return;
    this.panInsideBounds(this.options.maxBounds, { animate: false });
  };
  // The limits as they stand at the zoom there is, for a drag to stop at.
  function limitPan() {
    if (floorBounds && limiting) map.setMaxBounds(boundsAt(map.getZoom()));
  }
  map.on('zoomend', limitPan);
  // How large what stands on the map is drawn. Close up (CLOSE, pixels to the foot: a classroom is then some 150 across)
  // a marker is whole. Farther out it shrinks with the rooms around it, but more slowly than they do: each time the plan
  // is halved, a marker loses a third. So a room and its name stay in sight between its markers, and a marker can still
  // be made out. What a small one has no room for goes: the waves on its corner (the map is marked far), then its icon
  // (dots: the wall jacks are left off too), and it is a dot of its color, as large as its marker would be, and never
  // smaller than --marker-least. The network's own places (landmark), the marker that is open and one that would take
  // what is in hand keep their icons, to be found on a whole floor (--marker-gear). A marker's size is written with its
  // place, for where a zoom is going as the zoom begins: the plan and what stands on it go there in one motion.
  const CLOSE = 5;
  const SLOWER = 0.6;                              // (2 to this: what a marker loses as the plan is halved)
  const SMALL = { far: 0.8, dots: 0.535 };         // (shares of a whole marker, 22px and 15: drawn smaller than that, it is marked so)
  let sizes = null;                 // (in pixels, read from the tokens once)
  const sizeOf = () => (sizes ||= { whole: inPx('marker'), square: inPx('marker-holder'), least: inPx('marker-least'), gear: inPx('marker-gear') });
  let onPaper = false;              // (the page is being printed)
  let zoomThen = null; let shareThen = 1;         // (one zoom is asked about for every marker there is)
  // (On paper, which can be neither pointed at nor zoomed, every marker has its icon, however small: what is printed is
  // finer than what is shown. It is the plan that is read there, so none is larger than PAGE.marker.)
  const shareAt = (zoom) => {
    if (zoom !== zoomThen) {
      const share = Math.max(Math.min(1, (map.getZoomScale(zoom, 0) / CLOSE) ** SLOWER), sizeOf().least / sizeOf().whole);
      shareThen = onPaper ? Math.min(share, PAGE.marker / sizeOf().whole) : share;
      zoomThen = zoom;
    }
    return shareThen;
  };
  // How much of its whole size a marker, a device's or a wall jack's, is drawn at: no less, on the screen, than its own least.
  const drawnAt = (marker, zoom = map.getZoom()) => Math.max(shareAt(zoom), (!onPaper && marker?.least) || 0);
  const leastOf = (marker) => {
    const is = marker.getElement()?.firstElementChild?.classList;
    if (is?.contains('holder') && is.contains('chosen')) return 1;           // (a holder that is open stands forward with its column)
    return is?.contains('gear') || is?.contains('chosen') || is?.contains('target') ? sizeOf().gear / sizeOf().whole : 0;
  };
  // (Written by the library's own hand, 1.9.4: _setPos, with the scale it leaves out.)
  const Mark = L.Marker.extend({
    _initIcon() { L.Marker.prototype._initIcon.call(this); this.least = leastOf(this); },
    _setPos(pos) {
      this._icon._leaflet_pos = pos;
      L.DomUtil.setTransform(this._icon, pos, drawnAt(this, map._animatingZoom ? map._animateToZoom : map.getZoom()).toFixed(4));
      this._zIndex = pos.y + this.options.zIndexOffset;
      this._resetZIndex();
    },
  });
  // A marker marked so (chosen: what is open; target: it would take what is in hand) or not, and drawn at the size that goes with it.
  const markAs = (marker, as, on) => {
    const is = marker?.getElement()?.firstElementChild?.classList;
    if (is && is.contains(as) !== on) { is.toggle(as, on); marker.least = leastOf(marker); marker.update(); }
  };
  let distance = '';                // ('', far or dots. The marks add up: a map that is dots is far too.)
  const dotted = () => distance === 'dots';
  const farAway = (zoom) => {
    const share = shareAt(zoom);
    const now = share < SMALL.dots ? 'dots' : share < SMALL.far ? 'far' : '';
    if (now === distance) return;
    distance = now;
    map.getContainer().classList.toggle('far', now !== '');
    map.getContainer().classList.toggle('dots', now === 'dots');
  };
  map.on('zoom zoomend', () => farAway(map.getZoom()));          // (at every step of a pinch too; nothing is written between marks)
  map.on('zoomanim', ({ zoom }) => { if (zoom > map.getZoom()) farAway(zoom); });          // (coming in, what was left off is there from the start and grows; going out, it goes at the end, when it is small)
  // The map's box changes size with the window, the edit strip, a phone's address bar and the panel under it.
  // Whatever the cause, the map is told before the change is drawn. What is on the map stays where it stands on
  // the page (the box only shows more or less of it), and a view of the whole floor stays a view of the whole floor.
  let sized = false; let wasHome = false;           // (wasHome: the view was the whole floor's, as the box was last about to be told its size)
  let settling = false;             // (the map settles into its new size by itself, once it has held still: see hold)
  function onResize() {
    sized = true;
    if (settling) return;
    limitView(wasHome);
    if (wasHome && homeView) goHome();
  }
  map.on('resize', onResize);
  let mapAt = map.getContainer().getBoundingClientRect();          // where the map's box stood on the page, as it was last told
  function measure() {
    const at = map.getContainer().getBoundingClientRect();
    if (['left', 'top', 'width', 'height'].some((side) => at[side] !== mapAt[side])) endZoom();          // (worked out for the box as it was, it would end somewhere else)
    wasHome = limiting && atHome();
    const moved = L.point(Math.round(at.left - mapAt.left), Math.round(at.top - mapAt.top));
    mapAt = at;
    if (moved.x || moved.y) map._rawPanBy(moved);
    sized = false;
    map.invalidateSize({ animate: false, pan: false });
    if (!sized && (moved.x || moved.y)) map.fire('move').fire('moveend');
  }
  // (Told as the browser lays the page out, before it draws it: the frame that shows the new size shows the map fitted to it.)
  new ResizeObserver(() => { if (!onPaper && !holding && !lineMoving) measure(); }).observe(map.getContainer());
  // While the panel's edge is dragged, or a phone's sheet (or either glides to where it was let go), the map holds still.
  // Laid out again at every step, the floor's hundreds of markers placed again and the view fitted again each time, the
  // movement stuttered: on a district's largest floor a step took 60 ms. And a stage changing size beside the panel
  // has everything on the map drawn again, however still it stands. So the stage keeps its size and its place (a margin
  // takes up what the panel gives or takes: ui.js sets it beside the panel's edge, and this beside a phone's sheet), the
  // map's box reaches under the panel as far as the panel can go, and
  // what floats over the map on the panel's side (the tools, the hints, the legend) moves with the panel's edge. What
  // is on the map stays where it stands on the page throughout, as it does whenever the map's box changes: the panel
  // covers it or uncovers it, as a curtain is drawn. Once all is at rest the map is told its new size, once, and
  // settles into it: a view of the whole floor is fitted again, and whatever the limits now leave out is brought back,
  // in one movement. (across: the panel's edge, else a phone's sheet. base: how wide the panel was, or how tall the
  // sheet, as the map took hold; least: the narrowest or shortest it may get meanwhile. reach: how far the map's box
  // runs on past the stage, to there.)
  let holding = null;
  let lineMoving = null;            // (a phone's line for Undo and Save is on its way: see lineMoved)
  let settled = null;               // (what is done once the settling movement after a hold has ended)
  const stage = map.getContainer().parentElement;
  const besideMap = () => ({ bars: document.querySelector('.mapbars'), hints: document.querySelector('.maphints'), coords: $('coords'),
    corner: map.getContainer().querySelector('.leaflet-bottom.leaflet-left') });
  function hold(across, base, least) {
    if (holding || !floor || onPaper) return;
    // A movement under way stops where it is (the settling after the last hold, a fling's glide): its next frames would
    // put the map back where they are going, and undo what is done here.
    endZoom();
    if (settled) { map.off('moveend', settled); settled = null; }
    map._stop();
    const reach = Math.max(0, Math.round(base - least));
    holding = { across, base, reach, home: atHome() };
    map.on('viewreset', heldAnew);
    stage.classList.add('holding');
    map.getContainer().style.position = 'absolute';          // (the map library sets its box's own place, where the stylesheet cannot say otherwise: map.css, .holding)
    if (across) {
      map.getContainer().style.insetInlineStart = `${-reach}px`;
      map._rawPanBy(L.point(-reach, 0));             // (the box's left edge has moved out by that much: the map, back by as much)
    } else map.getContainer().style.insetBlockEnd = `${-reach}px`;
    heldBy(base);
  }
  // A floor put on the map while it holds still (one on its way has come: loadFloor) is laid out for the box the map had
  // as it took hold, from its left edge: kept where it would stand in that box, and once let go, fitted whole into the
  // room it has. (Any view laid out afresh meanwhile is put back the same way.)
  function heldAnew() {
    if (!holding) return;
    holding.home = atHome();
    if (holding.across) map._rawPanBy(L.point(-holding.reach, 0));
  }
  // The panel is now so wide (or the sheet so tall).
  function heldBy(size) {
    if (!holding) return;
    const by = Math.round(size - holding.base);
    const { bars, hints, coords, corner } = besideMap();
    if (holding.across) {
      [bars, hints].forEach((el) => { el.style.marginInlineStart = `${by}px`; });
      if (corner) corner.style.translate = `${holding.reach + by}px 0`;
    } else {
      stage.style.marginBlockEnd = `${-by}px`;
      [hints, coords].forEach((el) => { el.style.marginBlockEnd = `${by}px`; });
    }
  }
  function letGo() {
    if (!holding) return;
    const { across, reach, home } = holding;
    holding = null;
    map.off('viewreset', heldAnew);
    const { bars, hints, coords, corner } = besideMap();
    [stage, bars, hints, coords].forEach((el) => el?.style.removeProperty(across ? 'margin-inline-start' : 'margin-block-end'));
    if (corner) corner.style.translate = '';
    map.getContainer().style.insetInlineStart = map.getContainer().style.insetBlockEnd = '';
    map.getContainer().style.position = 'relative';
    stage.classList.remove('holding');
    if (across) map._rawPanBy(L.point(reach, 0));
    settleInto(home);
  }
  // The map is told the size and the place its box now has, with the limits let go of meanwhile: what is on it stays
  // where it stands.
  function sizedAnew() {
    settling = true;
    map.setMaxBounds(null);
    try { measure(); } finally { settling = false; }
  }
  // ...and it settles into that: the view of the whole floor and the limits for that size, and the view taken where
  // they hold it, in one movement. (home: the view was of the whole floor.)
  function settleInto(home) {
    sizedAnew();
    limiting = false;
    limitView(true, !home);
    limiting = true;
    // (An open holder's column is set out again in the room the map now has, the panel or the sheet at its new size, and
    // what floats over the map measured anew just now: more of it where there is more room. Once the view has gone
    // where it is going, again.)
    fanAgain();
    if (!floorBounds) return;
    const zoom = home ? homeView.zoom : Math.max(map.getZoom(), map.getMinZoom());
    const center = home ? homeView.center : map._limitCenter(map.getCenter(), zoom, boundsAt(zoom));
    if (Math.abs(zoom - map.getZoom()) < 0.001 && map.latLngToContainerPoint(center).distanceTo(map.getSize().divideBy(2)) < 1) { limitPan(); return; }
    settled = () => { settled = null; limitPan(); fanAgain(); };
    map.once('moveend', settled);
    map.setView(center, zoom, moved({ animate: true }));
  }
  // A phone's Undo and Save have a line of their own, which comes down from under the bar over the top of the map and
  // goes back up under it (stack.js: slide). The map holds still for that as well: what is on it stands where it
  // stands on the screen, the line covering it or uncovering it as a curtain is drawn, the map's tools going before
  // the line. The stage gives the line its room once the line is down, and has it back from the first as the line
  // sets off back up (map.css): the map is told its box as the line sets off and as it arrives, and then settles
  // into the room it has, as it does once let go of. Nothing else is measured while the line moves: the tools would
  // be found on their way, and the plan fitted to where they were just then. (lineMoving, home: the view was of the
  // whole floor as the line set off. Held meanwhile by the panel's edge or a phone's sheet, the map settles once
  // that lets go.)
  const topbar = document.querySelector('.topbar');
  const lineMoved = () => {
    if (!floor) return;
    if (topbar.dataset.slide && topbar.classList.contains('compact')) {
      if (!lineMoving) {
        endZoom();
        if (settled) { map.off('moveend', settled); settled = null; }
        map._stop();
        lineMoving = { home: atHome() };
      }
      sizedAnew();
    } else if (lineMoving) {
      const { home } = lineMoving;
      lineMoving = null;
      if (holding) sizedAnew(); else settleInto(home);
    }
  };
  if (topbar) new MutationObserver(lineMoved).observe(topbar, { attributes: true, attributeFilter: ['data-slide'] });
  // What floats over the map has come, gone or changed size (the legend, the edit tools): the same again. (The map's
  // own size is asked first: what changed may have changed that too.) Not while a floor is being put on the map: that
  // is fitted once, when all of it is there (see loadFloor); nor while the map holds still (see hold, and lineMoved).
  let framing = true;
  const unframed = (work) => { framing = false; try { work(); } finally { framing = true; } };
  function reframe(gliding = false) {
    if (!floor || !limiting || !framing || holding || lineMoving || onPaper) return;
    if (gliding) { settleInto(false); return; }
    measure();
    if (!sized) onResize();
  }

  // ---------- nothing is saved until Save ----------
  // What is changed on the map (a move, a reshape, a cable's route) is shown at once and kept here until Save:
  // nothing is sent to be saved. So that each change comes out as a save would bring it out (cables following
  // what moves, rooms snapped and checked, each thing in its room), the server is asked what the floor would
  // look like (tryOn) and the map takes on that look. What then differs from the floor as it was last saved is
  // what Save sends. Every change is a step that the bar's Undo takes back, newest first, in the order
  // things were done, and what is typed into the panel is among them, box by box. Save sends everything and
  // the steps are done with: like every other page, Undo reaches back as far as the last Save.
  // Two things are not held back, because whatever is done next needs them to be so: making something new
  // (placing a device or a jack, drawing a room) and deleting something, which asks first. Four more are saved
  // as they are done, each from a control of its own: a photo, a device's files, a switch port's state, and a
  // panel port recorded with its own button.
  const undoSteps = [];
  let savedShot = null;             // where everything stands and runs, as the floor was last saved
  // What a step may change, of each kind of thing, and so what a snapshot keeps of it; and which of that Save sends
  // (the room a thing stands in follows from where it stands: the server works that out).
  // (What a device is in, where in a rack and where in a stack, is where it stands too: a step, saved with Save.)
  const KEPT = { rooms: ['points'], devices: ['x', 'y', 'route', 'aim', 'reach', 'room', 'holder', 'slot', 'units', 'place'], jacks: ['x', 'y', 'route', 'room'], cables: ['route'] };
  const SENT = { rooms: ['points'], devices: ['x', 'y', 'route', 'aim', 'reach', 'holder', 'slot', 'units', 'place'], jacks: ['x', 'y', 'route'], cables: ['route'] };
  const changedIn = (step) => Object.keys(KEPT).some((kind) => Object.keys(step[kind]).length);
  const snapshot = () => ({
    floor: floor.id,
    ...Object.fromEntries(Object.entries(KEPT).map(([kind, fields]) =>
      [kind, new Map(floor[kind].map((o) => [o.id, Object.fromEntries(fields.map((f) => [f, JSON.stringify(o[f] ?? null)]))]))])),
  });
  // Where the map differs from how it was last saved, of the fields named for each kind of thing:
  // {rooms: {id: {points}}, devices: {id: {x, y, ...}}, ...}, holding each as it is now, or (then) as it was.
  function differing(fields, then = false) {
    const out = { rooms: {}, devices: {}, jacks: {}, cables: {} };
    if (!floor || !savedShot || savedShot.floor !== floor.id) return out;
    const now = snapshot();
    Object.entries(fields).forEach(([kind, named]) => now[kind].forEach((value, id) => {
      const was = savedShot[kind].get(id);
      const changed = was ? named.filter((f) => value[f] !== was[f]) : [];
      if (changed.length) out[kind][id] = Object.fromEntries(changed.map((f) => [f, JSON.parse((then ? was : value)[f])]));
    }));
    return out;
  }
  // What has been changed on the map and not saved, as Save sends it.
  function unsaved() { return differing(SENT); }
  // The same, as the server takes it (a room is sent as its outline alone).
  const toSend = (places) => ({ ...places, rooms: Object.fromEntries(Object.entries(places.rooms).map(([id, room]) => [id, room.points])) });
  // The bar's Save and its questions about leaving go by forms that have changes in them (ui.js). What is
  // changed on the map and not saved is one more such form, out of sight: it is "dirty" while there is any.
  const mapForm = document.body.appendChild(Object.assign(document.createElement('form'), { hidden: true }));
  const unsavedOnMap = () => mapForm.classList.contains('dirty');
  // What there is to save or to take back has changed, or may have: the bar is told, and its Save and Undo follow
  // at once (ui.js). Told once for however many changes one piece of work makes, when that piece is done.
  let telling = false;
  const told = () => {
    if (telling) return;
    telling = true;
    queueMicrotask(() => { telling = false; document.dispatchEvent(new Event('tracked')); });
  };
  const syncDirty = () => { mapForm.classList.toggle('dirty', Boolean(editing) && changedIn(unsaved())); told(); };
  // A form of the map is submitted (the bar's Save, Ctrl+S, Enter in a box): everything is saved together. If that
  // was asked for on the way to somewhere else (ui.js, asked about leaving: window.afterSave), it goes on there
  // once the save has gone through; refused, it stays.
  const submitted = async (e) => {
    e.preventDefault();
    const ok = await saveEverything();
    const next = window.afterSave;
    window.afterSave = null;
    if (ok && next) next();
  };
  mapForm.addEventListener('submit', submitted);

  function remember(label, before) {
    if (!floor || before.floor !== floor.id) return;
    const now = snapshot();
    const step = { label, floor: floor.id, made: [], rooms: {}, devices: {}, jacks: {}, cables: {} };
    Object.keys(KEPT).forEach((kind) => now[kind].forEach((value, id) => {
      // (A device's other cables are made in its form, not by a step. And something that appeared meanwhile because
      // someone else placed it is not this step's to take back: only what this page asked for is.)
      if (!before[kind].has(id)) { if (kind !== 'cables' && justMade.has(kind + id)) step.made.push([kind, id]); return; }
      // Only what this step changed is kept, so that undoing it puts back only that (not, say, a camera's view set since).
      const was = Object.entries(before[kind].get(id)).filter(([field, old]) => old !== value[field]);
      if (was.length) step[kind][id] = Object.fromEntries(was.map(([field, old]) => [field, JSON.parse(old)]));
    }));
    syncDirty();
    if (!step.made.length && !changedIn(step)) return;
    undoSteps.push(step);
    if (undoSteps.length > 200) undoSteps.shift();
  }
  // Steps are taken, and taken back, one after another: a second drag begun before the first has been worked out
  // waits for it, so each step holds its own changes and no one else's.
  let lastStep = Promise.resolve();
  const inTurn = (work) => {
    const mine = lastStep.then(work);
    lastStep = mine.catch(() => {}).finally(told);        // (whatever a step did, the bar hears of it)
    return mine;
  };
  let stepFrom = null;              // the step under way's picture of before: what a look ahead finds others have saved since goes into it too (takeIn)
  const tracked = (label, work) => inTurn(async () => {
    const before = stepFrom = snapshot();
    try { return await work(); } finally { stepFrom = null; remember(label, before); }
  });

  // What the floor would look like after one more change on the map: asked of the server, which works it out as
  // a save would and saves nothing (see api_try). The map takes on the answer. Nothing comes back if the change
  // was refused, and why has then been said. then: {device or jack: id, x, y}, {rooms: {id: outline}} or
  // {autoroute: {...}}.
  async function tryOn(then) {
    let told;
    const here = floor;
    try { told = await call('POST', `/api/floors/${floor.id}/try/`, { pending: toSend(unsaved()), then }, { title: 'Not allowed' }); } catch { return null; }
    await whole();                    // (taken in once the floor is drawn whole, not between its frames; and not on another)
    if (floor !== here) return null;
    const was = snapshot();
    adopt(told.floor, { saved: false });
    takeIn(told, was);
    return told;
  }
  // A look ahead answers with the floor as it would stand, and with which of its things this page's own changes
  // come to (mine). Everything else in it is as it is saved now: where that is not what this page last saw saved,
  // someone else has saved it since. It is taken as saved, so that Save sends this page's changes and nobody
  // else's; and into the step's picture of before, so that Undo takes back what the step did and nothing of
  // theirs. Where it stands is taken as where a Save will say it was (placeSeen), and its version as its stamp, but
  // for what the panel has open, whose form still shows it as it was: what is typed there meets their change when it
  // is saved, as it always did. Something changed here and not saved, that someone else has saved since where what this
  // page sends of it comes to as well (the same x, say: so it is not this page's), is theirs: it is taken out of the
  // steps, as giveWay takes a refused one, so that no Undo brings back an older place of it to be saved over theirs.
  // (was: the floor as this page had it before the look. A thing moved here and now back where it is saved is the
  // step's own, and stays in its picture.)
  function takeIn(told, was) {
    if (!told.mine || !savedShot || savedShot.floor !== floor.id) return;
    const now = snapshot();
    const open = panel.querySelector('form[data-of]')?.dataset.of || '';
    Object.keys(KEPT).forEach((kind) => {
      const mine = new Set(told.mine[kind]);
      const saved = savedShot[kind];
      const same = (a, b) => Boolean(a && b) && KEPT[kind].every((f) => a[f] === b[f]);
      now[kind].forEach((value, id) => {
        if (mine.has(id)) return;
        const had = was[kind].get(id), stood = saved.get(id);
        if (!had || same(had, stood)) stepFrom?.[kind].set(id, value);
        else if (!same(value, stood)) {           // (changed here, and saved since by someone else)
          stepFrom?.[kind].set(id, value);
          forget(kind, id, false);
        }
        saved.set(id, value);
      });
      [...saved.keys()].filter((id) => !now[kind].has(id)).forEach((id) => saved.delete(id));         // (deleted by someone else)
      told.floor[kind].forEach((o) => {
        if (mine.has(o.id)) return;
        placeSeen.set(kind + o.id, placeOf(kind, o));
        if (o.stamp && `${kind[0]}${o.id}` !== open) stamps.set(kind + o.id, o.stamp);
      });
    });
    syncDirty();
  }

  // What has just changed back (or been changed by someone else) pulses twice in the highlight color where it
  // stands: a ring round a device or a wall jack, a room's outline, a cable's line. Nothing is said, nothing moves.
  // marks: [{ at: [x, y] } or { line: [[x, y], ...] }].
  const ring = (points) => ({ line: [...points, points[0]] });
  const spot = (o) => ({ at: [o.x, o.y] });
  function pulse(marks) {
    const lit = tone('highlight');
    const seen = new Set();
    const shown = marks.filter((m) => { const key = JSON.stringify(m); if (seen.has(key)) return false; seen.add(key); return true; }).slice(0, 80)
      .map((m) => (m.line
        ? L.polyline(m.line.map(([x, y]) => [y, x]), { color: lit, weight: 7, className: 'pulseline', interactive: false, pmIgnore: true })
        : L.marker([m.at[1], m.at[0]], { interactive: false, keyboard: false, pmIgnore: true, zIndexOffset: -200,
          icon: L.divIcon({ className: '', html: '<div class="pulsering"></div>', iconSize: [52, 52], iconAnchor: [26, 26] }) })).addTo(map));
    setTimeout(() => shown.forEach((layer) => layer.remove()), 2 * ms('--t-pulse') + 100);        // (two beats, as the stylesheet draws them, and it is gone)
  }
  // In the panel, likewise: once it is drawn again (see keepPlace), the boxes that no longer hold what they held,
  // and a cable's route line if it no longer says what it said.
  let glow = null;
  const routeLinesSaid = () => [...panel.querySelectorAll('.routestate')].map((el) => el.textContent);
  function lightUp(els) {
    const seen = els.filter((el) => el.offsetParent);            // (a box that is not shown has nothing to show)
    seen.forEach((el) => el.classList.add('changed'));
    setTimeout(() => seen.forEach((el) => el.classList.remove('changed')), 2 * ms('--t-pulse') + 100);
  }
  const showsOf = (box) => (box.type === 'checkbox' ? box.closest('label') || box : box.hidden && box.name === 'type' ? $('typemark') || box : box);          // (a device's type is shown by its mark)
  function showGlow(form) {
    const was = glow;
    glow = null;
    if (!was) return;
    const lit = [];
    boxesOf(form).forEach((box, key) => {
      const now = box.type === 'checkbox' ? box.checked : box.value;
      if (was.boxes.has(key) && was.boxes.get(key) !== now) lit.push(showsOf(box));
    });
    panel.querySelectorAll('.routestate').forEach((el, i) => { if (i < was.routes.length && was.routes[i] !== el.textContent) lit.push(el); });
    lightUp(lit);
  }

  // Places and routes put on things as they stand on the map, with nothing asked of the server: an undo, or what
  // was not yet saved laid back over the floor after the server's word on it was taken. values: {rooms: {id:
  // {points}}, devices: {id: {x, y, ...}}, jacks: ..., cables: ...}. Returns what was touched, as marks to pulse.
  function setPlaces(values) {
    const marks = [];
    const one = (list, id) => list.find((o) => o.id === Number(id));
    Object.entries(values.rooms).forEach(([id, was]) => {
      const room = one(floor.rooms, id);
      if (!room) return;
      Object.assign(room, was);
      roomGroup.removeLayer(roomLayers.get(room.id));
      addRoom(room);
      marks.push(ring(room.points));
    });
    const stood = (list, redraw) => ([id, was]) => {
      const o = one(list, id);
      if (!o) return;
      Object.assign(o, was);
      redraw(o);
      marks.push(spot(o));
      if ('route' in was && o.route.length) marks.push({ line: chainOf(o) });
    };
    Object.entries(values.devices).forEach(stood(floor.devices, placedAgain));
    Object.entries(values.jacks).forEach(stood(floor.jacks, () => {}));
    if (Object.keys(values.jacks).length) { platesFrom = null; drawJacks(); }         // (a jack put back may be on another plate now)
    Object.entries(values.cables).forEach(([id, was]) => {
      const c = one(floor.cables, id);
      if (!c) return;
      Object.assign(c, was);
      drawRoute(c);
      if (c.from) marks.push(c.route.length ? { line: chainOf(c) } : spot(c.from));
    });
    return marks;
  }
  // After places have changed on the map: what is drawn from them is drawn again, and the bar knows whether
  // there is something to save.
  function placesChanged() {
    holderCounts();                             // (what a rack, a stack, a cart or a shelf holds may have changed, and where it stands)
    if (fanned) fanOut(fanned.key);
    roomsMoved();                               // (the rooms may have moved, and with them what is out on the grounds)
    groundsFollow();
    fitLabels();                                // (and the cameras' views: a camera sees as far as the walls, which may have moved)
    labelAll();
    layersFollow();
    hand();
    drawRoutes(routed());                       // (a cable starts where its device now stands)
    cableHandles();
    raiseOpen();
    syncDirty();
  }

  // The floor takes on what the server says of it. What differs is drawn again where it stands and nothing else
  // is touched: the view, the tool in use and the layers stay. saved: this is the floor as it is saved (not a
  // look ahead from tryOn), so what has been changed here and not saved is laid back over it. Returns what
  // differed, as marks to pulse.
  function adopt(fresh, { saved = true } = {}) {
    const mine = saved ? unsaved() : null;
    const differs = (a, b) => JSON.stringify(a) !== JSON.stringify(b);
    // Whether the server's word on something differs from what the map holds of it (which may hold more besides).
    const changed = (now, held) => Object.keys(now).some((key) => key !== 'stamp' && differs(now[key], held[key]));
    const marks = [];
    // Something that stands somewhere and may have a cable: itself, and its cable if that is what changed and is drawn.
    const mark = (was, now) => { marks.push(spot(now || was)); if (now && now.route.length && (!was || differs(was.route, now.route))) marks.push({ line: chainOf(now) }); };
    if (saved) for (const kind of ['rooms', 'devices', 'jacks', 'cables']) fresh[kind].forEach((o) => { if (!(o.id in mine[kind])) { if (o.stamp) stamps.set(kind + o.id, o.stamp); placeSeen.set(kind + o.id, placeOf(kind, o)); } });
    const rooms = new Map(fresh.rooms.map((r) => [r.id, r]));
    floor.rooms = floor.rooms.filter((room) => {
      const now = rooms.get(room.id);
      rooms.delete(room.id);
      if (now && !changed(now, room)) return true;
      marks.push(ring((now || room).points));
      roomGroup.removeLayer(roomLayers.get(room.id)); roomLayers.delete(room.id);
      if (!now) return false;
      Object.assign(room, now);
      addRoom(room);
      return true;
    });
    rooms.forEach((room) => { floor.rooms.push(room); addRoom(room); marks.push(ring(room.points)); });           // (one that someone else has drawn since)
    const devices = new Map(fresh.devices.map((d) => [d.id, pick(d)]));
    floor.devices = floor.devices.filter((d) => {
      const now = devices.get(d.id);
      devices.delete(d.id);
      if (now && !changed(now, d)) return true;
      mark({ ...d }, now);
      if (markers.get(d.id)) deviceGroup.removeLayer(markers.get(d.id));
      markers.delete(d.id);
      forgetRoute(d);
      if (!now) { drawCone({ id: d.id, aim: null }); return false; }
      Object.assign(d, now);
      addDevice(d);
      return true;
    });
    devices.forEach((d) => { floor.devices.push(d); addDevice(d); mark(null, d); });
    // Wall jacks and a device's other cables: each stays the one it was (what is open in the panel may be holding it).
    // (Their cables are drawn again with the rest, below: only those of what has gone are taken away here.)
    const jacks = new Map(fresh.jacks.map((j) => [j.id, pickJack(j)]));
    floor.jacks = floor.jacks.filter((j) => {
      const now = jacks.get(j.id);
      jacks.delete(j.id);
      if (now && changed(now, j)) { mark({ ...j }, now); Object.assign(j, now); }
      if (!now) { mark(j, null); forgetRoute(j); }
      return Boolean(now);
    });
    jacks.forEach((j) => { floor.jacks.push(j); mark(null, j); });
    const cables = new Map(fresh.cables.map((c) => [c.id, c]));
    floor.cables = floor.cables.filter((c) => {
      const now = cables.get(c.id);
      cables.delete(c.id);
      if (!now) { if (c.from) marks.push(spot(c.from)); forgetRoute(c); return false; }
      const moved = differs(now.route, c.route);
      Object.assign(c, { cable: now.kind, device: now.device, to_device: now.to_device, to_jack: now.to_jack, route: now.route });
      if (moved && c.from) marks.push(c.route.length ? { line: chainOf(c) } : spot(c.from));
      return true;
    });
    cables.forEach((c) => { const made = pickCable(c); floor.cables.push(made); if (made.from && made.route.length) marks.push({ line: chainOf(made) }); });
    floor.people = fresh.people;
    drawJacks();
    if (saved) {
      savedShot = snapshot();
      setPlaces(mine);
      renderLayers();
    }
    placesChanged();
    return marks;
  }
  // The server's word on the floor, asked for and taken: after something was made, deleted or saved there.
  async function refresh() {
    await whole();
    const here = floor;
    let fresh;
    try { fresh = await call('GET', `/api/floors/${floor.id}/`, undefined, { quiet: true }); } catch { return []; }
    return floor === here ? adopt(fresh) : [];
  }
  // The panel after the map has changed under it. What it shows is shown afresh in its place (and what differs
  // there glows, if asked), unless something typed into it is waiting: then only what follows the map is brought
  // up to date. If the thing it showed has gone, the floor is shown.
  const panelHolds = (form) => form.classList.contains('dirty') || Boolean($('ppform')?.classList.contains('dirty')) || undoSteps.some((step) => step.boxes && step.boxes.form === form);
  function panelFollows(showing) {
    if (routing) return;                        // a route being drawn has the panel: it is left to be finished
    const open = panel.querySelector('form[data-of]');
    if (!open) { if (panel.querySelector('.tiles')) reopen(); return; }
    const of = open.dataset.of;
    if (!{ r: floor.rooms, d: floor.devices, j: floor.jacks }[of[0]].some((o) => o.id === Number(of.slice(1)))) { showFloorSummary(); return; }
    if (panelHolds(open)) { syncRouteBars(); if (of[0] === 'r') syncRoomSize(); if (of[0] === 'd') { syncAim(); stackRowsFollow(); heldFollows(); } aimFollow?.(); return; }
    if (showing) glow = { boxes: typedIn(open), routes: routeLinesSaid() };
    reopen();
  }
  // After someone else's change was met, or something made here was taken back: the floor as the server has it,
  // what differs pulsing, the panel following.
  async function putRight() {
    pulse(await refresh());
    panelFollows(true);
  }
  // Someone else's change was met while something typed here was still waiting: the panel was left as it was, for
  // what was typed to be read or copied. Once none of it is left (Undo, as the message said), the map and the
  // panel show how things now stand, and a change made again is made to that.
  let behind = false;
  document.addEventListener('tracked', () => {
    const open = panel.querySelector('form[data-of]');
    if (!behind || saving || panelDirty() || (open && panelHolds(open))) return;
    behind = false;
    putRight();
  });

  // Undo: the newest step is taken back, and only that. A change on the map goes back to how it stood (nothing is
  // asked of the server: it was never sent); a box of the panel takes back what it held. Taking back the making
  // of something deletes it, which asks first.
  const undoLast = () => inTurn(async () => {
    const step = undoSteps.pop();
    if (!step || step.floor !== floor.id) return;
    if (step.boxes) { step.boxes.undo(); return; }
    if (step.made.length) {
      if (!await window.ask('What was placed is deleted, with anything recorded about it since.', { title: `Undo ${step.label}?`, ok: 'Undo', danger: true })) { undoSteps.push(step); return; }
      let stuck = 0;
      for (const [kind, id] of step.made) {
        try { await call('DELETE', `/api/${kind}/${id}/`, undefined, { quiet: true }); forget(kind, id); } catch { stuck += 1; }
      }
      await putRight();
      if (stuck) window.tell('It could not be deleted: something has been changed since.', 'Undo');
      return;
    }
    const marks = setPlaces(step);
    placesChanged();
    pulse(marks);
    panelFollows(true);
  });
  // Something deleted cannot be put back by undo, so it is taken out of the steps that mention it. (made false: what
  // is still there, of which only where it stood is let go of. Its making can still be taken back.)
  function forget(kind, id, made = true) {
    undoSteps.forEach((step) => {
      if (made) step.made = step.made.filter(([k, i]) => !(k === kind && i === id));
      delete step[kind][id];
    });
    for (let i = undoSteps.length - 1; i >= 0; i -= 1) {            // a step with nothing left to take back is no step
      const step = undoSteps[i];
      if (!step.made.length && !changedIn(step) && !step.boxes) undoSteps.splice(i, 1);
    }
    told();
  }
  // A box of the panel was changed: a step, like a change on the map. undo: what puts it back. The step lives as
  // long as its form does: once the panel shows something else (saved, or let go of), there is nothing to put back.
  function typedStep(form, label, undo) {
    undoSteps.push({ label, floor: floor.id, made: [], rooms: {}, devices: {}, jacks: {}, cables: {}, boxes: { form, undo } });
    told();
  }
  const newestStep = () => {
    while (undoSteps.length && undoSteps[undoSteps.length - 1].boxes && !undoSteps[undoSteps.length - 1].boxes.form.isConnected) undoSteps.pop();
    return undoSteps[undoSteps.length - 1];
  };
  // The bar's Undo asks here. While a cable's route is being drawn, the last thing done is the last point
  // clicked: that is what it takes back.
  window.mapUndo = {
    can: () => (!editing || !floor ? '' : routing ? (routing.points.length ? 'the last point of the route' : 'starting to draw the route')
      : newestStep() && newestStep().floor === floor.id ? newestStep().label : ''),
    run: () => { if (!routing) undoLast(); else if (routing.points.length) { routing.points.pop(); routeRedraw(); } else stopRouting(false); },        // (with no point placed yet, what is taken back is the drawing itself: never what is typed in the form under it)
  };

  // Save: everything changed on the map and whatever is typed into the panel, sent together and saved together
  // or not at all. Afterward the floor is as the server has it, the panel is shown afresh, and there is nothing
  // left to undo. False if it was refused (why has been said) or what is typed cannot be sent as it stands.
  // It takes its turn among the steps: a change still being worked out when Save is pressed has landed by the
  // time what is unsaved is gathered, and is sent with the rest.
  let saving = null;
  function saveEverything() {
    saving = saving || inTurn(async () => {
      // (A route half drawn is neither saved nor thrown away by a Save: it is finished or let go of first.)
      if (routing) { say('Finish the cable\'s route first (click what it connects to, or press Enter), or press Esc to cancel it.'); return false; }
      const form = panel.querySelector('form[data-of]');
      const port = form && $('ppform')?.classList.contains('dirty') ? $('ppform') : null;
      const places = unsaved();
      let typed = null;
      if (form && form.classList.contains('dirty')) {
        typed = await form.answers();
        if (!typed) return false;
      }
      // (A panel port typed in and not yet recorded goes with the rest, as a detail of the panel it is typed under:
      // in the one request, so that it is saved with everything else or, if any of it is refused, not at all.)
      if (port) {
        typed = typed || { kind: 'devices', id: Number(form.dataset.of.slice(1)), data: {} };
        typed.data.panel_port = port.said();
      }
      if (typed && stamps.has(typed.kind + typed.id)) typed.data.seen = stamps.get(typed.kind + typed.id);
      if (!typed && !changedIn(places)) return true;
      if (form) form.sent = typedIn(form);
      let answer;
      try {
        answer = await call('POST', `/api/floors/${floor.id}/changes/`, { ...toSend(places), seen: lastSeen(places), ...(typed ? { typed } : {}) });
      } catch (e) { if (form) form.sent = null; if (e.met) giveWay(e.met); return false; }
      port?.classList.remove('dirty');
      undoSteps.length = 0;
      savedShot = snapshot();                   // (what was sent is what is saved; the server's word on the rest follows)
      form?.saved?.();
      await refresh();
      if (form?.isConnected) { form.classList.remove('dirty'); reopen(); }
      if (answer?.said?.length) say(answer.said.join(' '));          // (what it did besides, that was not asked for in so many words: who moved to this building)
      document.dispatchEvent(new Event('savednow'));          // the bar's Save shows a tick for a moment (ui.js)
      return true;
    }).finally(() => { saving = null; });
    return saving;
  }
  // Where each thing a Save moves stood and ran as this page last took it as saved (placeSeen). A thing someone else
  // has moved since refuses the whole Save, naming it (map_page.theirs).
  const lastSeen = (places) => Object.fromEntries(Object.keys(SENT).map((kind) => [kind, Object.fromEntries(Object.keys(places[kind]).map((id) => [id, placeSeen.get(kind + id) ?? null]))]));
  // Where a thing stands and runs, as the server sent it: what a Save sends of it (SENT).
  const placeOf = (kind, o) => Object.fromEntries(SENT[kind].map((f) => [f, o[f] ?? null]));
  // A Save was refused because someone else has saved some of what it moved (met: {devices: [id], ...}). This page's
  // changes to those give way, there and in the steps that hold them: the map then shows their version (see
  // call), and Undo does not put this page's older picture of them back. The rest stays, to be saved.
  function giveWay(met) {
    const theirs = differing(KEPT, true);
    Object.keys(KEPT).forEach((kind) => Object.keys(theirs[kind]).forEach((id) => { if (!(met[kind] || []).includes(Number(id))) delete theirs[kind][id]; }));
    setPlaces(theirs);
    Object.keys(KEPT).forEach((kind) => (met[kind] || []).forEach((id) => forget(kind, id)));
    placesChanged();
  }
  // What has been changed on the map and not saved is let go of: everything stands as it was last saved.
  function dropUnsaved() {
    if (!savedShot || !floor || savedShot.floor !== floor.id) return;
    setPlaces(differing(KEPT, true));
    undoSteps.length = 0;
    placesChanged();
  }
  document.addEventListener('discarded', () => { if (floor) { dropUnsaved(); panelFollows(false); } });         // (ui.js: asked about leaving, the answer was to discard)

  // Going from one thing to another with something typed and not saved: ask first (save, discard or stay). What is
  // changed on the map stays as it is meanwhile, waiting for Save. Leaving the floor is leaving all of it: the
  // question is then about everything not saved (guardAll), as it is on leaving the page or switching Edit off.
  const panelDirty = () => Boolean(panel.querySelector('form.dirty'));
  window.addEventListener('beforeunload', (e) => { if (panelDirty() || unsavedOnMap()) e.preventDefault(); });       // closing or reloading the page: the browser asks
  // What the person chooses to see next, pressed, typed or found, passes here once any question about what is not saved
  // has been answered: a floor asked for and still on its way is then no longer wanted (see loadFloor). What is only
  // drawn again (Edit switched, a layer shown or hidden, a step that has landed) is no choice. choice: false, for a
  // guard that is not one. Leaving the floor waits first for a step still on its way (a move the server has not
  // answered yet): landed, it is something not saved, and asked about with the rest.
  let choices = 0;
  const chose = () => { choices += 1; if (asking) { asking = 0; loading += 1; } };
  const guard = (go, choice = true) => {
    const now = () => { if (choice) chose(); go(); };
    if (panelDirty() && window.askToLeave) window.askToLeave(now); else now();
  };
  const guardAll = (go) => lastStep.then(() => {
    const now = () => { chose(); go(); };
    if ((panelDirty() || unsavedOnMap()) && window.askToLeave) window.askToLeave(now, true); else now();
  });
  // Every way of filling the panel starts here: drawing a cable is let go of, and whatever was asked for before
  // and has not answered yet is no longer wanted.
  let roomOpen = null;                  // the room the panel shows, while it shows one
  function opening() {
    endRouting();
    behind = false;                         // (whatever is opened is opened as it now stands)
    roomOpen = null;
    ringRoom(null);
    if (inHand) hand();                     // (the room that was in hand is let go of)
    aimFollow = null;
    if (previewed) { const was = previewed; previewed = null; drawCone(was); }       // a cone shown from boxes that were never saved goes back to how it is
    showAimHandle(null);
    if (moving) stopPlacing();              // something else was opened: nothing is waiting to be moved any more
    wanted += 1;
    return wanted;
  }

  // ---------- rooms ----------
  // Every type of room has a color (set in Settings, the same one a map file is drawn with) AND a line pattern,
  // so types can still be told apart on a black-and-white printout. The types a copy starts with have a pattern
  // each; one added since takes the next that is free, and hallways and entrances are left plain. Outdoors, the
  // first type has the pattern of open ground and any others (a walk, a drive lane, a parking row) are plain,
  // like the halls indoors: ground one passes over, told apart by color.
  const KIND_MARKS = { classroom: 'dots', office: 'diag', common: 'back', restroom: 'horiz', utility: 'vert', closet: 'grid', outdoor: 'plus', other: 'cross' };
  const SPARE_MARKS = ['rings', 'dash', 'ticks', 'weave', 'dots', 'diag', 'back', 'horiz', 'vert', 'grid', 'cross'];
  const KINDS = new Map();          // key -> { key, name, color, role, mark }
  cfg.kinds.forEach(([key, name, color, role]) => {
    const used = new Set([...KINDS.values()].map((k) => k.mark));
    const mark = ['hallway', 'exit'].includes(role) ? '' : role === 'outdoor' ? (used.has('plus') ? '' : 'plus')
      : KIND_MARKS[key] || SPARE_MARKS.find((m) => !used.has(m) && !Object.values(KIND_MARKS).includes(m)) || SPARE_MARKS[KINDS.size % SPARE_MARKS.length];
    KINDS.set(key, { key, name, color: safeColor(color, 'var(--of-nothing)'), role, mark });
  });
  const kindOf = (room) => (KINDS.has(room.kind) ? room.kind : KINDS.keys().next().value);
  const roleOfRoom = (room) => (KINDS.get(room.kind) || {}).role || '';

  // ---------- outdoor areas: shown, or left off ----------
  // Layers can leave the ground off the map (the lots, the walks, the fields) for a plan of the building alone,
  // on screen and on paper. What stands out on that ground goes with it: a camera on a pole in the lot. What is
  // on the building stays: a camera over a door, an access point under a canopy; but a camera that looks out at
  // the grounds shows no view of them (unless it is the camera that is open). The setting is one for every
  // floor, and means something only on a floor that has outdoor areas.
  const outdoor = (room) => roleOfRoom(room) === 'outdoor';
  const roomShown = (room) => showGrounds || !outdoor(room);
  // Where a device or a wall jack stands: 0 in a room of the building, 1 outside it but on it (no farther from
  // one of its rooms than a cable is drawn in through a wall: OUTSIDE in autoroute.py), 2 out on the grounds
  // (in an outdoor area, or nearer to one than to the building).
  const BY_THE_WALL = 10;
  const standings = new Map();          // by place, until the rooms change
  function standing(o) {
    const key = `${o.x},${o.y}`;
    if (!standings.has(key)) {
      const home = floor.rooms.find((r) => inside(r.points, o.x, o.y));
      let building = Infinity; let ground = home ? 0 : Infinity;
      if (!home || outdoor(home)) {
        floor.rooms.forEach((r) => {
          if (r === home) return;
          const far = apart(r.points, o.x, o.y);
          if (outdoor(r)) ground = Math.min(ground, far); else building = Math.min(building, far);
        });
      }
      standings.set(key, home && !outdoor(home) ? 0 : building > BY_THE_WALL && ground < building ? 2 : 1);
    }
    return standings.get(key);
  }
  const afield = (o) => standing(o) === 2;
  const leftOff = (o) => !showGrounds && afield(o);                          // (a device or a jack: off the map with the grounds)
  // Does a camera look out at the grounds? A step along its aim from where it stands is in no room of the
  // building. (A camera is as often on a wall line as beside it: which way it looks says more than which side
  // of the line it is counted on.)
  const looks = new Map();
  function looksOut(d) {
    const key = `${d.x},${d.y},${d.aim}`;
    if (!looks.has(key)) {
      const [x, y] = [d.x + 3 * Math.cos(rad(d.aim)), d.y + 3 * Math.sin(rad(d.aim))];
      const there = floor.rooms.find((r) => inside(r.points, x, y));
      looks.set(key, !there || outdoor(there));
    }
    return looks.get(key);
  }
  let anyGrounds = null;                // whether this floor has outdoor areas at all
  const groundsOff = () => {
    if (anyGrounds === null) anyGrounds = floor.rooms.some(outdoor);
    return !showGrounds && anyGrounds;
  };
  const roomsMoved = () => { standings.clear(); looks.clear(); anyGrounds = null; };     // all of it is worked out afresh
  // After things or rooms have moved with the outdoor areas off: each marker is on the map or off it by where
  // it now stands, and its cables with it.
  function groundsFollow() {
    if (showGrounds) return;
    let changed = false;
    floor.devices.forEach((d) => {
      const m = markers.get(d.id);
      if (!m || deviceGroup.hasLayer(m) === markShown(d)) return;
      if (markShown(d)) m.addTo(deviceGroup); else deviceGroup.removeLayer(m);
      drawRoute(d);
      changed = true;
    });
    if (changed) drawRoutes(floor.cables);
    if (showJacks && plates().some((group) => jackGroup.hasLayer(jackMarkers.get(group[0].id)) === leftOff(group[0]))) drawJacks();
  }
  const deviceShown = (d) => !hidden.has(d.type) && !leftOff(d);
  const MARKS = {
    dots: [10, '<circle class="dot" cx="5" cy="5" r="1.1"/>'],
    diag: [10, '<path d="M-2,2 l4,-4 M0,10 l10,-10 M8,12 l4,-4"/>'],
    back: [10, '<path d="M-2,8 l4,4 M0,0 l10,10 M8,-2 l4,4"/>'],
    horiz: [8, '<path d="M0,4 h8"/>'],
    vert: [8, '<path d="M4,0 v8"/>'],
    grid: [8, '<path d="M0,4 h8 M4,0 v8"/>'],
    cross: [10, '<path d="M0,0 l10,10 M0,10 l10,-10"/>'],
    plus: [18, '<path d="M9,6 v6 M6,9 h6"/>'],
    rings: [12, '<circle cx="6" cy="6" r="2.6"/>'],
    dash: [12, '<path d="M1,6 h5 M7,12 h5 M7,0 h5"/>'],
    ticks: [10, '<path d="M5,2 v3 M0,7 v3 M10,7 v3"/>'],
    weave: [12, '<path d="M0,3 h6 M9,0 v6 M6,9 h6 M3,6 v6"/>'],
  };
  document.body.insertAdjacentHTML('beforeend', `<svg class="patterns" width="0" height="0" aria-hidden="true"><defs>${
    [...KINDS.values()].map((kind) => {
      const [tile, shape] = MARKS[kind.mark] || [8, ''];
      return `<pattern id="pat-${kind.key}" width="${tile}" height="${tile}" patternUnits="userSpaceOnUse">
        <rect width="${tile}" height="${tile}" ${kind.color.startsWith('var') ? 'class="nokind"' : `class="floor" style="--tint:${kind.color}"`}/>
        <rect class="veil" width="${tile}" height="${tile}"/>
        <g class="marks">${shape}</g></pattern>`;
    }).join('')}</defs></svg>`);

  // Outdoors is ground, not a room: a lighter fill and a finer line, so a building stands out from its grounds
  // and a picture laid under the floor shows through its lot.
  function roomStyle(room) {
    const outdoors = roleOfRoom(room) === 'outdoor';
    return {
      color: 'currentColor', weight: !room.measured ? 1.5 : outdoors ? 1 : 2, opacity: outdoors ? 0.55 : 1, fillColor: `url(#pat-${kindOf(room)})`,       // (the outline: the color of the layer it is drawn in, map.css)
      fillOpacity: outdoors ? 0.5 : 0.75, dashArray: room.measured ? null : '5 4',
    };
  }

  // Legend in the map corner (so it prints with the map): one row per room type on this floor.
  const legend = L.control({ position: 'bottomleft' });
  // It begins folded to a pill, its compass and its name (its first line is what opens and shuts it), and stays as
  // it was left: open, it lies over a corner of the map, and the view of the whole floor is fitted beside it. Its
  // first line says what it is while it is folded, and which way north is over its rows (and so on paper).
  legend.onAdd = () => {
    const box = L.DomUtil.create('div', 'legend');
    L.DomEvent.disableClickPropagation(box);
    // (How it is wanted is what a press on its first line leaves it as: being drawn open, or opened for the printer, says nothing of that.)
    box.addEventListener('click', (e) => { const first = e.target.closest('summary'); if (first) setTimeout(() => store.set('legendOpen', first.parentElement.open)); });
    box.addEventListener('toggle', legendMoved, true);          // (folded or opened: the plan is fitted beside what is left of it)
    return box;
  };
  let showLegend = store.get('showLegend', true);
  let legendWas = '';              // how large the legend last stood on the map
  const legendMoved = () => {
    const box = showLegend ? legend.getContainer()?.getBoundingClientRect() : null;
    const now = box ? `${Math.round(box.width)} ${Math.round(box.height)}` : '';
    if (now !== legendWas) { legendWas = now; reframe(); }
  };
  function renderLegend() {
    if (!showLegend) { legend.remove(); legendMoved(); return; }
    legend.addTo(map);
    const present = new Set(floor.rooms.filter(roomShown).map(kindOf));
    legend.getContainer().innerHTML = `<details ${store.get('legendOpen', false) ? 'open' : ''}><summary class="north" title="Show or hide the legend"><svg class="compass" width="26" height="26" viewBox="0 0 24 24" style="--turn:${turn * 90}deg">
      <circle class="rim" cx="12" cy="12" r="10.5"/><path class="north" d="M12 2.500l3.400 9.500H8.600z"/><path class="south" d="M12 21.500l3.400-9.500H8.600z"/></svg><b>Legend</b><span class="way">North ${['up', 'right', 'down', 'left'][turn]}</span><span class="chev">${ui('chevron')}</span></summary>`
      + [...KINDS.values()].filter((kind) => present.has(kind.key)).map((kind) =>
      `<div><svg class="key" width="26" height="14"><rect x="0.5" y="0.5" width="25" height="13" fill="url(#pat-${kind.key})"/></svg>${esc(kind.name)}</div>`).join('')
      + (floor.rooms.filter(roomShown).some((room) => !room.measured) ? `<div><svg class="key" width="26" height="14"><rect x="1" y="1" width="24" height="12" fill="none" stroke-dasharray="5 4"/></svg>Not measured</div>` : '')          // (only where a room shown is not)
      + [...kindsHere()].filter(([key]) => !hiddenCables.has(key)).map(([key]) => `<div>${wireSample(kindOfCable(key))}${esc(kindOfCable(key).label)}</div>`).join('')
      + '</details>';
    legendMoved();
  }

  function roomLabelHtml(room) {
    const top = esc(room.number || room.name);
    let sub = room.number && room.name ? `<br><span>${esc(room.name)}</span>` : '';
    if (showSizes) { const [w, h] = size(room.points); sub = `<br><span>${grouped(w)} × ${grouped(h)}${room.measured ? '' : ' ?'}</span>`; }
    return `<b>${top}</b>${sub}`;
  }

  // After a room is moved, pull its edges flush with (or in line with) the rooms
  // beside it. Left-right and up-down are handled separately, and only rooms that
  // sit alongside in the other direction count, so a far-off room never wins.
  function snapMove(room, points) {
    const tolerance = 12 / map.getZoomScale(map.getZoom(), 0);
    const mine = reach(points);
    const alongside = (a, b) => a[0] <= b[1] + tolerance && b[0] <= a[1] + tolerance;
    const shift = { x: 0, y: 0 }; const best = { x: tolerance, y: tolerance };
    floor.rooms.forEach((other) => {
      if (other.id === room.id) return;
      const theirs = reach(other.points);
      [['x', 'y'], ['y', 'x']].forEach(([axis, cross]) => {
        if (!alongside(mine[cross], theirs[cross])) return;
        mine[axis].forEach((m) => theirs[axis].forEach((t) => {
          if (Math.abs(t - m) < best[axis]) { best[axis] = Math.abs(t - m); shift[axis] = t - m; }
        }));
      });
    });
    return points.map(([x, y]) => [round(x + shift.x), round(y + shift.y)]);
  }

  // Rooms may not share floor space, and a room needs some. While one is being drawn, moved, reshaped or turned
  // it shows red wherever letting go would not be allowed; let go there, it goes back to where it was and a line
  // at the bottom of the map says why. (The server checks too, and has the last word.)
  const WONT_FIT = { get color() { return tone('danger'); }, get fillColor() { return tone('danger'); }, fillOpacity: 0.4, dashArray: null };       // (the color as the page has it when it is asked for)
  // Why these outlines cannot be: changes is a Map of room (or null, for a new one) to its new outline. '' if they can.
  function wontFit(changes) {
    for (const [room, points] of changes) {
      if (points.length < 3 || area(points) < 0.01) return 'A room must have some area.';
      const other = floor.rooms.find((o) => o !== room && overlaps(points, changes.get(o) || o.points));
      if (other) return `This would overlap ${other.label ? `"${other.label}"` : 'another room'}. Rooms can share walls but cannot overlap.`;
    }
    return '';
  }
  // The outline a tool reports while it is in use: a rectangle's bounds, or a ring of corners.
  const ringOf = (latlngs) => (latlngs.getSouthWest
    ? [latlngs.getSouthWest(), latlngs.getSouthEast(), latlngs.getNorthEast(), latlngs.getNorthWest()]
    : Array.isArray(latlngs[0]) ? latlngs[0] : latlngs).map((ll) => [round(ll.lng), round(ll.lat)]);
  // A line at the bottom of the map that says something and goes away by itself.
  let saying;
  function say(text, stay = false, action = null) {        // stay: it is shown until something else is said, or it is taken away; action: {label, go}, a button after it
    $('mapsay').textContent = text;
    if (text && action) {
      const b = Object.assign(document.createElement('button'), { type: 'button', className: 'link', textContent: action.label });
      b.addEventListener('click', () => { say(''); action.go(); });
      $('mapsay').append(' ', b);
    }
    $('mapsay').hidden = !text;
    clearTimeout(saying);
    if (text && !stay) saying = setTimeout(() => { $('mapsay').hidden = true; }, ms('--t-said'));
  }

  // named: with its name, as it is drawn (a floor being drawn names its rooms a frame later: loadFloor).
  function addRoom(room, named = true) {
    // Upright rectangles stay rectangles while being reshaped; anything else is a free polygon.
    const layer = (rectOf(room.points)
      ? L.rectangle(L.latLngBounds(toLatLngs(room.points)), roomStyle(room))
      : L.polygon(toLatLngs(room.points), roomStyle(room)));
    if (roomShown(room)) layer.addTo(roomGroup);        // (an outdoor area left off in Layers is kept, off the map, to be put back)
    if (!laying && editing && floorBounds && roomShown(room)) { floorBounds.extend(roomBox(room)); limitPan(); }          // (drawn just now, it is floor to go on from)
    layer.getCenter = () => {                   // where the label sits
      const box = boxOf(room);
      return L.latLng(box.y + box.h / 2, box.x + box.w / 2);
    };
    if (named) nameRoom(room, layer);
    layer.on('click', () => {
      if (inHand && inHand.room === room) return;                           // (it is open already, and in hand: there is nothing to leave)
      if (!placing && !measuring && !routing) guard(() => { comeToRoom(room.id); showRoom(room.id); });
    });
    byKeyboard(layer, () => `${[room.number, room.name].filter(Boolean).join(' ') || 'A room'}, ${(KINDS.get(kindOf(room)) || {}).name || 'room'}`, true);
    // While it is being moved, reshaped or turned: red where it would not be allowed to stay.
    let dragged = false;
    layer.on('pm:dragstart', () => { dragged = true; });
    const landing = (points, free) => (dragged && !free ? snapMove(room, points) : points);      // after a move, edges are pulled flush with nearby rooms (free: not this time, Alt is held)
    layer.on('pm:change', (e) => layer.setStyle(wontFit(new Map([[room, landing(ringOf(e.latlngs), e.free)]])) ? WONT_FIT : roomStyle(room)));
    // What was done to it while it was in hand (see hand): a corner dragged (the library says so), or the room
    // moved or turned (hand says so, in the library's words).
    layer.on('pm:dragend pm:rotateend', (e) => saveOutline(e.type, e.free));
    // (The library reports an edit as soon as a corner is added, and that is also how the drag begins that pulls a
    // new corner out of a side. That one is not the end of it: nothing is saved under a corner still being dragged.)
    layer.on('pm:edit', () => queueMicrotask(() => {
      if (inHand && inHand.layer === layer) { if (inHand.held) return; inHand.rest(); }
      saveOutline('pm:edit');
    }));
    // Let go of in the middle of being dragged (something else was opened meanwhile, or a second finger made it a
    // pinch): it is as it was.
    layer.on('hand:back', () => {
      dragged = false;
      if (layer instanceof L.Rectangle) layer.setBounds(L.latLngBounds(toLatLngs(room.points))); else layer.setLatLngs(toLatLngs(room.points));
      layer.setStyle(roomStyle(room));
    });
    const putBack = () => {                 // (asked for in its turn: by then an earlier step may have drawn it again, or it may be gone)
      if (!floor.rooms.includes(room)) return;
      const drawn = roomLayers.get(room.id);
      if (drawn) roomGroup.removeLayer(drawn);
      addRoom(room);
      fitLabels();
      hand();
    };
    const saveOutline = (how, free) => {
      const points = landing(toPoints(layer), free);
      dragged = false;
      roomSteps += 1;
      tracked(`${{ 'pm:dragend': 'moving', 'pm:rotateend': 'rotating' }[how] || 'reshaping'} ${room.label || 'a room'}`, () => outlineSaved(points))
        .finally(() => { roomSteps -= 1; if (inHand?.resting) hand(); });         // (however it came out, the room is taken in hand again: see resting)
    };
    const outlineSaved = async (points) => {
      // Let go of where it was, or near enough to be pulled back flush with it: nothing has changed. It is drawn
      // where it is, and there is no step to undo. (Asked in its turn, of the room as the step before left it.)
      const corners = (ring) => String(ring.map(String).sort());
      if (corners(points) === corners(room.points)) { putBack(); return; }
      const why = wontFit(new Map([[room, points]]));
      if (why) { say(why); putBack(); return; }
      if (!await tryOn({ rooms: { [room.id]: points } })) { putBack(); return; }       // refused all the same (the message has been shown)
      const open = panel.querySelector('form[data-of]');
      if (roomOpen === room.id && (!open || !panelHolds(open))) showRoom(room.id); else panelFollows(false);       // (something else opened meanwhile keeps the panel)
    };
    roomLayers.set(room.id, layer);
  }
  const nameRoom = (room, layer) => layer.bindTooltip(roomLabelHtml(room), { permanent: true, direction: 'center', className: 'roomlabel' });
  // The room that is open is outlined in the highlight, as a device that is open is ringed: a line of its own over the
  // floor's, which takes no press (the room under it does). Not while the room is in hand (Edit on: its handles mark
  // it, and its outline moves under them), and not on paper (map.css).
  let roomRing = null;
  function ringRoom(room) {
    roomRing?.remove();
    roomRing = room && !editing ? L.polygon(toLatLngs(room.points), { weight: 3, fill: false, interactive: false, pmIgnore: true, className: 'roomring' }).addTo(map) : null;
  }

  // A room being drawn shows red, likewise, where it could not be.
  map.on('pm:drawstart', ({ workingLayer }) => {
    const o = workingLayer.options;
    const usual = { color: o.color || tone('of-draft'), fillColor: o.fillColor || o.color || tone('of-draft'), fillOpacity: o.fillOpacity ?? 0.2 };
    workingLayer.on('pm:change', (e) => {
      const points = ringOf(e.latlngs);
      workingLayer.setStyle(points.length > 2 && wontFit(new Map([[null, points]])) ? WONT_FIT : usual);
    });
  });
  map.on('pm:create', (e) => tracked('drawing a room', async () => {
    const points = toPoints(e.layer);
    e.layer.remove();
    const why = wontFit(new Map([[null, points]]));
    if (why) { say(why); return; }
    let room;
    try {
      // (It starts as the type the last room was given: a row of classrooms is drawn without choosing each time.)
      const kind = store.get('roomKind', '');
      room = await call('POST', '/api/rooms/', { floor: floor.id, points, name: 'New room', ...(KINDS.has(kind) ? { kind } : {}) });
    } catch { return; }
    floor.rooms.push(room);
    addRoom(room);
    fitLabels();
    renderLayers();
    await refresh();
    if (!panelDirty()) showRoom(room.id);
  }));

  // ---------- devices ----------
  // A rack, a cart or a shelf holds devices (DeviceType.HOLDERS): fixtures, placed by hand, whose marker stands for
  // it and all it holds, with how many on its corner. Any other device standing on the map by itself can be the top
  // of a stack (a display with the player and the soundbar under it): what is under it points at it, in its order
  // (place: 1 just under the top), and stands where it stands. A stack's marker is its top's, square, in the top's
  // icon and color, with how many devices are in the stack, the top among them. What is in a rack, a cart, a shelf
  // or a stack has no marker of its own: it is reached through it, on the map and in the panel.
  const HOLDERS = ['rack', 'cart', 'storage'];
  const holds = (d) => HOLDERS.includes((types.get(d?.type) || {}).role);         // a rack, a cart or a shelf
  const holderOf = (d) => (d?.holder ? floor.devices.find((x) => x.id === d.holder) || null : null);         // what it is in: a fixture, or its stack's top
  // (What asks this of every marker on a floor, as its names and its labels are laid out, has it worked out for all of
  // them at once first, and nothing on the floor changes until it is done: atOnce. Anything else asks as things stand.)
  let tally = null;                 // {a holder's id, or a stack's top's: what is in it}, while that lasts
  const atOnce = (work) => {
    if (tally) return work();
    tally = new Map();
    floor.devices.forEach((x) => { if (!x.holder) return; if (tally.has(x.holder)) tally.get(x.holder).push(x); else tally.set(x.holder, [x]); });
    try { return work(); } finally { tally = null; }
  };
  const heldIn = (h) => (tally ? [...(tally.get(h.id) || [])] : floor.devices.filter((x) => x.holder === h.id));
  const held = (d) => Boolean(holderOf(d));
  const under = (d) => { if (tally) return tally.get(d.id)?.length || 0; let n = 0; for (const x of floor.devices) if (x.holder === d.id) n += 1; return n; };       // (counted, not listed: asked of every marker on a floor)
  const isTop = (d) => Boolean(d) && !holds(d) && !d.holder && under(d) > 0;          // the top of a stack
  const squared = (d) => holds(d) || isTop(d);          // drawn as a square: what stands for more than itself
  const tallOf = (d) => d.units || (roleOf(d) === 'rack' ? 42 : 1);
  const whatIs = (d) => d.model || (types.get(d.type) || {}).name || '';        // what a device is, in a line under its name: its model, else its type
  // How many its marker says: what a fixture holds; every device of a stack, its top too (a display, its player and
  // its soundbar: 3); nothing for a device by itself.
  const countOf = (d) => { const n = under(d); return holds(d) || !n ? n : n + 1; };
  // What a fixture holds, or a stack is, in the order the panel lists it and the map spreads it: a stack's top first,
  // then the rest by place (any with no place yet after them, by name); a rack's from its top unit down, what has no
  // position yet last; a cart's or a shelf's by name.
  function inOrder(h) {
    const inside = byName(heldIn(h));
    if (roleOf(h) === 'rack') return inside.sort((a, b) => (b.slot || 0) - (a.slot || 0));
    return holds(h) ? inside : [h, ...inside.sort((a, b) => (a.place ?? 1e9) - (b.place ?? 1e9))];
  }
  // A stack on the map is its face: its first device Layers shows (its top, unless the top's type is hidden), whose icon
  // and color its square takes, counting those of it shown; with none shown it has no marker, as any hidden device.
  // A click on it opens its face. Anything else stands for itself.
  const faceOf = (d) => (isTop(d) ? inOrder(d).find(deviceShown) || null : d);
  const markShown = (d) => (isTop(d) ? Boolean(faceOf(d)) : deviceShown(d));
  // The network's own places on a floor: a rack, and a switch or a patch panel that stands by itself (a stack by its
  // face). The floor's panel lists them first, and they stay markers where the rest are dots (farAway).
  const GEAR = ['switch', 'panel'];
  const landmark = (d) => { const role = (x) => (types.get(x?.type) || {}).role; return role(d) === 'rack' || GEAR.includes(role(faceOf(d) || d)); };
  const stackTop = (d) => { if (!d || holds(d)) return null; if (isTop(d)) return d; const h = holderOf(d); return h && !holds(h) ? h : null; };       // the top of the stack it is in, or tops
  // How a marker is to look, as far as what it holds goes: a fixture's count; a stack's face and how many of it are shown.
  const markLook = (d) => { if (holds(d)) return under(d); if (!isTop(d)) return 0; const f = faceOf(d); return `${f?.id}:${f?.type}:${f?.connection}:${inOrder(d).filter(deviceShown).length}`; };
  function deviceIcon(device) {
    const face = faceOf(device) || device;
    const t = types.get(face.type) || { color: tone('of-device') };
    const marked = device.key === selectedKey || (selectedKey && holderOf(floor.devices.find((x) => x.key === selectedKey))?.id === device.id) ? ' chosen' : '';
    const shown = isTop(device) ? inOrder(device).filter(deviceShown).length : 0;
    return L.divIcon({
      className: '',
      html: badge(t, `${marked}${landmark(device) ? ' gear' : ''}`, face.connection === 'wifi', holds(device) ? under(device) : shown > 1 ? shown : 0, holds(device) || shown > 1), iconSize: [28, 28], iconAnchor: [14, 14],
    });
  }
  // How many a marker counts, and whether it is square, after what is in what has changed (a device put in, taken
  // out, a stack made or undone): only a marker whose count has changed is drawn again. (Counted in one pass.)
  function holderCounts() {
    const counts = new Map();
    floor.devices.forEach((d) => { if (d.holder) counts.set(d.holder, (counts.get(d.holder) || 0) + 1); });
    floor.devices.forEach((d) => {
      const marker = markers.get(d.id);
      if (!marker) return;
      const said = counts.get(d.id) ? markLook(d) : 0;
      if (marker.held !== said) { marker.held = said; marker.setIcon(deviceIcon(d)); marker.sayName?.(); }          // (and what a screen reader is told of it)
      if (deviceGroup.hasLayer(marker) !== markShown(d)) { if (markShown(d)) marker.addTo(deviceGroup); else deviceGroup.removeLayer(marker); }
    });
  }

  // ---------- what a camera sees ----------
  // A cone from where the camera stands: which way it looks (aim, in degrees counterclockwise from the floor's +x),
  // how wide (spread) and how far (reach, in feet). A device with no aim has none. A camera does not see through
  // walls, so the cone stops at the first one in each direction; it is shaded strongest at the camera and fades
  // out toward the end of its reach. Cones lie over the rooms and under the markers, and take no clicks.
  map.createPane('views').style.zIndex = 450;
  map.getPane('views').style.pointerEvents = 'none';
  const viewGroup = L.layerGroup().addTo(map);
  const cones = new Map();
  const rad = (degrees) => (degrees * Math.PI) / 180;
  const coneEnd = (d) => [d.y + d.reach * Math.sin(rad(d.aim)), d.x + d.reach * Math.cos(rad(d.aim))];

  // The floor's walls, as [[x1, y1], [x2, y2]] stretches: every side of every room, less the stretches where two
  // rooms that run into one another meet, since no wall stands there: a hallway into a hallway or an entrance,
  // and any of those into a room marked an open area (a kitchen's stations, a dining room), or two such rooms.
  // An open area's other sides are walls like any room's, so the building's own outline still stops a view.
  // An outdoor area has no walls of its own: a parking lot's outline is paint on the ground, and a camera on the
  // building looks straight across it (the building's own rooms are what stop a view there).
  // Worked out when first wanted, and again whenever a room changes (drawViews).
  const isOpen = (room) => ['hallway', 'exit'].includes(roleOfRoom(room)) || Boolean(room.open && !roleOfRoom(room));       // (the tick is a room's: left on something since made a hallway or ground outdoors, it means nothing)
  let walls = null;
  function wallsOfFloor() {
    if (walls) return walls;
    walls = [];
    const sides = (room) => room.points.map((p, i) => [p, room.points[(i + 1) % room.points.length]]);
    // An upright or level side lies on a line ("x:12" or "y:40") and covers a span of it; a slanted one is only ever a wall.
    const lineOf = ([p, q]) => (p[0] === q[0] ? { key: `x:${p[0]}`, at: p[0], upright: true, span: [Math.min(p[1], q[1]), Math.max(p[1], q[1])] }
      : p[1] === q[1] ? { key: `y:${p[1]}`, at: p[1], upright: false, span: [Math.min(p[0], q[0]), Math.max(p[0], q[0])] } : null);
    const open = new Map();
    floor.rooms.filter(isOpen).forEach((room) => sides(room).forEach((side) => {
      const lies = lineOf(side);
      if (lies) open.set(lies.key, [...(open.get(lies.key) || []), { room: room.id, span: lies.span }]);
    }));
    floor.rooms.filter((room) => roleOfRoom(room) !== 'outdoor').forEach((room) => sides(room).forEach((side) => {
      const lies = lineOf(side);
      const meets = lies && isOpen(room) ? (open.get(lies.key) || []).filter((o) => o.room !== room.id) : [];
      let left = lies ? [lies.span] : [];
      meets.forEach((o) => {                      // what is left of this side once the stretch shared with that room is cut out
        left = left.flatMap(([from, to]) => (Math.min(to, o.span[1]) - Math.max(from, o.span[0]) < 0.01 ? [[from, to]]
          : [[from, Math.max(from, o.span[0])], [Math.min(to, o.span[1]), to]].filter(([p, q]) => q - p > 0.01)));
      });
      if (!meets.length) walls.push(side);
      else left.forEach(([from, to]) => walls.push(lies.upright ? [[lies.at, from], [lies.at, to]] : [[from, lies.at], [to, lies.at]]));
    }));
    return walls;
  }

  // A camera is mounted on a wall, or in a corner. The walls it stands on lead off from it in some directions
  // (ways: angles), and divide what is around it into parts; it sees the part it is aimed into, and nothing of
  // the others. Returns that part as [where it begins, how far round it goes]: none when nothing is shut off,
  // and two when it is aimed straight along one of those walls (the part to either side of it).
  const FULL = 2 * Math.PI;
  const round360 = (angle) => ((angle % FULL) + FULL) % FULL;
  function partsSeen(d, ways) {
    if (ways.length < 2) return [];                   // (the end of one wall shuts nothing off)
    const aim = round360(rad(d.aim));
    const ALONG = 0.02;                                // about a degree
    const offAim = ways.filter((way) => Math.min(round360(way - aim), round360(aim - way)) > ALONG);
    if (!offAim.length) return [];
    const before = offAim.reduce((best, way) => (round360(aim - way) < round360(aim - best) ? way : best));      // the first wall met turning one way from the aim,
    const after = offAim.reduce((best, way) => (round360(way - aim) < round360(best - aim) ? way : best));       // and the other
    if (offAim.length === ways.length) return [[before, round360(after - before) || FULL]];
    return [[before, round360(aim - before) || FULL], [aim, round360(after - aim) || FULL]];
  }

  // What the camera can see: the corners of its cone, [lat, lng] each, cut off at the walls. Rays are cast across
  // the cone, with one to each side of every wall end in it so that corners come out sharp. Aimed straight along
  // a wall it stands on, it looks to the side where it sees more: down the hall, not into the room beside it.
  function sight(d) {
    const from = rad(d.aim - d.spread / 2);
    const across = rad(d.spread);
    const near = [];                // the walls it could see
    const ways = [];                // the walls it stands on: which ways they lead off from it
    wallsOfFloor().forEach(([[x1, y1], [x2, y2]]) => {
      const ex = x2 - x1; const ey = y2 - y1;
      const along = Math.max(0, Math.min(1, ((d.x - x1) * ex + (d.y - y1) * ey) / (ex * ex + ey * ey || 1)));
      const away = Math.hypot(d.x - (x1 + along * ex), d.y - (y1 + along * ey));
      if (away > d.reach) return;
      if (away >= 0.3) { near.push({ x1, y1, ex, ey, x2, y2 }); return; }
      [[x1, y1], [x2, y2]].forEach(([x, y]) => { if (Math.hypot(x - d.x, y - d.y) >= 0.3) ways.push(round360(Math.atan2(y - d.y, x - d.x))); });
    });
    // The cone as it is with one part of its surroundings open to it (or all of them): its corners, and how much it takes in.
    const view = (part) => {
      const swings = new Set();     // how far round from the cone's first edge each ray goes, 0 to across
      const steps = Math.max(2, Math.ceil(d.spread / 1.5));
      for (let i = 0; i <= steps; i += 1) swings.add((across * i) / steps);
      const sharp = (angle) => {
        const swing = round360(angle - from);
        [swing - 0.0005, swing + 0.0005].forEach((a) => { if (a > 0 && a < across) swings.add(a); });
      };
      near.forEach((w) => [[w.x1, w.y1], [w.x2, w.y2]].forEach(([x, y]) => sharp(Math.atan2(y - d.y, x - d.x))));
      if (part) [part[0], part[0] + part[1]].forEach(sharp);
      const rays = [...swings].sort((p, q) => p - q).map((swing) => {
        const dx = Math.cos(from + swing); const dy = Math.sin(from + swing);
        let far = part && round360(from + swing - part[0]) > part[1] ? 0 : d.reach;       // behind a wall it stands on: nothing
        for (const w of near) {
          if (!far) break;
          const facing = dx * w.ey - dy * w.ex;
          if (Math.abs(facing) < 1e-9) continue;
          const t = ((w.x1 - d.x) * w.ey - (w.y1 - d.y) * w.ex) / facing;           // how far along the ray
          const u = ((w.x1 - d.x) * dy - (w.y1 - d.y) * dx) / facing;               // how far along the wall, 0 to 1
          if (t > 1e-6 && t < far && u >= 0 && u <= 1) far = t;
        }
        return { swing, far, corner: [d.y + far * dy, d.x + far * dx] };
      });
      const area = rays.slice(1).reduce((sum, ray, i) => sum + 0.5 * ray.far * rays[i].far * Math.sin(ray.swing - rays[i].swing), 0);
      return { corners: rays.map((ray) => ray.corner), area };
    };
    const parts = partsSeen(d, ways);
    const seen = (parts.length ? parts.map(view) : [view(null)]).reduce((best, other) => (other.area > best.area ? other : best)).corners;
    return d.spread >= 360 ? seen : [[d.y, d.x], ...seen];
  }

  // A cone is cast again only when its camera or the walls have changed; otherwise (the zoom has changed, say) only
  // its shading is set out again. Its key says what it was cast from (wallsCast: which walls).
  let wallsCast = 0; let wallsFrom = '';
  function drawCone(d) {
    const was = cones.get(d.id);
    // Switched off in Layers, or a view of grounds that are off: only that of the camera that is open.
    const shown = d.aim != null && floor && deviceShown(d) && !((!showViews || (groundsOff() && looksOut(d))) && selectedKey !== `d${d.id}` && d !== previewed);
    const key = shown ? [wallsCast, d.x, d.y, d.aim, d.spread, d.reach, d.type].join(' ') : '';
    if (was && was.key === key) { was.camera = d; shade(was); light(was); return; }
    if (was) { viewGroup.removeLayer(was); cones.delete(d.id); }
    document.getElementById(`view${d.id}`)?.remove();
    if (!shown) return;
    const color = safeColor((types.get(d.type) || {}).color, tone('of-device'));
    const cone = L.polygon(sight(d), { pane: 'views', stroke: false, fillColor: color, fillOpacity: 0.3, interactive: false, pmIgnore: true }).addTo(viewGroup);
    Object.assign(cone, { key, camera: d });
    cones.set(d.id, cone);
    // Its shading: a gradient centered on the camera and as wide as its reach (see shade).
    const path = cone.getElement();
    const svg = path?.ownerSVGElement;
    if (!svg) return;
    const defs = svg.querySelector('defs') || svg.insertBefore(L.SVG.create('defs'), svg.firstChild);
    const gradient = L.SVG.create('radialGradient');
    gradient.setAttribute('id', `view${d.id}`);
    gradient.setAttribute('gradientUnits', 'userSpaceOnUse');
    [[0, 0.5], [0.55, 0.26], [1, 0.03]].forEach(([at, strength]) => {
      const stop = L.SVG.create('stop');
      stop.setAttribute('offset', at); stop.setAttribute('stop-color', color); stop.setAttribute('stop-opacity', strength);
      gradient.appendChild(stop);
    });
    defs.appendChild(gradient);
    path.setAttribute('fill', `url(#view${d.id})`);
    path.setAttribute('fill-opacity', 1);
    shade(cone);
    light(cone);
  }
  // A view is drawn faintly: which way its camera looks, without a hall's dozen views taking the floor over. It is
  // drawn whole for the camera that is open (and so the one being aimed), the one whose boxes are being tried, and the
  // one the pointer or the keyboard is on (map.css: .lit; on paper every view is whole).
  let pointedAt = 0;                // the camera the pointer or the keyboard is on, by its id
  function light(cone) {
    const id = cone.camera.id;
    cone.getElement()?.classList.toggle('lit', selectedKey === `d${id}` || previewed?.id === id || pointedAt === id);
  }
  function pointAt(e, on) {
    const icon = e.target.closest?.('.leaflet-marker-icon');
    if (!on && icon && icon.contains(e.relatedTarget)) return;          // (from one part of a marker to another: still on it)
    const d = on ? icon?.carries?.().device : null;
    const id = d && d.aim != null ? d.id : 0;
    if (id === pointedAt) return;
    const was = cones.get(pointedAt);
    pointedAt = id;
    [was, cones.get(id)].forEach((cone) => { if (cone) light(cone); });
  }
  map.getPane('markerPane').addEventListener('pointerover', (e) => pointAt(e, e.pointerType !== 'touch'));        // (a finger has nothing to point with: what it presses is opened)
  map.getPane('markerPane').addEventListener('pointerout', (e) => pointAt(e, false));
  map.getPane('markerPane').addEventListener('focusin', (e) => pointAt(e, e.target.matches?.(':focus-visible')));        // (the keyboard's: a marker pressed keeps the keyboard's place without being pointed at)
  map.getPane('markerPane').addEventListener('focusout', (e) => pointAt(e, false));
  // A cone's shading is set out in the pixels of the drawing, which are other after every zoom, and after the
  // view is laid out afresh.
  function shade(cone) {
    const d = cone.camera;
    const gradient = document.getElementById(`view${d.id}`);
    if (!gradient) return;
    const center = map.latLngToLayerPoint([d.y, d.x]);
    gradient.setAttribute('cx', center.x); gradient.setAttribute('cy', center.y);
    gradient.setAttribute('r', center.distanceTo(map.latLngToLayerPoint(coneEnd(d))) || 1);
  }
  map.on('viewreset', () => cones.forEach(shade));
  // Every cone again: the rooms may have changed (so the walls have), or the zoom has (so the pixels have).
  function drawViews() {
    if (!floor) return;
    wallsNow();
    floor.devices.forEach((d) => { if (d !== previewed) drawCone(d); });
    aimFollow?.();
  }
  // The walls as the rooms now stand: worked out afresh (when first wanted) once the rooms have changed.
  function wallsNow() {
    const from = JSON.stringify(floor.rooms.map((r) => [r.points, r.kind, r.open]));
    if (from !== wallsFrom) { wallsFrom = from; walls = null; wallsCast += 1; }
  }

  // While a camera is open for editing, a handle at the far end of its cone points it: dragging turns the view and
  // sets how far it reaches. Like every drag it waits for Save, and Undo takes it back. shown: the cone as
  // the panel's boxes have it, which may not be saved yet.
  function showAimHandle(d, shown = d) {
    if (aimHandle) { handleGroup.removeLayer(aimHandle); aimHandle = null; }
    if (!editing || toolInHand() || !d || shown.aim == null || !deviceShown(d)) return;          // (a tool in hand has the map's clicks: see cardFollowsTools)
    aimHandle = L.marker(coneEnd(shown), {
      draggable: true, keyboard: false, pmIgnore: true, zIndexOffset: 2500, title: 'Drag to aim the camera and set how far it sees',
      icon: L.divIcon({ className: '', html: '<div class="aimhandle"></div>', iconSize: [18, 18], iconAnchor: [9, 9] }),
    }).addTo(handleGroup);
    const dragged = () => {
      const ll = aimHandle.getLatLng();
      const aim = Math.round(((Math.atan2(ll.lat - d.y, ll.lng - d.x) * 180) / Math.PI + 360) % 360);
      return { ...shown, aim, reach: Math.min(VIEW.farthest, Math.max(VIEW.nearest, Math.round(Math.hypot(ll.lat - d.y, ll.lng - d.x)))) };
    };
    const cut = cutShort(aimHandle, () => { drawCone(shown); showAimHandle(d, shown); }, () => { if (previewed !== d) drawCone(d); });       // (drawn again from the boxes, previewed: that drawing stands)
    aimHandle.on('drag', () => drawCone(dragged()));
    aimHandle.on('dragend', () => !cut() && tracked(`aiming ${d.name}`, async () => {
      const to = dragged();
      const form = $('deviceform');
      const clean = !panelDirty();
      Object.assign(d, { aim: to.aim, reach: to.reach });
      if (!form?.fov) { previewed = null; drawCone(d); showAimHandle(d); return; }
      // The panel stays as it is, where it is: its boxes take the new aim and reach, and if nothing else in it was
      // waiting to be saved, nothing is now.
      form.fov.checked = true; form.aim.value = compass(d.aim); form.reach.value = d.reach;
      form.mapAim = `${d.aim} ${d.reach}`;
      if (clean) form.dispatchEvent(new Event('saved'));
      aimFollow?.();
    }));
  }
  // The view changed on the map while the camera's form holds something typed (so the form stays as it is): its
  // boxes are brought up to where the map now has the view. That is what a drag of the handle does itself, and
  // what taking such a drag back must do, or the boxes would keep the view that was taken back, and Save send it.
  // Nothing happens when the view on the map is as the form last knew it: what is typed there stays.
  function syncAim() {
    const form = $('deviceform');
    const d = form?.fov && floor.devices.find((x) => x.id === Number(form.dataset.of.slice(1)));
    if (!d || form.mapAim === `${d.aim} ${d.reach}`) return;
    form.mapAim = `${d.aim} ${d.reach}`;
    form.fov.checked = d.aim != null;
    if (d.aim != null) { form.aim.value = compass(d.aim); form.reach.value = d.reach; }
    form.dispatchEvent(new Event('input', { bubbles: true }));
  }
  // A camera's aim is kept as mathematics has it (0 to the right, turning counterclockwise) and typed as a
  // compass has it (0 north, 90 east, on the map as it is drawn before any turning). The same sum goes both ways.
  const compass = (angle) => (((450 - Number(angle)) % 360) + 360) % 360;
  // Which way a camera looks when it is first given a cone: toward the middle of its room, if it is in one.
  function aimAtRoom(d) {
    const room = floor.rooms.find((r) => r.id === d.room);
    if (!room) return 0;
    const cx = room.points.reduce((sum, p) => sum + p[0], 0) / room.points.length;
    const cy = room.points.reduce((sum, p) => sum + p[1], 0) / room.points.length;
    return Math.hypot(cx - d.x, cy - d.y) < 1 ? 0 : Math.round(((Math.atan2(cy - d.y, cx - d.x) * 180) / Math.PI + 360) % 360);
  }

  // A device lands somewhere new, dragged there or pointed to: shown at once (its cables and cone follow) and saved with Save.
  // (Whether something takes it instead has been decided: by the carry, or by a click on a marker while Move waits.)
  const landDevice = (device, latlng, free = false) => tracked(`moving ${device.name}`, async () => {
    if (moving === device) stopPlacing();         // (it was waiting to be pointed to its place, and was dragged there instead)
    const [x, y] = neatSnap(latlng.lng, latlng.lat, [device], free);
    const told = await tryOn({ device: device.id, x, y });
    markers.get(device.id)?.setLatLng([device.y, device.x]);      // (where it now stands: back where it was, if the move was refused)
    if (!told) return;          // (refused, which has been said; or another floor is on the map now)
    showWhatHid([device.id]);           // (moved from its panel onto outdoor areas that are off, or with its type off)
    bringOut(device);
    const open = panel.querySelector('form[data-of]');
    if (!open || !panelHolds(open)) showDevice(device.id); else panelFollows(false);
  });

  // A marker can be reached with Tab: Enter or Space then does what a click does, and what it opened is where
  // the keyboard goes next (see arrived). A screen reader is told what the marker is.
  // A room is reached the same way: its outline is made a stop for Tab like a marker, with its name to say.
  let openedByKey = false;
  // Reached with Tab while it is out of sight (a floor's rooms and markers are stops in the order they were drawn): the
  // map goes to it. By the keyboard alone: a press of the pointer is on what is in sight already. (Whatever on the map
  // takes the keyboard is known to the map library by its element: _targets, as the copy in vendor/ has it.)
  map.getContainer().addEventListener('focusin', (e) => {
    const on = e.target.matches?.(':focus-visible') ? map._targets[L.Util.stamp(e.target)] : null;
    if (!on || on === map || !(on.getLatLng || on.getCenter)) return;
    const at = on.getLatLng ? on.getLatLng() : on.getCenter();
    const p = map.latLngToContainerPoint(at); const size = map.getSize(); const edge = 28;
    if (p.x < edge + overhang.left || p.x > size.x - edge || p.y < edge + overhang.top || p.y > size.y - edge) map.panTo(at, moved({ animate: true }));
  });
  function byKeyboard(marker, name, outline = false) {
    const say = () => {
      const el = marker.getElement?.();
      if (!el) return;
      el.setAttribute('aria-label', name());
      if (outline) { el.setAttribute('role', 'button'); el.setAttribute('tabindex', '0'); }
    };
    marker.on('add', say);
    marker.sayName = say;                   // (told again when what it stands for changes: holderCounts)
    say();                                  // (already on the map, if it is)
    marker.on('keydown', (e) => {
      if (!['Enter', ' '].includes(e.originalEvent.key) || routing || placing || measuring) return;       // (with a tool in hand, Enter is the tool's: it finishes a route)
      e.originalEvent.preventDefault();
      openedByKey = true;
      marker.fire('click');
    });
  }
  function arrived() {
    if (!openedByKey) return;
    openedByKey = false;
    panel.focus();
  }
  // A room or a marker that is clicked would take the keyboard from the map, as anything with a place in the Tab
  // order does, and the map's own keys (the arrows, + and -, Enter to finish a route) are heard only while the
  // map itself has it. So what a pointer picks leaves the keyboard with the map; where Tab puts it, it stays.
  let pointing = false;
  map.getContainer().addEventListener('pointerdown', () => { pointing = true; }, true);
  for (const lifted of ['pointerup', 'pointercancel', 'keydown']) window.addEventListener(lifted, () => { pointing = false; }, true);       // (a key pressed is the keyboard's turn, whatever became of the pointer)
  map.getContainer().addEventListener('focusin', (e) => {
    if (pointing && e.target !== map.getContainer() && e.target.closest('.leaflet-pane')) map.getContainer().focus({ preventScroll: true });
  });

  // What a marker shows, read once for each look it has and copied for each marker (the map's library takes it so):
  // read afresh for each of a floor's hundreds of markers, it would be most of the time the floor takes to draw.
  const insides = new Map();
  const copied = (icon) => {
    const html = icon.options.html;
    if (!insides.has(html)) { const read = document.createElement('template'); read.innerHTML = html; insides.set(html, read.content.firstElementChild); }
    icon.options.html = insides.get(html).cloneNode(true);
    return icon;
  };
  function addDevice(device) {
    drawCone(device);
    drawRoute(device);
    if (held(device)) return;           // (in a rack, a stack, a cart or a shelf: its holder's marker stands for it)
    const marker = new Mark([device.y, device.x], { icon: copied(deviceIcon(device)), pmIgnore: true });       // (dragged with Edit on: see takeUp)
    marker.held = markLook(device);
    marker.on('click', (e) => {
      if (measuring) { measureClick({ latlng: marker.getLatLng() }); return; }
      // (What is in hand goes into a rack, a cart or a shelf clicked, or at the bottom of a device's stack, where the
      // click is on the marker as it is drawn, ringed as the pointer comes onto it: see placedOn. Beside it, in the box
      // the marker takes on the page, the click is the map's: what is in hand goes there, as anywhere.)
      if (placingClick(e)) return;
      // (A stack's square opens its face, the top unless the top is hidden; a member open, it goes up to that; and the
      // face open, clicked again, it goes up to the room.)
      const face = faceOf(device) || device;
      if (!routing) { if (clickedAgain(e, face.key)) guard(() => upToRoom(face)); else guard(() => { comeTo(device); showDevice(face.id); }); return; }
      if (routing.owner !== device) routeAdd(L.latLng(device.y, device.x));
    });
    carriable(marker, () => ({ device, from: 'map', marker }));
    byKeyboard(marker, () => { const face = faceOf(device) || device; const n = holds(device) ? under(device) : isTop(device) ? inOrder(device).filter(deviceShown).length : 0;
      return `${face.name}, ${(types.get(face.type) || {}).name || 'device'}${n < (holds(device) ? 1 : 2) ? '' : holds(device) ? `, holding ${howMany(n, 'device')}` : `, a stack of ${howMany(n, 'device')} shown`}`; });
    markers.set(device.id, marker);
    if (markShown(device)) marker.addTo(deviceGroup);
  }
  const typeInHand = () => (String(addType).startsWith('m:') || addType === 'typed' ? placedType() : types.get(Number(addType)));        // (the type of what is being placed)
  // While something new is being placed, or Move waits: the device whose marker, as it is drawn (smaller zoomed far out,
  // not the box it takes on the page), a pointer is on, if it would take what is in hand: a rack, a cart or a shelf; any
  // other device standing by itself, at the bottom of its stack. Found by where its marker is drawn, the nearest whose
  // drawing the pointer is on, whichever marker's box the pointer came to (zoomed far out, a neighbor's box lies over
  // most markers' middles). It is ringed while the pointer is on it, as what is carried rings what would take it; a
  // click there puts what is in hand in it.
  function placedOn(e) {
    if (!placing || !e || !floor || (!moving && (addType === 'jack' || HOLDERS.includes(typeInHand()?.role)))) return null;
    const box = map.getContainer().getBoundingClientRect();
    const at = L.point(e.clientX - box.left, e.clientY - box.top);
    let best = null;
    floor.devices.forEach((d) => {
      const m = !d.holder && markers.get(d.id);
      if (!m || !deviceGroup.hasLayer(m)) return;
      const gap = at.distanceTo(map.latLngToContainerPoint([d.y, d.x]));
      if (gap > 14 || (best && gap >= best.gap)) return;
      if (gap > drawnHalf(d)) return;          // (as drawn: a disc, or a square, a little narrower; smaller far out, a dot farther, but the open holder's whole)
      if (moving ? moving !== d && !holds(moving) && !(holds(d) && isTop(moving)) : true) best = { d, gap };
    });
    return best?.d || null;
  }
  // A click on a marker while something new is placed, or Move waits: on a device's marker as it is drawn (whatever
  // marker's box the click came to), what is in hand goes in that device; anywhere else, there on the map, as anywhere.
  // Whether it was taken so: a wall plate's own click is its own where no device's marker is under it.
  function placingClick(e, always = true) {
    if (!placing || !e?.originalEvent) return false;
    const into = placedOn(e.originalEvent);
    if (into) { if (moving) { const m = moving; stopPlacing(); putIn(m, into); } else placeAt({ latlng: L.latLng(into.y, into.x), holder: into }); return true; }
    if (!always) return false;
    const latlng = map.mouseEventToLatLng(e.originalEvent);
    if (moving) moveTo({ latlng }); else placeAt({ latlng });
    return true;
  }
  let ringedFor = null;
  const ringPlaced = (d) => {
    if (d === ringedFor) return;
    markAs(markers.get(ringedFor?.id), 'target', false);
    ringedFor = d;
    markAs(markers.get(d?.id), 'target', true);
  };
  map.getContainer().addEventListener('pointermove', (e) => { if (placing || ringedFor) ringPlaced(e.pointerType === 'mouse' ? placedOn(e) : null); });
  // The marker of what holds the device that is open (a rack, a cart, a shelf, its stack's top) is marked with it: it
  // stands for it on the map. And while one (or something in it) is open, what it holds is spread out of it.
  function holderMarks(key) {
    const h = holderOf(floor?.devices.find((x) => x.key === key));
    const tops = new Set(floor?.devices.map((x) => x.holder));
    floor?.devices.filter((x) => holds(x) || tops.has(x.id)).forEach((x) => markAs(markers.get(x.id), 'chosen', x === h || x.key === key));
    fanOut(key);
  }
  // ---------- what a holder holds, spread out of it while it is open ----------
  // While a rack, a cart or a shelf (or something in it) is open in the panel, what it holds is spread out of its marker
  // as a short column, in the panel's order (a rack's from its top unit down): each device a disc a little smaller than
  // a marker, on a thin spine that runs from the marker through them, its name beside it (a rack's with its unit), to
  // be clicked; with Edit on, one dragged up or down the column moves there, and one dragged off it is taken out where
  // it is let go (see takeUp). The column reads down from the marker. Where it would not be all in sight under it (out
  // of the map's box, or under what floats over the map), the map moves up a little to make room, as far as the floor
  // goes; at the floor's edge it stands over the marker instead, still reading down. Past what fits, its last place
  // says how many more there are, and opens the panel's list. It is in the screen's own measure, the same size at any
  // zoom, and stands on the holder's place: the spine and each device on it are markers there, set off from it by so
  // many pixels, so that the whole moves with the holder as one, through a zoom or a pinch as well. It comes out of the
  // marker and goes back into it as it opens and closes; drawn again in place, it is simply there.
  map.createPane('fan');            // (over the markers and the words on the map, under what floats over it: map.css)
  let fanGroup = L.layerGroup().addTo(map);
  let fanned = null;                // { h, key, side, flip, ys, box }: the holder open, for the key that is open; where its column stands
  // In pixels, as map.css draws them: a device's disc, from one disc's middle to the next, between the marker's edge
  // and the first disc, between a disc and its name, the longest name written whole, the most places, and what is
  // kept clear round the column.
  const FAN = { disc: 22, step: 30, gap: 7, beside: 4, longest: 180, most: 8, pad: 4 };
  const boxArea = (b) => (b ? Math.max(0, b.max.x - b.min.x) * Math.max(0, b.max.y - b.min.y) : 0);
  const boxMeet = (a, b) => (a.overlaps(b) ? L.bounds([Math.max(a.min.x, b.min.x), Math.max(a.min.y, b.min.y)], [Math.min(a.max.x, b.max.x), Math.min(a.max.y, b.max.y)]) : null);
  function outOfSight(box, free = sightNow()) {       // how much of a box on the map's screen is out of sight: under what floats over the map, or out of what is in sight of its box
    return floatsOver.reduce((sum, o) => sum + boxArea(boxMeet(box, o)), 0) + boxArea(box) - boxArea(boxMeet(box, free));
  }
  // What is in sight of the map's box just now, in its own pixels, a margin in from its edges: its box as it stands on
  // the page (asked of the page as the column is set out, not of what the map library last measured), less what the
  // panel or a phone's sheet covers of it while the map holds still under them (see hold).
  function sightNow() {
    const box = map.getContainer().getBoundingClientRect();
    const over = side.getBoundingClientRect();
    let { left, top, right, bottom } = box;
    if (over.width && over.height && over.left < right && over.right > left && over.top < bottom && over.bottom > top) {
      if (over.top > top + 1) bottom = Math.min(bottom, over.top);          // (a phone's sheet, under the map)
      else if (over.right < right) left = Math.max(left, over.right);       // (the panel, beside it)
      else right = Math.min(right, over.left);
    }
    return L.bounds([left - box.left + CLEAR, top - box.top + CLEAR], [right - box.left - CLEAR, bottom - box.top - CLEAR]);
  }
  // A name's width as the browser writes it on the column (map.css, .fandev > .name), measured off the page: nothing is laid out for it.
  let ruler = null;
  function nameWidth(text) {
    if (!ruler) {
      ruler = document.createElement('canvas').getContext('2d');
      ruler.font = `${tone('weight-mid')} ${inPx('map-text')}px ${tone('font')}`;
    }
    return Math.ceil(ruler.measureText(text).width) + 10;           // (and its padding and edge)
  }
  // Half the width a marker is drawn at: a disc's, or a square's, a little narrower (see drawnAt). halfMark: any device's, just now.
  const halfMark = () => (sizeOf().whole / 2) * shareAt(map.getZoom());
  const drawnHalf = (d) => ((squared(d) ? sizeOf().square : sizeOf().whole) / 2) * drawnAt(markers.get(d.id));
  const HALF = 12.5;
  // Where its places stand, from the holder's middle: the middle of each, top first, below the marker or over it.
  const placesAt = (side, rows, r) => Array.from({ length: rows }, (_, i) => (side === 'below'
    ? r + FAN.gap + FAN.disc / 2 + i * FAN.step : -(r + FAN.gap + FAN.disc / 2) - (rows - 1 - i) * FAN.step));
  // The column's box, from the holder's middle: its discs, and their names on the right of them (or, flipped, the left).
  const columnBox = (ys, flip, wide) => {
    const near = FAN.disc / 2 + FAN.pad; const far = FAN.disc / 2 + FAN.beside + wide + FAN.pad;
    return L.bounds([flip ? -far : -near, ys[0] - FAN.disc / 2 - FAN.pad], [flip ? near : far, ys[ys.length - 1] + FAN.disc / 2 + FAN.pad]);
  };
  // How far the map would move up (below) or down (above) for a column and its marker to be all in sight there,
  // as far as the floor lets it: 0 where they are in sight as they stand, null where no move would do. (Only as a
  // holder opens: the map is not moved under anyone's hand otherwise.)
  function roomFor(at, box, side, r, moves, free) {
    const mark = L.bounds([-r - 6, -r - 6], [r, r]);          // (its count on its corner too)
    const seen = (by) => !outOfSight(L.bounds(at.add(box.min).add([0, by]), at.add(box.max).add([0, by])), free)
      && !outOfSight(L.bounds(at.add(mark.min).add([0, by]), at.add(mark.max).add([0, by])), free);
    if (seen(0)) return 0;
    if (!moves) return null;
    const lo = at.x + box.min.x; const hi = at.x + box.max.x;
    const across = floatsOver.filter((o) => o.min.x < hi && o.max.x > lo);
    const ways = side === 'below' ? [at.y + box.max.y - free.max.y, ...across.map((o) => at.y + box.max.y - (o.min.y - CLEAR))]
      : [free.min.y - (at.y + box.min.y), ...across.map((o) => o.max.y + CLEAR - (at.y + box.min.y))];
    for (const by of ways.filter((w) => w > 0).sort((a, b) => a - b)) {
      if (!seen(side === 'below' ? -by : by)) continue;
      const allowed = map.options.maxBounds ? map._limitOffset(L.point(0, side === 'below' ? by : -by), map.options.maxBounds) : L.point(0, 0);
      if (Math.abs(Math.abs(allowed.y) - by) < 1) return by;
    }
    return null;
  }
  // Where the column stands for a holder at this point of the map's box, with n places and these names: the most of
  // it in sight; then below the marker (the map moved up as little as it needs), then over it; names on the right,
  // then the left; as it stood before, if it was drawn there. Null where not even one place is in sight.
  function fanPlace(at, n, wide, had, moves, free = sightNow()) {
    const r = HALF;
    let best = null;
    for (const side of ['below', 'above']) {
      for (const flip of [false, true]) {
        for (let rows = Math.min(n, FAN.most); rows > 0; rows -= 1) {
          const ys = placesAt(side, rows, r);
          const box = columnBox(ys, flip, wide);
          const by = roomFor(at, box, side, r, moves, free);
          if (by === null) continue;
          const cost = [n - rows, had && had.side === side && had.flip === flip && !by ? 0 : 1, side === 'below' ? 0 : 1, by, flip ? 1 : 0];
          if (!best || cost.reduce((d, c, i) => d || c - best.cost[i], 0) < 0) best = { side, flip, ys, box, by, rows, cost };
          break;               // (fewer would show fewer)
        }
      }
    }
    return best;
  }
  // The column, drawn for what is open (key), or taken away (nothing open, or what is open holds nothing and is in
  // nothing). The one before goes back into its marker as this one comes out of its own.
  let fanAtRest = null;             // (set out again where the map comes to rest: see fanOut)
  // (In the frame after it has come to rest, not in its last one: setting the column out asks the map's box and the
  // panel's, which there and then would have the browser work out every marker and name the library has just moved.)
  const atRest = () => requestAnimationFrame(() => requestAnimationFrame(() => fanAtRest?.()));
  function fanOut(key, anew = false) {
    const d = key && key[0] === 'd' ? floor?.devices.find((x) => x.key === key) : null;
    const h = d && (holds(d) ? d : holds(holderOf(d)) ? holderOf(d) : null);          // (a rack, a cart or a shelf: a stack is its square, its devices in the panel)
    const marker = h && markers.get(h.id);
    const all = h ? inOrder(h) : [];
    const was = fanned;
    // (The same holder drawn again in place: no movement, and its column where it was if it is still in sight.)
    const again = Boolean(h) && was?.h === h;
    // (Opened while the map is still on its way somewhere, a device found by a search: drawn once it is there. Drawn
    // again while it moves, to make room for it or on its way to it: where it was, and set out anew, as if just opened,
    // where the map comes to rest: not for a place the map has moved on from.)
    const moving = Boolean(map._animatingZoom || map._panAnim?._inProgress);
    if (h && moving && !fanAtRest) {
      fanAtRest = () => { fanAtRest = null; if (selectedKey && (fanned || selectedKey === key)) fanOut(selectedKey, true); };
      map.once('moveend', atRest);
    }
    const at = h && map.latLngToContainerPoint([h.y, h.x]);
    const names = all.slice(0, FAN.most).map((x) => x.name + (unitsOf(h, x) ? ` ${unitsOf(h, x)}` : ''));
    const wide = Math.min(FAN.longest, Math.max(0, ...names.map(nameWidth)));
    const shows = h && all.length > (holds(h) ? 0 : 1) && marker && deviceGroup.hasLayer(marker) && !toolInHand() && (again || !moving);
    if (shows && again && moving && was.ys.length !== Math.min(all.length, FAN.most)) return;          // (left as it is until the map is at rest)
    const place = !shows ? null : again && moving ? { ...was, by: 0 } : fanPlace(at, all.length, wide, again ? was : null, !again || anew, sightNow());
    map.getContainer().classList.toggle('fanning', Boolean(place));        // (the rest of the map steps back while a holder is open)
    // The column there was goes: back into its marker as it closes, at once where it is drawn again in place.
    const old = fanGroup;
    fanGroup = L.layerGroup().addTo(map);
    fanned = null;
    if (again && place) old.remove();
    else if (old.getLayers().length) {
      old.eachLayer((part) => part.getElement()?.classList.add('closing'));
      if (calm.matches) old.remove(); else setTimeout(() => old.remove(), ms('--t-1'));          // (as long as the stylesheet takes to close it)
    } else old.remove();
    if (was && (was.h !== h || !place)) {             // (one that closes has its own words back: they would have stood over its column)
      markers.get(was.h.id)?.getElement()?.firstElementChild?.setAttribute('title', (types.get(was.h.type) || {}).name || '');
      labelAll();
    }
    if (!place) return;
    const { side, flip, ys, box, by } = place;
    fanned = { h, key, side, flip, ys, box };
    if (by) map.panBy([0, side === 'below' ? by : -by], moved({ animate: true }));       // (room made for it: the map moves a little)
    marker.unbindTooltip();                             // (its name is on the column, the top's first)
    marker.getElement()?.firstElementChild?.removeAttribute('title');
    const still = again ? ';--fan:none' : '';
    // (The holder stands forward with its column while the rest of the map steps back, layer by layer: a copy of its
    // marker as it looks now, on the column's layer, that a pointer passes through to the marker itself under it.)
    const self = marker.getElement();
    if (self) {
      L.marker([h.y, h.x], { pane: 'fan', interactive: false, keyboard: false, pmIgnore: true, zIndexOffset: -2,
        icon: L.divIcon({ className: '', iconSize: marker.options.icon.options.iconSize, iconAnchor: marker.options.icon.options.iconAnchor, html: self.innerHTML }) }).addTo(fanGroup);
    }
    // Each part is a marker on the holder's place, its box set off from there; each comes out of the holder's middle
    // (--fy: how far that is above its own).
    const part = (o, size, html, options = {}) => L.marker([h.y, h.x], { pane: 'fan', pmIgnore: true, keyboard: false, ...options,
      icon: L.divIcon({ className: '', iconSize: [size.x, size.y], iconAnchor: [size.x / 2 - o.x, size.y / 2 - o.y], html }) });
    const [from, to] = side === 'below' ? [HALF, ys[ys.length - 1]] : [ys[0], -HALF];
    part(L.point(0, (from + to) / 2), L.point(2, to - from), `<div class="fanspine" data-side="${side}" style="--tint:${safeColor((types.get(h.type) || {}).color, tone('of-device'))}${still}"></div>`,
      { interactive: false, zIndexOffset: -1 }).addTo(fanGroup);
    const shown = all.slice(0, all.length > ys.length ? ys.length - 1 : ys.length);
    shown.forEach((x, i) => {
      const t = types.get(x.type) || {};
      const units = unitsOf(h, x);
      const said = [x.name, whatIs(x), units].filter(Boolean).join(' · ');
      const m = part(L.point(0, ys[i]), L.point(FAN.disc, FAN.disc), `<div class="fandev${x.key === key ? ' chosen' : ''}" data-names="${flip ? 'left' : 'right'}" data-device="${x.id}" style="--tint:${safeColor(t.color, tone('of-device'))};--fy:${-ys[i]}px${still}"
        title="${esc(said)}${!editing ? '' : roleOf(h) !== 'rack' ? '. Drag it off the column to take it out.' : '. Drag it up or down to move it in the rack, or off to take it out.'}"><span class="disc">${iconSvg(t.icon)}</span><span class="name">${esc(x.name)}${units ? `<small>${units}</small>` : ''}</span></div>`, { keyboard: true });
      m.on('click', (e) => { if (clickedAgain(e, x.key)) stepUp(x); else guard(() => showDevice(x.id)); });
      byKeyboard(m, () => `${x.name}, ${ordinal(i + 1)} in ${h.name}${units ? `, ${units}` : ''}`);
      m.addTo(fanGroup);
      dragOutOfFan(m.getElement(), x);        // (with Edit on, dragged along the column or off it: see takeUp)
    });
    if (all.length > shown.length) {                    // (its last place: how many more, opened in the holder's panel, which lists them all)
      const y = ys[shown.length];
      const more = part(L.point(0, y), L.point(FAN.disc, FAN.disc), `<div class="fandev more" data-names="${flip ? 'left' : 'right'}" style="--fy:${-y}px${still}" title="All of them are listed in the panel"><span class="disc">+${all.length - shown.length}</span><span class="name">more</span></div>`, { keyboard: true });
      more.on('click', () => guard(() => { showDevice(h.id).then(() => panel.querySelector('.holds')?.scrollIntoView({ block: 'nearest', behavior: calm.matches ? 'auto' : 'smooth' })); }));
      byKeyboard(more, () => `${all.length - shown.length} more in ${h.name}, listed in the panel`);
      more.addTo(fanGroup);
    }
  }
  // A second click on what is open (a device's marker, a stack's or a rack's, a device on an open holder's column, a
  // wall jack) lets go of it: the panel goes up a level, to the stack or the rack it is in, else to the room it stands
  // in, else to the floor; its mark goes, and a column it had open goes back into its marker.
  // Whether a click on what is open is that second click: not the second of a double-click (the first opened it), and
  // only on what was open as its press began (an answer that came between the two presses has opened it since). From
  // the keyboard, Enter on what is open.
  let openAtPress = null;
  map.getContainer().addEventListener('pointerdown', () => { openAtPress = selectedKey; }, true);
  const clickedAgain = (e, key) => key === selectedKey && (!e?.originalEvent || (e.originalEvent.detail < 2 && openAtPress === key));
  const upToRoom = (o) => (o.room && floor.rooms.some((r) => r.id === o.room) ? showRoom(o.room) : showFloorSummary());
  function stepUp(o) {
    guard(() => {
      const h = o.kind === 'd' ? holderOf(o) : null;
      if (h) showDevice(h.id); else upToRoom(o);
    });
  }
  const ordinal = (n) => `${n}${[, 'st', 'nd', 'rd'][n % 100 > 10 && n % 100 < 14 ? 0 : n % 10] || 'th'}`;          // 1st, 2nd, 3rd, 4th, 11th
  // A rack's device's units, said beside its name: "U42", "U1–U2"; nothing for one with no position yet, or in anything else.
  const unitsOf = (h, x) => (roleOf(h) === 'rack' && x.slot ? `U${x.slot}${tallOf(x) > 1 ? `–U${x.slot + tallOf(x) - 1}` : ''}` : '');
  // While a tool is in hand (a cable's route being drawn, measuring, placing, a room being drawn), what stands over the
  // map for what is open steps aside: an open holder's column, a cable's handles, a camera's aim handle. The map under
  // them takes the tool's clicks, and so does a holder's own marker (a click on it puts what is being placed in it).
  // They come back as the tool is put down. (Told whenever what is in hand changes: toolSays, and drawing a route.)
  const toolInHand = () => Boolean(routing || measuring || placing || drawingRoom());
  let asideFor = false;             // (whether they stand aside for a tool just now)
  function cardFollowsTools() {
    if (toolInHand() === asideFor) return;
    asideFor = !asideFor;
    fanOut(asideFor ? null : selectedKey);
    cableHandles();
    if (asideFor) showAimHandle(null); else aimFollow?.();
  }
  // The column moves with its holder as the map is zoomed or its box resized: it is set out again only where it is no
  // longer all in sight (and once the map has settled after its box was held still: see hold), and the map is not
  // moved for it then.
  function cardInSight() {
    if (!fanned) return;
    const home = map.latLngToContainerPoint([fanned.h.y, fanned.h.x]);
    if (outOfSight(L.bounds(home.add(fanned.box.min), home.add(fanned.box.max)))) fanOut(fanned.key);
  }
  map.on('zoomend resize', cardInSight);
  const fanAgain = () => { if (fanned) fanOut(fanned.key); };
  // A device whose place was put back (Undo): its marker moved, or made or taken away as what it is in now says.
  function placedAgain(d) {
    const marker = markers.get(d.id);
    if (!marker && !held(d)) { addDevice(d); return; }
    if (marker && held(d)) { deviceGroup.removeLayer(marker); markers.delete(d.id); }
    marker?.setLatLng([d.y, d.x]);
    drawCone(d);
    drawRoute(d);
  }
  // A marker dragged over a rack, a cart or a shelf goes into it when let go; one let go right on another device's
  // marker is stacked under it. What would take it is marked while it would (see aim).
  const HOLD_REACH = 18;          // how near, in pixels, a dropped marker must land to a fixture's to go into it
  // The fixture whose marker is nearest a point of the map's box, within that reach (but `except`).
  function holderAt(at, except) {
    return floor.devices.filter((h) => holds(h) && h !== except && markers.get(h.id) && deviceGroup.hasLayer(markers.get(h.id)))
      .map((h) => ({ h, gap: at.distanceTo(map.latLngToContainerPoint([h.y, h.x])) })).filter((o) => o.gap <= HOLD_REACH)
      .sort((a, b) => a.gap - b.gap)[0]?.h || null;
  }
  // The device standing by itself (a stack's top, or one that would become one) whose marker a point is right on
  // (but `except`): not near it, which is a move to stand beside it, as any.
  function deviceAt(at, except) {
    let best = null;
    floor.devices.forEach((d) => {
      if (d === except || holds(d) || d.holder) return;
      const m = markers.get(d.id);
      if (!m || !deviceGroup.hasLayer(m)) return;
      const gap = at.distanceTo(map.latLngToContainerPoint([d.y, d.x]));
      if (gap > 14 || (best && gap >= best.gap)) return;          // (none is drawn larger: only one this near is asked how large it is, which takes a count of what is under it)
      if (gap <= drawnHalf(d)) best = { d, gap };
    });
    return best?.d || null;
  }
  // Where a device let go at a point of the map's box goes in: a fixture near it, else a device it is right on. A
  // fixture is put in nothing, and a stack (whole: its top carried by its marker) is not put in a fixture: let go
  // there, they simply stand there, as racks in one closet do.
  function takerAt(at, device, whole = true) {
    if (holds(device)) return null;
    const h = holderAt(at, device);
    if (h) return whole && isTop(device) ? null : h;
    return deviceAt(at, whole || !isTop(device) ? device : null);          // (a stack's top taken up alone finds its own square: back in its place)
  }
  // Whether what is carried is a whole stack: its top, by its marker. (Its top taken up from the stack's column or
  // list is that device alone: it comes out, and the next one is the top.)
  const wholeStack = (what) => what.from === 'map' && isTop(what.device);
  // Put in a fixture or stacked under a device, or taken out of either (h: null): a step like a move, shown at once and
  // saved with Save. The panel follows unless something typed into it is waiting.
  const putIn = (device, h) => tracked(h ? putting(device, h) : `taking ${device.name} out`, async () => {
    const left = holderOf(device) === h ? null : leftBehind(device);
    if (await tryOn({ device: device.id, holder: h ? h.id : null, ...(h ? {} : beside(holderOf(device) || device)) })) { showWhatHid([device.id, ...(left ? [left.id] : [])]); showAgain(device.id); }
  });
  // What is made in a stack is made by the server at the bottom of the stack as it was last saved. Where the map shows
  // that stack otherwise (an order not saved yet, another top), it is put at the bottom of the stack the map shows, in
  // the step that made it: shown there at once, and saved there with the rest.
  async function atTheBottom(id, top) {
    const x = floor.devices.find((d) => d.id === id);
    if (!x || !floor.devices.includes(top)) return;
    if (x.holder !== top.id && !await tryOn({ device: id, holder: top.id })) return;
    const order = inOrder(top);
    if (order[order.length - 1]?.id !== id) await tryOn({ stack: top.id, order: [...order.filter((d) => d.id !== id), x].map((d) => d.id) });
  }
  // Devices put down on the map where Layers leaves them off (their type hidden, or the outdoor areas they stand on)
  // would stand there unseen: what hid them is turned back on, and the Layers button blinks in the highlight color to
  // say Layers has changed. Taken out of a stack or a holder, or moved: only what would not be seen, the stack one
  // came out of among them (its other devices, all hidden, would go with its square). Made new: always, even in a stack
  // that shows, for what was just made to be counted where it is. (What is in a rack, a cart or a shelf is drawn by
  // its holder, whatever Layers says of its type.) Called before the panel follows, which would bring out the outdoor
  // areas for what it opens without a word.
  function showWhatHid(ids, made = false) {
    const kinds = new Set();
    let outdoors = false;
    ids.forEach((id) => {
      const d = floor.devices.find((x) => x.id === id);
      const top = d && stackTop(d);
      if (!d || (d.holder && !top) || (!made && markShown(top || d))) return;
      if (hidden.has(d.type)) kinds.add(d.type);
      if (leftOff(top || d)) outdoors = true;
    });
    if (!kinds.size && !outdoors) return;
    kinds.forEach((k) => hidden.delete(k));
    if (kinds.size) typesSwitched(kinds);
    if (outdoors) groundsSwitched(true);
    renderLayers();                     // (their switches on again in the Layers box)
    lightUp([$('layersmenu')?.querySelector('summary')].filter(Boolean));
    say(`${[...[...kinds].map((k) => (types.get(k) || {}).name || 'A type'), ...(outdoors ? ['Outdoor areas'] : [])].join(' and ')} turned back on in Layers.`);
  }
  // What is left of the stack a device comes out of: its top, which stays (or, the top coming out, the next, which
  // is the top then). None for a rack, a cart or a shelf, which stands whatever it holds.
  const leftBehind = (d) => (isTop(d) ? inOrder(d).find((x) => x !== d) : stackTop(d)) || null;
  // What putting it there is called, for Undo: in a rack, a cart or a shelf; on a device, a stack (the whole stack,
  // for a stack's top: they go together).
  const putting = (d, h) => (holds(h) ? `putting ${d.name} in ${h.name}` : `stacking ${d.name}${isTop(d) ? ' and its stack' : ''} on ${h.name}`);
  // Where something taken out of a holder is put: just clear of the holder's marker, to its right on the screen.
  const beside = (h) => {
    const at = map.containerPointToLatLng(map.latLngToContainerPoint([h.y, h.x]).add([HOLD_REACH * 2.5, 0]));
    return { x: round(at.lng), y: round(at.lat) };
  };
  const showAgain = (id) => {
    const open = panel.querySelector('form[data-of]');
    if (!open || !panelHolds(open)) showDevice(id); else panelFollows(false);
  };

  // ---------- where a dropped marker lands ----------
  const roomAt = (x, y) => (floor.rooms.find((r) => inside(r.points, x, y)) || {}).id || null;

  // Where a dropped marker ends up: where it was put. The only help is that it snaps into line with a marker it is
  // already nearly level with (within a foot, across or up and down): one in the same room, or one just across a wall
  // (two displays back to back), the nearest of them. free: Alt held as it was let go of, and no snapping.
  const ACROSS = 6;               // how near, in feet, a marker in another room is to be lined up with
  function neatSnap(x, y, movers = [], free = false) {
    const p = [round(x), round(y)];
    if (free) return p;
    const room = roomAt(x, y);
    const away = (o) => Math.hypot(o.x - x, o.y - y);
    const near = owners().filter((o) => !movers.includes(o) && (o.room === room || away(o) <= ACROSS));        // (each thing knows its room: the server keeps that up to date)
    [0, 1].forEach((axis) => {
      const at = (o) => (axis ? o.y : o.x);
      const best = near.filter((o) => Math.abs(at(o) - p[axis]) <= 1).sort((m, n) => away(m) - away(n))[0];
      const to = axis ? [p[0], best?.y] : [best?.x, p[1]];
      if (best && roomAt(...to) === room) p[axis] = at(best);          // (never through a wall into the room beside it)
    });
    return p;
  }

  // What is dragged, on the map or in the panel, is carried by its pointer from where it is taken up to wherever it is
  // let go: on the map, in the panel, or off them both. (The map library's own dragging moves a marker within the map,
  // which clips it, and knows nothing of the panel.)
  //   taken up    a device's or a wall plate's marker, or a device on an open holder's column, once the press moves (a
  //               press that does not is a click). In the panel, a band of a rack's front or a row of what a
  //               holder holds: the same by mouse; by finger, once it has rested there a moment (a finger that moves
  //               at once scrolls the panel).
  //   carried     a copy of its marker follows the pointer over everything, and the thing itself pales where it was.
  //               What would take it is marked; where nothing would, the copy pales too and the pointer says so. Near
  //               an edge of the map (not the one beside the panel) the map moves along; near the panel's top or
  //               foot, the panel scrolls.
  //   let go      it goes where it was over (putDown); where nothing would take it, back where it was.
  //   cut short   Esc, the pointer lost, the window left, a second finger put down, another floor put on the map:
  //               back where it was.
  // Nothing is taken up while a tool is in hand (measuring, placing, drawing a room or a cable's route), but what Move
  // is waiting to put down; and under a carry the map keeps still (see mapGestures).
  let carried = null;               // what is being carried, while it is (see takeUp: what it keeps of it is set out as it is taken up)
  let pressed = false;              // a press on something that may be carried, until it is let go of or becomes a carry
  const LIFT = 4;                   // how far, in pixels, a press moves before it is a drag (less is a click)
  const SLOP = 10;                  // ...a finger's, which wobbles as it taps (and a drag let go of no further than this, having done nothing, was a click)
  const SCROLLS = 8;                // how far a finger in the panel moves before its press is taken for scrolling the panel
  const EDGE = 40;                  // how near, in pixels, to an edge the map or the panel moves along
  const ALONG = 12;                 // how far, in pixels, it moves in a frame at the edge itself
  // A marker on the map is taken up by a press on it, whichever element it is drawn with just now (one put back on
  // the map is drawn afresh). what: () => {device} or {plate}, with from: 'map' and its marker.
  function carriable(marker, what) {
    const hook = () => { const el = marker.getElement(); if (el) el.carries = what; };
    marker.on('add', hook);
    hook();
  }
  map.getContainer().addEventListener('pointerdown', (e) => {
    const icon = e.target.closest?.('.leaflet-marker-icon');
    if (icon?.carries) takeUp(e, { ...icon.carries(), el: icon });
  });
  // A device on an open holder's column is dragged by whatever stands for it there (el): along the column, it moves in
  // its order; let go off it, on the map, it is taken out and stands there; on its own holder, it is back in its
  // place; on another holder or device, or on what the panel offers, it goes there (see putDown, as for anything carried).
  function dragOutOfFan(el, x) {
    el?.addEventListener('pointerdown', (e) => takeUp(e, { device: x, from: 'fan', el }));
  }

  // A press on something that may be carried. what: {device} or {plate} (a wall plate's jacks), from: 'map', 'fan' or
  // 'panel', el: what was pressed, marker: its marker, if it is one. Nothing happens until the press moves (or a
  // finger in the panel rests): a press let go of before then is a click, and the browser goes on with it.
  function takeUp(down, what) {
    if (pressed || carried || down.button || !down.isPrimary || down.shiftKey || !editing || !floor) return;
    if (measuring || routing || drawingRoom() || (placing && !(moving && moving === what.device))) return;
    pressed = true;
    const here = floor;                 // (another floor put on the map meanwhile, from the keyboard or by a second finger: what was carried is not on it)
    const fromPanel = what.from === 'panel';
    const resting = fromPanel && down.pointerType !== 'mouse';           // (a finger in the panel: taken up once it has rested)
    const start = L.point(down.clientX, down.clientY);
    const box = what.el.getBoundingClientRect();
    const off = fromPanel ? L.point(0, 0) : L.point(box.left + box.width / 2, box.top + box.height / 2).subtract(start);       // (a marker stays held where it was pressed)
    let at = start;
    let frame = 0;
    let rest = 0;
    // The marker moves, not the map under it: the map's own drag is held off while it is pressed. (Its inner part
    // alone, as the library has it, 1.9.4: Map.Drag's _draggable. Switched off whole, the map's own classes change,
    // and every marker and outline on the floor is styled again, as it is pressed and again as it is let go.)
    const pan = !fromPanel && map.dragging.enabled() ? map.dragging._draggable : null;
    pan?.disable();
    const follow = () => {
      frame = 0;
      if (!carried) return;
      if (floor !== here) { stop(); return; }
      const p = at.add(off);
      carried.copy.style.translate = `${p.x}px ${p.y}px`;
      aim(carried, judged(what, underPointer(carried, at, p)));
      snapSaid(carried);
      if (alongEdge(carried, at)) frame = requestAnimationFrame(follow);
      else if (carried.moving) { carried.moving = false; map.fire('moveend'); }
    };
    const lift = () => {
      clearTimeout(rest);
      if (carried || !pressed) return;
      const layer = document.body.appendChild(document.createElement('div'));
      layer.className = 'carrying';
      const look = what.plate ? what.marker.options.icon.options.html : deviceIcon(what.device).options.html;        // (a plate's as its marker has it: read once and copied, see copied)
      layer.innerHTML = `<div class="carried">${typeof look === 'string' ? look : look.outerHTML}</div>`;
      layer.addEventListener('wheel', wheel, { passive: false });
      // (Where the map, the panel and what floats over the map stand, measured once: none of them moves under a carry,
      // and asking what lies under the pointer of the map itself would have the browser search its hundreds of
      // markers and outlines at every step.)
      const side = panel.parentElement.getBoundingClientRect(); const mapBox = map.getContainer().getBoundingClientRect();
      const floats = [...document.querySelectorAll('.mapbars > *, .maphint:not([hidden]):not(#toolhint), #map .leaflet-control')].map((el) => el.getBoundingClientRect()).filter((r) => r.width && r.height);
      carried = { what, layer, copy: layer.firstElementChild, to: undefined, moving: false, inside: '', settled: false, side, mapBox, floats, mouse: down.pointerType === 'mouse',
        again: () => { if (!frame) frame = requestAnimationFrame(follow); },          // (looked at again where the pointer rests: see underPointer)
        beside: side.right <= mapBox.left + 1 ? 'left' : side.top >= mapBox.bottom - 1 ? 'bottom' : side.left >= mapBox.right - 1 ? 'right' : 'top' };
      paled(what, true);
      getSelection()?.removeAllRanges();              // (a mouse pressed on a row's name would have begun choosing its words)
      if (!frame) frame = requestAnimationFrame(follow);
    };
    const moved = (e) => {
      if (e.pointerId !== down.pointerId) return;
      if (floor !== here) { stop(); return; }
      if (e.pointerType === 'mouse' && !(e.buttons & 1)) { letGo({ type: 'pointerup', pointerId: e.pointerId }); return; }      // (let go of where the page did not hear it)
      at = L.point(e.clientX, e.clientY);
      if (!carried) {
        if (resting) { if (at.distanceTo(start) > SCROLLS) stop(); return; }        // (the finger is scrolling the panel)
        if (at.distanceTo(start) < (e.pointerType === 'mouse' ? LIFT : SLOP)) return;
        lift();
      }
      if (!frame) frame = requestAnimationFrame(follow);
    };
    // The wheel under a carry scrolls the panel, where the pointer is over it; the map keeps still.
    const wheel = (e) => {
      e.preventDefault();
      const r = carried?.side;
      if (!r || e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) return;
      panel.parentElement.scrollTop += e.deltaY * (e.deltaMode ? 30 : 1);
      if (!frame) frame = requestAnimationFrame(follow);
    };
    const letGo = (e) => {                // (where it is let go, as it is now: not as the last frame drew it)
      if (e.pointerId !== down.pointerId) return;
      const up = e.type === 'pointerup';
      if (up && carried && e.clientX !== undefined) at = L.point(e.clientX, e.clientY);
      const to = up && carried && floor === here ? judged(what, underPointer(carried, at, at.add(off))) : null;
      if (to?.kind === 'map') to.free = Boolean(e.altKey);        // (Alt held as it is let go of: put exactly there, lined up with nothing)
      if (up && carried && e.altKey) window.addEventListener('keyup', (k) => { if (k.key === 'Alt') k.preventDefault(); }, { capture: true, once: true });      // (and let go of after: still no call for the browser's menu)
      stop(to, up);
    };
    const another = (e) => { if (e.pointerId !== down.pointerId) stop(); };        // (a second finger: a pinch, which is the map's)
    const key = (e) => {
      if (e.key === 'Escape' && carried) { e.preventDefault(); e.stopPropagation(); stop(); }
      if (e.key === 'Alt') e.preventDefault();          // (kept from the browser, which takes Alt pressed and let go of by itself as a call for its menu)
    };
    const away = () => stop();
    const unseen = () => { if (document.hidden) stop(); };
    const still = (e) => { if (carried && e.cancelable) e.preventDefault(); };        // (a finger carrying something does not scroll the panel)
    const noMenu = (e) => e.preventDefault();          // (nor bring the menu a long press brings)
    const listen = (on) => {
      const way = on ? 'addEventListener' : 'removeEventListener';
      window[way]('pointermove', moved, true);
      window[way]('pointerup', letGo, true);
      window[way]('pointercancel', letGo, true);
      window[way]('pointerdown', another, true);
      window[way]('keydown', key, true);
      window[way]('keyup', key, true);
      window[way]('blur', away);
      document[way]('visibilitychange', unseen);
      window[way]('touchmove', still, { capture: true, passive: false });
      window[way]('contextmenu', noMenu, true);
    };
    // Let go of (up): put down where it is over (to), or (nothing under it) back where it was; or cut short, the
    // pointer still down: back where it was.
    const stop = (to = null, up = false) => {
      cancelAnimationFrame(frame);
      clearTimeout(rest);
      listen(false);
      pressed = false;
      if (pan && map.dragging.enabled()) pan.enable();
      if (!carried) {
        // (A finger that wobbled a little as it tapped made a tap: where the browser makes no click of a touch that moved,
        // the click is made here, once the browser's would have come.)
        if (up && down.pointerType !== 'mouse' && at.distanceTo(start) > 0) {
          let heard = false;
          const hear = () => { heard = true; };
          what.el?.addEventListener('click', hear, { capture: true, once: true });
          setTimeout(() => { what.el?.removeEventListener('click', hear, true); if (!heard && what.el?.isConnected) what.el.click(); }, ms('--t-3'));
        }
        return;
      }
      const was = carried;
      carried = null;
      if (was.hinted) toolSays();          // (the foot of the map says again what it said before, if anything)
      if (was.moving) map.fire('moveend');
      unmark(was.to);
      if (was.to?.refused) say('');
      // (The click a mouse makes as it is let go is no click on whatever lies there, however long after a carry cut
      // short that comes. The next press is a new one.)
      const click = (e) => { e.preventDefault(); e.stopPropagation(); };
      const over = () => setTimeout(() => window.removeEventListener('click', click, true));
      window.addEventListener('click', click, true);
      window.addEventListener('pointerdown', over, { capture: true, once: true });
      if (up) over(); else window.addEventListener('pointerup', over, { capture: true, once: true });
      const step = to && putDown(what, to);
      // (Let go of having done nothing, hardly moved from where it was pressed: that was a click, and is one.)
      if (!to && up && at.distanceTo(start) <= SLOP) setTimeout(() => { if (what.el?.isConnected) what.el.click(); });
      was.layer.classList.add('done');
      if (step) { step.catch(() => {}).finally(() => { was.layer.remove(); paled(what, false); }); return; }       // (the copy stays where it was put until the map has it there; refused, it has been said)
      // Back where it was: the copy goes back to what it is a copy of, and that shows again.
      const there = (what.marker?.getElement() || what.el);
      const r = there?.isConnected ? there.getBoundingClientRect() : null;
      if (!r || calm.matches) { was.layer.remove(); paled(what, false); return; }
      was.layer.classList.add('back');
      was.copy.style.translate = `${r.left + r.width / 2}px ${r.top + r.height / 2}px`;
      setTimeout(() => { was.layer.remove(); paled(what, false); }, ms('--t-2'));
    };
    listen(true);
    if (resting) rest = setTimeout(lift, ms('--t-hold'));
  }
  // What is carried pales where it was, until it is put down: its marker as the map draws it now; a device, wherever
  // else it stands for itself, its band or row in the panel and its place on its holder's column (or, where the
  // column does not say whose a place is, what was pressed).
  function paled(what, on) {
    const marker = what.plate ? jackMarkers.get(what.plate[0].id) : what.marker && markers.get(what.device.id);
    if (what.marker) (marker?.getElement()?.firstElementChild || what.el)?.classList.toggle('lifted', on);
    if (!what.device) return;
    const its = `[data-device="${what.device.id}"]`;
    const places = [...panel.querySelectorAll(`.rack .band${its}, .levels a.layer${its}`), ...map.getPane('fan').querySelectorAll(`.fandev${its}`)];
    if (what.from === 'fan' && !places.some((el) => what.el.contains(el))) places.push(what.el);
    if (what.from === 'panel' && !places.includes(what.el)) places.push(what.el);
    places.forEach((el) => el.classList.toggle('lifted', on));
  }
  // A handle the map library drags (a camera's aim, a stretch of cable) is cut short as anything carried is: Esc, the
  // window left or the pointer lost end its drag there and then, back() puts things as they were, and what letting it
  // go would have done is not done (its own end asks the function returned whether it was cut short). Under its drag
  // the map keeps still (see mapGestures). Should the handle be drawn again all the same, under the pointer (a step
  // landing, the map zoomed from the keys), the library takes it away without ending its drag: the drag comes to
  // nothing, settle() draws what it had bent from what is kept (once whatever drew the handle again has done its
  // drawing), and nothing of it is left listening. What is left of the press is no click where it ends.
  let handleHeld = false;           // (one of them is being dragged)
  function cutShort(handle, back, settle) {
    let cut = false;
    let held = false;
    let began = null;                 // (the floor its drag began on: what settle draws is drawn there or nowhere)
    const listen = (on) => {
      held = on;
      handleHeld = on;
      ['keydown', 'pointercancel', 'blur'].forEach((kind) => window[on ? 'addEventListener' : 'removeEventListener'](kind, stop, kind !== 'blur'));
    };
    const stop = (e) => {
      if (e.type === 'keydown') { if (e.key !== 'Escape') return; e.preventDefault(); e.stopPropagation(); }
      cut = true;
      listen(false);
      handle.dragging?._draggable?.finishDrag();
      back();
      if (pressOn !== null) hush = hushPress = true;
    };
    handle.on('dragstart', () => { cut = false; began = floor; listen(true); });
    handle.on('dragend', () => listen(false));
    handle.on('remove', () => {
      if (!held) return;
      listen(false);
      if (pressOn !== null) hush = hushPress = true;
      queueMicrotask(() => { if (floor === began) settle(); });      // (taken away with its floor, another floor drawn in its place: nothing)
    });
    return () => cut;
  }

  // What lies under the pointer for what is carried (c: see takeUp; at: the pointer; p: the middle of its marker, held
  // where it was pressed):
  //   {kind: 'map', latlng}               the map itself
  //   {kind: 'into', holder, el?}         a rack, a cart or a shelf by its marker (near it), a device by its marker (right
  //                                       on it: stacked there), a row of the panel, or the one open there (el: what is
  //                                       marked in the panel)
  //   {kind: 'unit', holder, at, el}      an empty unit of the rack open in the panel
  //   {kind: 'order', holder, at, el?}    a place in the order of an open stack or rack, before its at'th device: on its
  //                                       column on the map (a rack's)
  // Null for anything else: the rest of the panel, what floats over the map (where what is let go could not be seen),
  // and whatever is off them both.
  function underPointer(c, at, p) {
    const { what } = c;
    const rest = c.rest;          // (a rest on a device goes on only while the pointer stays on it: anywhere else, it begins again)
    c.rest = null;
    const within = (r) => at.x >= r.left && at.x <= r.right && at.y >= r.top && at.y <= r.bottom;
    if (within(c.side)) {
      const hit = document.elementsFromPoint(at.x, at.y).find((el) => !el.closest('.carrying'));
      if (!hit || !panel.contains(hit) || what.plate) return null;
      const of = panel.querySelector('form[data-of]')?.dataset.of;
      const open = floor.devices.find((x) => x.key === of);
      const unit = hit.closest('.rack .u.free[data-at]');
      if (unit && open) return { kind: 'unit', holder: open, at: Number(unit.dataset.at), el: unit };
      const row = hit.closest('a.layer[data-device]');
      const named = row && floor.devices.find((x) => x.id === Number(row.dataset.device));
      if (named && 'stack' in row.dataset && stackTop(named)) return { kind: 'swap', holder: stackTop(named), with: named, el: row };          // (a row of a stack: trading places, or into it)
      const heading = open && stackTop(open) && hit.closest('.levels > .head');
      if (heading) return { kind: 'swap', holder: stackTop(open), with: open, el: heading };          // (the heading of the one open, among its stack's rows: likewise)
      if (named && (holds(named) || isTop(named))) return { kind: 'into', holder: named, el: row };
      const into = open && (holds(open) ? open : stackTop(open));
      const form = into && hit.closest('form[data-of]');
      return form ? { kind: 'into', holder: into, el: form } : null;
    }
    if (!within(c.mapBox) || c.floats.some(within)) return null;
    const point = p.subtract([c.mapBox.left, c.mapBox.top]);
    if (what.plate) return { kind: 'map', latlng: map.containerPointToLatLng(point) };
    const spot = what.from === 'map' && what.device === fanned?.h ? null : fanAt(at.subtract([c.mapBox.left, c.mapBox.top]));         // (the open holder carried by its own marker is moved: its column is no place for it)
    if (spot) return spot;
    const h = takerAt(point, what.device, wholeStack(what));
    if (!h || holds(h) || h === what.device || h === holderOf(what.device)) return h ? { kind: 'into', holder: h } : { kind: 'map', latlng: map.containerPointToLatLng(point) };
    // (A device takes what is carried once it has rested on it a moment: passed over, or let go of at once, it is a move.)
    c.rest = rest?.d === h ? rest : { d: h, since: performance.now() };
    if (c.rest !== rest) setTimeout(() => c.again?.(), ms('--t-dwell'));
    return performance.now() - c.rest.since >= ms('--t-dwell') - 1 ? { kind: 'into', holder: h } : { kind: 'map', latlng: map.containerPointToLatLng(point) };
  }
  // Where a point of the map's box is on the open holder's column, if it is: a place in its order (a stack's, a rack's),
  // between the two devices it is nearest; anywhere on a cart's or a shelf's, that holder.
  function fanAt(at) {
    if (!fanned) return null;
    const home = map.latLngToContainerPoint([fanned.h.y, fanned.h.x]);
    const { ys, box } = fanned;
    if (at.x < home.x + box.min.x || at.x > home.x + box.max.x || at.y < home.y + ys[0] - FAN.step / 2 || at.y > home.y + ys[ys.length - 1] + FAN.step / 2) return null;
    if (holds(fanned.h) && roleOf(fanned.h) !== 'rack') return { kind: 'into', holder: fanned.h };
    const i = Math.max(0, Math.min(ys.length, Math.round((at.y - home.y - ys[0]) / FAN.step + 0.5)));
    return { kind: 'order', holder: fanned.h, at: i };
  }
  // ...and whether it may go there: `to` as it is, with what it comes to (a stack's new order, the unit a rack's device
  // goes to); null where nothing would happen (nothing is there; it is in that holder already, let go on its marker;
  // it is that holder itself; it is let go where it stands in the order); and `to` with why it is refused, which is
  // said, where it cannot go: a rack, a cart or a shelf in anything; a stack in a rack, a cart or a shelf; a rack's
  // device moved to where its units are not free.
  function judged(what, to) {
    if (!to || what.plate || to.kind === 'map') return to;
    const d = what.device;
    const h = holderOf(d);
    const into = to.holder;
    if (into === d && to.kind !== 'order' && to.kind !== 'swap') return null;
    if (holds(d)) return { ...to, refused: `${d.name} holds devices itself, so it cannot go in ${holds(into) ? into.name : 'a stack'}.` };
    if (holds(into) && wholeStack(what) && into !== h) return { ...to, refused: `${d.name} tops a stack, so it cannot go in ${into.name}. Take the other devices out of its stack first.` };
    if (to.kind === 'swap' || (to.kind === 'into' && !to.el && into === h && !holds(h))) {          // (in its own stack: the two trade places; from elsewhere, into it)
      const other = to.with || into;
      const now = inOrder(into);
      if (other === d) return null;
      if (!now.includes(d)) return { kind: 'into', holder: into, el: to.el };
      const order = now.map((x) => (x === d ? other : x === other ? d : x));
      return { ...to, kind: 'swap', order };
    }
    if (to.kind === 'order' && roleOf(into) === 'rack') {
      const from = h === into ? inOrder(into).indexOf(d) : -1;
      if (from >= 0 && (to.at === from || to.at === from + 1)) return null;          // (let go at its own place: as it was)
      const slot = freeUnits(into, d, to.at);
      if (slot === null) return { ...to, refused: `No free units there: ${d.name} takes ${howMany(tallOf(d), 'unit')}.` };
      return slot === d.slot && h === into ? null : { ...to, slot };
    }
    return to.kind === 'into' && into === h ? null : to;
  }
  // The unit a rack's device would go to, let go before the at'th of the rack's order: the free units between the
  // devices placed above and below that place, from the top of them down (its top just under the one above); null
  // where no run of them is as tall as it is.
  function freeUnits(rack, d, at) {
    const now = inOrder(rack);
    const from = now.indexOf(d);
    const others = now.filter((x) => x !== d);
    const cut = at - (from >= 0 && from < at ? 1 : 0);          // (where it would stand among the others)
    const above = others.slice(0, cut).filter((x) => x.slot).pop();
    const below = others.slice(cut).find((x) => x.slot);
    const hi = above ? above.slot - 1 : tallOf(rack);
    const lo = below ? below.slot + tallOf(below) : 1;
    const taken = new Set();
    [...others.filter((x) => x.slot).map((x) => [x.slot, tallOf(x)]), ...(rack.taken || [])].forEach(([slot, units]) => { for (let u = slot; u < slot + (units || 1); u += 1) taken.add(u); });
    const tall = tallOf(d);
    for (let top = hi; top - tall + 1 >= lo; top -= 1) {
      let free = true;
      for (let u = top - tall + 1; u <= top && free; u += 1) free = !taken.has(u);
      if (free) return top - tall + 1;
    }
    return null;
  }
  // What would take what is carried is marked: an empty unit or a row of the panel, the holder open there, a rack's, a
  // cart's, a shelf's or a device's marker on the map, the place in an open column's order it would go to (a bar
  // across the spine), or a row of a stack it would trade places with. Where nothing would, the copy pales and the
  // pointer says so; a refusal is said.
  const unmark = (to) => {
    if (to?.el) to.el.classList.remove('over');
    else if (to?.kind === 'order') fanGap(null);
    else if (to?.holder) markAs(markers.get(to.holder.id), 'target', false);
  };
  function aim(c, to) {
    const was = c.to;
    c.to = to;
    if (was && to && was.kind === to.kind && was.holder === to.holder && was.el === to.el && was.at === to.at && was.with === to.with && was.refused === to.refused) return;
    unmark(was);
    if (to?.refused) { /* nothing is marked */ } else if (to?.kind === 'order') fanGap(to.at);
    else if (to?.el) to.el.classList.add('over');
    else if (to?.holder) markAs(markers.get(to.holder.id), 'target', true);
    c.layer.classList.toggle('nodrop', !to || Boolean(to.refused));
    if (to?.refused) say(to.refused, true); else if (was?.refused) say('');
  }
  // Over open map, carried by a mouse, where letting go would line it up: the foot of the map says how not to.
  function snapSaid(c) {
    const now = c.mouse && c.to?.kind === 'map' && !c.to.refused;
    if (now === Boolean(c.hinted)) return;
    c.hinted = now;
    if (!now) { toolSays(); return; }
    $('toolhint').textContent = `Hold ${ALT} as you let go to turn off snapping.`;
    $('toolhint').hidden = false;
  }
  // The bar across the open column, discs and names, before its at'th place (null: none).
  let gapMark = null;
  function fanGap(at) {
    gapMark?.remove();
    gapMark = null;
    if (at === null || !fanned) return;
    const { ys, h, box } = fanned;
    const y = at === 0 ? ys[0] - FAN.step / 2 : at >= ys.length ? ys[ys.length - 1] + FAN.step / 2 : (ys[at - 1] + ys[at]) / 2;
    const wide = box.max.x - box.min.x;
    gapMark = L.marker([h.y, h.x], { pane: 'fan', interactive: false, keyboard: false, pmIgnore: true, zIndexOffset: 5,
      icon: L.divIcon({ className: '', iconSize: [wide, 4], iconAnchor: [-box.min.x, 2 - y], html: '<div class="fangap"></div>' }) }).addTo(fanGroup);
  }
  // Near an edge of the map, but the one beside the panel, the map moves along under what is carried, the faster the
  // nearer the edge, as far as the floor goes (as any move does); near the panel's top or foot, the panel scrolls.
  // Only once the pointer has been well inside the one or the other: taken up near an edge, or come in across one
  // (a phone's sheet is short, and its top is where what comes from the map comes in), nothing moves yet.
  // Whether anything moved: if it did, it moves again next frame, for as long as the pointer stays there.
  function alongEdge(c, at) {
    const pace = (gap) => (gap < EDGE ? Math.round(ALONG * (1 - Math.max(0, gap) / EDGE)) : 0);
    const within = (r) => at.x >= r.left && at.x <= r.right && at.y >= r.top && at.y <= r.bottom;
    const { mapBox: box, side: r } = c;
    const side = panel.parentElement;
    const here = within(box) ? 'map' : within(r) ? 'panel' : '';
    const rim = here === 'map' ? box : r;
    if (here !== c.inside) { c.inside = here; c.settled = false; }
    c.settled = c.settled || (Boolean(here) && Math.min(at.x - rim.left, rim.right - at.x, at.y - rim.top, rim.bottom - at.y) >= EDGE);
    if (!c.settled) return false;
    if (here === 'map') {
      const dx = (c.beside === 'right' ? 0 : pace(box.right - at.x)) - (c.beside === 'left' ? 0 : pace(at.x - box.left));
      const dy = (c.beside === 'bottom' ? 0 : pace(box.bottom - at.y)) - (c.beside === 'top' ? 0 : pace(at.y - box.top));
      const step = map._limitOffset(L.point(dx, dy), map.options.maxBounds).round();
      if (!step.x && !step.y) return false;
      if (!c.moving) { c.moving = true; map.fire('movestart'); }
      map._rawPanBy(step);
      map.fire('move');
      return true;
    }
    const was = side.scrollTop;
    side.scrollTop += pace(r.bottom - at.y) - pace(at.y - r.top);
    return side.scrollTop !== was;
  }

  // What is carried, let go where it may go (to: see underPointer): a step, shown at once and saved with Save, as a
  // move is. Returns the step; nothing where nothing is done (what was carried then goes back where it was).
  //   on the map         a device stands there (one in a holder or a stack is taken out); a wall plate goes there, all its jacks
  //   a holder           it goes in a rack, a cart or a shelf, by its marker, its row, or the one open in the panel (a
  //                      rack: with no position yet); on a device, by its marker, or a stack's top open in the panel,
  //                      it goes at the bottom of that stack (a stack's top takes its whole stack with it)
  //   an empty unit      of the rack open in the panel: it goes in there, its top at that unit
  //   a place in order   of a stack: that is the stack's order (one moved to the top is its top); of a rack: it goes to
  //                      the free units there
  function putDown(what, to) {
    if (to.refused) { say(to.refused); return null; }
    if (what.plate) {
      jackMarkers.get(what.plate[0].id)?.setLatLng(to.latlng);        // (where it was let go until the floor has it there: it does not jump back meanwhile)
      return moveJack(what.plate, to.latlng, to.free);
    }
    const d = what.device;
    const h = holderOf(d);
    if (moving === d) stopPlacing();             // (it was waiting to be put down by a click, and was dragged there instead)
    // (A stack's top taken up from its column or its list comes out of it alone, as any of its devices would, before
    // it goes anywhere else: the next one is the top. By its marker, the whole stack moves, or goes with it.)
    const alone = isTop(d) && !wholeStack(what);
    if (to.kind === 'map' && !h && !alone) {
      markers.get(d.id)?.setLatLng(to.latlng);
      return landDevice(d, to.latlng, to.free);
    }
    if (to.kind === 'map') {
      const [x, y] = neatSnap(to.latlng.lng, to.latlng.lat, [d], to.free);
      const left = leftBehind(d);
      return tracked(`taking ${d.name} out of ${holds(h) ? h.name : 'its stack'}`, async () => { if (await tryOn({ device: d.id, holder: null, x, y })) { showWhatHid([d.id, ...(left ? [left.id] : [])]); showAgain(d.id); } });
    }
    const into = to.holder;
    const out = async () => !alone || into === d || Boolean(await tryOn({ device: d.id, holder: null }));
    const said = alone && !holds(into) ? `stacking ${d.name} on ${into.name}` : putting(d, into);
    // (What it comes out of, when it goes elsewhere: a stack left with only hidden devices is turned back on with it.)
    const left = into === h || into === d ? null : leftBehind(d);
    const seen = () => showWhatHid([d.id, ...(left ? [left.id] : [])]);
    if (to.kind === 'swap' && to.order) {        // (a stack's order: two of it trading places)
      const shown = Number(panel.querySelector('form[data-of]')?.dataset.of?.slice(1)) || 0;          // (the panel stays on what it showed)
      return tracked(h === into || d === into ? `${to.kind === 'swap' ? 'trading' : 'moving'} ${d.name}${to.kind === 'swap' ? ` and ${to.with?.name || into.name}` : ''} in the stack` : said, async () => {
        if (h !== into && d !== into && !(await out() && await tryOn({ device: d.id, holder: into.id }))) return;
        const order = to.order.map((x) => x.id);
        if (await tryOn({ stack: into.id, order })) { seen(); showAgain(floor.devices.some((x) => x.id === shown) ? shown : order[0]); }
      });
    }
    return tracked(into === h ? `moving ${d.name} in ${into.name}` : said, async () => {           // (refused, and said: the panel stays as it was)
      const slot = to.kind === 'unit' ? Math.max(1, to.at - tallOf(d) + 1) : to.slot;
      if (!await out()) return;
      if (await tryOn({ device: d.id, ...(into === h && slot ? {} : { holder: into.id }), ...(slot ? { slot } : {}) })) { seen(); showAgain(into.id); }
    });
  }

  // ---------- wall jacks ----------
  // A jack is wired to a panel port whether or not it is in use; "on" means patched to a switch there. A jack
  // that is not building wiring (an HDMI plate) runs straight to a device, and is on once it is known which.
  const JACK_STATE = { on: 'On', off: 'Off at panel', unknown: 'Not checked' };
  const jackState = (kind, state) => (kindOfCable(kind).toPanel ? JACK_STATE[state] : state === 'on' ? 'Connected' : 'Not traced');
  // What a jack is drawn with: a network jack as the jack it is, the others by what plugs into them.
  const JACK_ICONS = { network: 'jack', phone: 'phone', hdmi: 'display', displayport: 'display', vga: 'display', usb: 'plug', audio: 'speaker' };
  const jackIcon = (kinds) => (new Set(kinds).size === 1 && JACK_ICONS[kinds[0]]) || 'jack';
  const jackName = (j) => `${j.cable === 'network' ? 'Jack' : `${kindOfCable(j.cable).label} jack`} ${j.label}`;
  // Jacks at the same spot are one wall plate: one marker, with a count. The plates are worked out when first wanted
  // and kept until the jacks change (another floor or the server's word on them is a list of its own; a place put
  // back is said so: see setPlaces), so that a jack's plate is found at once, however many jacks the floor has.
  let platesFrom = null; let platesOf = 0; let platesAt = new Map();      // the list they were worked out from, how many it held, and "x,y" -> the jacks there
  const platesNow = () => {
    if (platesFrom !== floor.jacks || platesOf !== floor.jacks.length) {
      platesAt = new Map();
      floor.jacks.forEach((j) => {
        const key = `${j.x},${j.y}`;
        if (platesAt.has(key)) platesAt.get(key).push(j); else platesAt.set(key, [j]);
      });
      platesFrom = floor.jacks; platesOf = floor.jacks.length;
    }
    return platesAt;
  };
  const plates = () => [...platesNow().values()];
  const plateOf = (jack) => platesNow().get(`${jack.x},${jack.y}`) || [];

  function drawJacks() {
    // A plate drawn just as it was, and standing where it was drawn, keeps its marker (one dragged off and not let
    // stay there is drawn afresh, back in its place). The rest are drawn afresh, and the markers of plates gone go.
    const before = new Map([...new Set(jackMarkers.values())].map((m) => [m.drawnAs, m]));
    jackMarkers.clear();
    const runs = [];                  // (their cables, plate by plate)
    plates().forEach((group) => {
      const drawnAs = JSON.stringify(group.map((j) => [j.id, j.x, j.y, j.state, j.cable, j.label]));
      const was = before.get(drawnAs);
      if (was && was.plate.every((j, i) => j === group[i]) && was.getLatLng().equals([group[0].y, group[0].x])) {
        before.delete(drawnAs);
        markAs(was, 'chosen', false);            // (as one drawn afresh: the one open is marked again below)
        group.forEach((j) => { jackMarkers.set(j.id, was); runs.push(j); });
        if (showJacks && !leftOff(group[0])) was.addTo(jackGroup); else jackGroup.removeLayer(was);
        return;
      }
      const states = new Set(group.map((j) => j.state));
      const marker = new Mark([group[0].y, group[0].x], {
        icon: copied(L.divIcon({
          className: '', iconSize: [20, 20], iconAnchor: [10, 10],
          html: `<div class="jack ${states.size === 1 ? group[0].state : 'mixed'}">${iconSvg(jackIcon(group.map((j) => j.cable)))}${
            group.length > 1 ? `<span class="count">${group.length}</span>` : ''}</div>`,
        })),
        pmIgnore: true, zIndexOffset: -200,
      });
      Object.assign(marker, { drawnAs, plate: group });
      const open = () => (group.length > 1 ? showPlate(group[0]) : showJack(group[0].id));
      marker.on('click', (e) => {
        if (measuring) { measureClick({ latlng: marker.getLatLng() }); return; }
        if (placingClick(e, false)) return;          // (a device's marker under the click, as drawn: what is in hand goes in it)
        if (!routing) { const chosen = group.find((j) => clickedAgain(e, j.key)); if (chosen) stepUp(chosen); else guard(() => { comeTo(group[0]); open(); }); return; }
        if (!group.includes(routing.owner)) routeAdd(L.latLng(group[0].y, group[0].x));
      });
      carriable(marker, () => ({ plate: group, from: 'map', marker }));         // (dragged with Edit on: see takeUp)
      byKeyboard(marker, () => (group.length > 1 ? `Wall plate: jacks ${group.map((j) => j.label).join(', ')}` : `Wall jack ${group[0].label}${group[0].cable === 'network' ? '' : `, ${kindOfCable(group[0].cable).label}`}, ${jackState(group[0].cable, group[0].state).toLowerCase()}`));
      group.forEach((j) => { jackMarkers.set(j.id, marker); runs.push(j); });
      if (showJacks && !leftOff(group[0])) marker.addTo(jackGroup);
    });
    before.forEach((gone) => jackGroup.removeLayer(gone));
    drawRoutes(runs);
    if (selectedKey && selectedKey[0] === 'j') markAs(jackMarkers.get(Number(selectedKey.slice(1))), 'chosen', true);     // the one that is open keeps its ring
    raiseOpen();
    labelAll();
  }
  // A wall plate dragged somewhere new (see putDown): the whole plate goes there, or (the message has been shown) none
  // of it, and it is drawn back where it was. Then it is open in the panel, unless something typed there is waiting.
  const moveJack = (group, latlng, free = false) => tracked('moving a wall jack', async () => {
    const [x, y] = neatSnap(latlng.lng, latlng.lat, group, free);
    const { id } = group[0];
    if (!await tryOn({ jack: id, x, y })) drawJacks();
    const now = floor.jacks.find((j) => j.id === id);
    bringOut(now);
    const open = panel.querySelector('form[data-of]');
    if (open && panelHolds(open)) panelFollows(false);
    else if (now) { if (plateOf(now).length > 1) showPlate(now); else showJack(id); }
  });

  // ---------- labels ----------
  // Hover text normally; with "Labels" on, a small card beside each marker, placed so cards avoid markers and
  // each other. Where markers stand too close for that (a whole floor in view), a card with no clear place is
  // left off and its marker keeps its hover text: zoomed in, there is room for it. Recomputed whenever the view
  // changes, including for the printed page.
  const addressLine = (d) => d.ip || (d.dhcp ? 'DHCP' : d.connection === 'wifi' ? 'Wi-Fi' : '');
  // Asked for from many places, often several times running (a floor being loaded draws its devices, then its
  // jacks, then its layers): done once, before the next frame is drawn. Printing does it on the spot (labelNow):
  // the page is made as soon as it has been asked for.
  let labelsDue = 0;
  let laidAsDots = null;            // (whether they were last laid out for a map of dots, which has no wall jacks on it)
  const CROWDED = 0.15;             // how much of a card, or of a marker or another card, may lie under one before it is left off
  function labelAll() {
    cancelAnimationFrame(labelsDue);
    labelsDue = requestAnimationFrame(labelNow);
  }
  function labelNow() {
    cancelAnimationFrame(labelsDue);
    if (floor) atOnce(layLabels);
  }
  function layLabels() {
    dodgeNames();                           // (the markers may have moved: the rooms' names stand clear of them)
    // (r: how far from its middle a marker's hover text opens, a whole marker's at any distance, so that none is given
    // anew as the map is zoomed: see nearer; h: its half as it is drawn, which a card stands against. Far out, where devices are dots
    // (farAway), the wall jacks are left off and have no card, and the network's own places, still markers, are given
    // theirs first: a whole floor names its racks before anything else there is room to name.)
    const dots = !onPaper && dotted();
    laidAsDots = dots;
    const items = [
      ...floor.devices.filter((d) => markShown(d) && (onPaper || d !== fanned?.h)).map((d) => [d, faceOf(d) || d]).map(([d, f]) => ({          // (an open rack's devices are named on its column: fanOut; a stack goes by its face)
        marker: markers.get(d.id), x: d.x, y: d.y, r: onPaper ? PAGE.marker / 2 : 14, h: drawnHalf(d), first: dots && landmark(d),
        card: showLabels && !noLabel.has(f.type),
        lines: [f.name, addressLine(f)].filter(Boolean),
        hover: `<b>${esc(f.name)}</b>${addressLine(f) ? `<br>${esc(addressLine(f))}` : ''}<br><span>${esc((types.get(f.type) || {}).name || '')}</span>`,
      })),
      ...(showJacks && !dots ? plates() : []).filter((group) => !leftOff(group[0])).map((group) => ({
        marker: jackMarkers.get(group[0].id), x: group[0].x, y: group[0].y, r: onPaper ? 7 : 10, h: 10 * drawnAt(jackMarkers.get(group[0].id)), jack: true,
        lines: [group.map((j) => j.label).join(' · ')], card: showLabels && !noLabel.has('jack'),
        hover: group.length > 1 ? `<b>Wall plate</b><br>${group.map((j) => `${esc(j.label)}: <span>${j.cable === 'network' ? '' : `${esc(kindOfCable(j.cable).label)}, `}${jackState(j.cable, j.state)}</span>`).join('<br>')}`
          : `<b>${esc(jackName(group[0]))}</b><br><span>${jackState(group[0].cable, group[0].state)}</span>`,
      })),
    ].filter((i) => i.marker);
    if (fanned && !onPaper) markers.get(fanned.h.id)?.unbindTooltip();
    if (dots && !showLabels) jackMarkers.forEach((m) => { if (m.getTooltip()?.options.permanent) m.unbindTooltip(); });          // (no card waits on a jack left off for when it comes back)
    // What a marker is to carry, given to it unless it carries that already: one that is the same is left as it
    // is (and stays open under the pointer), so a zoom changes only the cards that move to another side. (Given
    // to the marker as it is drawn now: one drawn afresh since, put back on the map from Layers, has hover text
    // that the keyboard opens only once it is given again.)
    const give = (i, html, options) => {
      const was = i.marker.getTooltip();
      if (was && was._content === html && was.drawnOn === i.marker.getElement() && Boolean(was.options.permanent) === Boolean(options.permanent)
        && was.options.direction === options.direction && String(was.options.offset) === String(options.offset)) return;
      i.marker.unbindTooltip();
      i.marker.bindTooltip(html, options);
      i.marker.getTooltip().drawnOn = i.marker.getElement();
    };
    const hover = (i) => give(i, i.hover, { direction: 'top', offset: [0, -i.r], className: 'devtip' });
    items.filter((i) => !i.card).forEach(hover);
    if (!showLabels) return;
    items.forEach((i) => { i.p = map.latLngToContainerPoint([i.y, i.x]); });
    // What is taken on the screen (the markers, then each card as it is placed), filed by where it is: a card is
    // weighed against what is near it, not against everything on the floor.
    const CELL = 64;
    const taken = new Map();
    const cells = (b, each) => { for (let gx = Math.floor(b[0] / CELL); gx <= Math.floor(b[2] / CELL); gx += 1) for (let gy = Math.floor(b[1] / CELL); gy <= Math.floor(b[3] / CELL); gy += 1) each(`${gx} ${gy}`); };
    const take = (b) => cells(b, (cell) => { if (taken.has(cell)) taken.get(cell).push(b); else taken.set(cell, [b]); });
    const near = (b) => { const found = new Set(); cells(b, (cell) => taken.get(cell)?.forEach((o) => found.add(o))); return [...found]; };
    items.forEach((i) => take([i.p.x - i.h, i.p.y - i.h, i.p.x + i.h, i.p.y + i.h]));
    // The rooms' names, as they are written, are taken too: a card stands clear of a name as of a marker.
    floor.rooms.forEach((room) => {
      const tip = roomLayers.get(room.id)?.getTooltip();
      const el = tip?.getElement();
      if (!el || !tip._map || !tip._half || el.classList.contains('tiny')) return;
      const c = map.latLngToContainerPoint(tip.getLatLng()).add(L.point(tip.options.offset || [0, 0]));
      take([c.x - tip._half.x, c.y - tip._half.y, c.x + tip._half.x, c.y + tip._half.y]);
    });
    // On paper the page's edge is where the map ends, and the legend lies on it for good: no card past the one or under
    // the other, not by a little either (a card's size here is reckoned from its letters, and may be a few pixels short).
    const page = onPaper ? map.getSize() : null;
    const key = onPaper && showLegend ? legend.getContainer()?.getBoundingClientRect() : null;
    const at = key?.width ? map.getContainer().getBoundingClientRect() : null;
    const keyBox = at ? [key.left - at.left, key.top - at.top, key.right - at.left, key.bottom - at.top] : null;
    const SLACK = 8;
    const offPage = (box) => page && (box[0] < SLACK || box[1] < 0 || box[2] > page.x - SLACK || box[3] > page.y
      || (keyBox && box[0] - SLACK < keyBox[2] && box[2] + SLACK > keyBox[0] && box[1] < keyBox[3] && box[3] > keyBox[1]));
    const overlap = (a, b) => Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
    items.filter((i) => i.card).sort((a, b) => Boolean(b.first) - Boolean(a.first) || a.p.y - b.p.y || a.p.x - b.p.x).forEach((i) => {
      const w = Math.max(...i.lines.map((t) => t.length)) * 5.6 + 12; const h = i.lines.length * 12 + 6;
      const { x, y } = i.p; const g = i.h + 3;
      const spots = {
        right: [x + g, y - h / 2, x + g + w, y + h / 2], left: [x - g - w, y - h / 2, x - g, y + h / 2],
        bottom: [x - w / 2, y + g, x + w / 2, y + g + h], top: [x - w / 2, y - g - h, x + w / 2, y - g],
      };
      let best = null;
      const size = (box) => (box[2] - box[0]) * (box[3] - box[1]);
      Object.entries(spots).forEach(([side, box]) => {
        if (offPage(box)) return;
        const cost = near(box).reduce((sum, other) => sum + overlap(box, other), 0);
        if (!best || cost < best.cost) best = { side, box, cost };
      });
      // (A long card over a small marker covers little of itself and all of the marker: each is asked how much of it is covered.)
      if (!best || best.cost > CROWDED * w * h || near(best.box).some((other) => overlap(best.box, other) > CROWDED * size(other))) {       // every side of it is taken: no card, rather than one over another
        hover(i);
        return;
      }
      take(best.box);
      const off = { right: [i.h - 3, 0], left: [3 - i.h, 0], bottom: [0, i.h - 3], top: [0, 3 - i.h] }[best.side];
      // (ofjack: a wall jack's card. The stylesheet leaves it off with its jack as soon as the map is dots, at that step
      // of a pinch: the cards are laid out again here once the map has come to rest.)
      const card = { permanent: true, direction: best.side, offset: off, interactive: false };
      give(i, `<b>${esc(i.lines[0])}</b>${i.lines[1] ? `<br>${esc(i.lines[1])}` : ''}`, i.jack ? { ...card, className: 'devlabel ofjack' } : { ...card, className: 'devlabel' });
    });
  }
  // A marker's hover text is placed for a whole marker: over a smaller one it is brought that much nearer, as it opens
  // and for as long as it is open (nobody zooms with more than one open).
  let pointed = null;
  const nearer = () => { const m = pointed?._source; if (m) pointed.getElement()?.style.setProperty('--nearer', `${Math.round((1 - drawnAt(m)) * (jackMarkers.has(m.plate?.[0].id) ? 10 : 14))}px`); };
  map.on('tooltipopen', ({ tooltip }) => { if (tooltip.options.className === 'devtip') { pointed = tooltip; nearer(); } });
  map.on('tooltipclose', ({ tooltip }) => { if (tooltip === pointed) pointed = null; });
  map.on('zoom', nearer);
  // Hover text does not depend on the zoom; label cards do. But as the map turns to dots, or back, the wall jacks go from
  // it or come: with Labels off, those that come are given their hover text in the first quiet moment (nobody points at
  // one sooner, and the end of a zoom on a large floor has enough to do).
  const jacksCame = () => { if (laidAsDots === dotted()) return; if (map._animatingZoom) idle(jacksCame); else labelAll(); };
  map.on('zoomend', () => { if (showLabels) labelAll(); else idle(jacksCame); });

  // ---------- cables and their routes ----------
  // Three things carry a drawn cable, each with x, y, route and a key: a device ("d5": its network cable), a wall
  // jack ("j3": its run in the wall) and one of a device's other cables ("c7"). The first two have a place on the
  // map (owners); all three have a path (routed).
  const owners = () => [...floor.devices, ...floor.jacks];
  const routed = () => [...owners(), ...floor.cables];
  // What kind of cable each of them is.
  const wire = (o) => kindOfCable(o.kind === 'd' ? 'network' : o.cable);
  // Building wiring of one kind on one wall plate shares a single cable path, so it counts as one cable: the first
  // jack stands for it. A jack that runs straight to a device (an HDMI plate) has a path of its own.
  const mates = (o) => (o.kind === 'j' && wire(o).toPanel ? plateOf(o).filter((j) => j.cable === o.cable) : [o]);
  const farName = (far) => (far ? far.name ?? `jack ${far.label}` : 'something no longer here');
  const ownerName = (o) => (o.kind === 'c' ? `${wire(o).label}: ${o.from?.name || ''} to ${farName(o.far)}`
    : o.kind !== 'j' ? o.name
      : mates(o).length > 1 ? `Jacks ${mates(o).map((j) => j.label).join(' · ')}` : jackName(o));
  const openOwner = (o) => (o.kind === 'c' ? showDevice(o.device) : o.kind !== 'j' ? showDevice(o.id) : plateOf(o).length > 1 ? showPlate(o) : showJack(o.id));
  // The points a cable is drawn through, as [x, y]: from its marker along its route. A cable with no route is
  // recorded and not drawn: nothing is on the map that nobody drew.
  const chainOf = (o) => [[o.x, o.y], ...(o.route || [])];
  const routeLength = (o) => pathLength(chainOf(o));
  // Its length, as said after what it is (before: what comes between them): " · about 57 ft". Nothing under a foot: a
  // cable between the devices of a stack, which stand on one spot, is not "about 0 ft".
  const aboutLong = (o, before = ' · ') => { const ft = routeLength(o); return ft >= 1 ? `${before}about ${grouped(ft)} ft` : ''; };
  // The kinds of cable there are on this floor, each with how many: what the Layers box and the legend list.
  function kindsHere() {
    const count = new Map();
    routed().filter((o) => mates(o)[0] === o && chainOf(o).length > 1).forEach((o) => count.set(wire(o).key, (count.get(wire(o).key) || 0) + 1));
    return new Map([...CABLES.keys()].filter((key) => count.has(key)).map((key) => [key, count.get(key)]));
  }
  // A short stretch of a kind of cable, as it is drawn: for the Layers box, the legend and lists.
  const wireSample = (w, lit = false) => `<svg class="wire" width="26" height="14" aria-hidden="true"><line class="c-${w.key}" x1="1" y1="7" x2="25" y2="7" stroke="${w.color}" stroke-width="2.5"
    stroke-linecap="round" ${lit ? '' : `stroke-dasharray="${w.dashes}"`}/></svg>`;

  function forgetRoute(o) {
    const drawn = routeLines.get(o.key);
    if (drawn) { routeGroup.removeLayer(drawn); routeLines.delete(o.key); }
  }
  // A cable: a line from the marker through the points of its route, in the color of its kind. The cables of
  // what is selected are drawn whole and heavy; the rest, when their kind is switched on in Layers, light and broken.
  function drawRoute(o) { routeLine(o, false); }
  // A line that would come out just as the one drawn is kept, and only put on top, where one drawn afresh would lie
  // (in a pass, once the pass is done: see drawRoutes). Returns the line, if one is drawn.
  function routeLine(o, inPass) {
    const chain = chainOf(o);
    const none = () => { forgetRoute(o); return null; };
    if (chain.length < 2 || mates(o)[0] !== o || (o.kind === 'c' && !(o.from && o.far))) return none();
    const lit = mates(o).some((m) => related.has(m.key));
    const w = wire(o);
    if (!lit && hiddenCables.has(w.key) && !routing) return none();
    const unseen = o.kind === 'j' ? !showJacks || leftOff(o) : !deviceShown(o.kind === 'c' ? o.from : o);
    if (unseen || (routing && mates(o).includes(routing.owner))) return none();
    const look = {
      color: w.color, weight: lit ? (mates(o).some((m) => m.key === selectedKey) ? 4 : 3) : 2,
      opacity: lit ? 1 : 0.6, dashArray: lit ? null : w.dashes, className: `cable c-${w.key}${lit ? ' lit' : ''}`, pmIgnore: true,       // (c-: its kind, by which a dark page draws it lighter: map.html)
    };
    const drawnAs = JSON.stringify([chain, look]);
    const was = routeLines.get(o.key);
    if (was && was.owner === o && was.drawnAs === drawnAs && routeGroup.hasLayer(was)) {
      if (!inPass) was.bringToFront();
      return was;
    }
    forgetRoute(o);
    const cable = Object.assign(L.polyline(chain.map(([x, y]) => [y, x]), look), { owner: o, drawnAs });
    cable.bindTooltip(() => `${esc(ownerName(o))}${o.kind === 'c' ? '' : ` · ${esc(wire(o).label)} cable`}${aboutLong(o, ', ')}`, { sticky: true, className: 'cabletip' });
    cable.on('add', () => cable.getElement()?.setAttribute('tabindex', '-1'));         // (not a stop for Tab: a cable is opened from what it connects, and there are hundreds)
    cable.on('click', (e) => {
      if (routing || placing || measuring) return;
      const here = cablesAt(e.latlng);
      guard(() => { comeTo({ x: e.latlng.lng, y: e.latlng.lat }); if (here.length > 1) showCables(here); else openOwner(o); });
    });
    routeLines.set(o.key, cable);
    cable.addTo(routeGroup);
    if (lit) cable.bringToFront();
    return cable;
  }
  // The cables of all these drawn again, one after another (a pass). Whichever are kept as they were, they all end
  // up over everything else in the drawing, in this order, as they would if each had been drawn afresh: those
  // already in that order stay where they are (the longest run of them, found as cards are dealt into piles), and
  // only the rest are moved.
  function drawRoutes(list) {
    const lines = list.map((o) => routeLine(o, true)?.getElement()).filter(Boolean);
    const root = lines[0]?.parentNode;
    if (!root) return;
    const mine = new Set(lines);
    const now = [...root.children];
    const wanted = [...now.filter((el) => !mine.has(el)), ...lines];
    const rank = new Map(wanted.map((el, i) => [el, i]));
    const tops = []; const before = [];       // tops[n]: the one that ends the best run of n + 1 in order so far; before: the one ahead of each in its run
    now.forEach((el, i) => {
      let lo = 0; let hi = tops.length;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (rank.get(now[tops[mid]]) < rank.get(el)) lo = mid + 1; else hi = mid; }
      before[i] = lo ? tops[lo - 1] : -1;
      tops[lo] = i;
    });
    const stay = new Set();
    for (let i = tops.length ? tops[tops.length - 1] : -1; i >= 0; i = before[i]) stay.add(now[i]);
    let next = null;
    for (let i = wanted.length - 1; i >= 0; i -= 1) {
      if (!stay.has(wanted[i])) root.insertBefore(wanted[i], next);
      next = wanted[i];
    }
  }

  // Cables often share a path, so a click may be on several at once.
  function cablesAt(latlng) {
    const p = map.latLngToContainerPoint(latlng);
    return routed().filter((o) => {
      const drawn = routeLines.get(o.key);
      if (!drawn) return false;
      const pts = drawn.getLatLngs().map((ll) => map.latLngToContainerPoint(ll));
      return pts.some((a, i) => i && L.LineUtil.pointToSegmentDistance(p, pts[i - 1], a) <= 6);
    });
  }

  // Light up these cables (keys like "d5", "j3"). Only those whose look changes are drawn again: whether they are
  // lit, and whether one is the cable of what is open (drawn heavier). wasOpen: what was open as they were drawn.
  function setRelated(keys, wasOpen = selectedKey) {
    const was = related;
    related = new Set(keys);
    const look = (o, lit, open) => { const all = mates(o); return all.some((m) => lit.has(m.key)) ? 1 + all.some((m) => m.key === open) : 0; };
    routed().forEach((o) => { if (look(o, was, wasOpen) !== look(o, related, selectedKey)) drawRoute(o); });
    cableHandles();
  }
  // The other cables that belong with these devices and jacks: plugged into one of them at either end.
  const cableKeys = (devices, jacks = []) => floor.cables.filter((c) => devices.includes(c.device) || devices.includes(c.to_device) || jacks.includes(c.to_jack)).map((c) => c.key);
  // What is open in the panel is marked on the map, and its cable lit along with any others that belong with it.
  function choose(key, alsoKeys = []) {
    const before = selectedKey;
    selectedKey = key;
    [before, key].forEach((k) => {
      const d = k && k[0] === 'd' && floor.devices.find((dev) => dev.key === k);
      const marker = d ? markers.get(d.id) : null;               // (d is false for a jack or a room: false?.x would not stop there)
      const shown = marker?.getElement()?.querySelector(':scope > .dev');
      if (marker) marker.options.icon = deviceIcon(d);                  // (what it is made from when it is put back on the map: Layers)
      if (shown) markAs(marker, 'chosen', d.key === selectedKey);           // (its own marker, marked: made anew, its column would go and come back)
      else if (marker) marker.setIcon(marker.options.icon);
      if (d && !(showViews && showGrounds) && before !== key && d !== previewed) drawCone(d);       // (with views left off in Layers, the camera that is open still shows its own)
      else if (d && cones.has(d.id)) light(cones.get(d.id));           // (and where they are on, the one that is open is drawn whole)
    });
    holderMarks(key);                           // (after them: the holder that was open stays marked when what it holds is opened)
    jackMarkers.forEach((m) => markAs(m, 'chosen', false));
    if (key && key[0] === 'j') markAs(jackMarkers.get(Number(key.slice(1))), 'chosen', true);
    raiseOpen();
    setRelated(key ? [key, ...alsoKeys] : alsoKeys, before);
  }
  // What is open stands in front of what it overlaps (its own marker, its holder's while it is held, its plate's),
  // and whatever stood in front for the last goes back. Again whenever markers are made anew (a drag, Undo, Save):
  // the marker that stands for what is open may be a new one.
  function raiseOpen() {
    raised.forEach(([m, z]) => m.setZIndexOffset(z));
    const key = selectedKey;
    const d = key && key[0] === 'd' && floor.devices.find((dev) => dev.key === key);
    const front = [d && (markers.get(d.id) || markers.get(holderOf(d)?.id)), key && key[0] === 'j' && jackMarkers.get(Number(key.slice(1)))].filter(Boolean);
    raised = front.map((m) => [m, m.options.zIndexOffset || 0]);
    front.forEach((m) => m.setZIndexOffset(FRONT));
  }

  // A cable's route as drawn (an empty one erases it): on the map at once, saved with Save. Building wiring of
  // one kind on one wall plate shares the route, so every jack it stands for is given it.
  const setRoute = (o, route, label) => tracked(label, async () => {
    mates(o).forEach((m) => { m.route = route.map((p) => [...p]); });
    mates(o).forEach(drawRoute);
    placesChanged();
  });

  // In edit mode the selected cable gets a small square on each stretch; dragging one shifts that stretch.
  const segmentHandles = [];
  function cableHandles() {
    segmentHandles.splice(0).forEach((h) => handleGroup.removeLayer(h));
    if (!editing || toolInHand() || !selectedKey) return;           // (a tool in hand has the map's clicks: see cardFollowsTools)
    const chosen = owners().find((x) => x.key === selectedKey);
    if (!chosen) return;
    // Its own cable, and the other cables plugged into it at either end.
    const plugged = chosen.kind === 'd' ? cableKeys([chosen.id]) : cableKeys([], [chosen.id]);
    const standing = (m, half) => (m && map.hasLayer(m) ? [Object.assign(map.latLngToContainerPoint(m.getLatLng()), { clear: half + HANDLE })] : []);
    const marks = [...floor.devices.flatMap((d) => standing(markers.get(d.id), drawnHalf(d))), ...[...jackMarkers.values()].flatMap((m) => standing(m, (sizeOf().whole / 2) * drawnAt(m)))];
    [mates(chosen)[0], ...floor.cables.filter((c) => plugged.includes(c.key))].forEach((c) => handlesOn(c, marks));
  }
  // A stretch's square stands in the middle of the longest part of it that is clear of the markers drawn on the map:
  // those at the cable's ends (a device's, and a wall jack's or another device's), whichever stretch it is (a first
  // stretch shorter than a marker leaves the next one starting under it), and any other it passes over, so that a press
  // on a marker takes the marker. (Where along it the square is held makes no difference: a stretch moves sideways.)
  // A stretch with nothing of it clear at this zoom has none; zoomed in, it has one again.
  // Of a stretch from a to b on the screen, the part (as shares of it, 0 to 1) within r of c, or null.
  const partNear = (a, b, c, r) => {
    const dx = b.x - a.x, dy = b.y - a.y, fx = a.x - c.x, fy = a.y - c.y;
    const qa = dx * dx + dy * dy, qb = 2 * (fx * dx + fy * dy), qc = fx * fx + fy * fy - r * r;
    const disc = qb * qb - 4 * qa * qc;
    if (!qa || disc <= 0) return qc < 0 ? [0, 1] : null;
    const t1 = (-qb - Math.sqrt(disc)) / (2 * qa), t2 = (-qb + Math.sqrt(disc)) / (2 * qa);
    return t2 < 0 || t1 > 1 ? null : [Math.max(0, t1), Math.min(1, t2)];
  };
  const HANDLE = 7;                 // (half the square)
  // standing: the markers on the map, where they are on the screen, and how near the square may come to the middle of each
  // (as large as it is drawn: the one that is open stands larger than the rest, seen from far).
  function handlesOn(o, standing) {
    const drawn = routeLines.get(o.key);
    if (!drawn) return;
    const chain = chainOf(o);
    const onScreen = ([x, y]) => map.latLngToContainerPoint([y, x]);
    const marks = [...[chain[0], chain[chain.length - 1]].map((end) => Object.assign(onScreen(end), { clear: halfMark() + HANDLE })), ...standing];
    chain.slice(1).forEach((b, i) => {
      const a = chain[i];
      const [pa, pb] = [onScreen(a), onScreen(b)];
      let parts = [[0, 1]];                         // (what of it is clear, cut down by each marker near it)
      marks.forEach((m) => {
        if (m.x < Math.min(pa.x, pb.x) - m.clear || m.x > Math.max(pa.x, pb.x) + m.clear || m.y < Math.min(pa.y, pb.y) - m.clear || m.y > Math.max(pa.y, pb.y) + m.clear) return;
        const under = partNear(pa, pb, m, m.clear);
        if (under) parts = parts.flatMap(([p, q]) => [[p, Math.min(q, under[0])], [Math.max(p, under[1]), q]]).filter(([p, q]) => q > p);
      });
      const part = parts.reduce((best, x) => (!best || x[1] - x[0] > best[1] - best[0] ? x : best), null);
      if (!part) return;
      const t = (part[0] + part[1]) / 2;
      const h = L.marker([a[1] + (b[1] - a[1]) * t, a[0] + (b[0] - a[0]) * t], {
        draggable: true, keyboard: false, pmIgnore: true, zIndexOffset: 2000, title: 'Drag to move this stretch of the cable',
        icon: L.divIcon({ className: '', html: '<div class="seghandle"></div>', iconSize: [14, 14], iconAnchor: [7, 7] }),
      });
      let moved = chain;
      const cut = cutShort(h, () => { drawRoute(o); cableHandles(); }, () => drawRoute(o));
      h.on('drag', (e) => {
        const ll = e.target.getLatLng();
        moved = shiftSegment(chain, i, ll.lng, ll.lat);
        drawn.setLatLngs(moved.map(([x, y]) => [y, x]));
        drawn.drawnAs = null;               // (bent by hand: drawn again from its data next time, whether or not the drag ends in a change)
      });
      h.on('dragend', async () => {
        if (cut()) return;
        await setRoute(o, moved.slice(1), `moving the cable of ${ownerName(o)}`);
        panelFollows(false);
      });
      h.addTo(handleGroup);
      segmentHandles.push(h);
    });
  }
  map.on('zoomend', () => { if (!handleHeld && (segmentHandles.length || selectedKey)) cableHandles(); });      // (a short stretch's square comes and goes with the zoom; one held is let be)


  // Drawing: each click adds a point. A click near a device, jack or the corner of another cable lands
  // exactly on it. Unless "Freeform" is checked, every stretch runs in one of the eight compass directions:
  // a free click is pulled onto the nearest of them, and a click on a target gets a corner added if needed.
  function routeTarget(latlng) {
    const here = map.latLngToContainerPoint(latlng);
    let best = null; let bestDist = 14;
    const start = routing.owner.kind === 'c' ? routing.owner.from : routing.owner;       // (where the cable begins is no place for it to go next)
    owners().filter((o) => o !== start).forEach((o) => {
      const dist = here.distanceTo(map.latLngToContainerPoint([o.y, o.x]));
      if (dist < bestDist) { bestDist = dist; best = [o.x, o.y]; }
    });
    if (!best) {                 // corners of other cables, so shared runs sit exactly on top of each other
      routed().filter((o) => o !== routing.owner).forEach((o) => (o.route || []).forEach(([x, y]) => {
        const dist = here.distanceTo(map.latLngToContainerPoint([y, x]));
        if (dist < bestDist) { bestDist = dist; best = [x, y]; }
      }));
    }
    return best;
  }

  // The point(s) a click at latlng adds to the cable being drawn.
  function routeNext(latlng) {
    const target = routeTarget(latlng);
    const [px, py] = routing.points.length ? routing.points[routing.points.length - 1] : [routing.owner.x, routing.owner.y];
    if (freeform) return [target || [round(latlng.lng), round(latlng.lat)]];
    if (target) {
      const dx = target[0] - px; const dy = target[1] - py;
      if (straight(dx, dy)) return [target];
      return [Math.abs(dx) >= Math.abs(dy) ? [target[0], py] : [px, target[1]], target];     // run along, then turn in
    }
    const dx = latlng.lng - px; const dy = latlng.lat - py;
    const dir = Math.round(Math.atan2(dy, dx) / (Math.PI / 4));
    if (dir % 2 === 0) return [dir % 4 === 0 ? [round(px + dx), py] : [px, round(py + dy)]];
    const len = round((Math.abs(dx) + Math.abs(dy)) / 2);
    return [[px + Math.sign(dx) * len, py + Math.sign(dy) * len]];
  }

  function routeAdd(latlng) {
    routing.points.push(...routeNext(latlng));
    routeRedraw();
    const [x, y] = routing.points[routing.points.length - 1];
    if (routing.goal && x === routing.goal.x && y === routing.goal.y) stopRouting(true);        // it has arrived
  }
  const routeClick = (e) => routeAdd(e.latlng);

  function routeRedraw(hover) {
    const o = routing.owner;
    const pts = [[o.y, o.x], ...routing.points.map(([x, y]) => [y, x])];
    if (hover) pts.push(...routeNext(hover).map(([x, y]) => [y, x]));
    routing.line.setLatLngs(pts);
    if ($('routecount')) $('routecount').textContent = `${howMany(routing.points.length, 'point')} placed.`;
    if ($('routedone')) $('routedone').disabled = $('routeundo').disabled = !routing.points.length;
    if (!hover) told();                         // (a point more or a point less: the bar's Undo takes back the last)
  }

  // Draw a cable's route by hand. goal: what the cable is recorded as running to, when that is on this floor (a
  // device or a wall jack as the map holds it). It is ringed on the map, and a click on it finishes the route.
  function startRouting(owner, goal) {
    if (measuring) setMeasuring(false);
    stopPlacing(); stopRoomTools();
    opening();
    const w = wire(owner);
    routing = {
      owner, goal, points: [],
      line: L.polyline([], { color: tone('of-route'), weight: 4, interactive: false, pmIgnore: true }).addTo(map),
      ring: goal && L.marker([goal.y, goal.x], { interactive: false, keyboard: false, pmIgnore: true, zIndexOffset: -100,
        icon: L.divIcon({ className: '', html: '<div class="routegoal"></div>', iconSize: [44, 44], iconAnchor: [22, 22] }) }).addTo(map),
    };
    drawRoutes(routed());                      // every cable shows while drawing, to follow existing runs
    map.getContainer().classList.add('measuring');
    map.doubleClickZoom.disable();
    map.on('click', routeClick);
    map.on('mousemove', routeHover);
    const from = owner.kind === 'c' ? owner.from?.name || '' : ownerName(owner);
    // What is open in the panel stays there, out of sight, with whatever is typed into it: the route is drawn
    // over it, and it is back when the drawing is done.
    routing.pane = panel.appendChild(Object.assign(document.createElement('div'), { className: 'routepane flow' }));
    routing.scrolled = panel.parentElement.scrollTop;
    panel.classList.add('drawing');
    panel.parentElement.scrollTop = 0;
    routing.pane.innerHTML = `<div class="head"><div class="tile-icon">${ui('pencil')}</div><div class="grow"><h2>Draw the cable route</h2>
      <p class="sub">${wireSample(w, true)} ${esc(w.label)} cable from ${esc(from)}${goal ? ` to ${esc(farName(goal))}` : ''}</p></div></div>
      <ol class="steps"><li>Click along the route, corner by corner, starting from ${esc(from)}.</li>
        <li>${goal ? `Click <b>${esc(farName(goal))}</b> (ringed on the map) to finish.` : 'Click <b>Finish</b> where the cable ends. What it connects to is not recorded on this floor, so there is nothing to click to end it.'}</li></ol>
      <p class="hint">Stretches snap to 45° steps. A click near a device, a wall jack or another cable's corner snaps onto it, so cables that share a run overlap exactly.</p>
      <label class="check"><input type="checkbox" id="freeform" ${freeform ? 'checked' : ''}> Freeform (any angle)</label>
      <p class="hint" id="routecount">0 points placed.</p>
      <div class="actions"><button type="button" class="primary" id="routedone" disabled>${ui('check')} Finish here</button>
      <button type="button" id="routeundo" disabled>${ui('undo')} Undo point</button>
      <button type="button" id="routecancel">Cancel</button></div>
      <p class="hint"><kbd>Enter</kbd> finishes, <kbd>Backspace</kbd> removes the last point, <kbd>Esc</kbd> cancels.</p>`;
    cardFollowsTools();
    $('routedone').addEventListener('click', () => stopRouting(true));
    $('routecancel').addEventListener('click', () => stopRouting(false));
    $('routeundo').addEventListener('click', () => { if (routing) { routing.points.pop(); routeRedraw(); } });
    $('freeform').addEventListener('change', (e) => { freeform = e.target.checked; store.set('freeform', freeform); });
  }
  const routeHover = (e) => routeRedraw(e.latlng);

  // Let go of the cable being drawn, without keeping it. Returns what was being drawn, if anything was.
  function endRouting() {
    if (!routing) return null;
    const was = routing;
    routing = null;
    told();
    was.line.remove();
    was.ring?.remove();
    was.pane?.remove();
    panel.classList.remove('drawing');
    panel.parentElement.scrollTop = was.scrolled || 0;
    map.getContainer().classList.remove('measuring');
    map.doubleClickZoom.enable();
    map.off('click', routeClick);
    map.off('mousemove', routeHover);
    drawRoutes(routed());                       // back to only the cables that are lit or asked for
    cardFollowsTools();
    return was;
  }
  // Finish or cancel from the drawing panel: the cable is kept if asked (it waits for Save like everything
  // else on the map), and its owner opened again.
  async function stopRouting(keep) {
    if (!routing || routing.keeping) return;          // (finished twice in a row: the first is still at it)
    if (keep && routing.points.length) {
      routing.keeping = true;
      await setRoute(routing.owner, routing.points, `drawing the cable of ${ownerName(routing.owner)}`);
    }
    const was = endRouting();
    if (!was) return;
    const open = panel.querySelector('form[data-of]');
    if (open && panelHolds(open)) panelFollows(false); else openOwner(was.owner);
  }

  // ---------- the Layers box ----------
  // With Labels on, each row gets a small "Aa" switch to leave that kind unlabeled.
  const labelSwitch = (key) => (showLabels ? `<button type="button" class="aa" aria-pressed="${!noLabel.has(key)}" aria-label="Label these on the map" data-aa="${key}"
    title="${noLabel.has(key) ? 'Not labeled: click to label these' : 'Labeled: click to leave these unlabeled'}">Aa</button>` : '');

  // The Layers box lists the kinds of cable on the floor with how many of each, and how many cameras show a view:
  // drawn again when that has changed (the first cable of a kind drawn, the last one erased, a camera given a
  // view), and otherwise left as it is.
  let layersListed = '';
  const layersNow = () => JSON.stringify([[...kindsHere()], floor.devices.filter((d) => d.aim != null).length, floor.rooms.filter(outdoor).length, typesHere().sort()]);        // (a type comes or goes as its devices are put in a holder or taken out)
  const layersFollow = () => { if (layersNow() !== layersListed) renderLayers(); };
  // A device type is switched on or off (hidden holds those that are off): its markers come or go, and with them
  // their cones, their cables and the cables plugged into them. ids: the types that changed.
  function typesSwitched(ids) {
    store.set('hiddenTypes', [...hidden]);
    floor.devices.filter((d) => ids.has(d.type)).forEach((d) => {
      const m = markers.get(d.id);         // (none for one in a rack, a stack, a cart or a shelf: its holder's stands for it)
      if (m && markShown(d)) m.addTo(deviceGroup); else if (m) deviceGroup.removeLayer(m);            // out of the group, so it can be added back
      drawCone(d);
      drawRoute(d);
    });
    holderCounts();                             // (a stack whose face is of that type takes its next one shown, or goes)
    drawRoutes(floor.cables);                   // (those plugged into a device of that type come and go with it)
    aimFollow?.();
    labelAll();
    if (panel.querySelector('.tiles')) reopen();       // its count is of what is showing
  }
  function jacksSwitched(on) {
    showJacks = on;
    store.set('showJacks', on);
    drawJacks();              // redraws the plates and their cables, or leaves them off
  }
  function cablesSwitched() {
    store.set('hiddenCables', [...hiddenCables]);
    drawRoutes(routed());
    renderLegend();
  }
  function underlaySwitched(on) {
    if (!underlayLayer || on === map.hasLayer(underlayLayer)) return;
    if (on) underlayLayer.addTo(map).bringToBack(); else underlayLayer.remove();       // (seen or not: the view stays as it is. See limitView)
  }
  function sizesSwitched(on) {
    showSizes = on;
    store.set('showSizes', on);
    floor.rooms.forEach((r) => roomLayers.get(r.id).setTooltipContent(roomLabelHtml(r)));
    fitLabels();
  }
  // The outdoor areas come or go, and with them what stands out on them (see standing). The whole floor is then
  // another size: a view of all of it stays a view of all of it, and the page it prints on fits what is shown.
  // The panel is not left on something that is about to go from the map: it shows the floor first, asking if
  // something typed into it is waiting (and if the answer is to stay, the areas stay as well).
  function openOnGrounds() {
    const picked = selectedKey && [...floor.devices, ...floor.jacks].find((o) => o.key === selectedKey);
    const room = roomOpen && floor.rooms.find((r) => r.id === roomOpen);
    return Boolean((room && outdoor(room)) || (picked && afield(picked)));
  }
  // kept: switched in Layers, which the next page keeps. Brought back by something opened, placed or drawn out
  // there, they are back for this page only: the map opens again as it was set (the building alone, as it starts).
  function groundsSwitched(on, kept = false) {
    if (on === showGrounds) return;
    if (!on && openOnGrounds()) { guard(() => { showFloorSummary(); groundsSwitched(false, kept); renderLayers(); }, false); return; }
    if (!on && drawingRoom()) stopRoomTools();       // (rooms are drawn against all of them)
    const home = atHome();
    showGrounds = on;
    if (kept) store.set('showGrounds', on);
    // Put back, they go under the building and its cables, as they lay when the floor was drawn.
    [...floor.rooms].reverse().filter(outdoor).forEach((room) => {
      const layer = roomLayers.get(room.id);
      if (on) layer.addTo(roomGroup).bringToBack(); else roomGroup.removeLayer(layer);
    });
    floor.devices.filter(afield).forEach((d) => {
      const m = markers.get(d.id);
      if (m && markShown(d)) m.addTo(deviceGroup); else if (m) deviceGroup.removeLayer(m);
      drawRoute(d);
    });
    drawJacks();
    drawRoutes(floor.cables);
    limitView(home && limiting);
    if (home && homeView && limiting) goHome();
    fitLabels();                                // (and with the labels, every camera's view)
    showTurn();                                 // (the legend lists what is shown, and the page is the shape of it)
    aimFollow?.();
    if (panel.querySelector('.tiles')) reopen();       // its count is of what is showing
    hand();                                     // (a room in hand is taken hold of differently with them off: its first press brings them back)
  }
  // Whatever is opened, placed or moved is on the map to be seen: if it is an outdoor area, or stands out on
  // one, and they are off, they come back.
  function bringOut(o, isRoom = false) {
    if (showGrounds || !o || !(isRoom ? outdoor(o) : afield(o))) return;
    groundsSwitched(true);
    renderLayers();
  }
  // The devices and the cables can each be switched all at once: whether anything of the part is on now, and what
  // switches all of it. (What the cameras see has its own switch and is left as it is: with the cameras off there is
  // nothing to see it from.)
  // (The types whose devices show on the map: what is in a rack, a stack, a cart or a shelf shows only through its
  // holder's marker, so its type is listed only where it draws something of its own there, a cable or a view.)
  const typesHere = () => {           // (what is in a rack, a cart or a shelf has no marker of its own; what is in a stack may be its face)
    const fixtures = new Set(floor.devices.filter(holds).map((d) => d.id));
    return [...new Set(floor.devices.filter((d) => !(d.holder && fixtures.has(d.holder)) || d.route.length || d.aim != null).map((d) => d.type))];
  };
  const PARTS = {
    devices: {
      on: () => typesHere().some((id) => !hidden.has(id)) || Boolean(wiring && floor.jacks.length && showJacks),
      all(on) {
        typesHere().forEach((id) => { if (on) hidden.delete(id); else hidden.add(id); });
        typesSwitched(new Set(typesHere()));
        if (wiring) jacksSwitched(on);
      },
    },
    cables: {
      on: () => [...kindsHere().keys()].some((key) => !hiddenCables.has(key)),
      all(on) {
        [...kindsHere().keys()].forEach((key) => { if (on) hiddenCables.delete(key); else hiddenCables.add(key); });
        cablesSwitched();
      },
    },
  };
  function renderLayers() {
    layersListed = layersNow();
    const counts = new Map();
    floor.devices.forEach((d) => counts.set(d.type, (counts.get(d.type) || 0) + 1));
    const listed = new Set(typesHere());           // (a type all of whose devices are in racks and draw nothing of their own is not offered)
    const part = (key, name, any = true) => `<h3>${name}${any ? `<button type="button" class="link all" data-all="${key}"></button>` : ''}</h3>`;
    // (A login shown no device types and no wiring, a guest as it starts, has no devices to show or hide: no part for them,
    // and no cards to label.)
    const told = floor.types.length > 0 || wiring;
    let html = `<div class="sheethead"><b>Layers</b><button type="button" class="primary" data-close>Close</button></div>`;          // (on a phone the box is a sheet: see where it opens)
    // The map's own parts are each a thing of its kind (the grounds, a picture, a key, name cards, sizes): a button
    // apiece, pressed in while it shows. What each is for is its title; the help block says the rest.
    const done = floor.rooms.filter((r) => r.measured).length;
    const shows = (id, icon, name, on, title) => `<button type="button" id="${id}" aria-pressed="${Boolean(on)}" title="${esc(title)}">${ui(icon)}<span>${name}</span></button>`;
    html += part('map', 'Map', false) + `<div class="shows" role="group" aria-label="Map">${[
      floor.rooms.some(outdoor) && shows('groundstoggle', 'grounds', 'Outdoor areas', showGrounds, 'The lots, walks and fields around the building. Off, the map and the printed page are the building alone.'),
      underlayLayer && shows('underlaytoggle', 'image', 'Tracing image', map.hasLayer(underlayLayer), 'The picture this floor was traced from.'),
      shows('legendtoggle', 'legend', 'Legend', showLegend, 'What the colors and lines on the map stand for.'),
      told && shows('labeltoggle', 'label', 'Labels', showLabels, `A card beside each marker with its name${cfg.addresses ? ' and address' : ''}, wherever there is room for one. Aa beside a type below leaves that type without.`),
      shows('sizetoggle', 'sizes', 'Room sizes', showSizes, `The size of each room, on the map. ${done} of ${floor.rooms.length} rooms are measured; a dashed outline is an estimate.`),
    ].filter(Boolean).join('')}</div>`;
    if (told) html += part('devices', 'Devices', floor.devices.length || (wiring && floor.jacks.length));
    types.forEach((t) => {
      if (!counts.get(t.id) || !listed.has(t.id)) return;        // only what is on this floor, and shows there
      html += `<label class="check"><input type="checkbox" data-type="${t.id}" ${hidden.has(t.id) ? '' : 'checked'}>
        ${badge(t, ' mini')} ${esc(t.name)} <em>${counts.get(t.id)}</em>${labelSwitch(t.id)}</label>`;
    });
    if (told && !floor.devices.length) html += '<p class="hint">No devices on this floor yet.</p>';
    if (told) {
      html += `<label class="check"><input type="checkbox" id="jacktoggle" ${showJacks ? 'checked' : ''}>
        <div class="jack mini">${iconSvg('jack')}</div> Wall jacks <em>${floor.jacks.length}</em>${labelSwitch('jack')}</label>`;
    }
    if (floor.jacks.length) {
      html += `<p class="hint jackkey"><span class="jack mini on"></span> On <span class="jack mini off"></span> Off
        <span class="jack mini unknown"></span> Not checked</p>`;
    }
    // What the cameras see is switched apart from the cameras themselves (only where one has been given a view).
    const aimed = floor.devices.filter((d) => d.aim != null);
    if (aimed.length) {
      const color = safeColor((types.get(aimed[0].type) || {}).color, tone('of-device'));
      html += `<label class="check"><input type="checkbox" id="viewtoggle" ${showViews ? 'checked' : ''}>
        <svg class="conemark" width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><path d="M2 10 17 2.500a15 15 0 0 1 0 15z" fill="${color}" fill-opacity=".5"/><circle cx="3" cy="10" r="2.500" fill="${color}"/></svg>
        Camera views <em>${aimed.length}</em></label>
        ${showViews ? '' : '<p class="hint jackkey">The view of a selected camera is still shown.</p>'}`;
    }
    if (wiring) {                   // (only a login shown how things are wired is shown the cables)
      const kinds = kindsHere();
      html += part('cables', 'Cables', kinds.size) + ([...kinds].map(([key, n]) => `<label class="check"><input type="checkbox" data-cable="${key}" ${hiddenCables.has(key) ? '' : 'checked'}>
        ${wireSample(kindOfCable(key))} ${esc(kindOfCable(key).label)} <em>${n}</em></label>`).join('') || '<p class="hint">No cables on this floor yet.</p>')
        + (kinds.size ? '<p class="hint">The cables of whatever is selected are always shown.</p>' : '');
    }
    const box = $('layers');
    // (Drawn again at every switch: the keyboard goes back onto the switch that was pressed.)
    const on = box.contains(document.activeElement) ? document.activeElement : null;
    const again = on && (on.id ? `#${CSS.escape(on.id)}` : ['type', 'cable', 'aa', 'all'].map((k) => (k in on.dataset ? `[data-${k}="${CSS.escape(on.dataset[k])}"]` : '')).find(Boolean));
    box.innerHTML = html;
    if (again) box.querySelector(again)?.focus({ preventScroll: true });
    renderLegend();
    labelAll();
    // The switch at the head of each part says what it will do: hide all of it while any of it shows, show all of it otherwise.
    const allSwitches = () => box.querySelectorAll('button[data-all]').forEach((b) => { b.textContent = PARTS[b.dataset.all].on() ? 'Hide all' : 'Show all'; });
    allSwitches();
    box.querySelectorAll('button[data-all]').forEach((b) => b.addEventListener('click', () => {
      PARTS[b.dataset.all].all(!PARTS[b.dataset.all].on());
      renderLayers();
    }));
    box.querySelector('[data-close]').addEventListener('click', () => { $('layersmenu').open = false; $('layersmenu').querySelector('summary').focus({ preventScroll: true }); });
    $('labeltoggle')?.addEventListener('click', () => {
      showLabels = !showLabels;
      store.set('showLabels', showLabels);
      renderLayers();
    });
    box.querySelectorAll('button[data-aa]').forEach((b) => b.addEventListener('click', (e) => {
      e.preventDefault();
      const key = b.dataset.aa === 'jack' ? 'jack' : Number(b.dataset.aa);
      if (noLabel.has(key)) noLabel.delete(key); else noLabel.add(key);
      store.set('noLabel', [...noLabel]);
      renderLayers();
    }));
    $('jacktoggle')?.addEventListener('change', (e) => { jacksSwitched(e.target.checked); allSwitches(); });
    box.querySelectorAll('input[data-cable]').forEach((one) => one.addEventListener('change', () => {
      if (one.checked) hiddenCables.delete(one.dataset.cable); else hiddenCables.add(one.dataset.cable);
      cablesSwitched();
      allSwitches();
    }));
    $('viewtoggle')?.addEventListener('change', (e) => {
      showViews = e.target.checked;
      store.set('showViews', showViews);
      drawViews();
      renderLayers();
    });
    $('legendtoggle').addEventListener('click', () => {
      showLegend = !showLegend;
      store.set('showLegend', showLegend);
      renderLayers();                     // (which draws the legend, or takes it away)
    });
    $('sizetoggle').addEventListener('click', () => { sizesSwitched(!showSizes); renderLayers(); });
    box.querySelectorAll('input[data-type]').forEach((one) => one.addEventListener('change', () => {
      const id = Number(one.dataset.type);
      if (one.checked) hidden.delete(id); else hidden.add(id);
      typesSwitched(new Set([id]));
      allSwitches();
    }));
    $('underlaytoggle')?.addEventListener('click', () => { underlaySwitched(!map.hasLayer(underlayLayer)); renderLayers(); });
    $('groundstoggle')?.addEventListener('click', () => { groundsSwitched(!showGrounds, true); renderLayers(); });
  }

  // ---------- loading a floor ----------
  // given: the floor as the server tells it, when that is in hand already (it is then drawn on the spot), or still on
  // its way: fetched early. summary: the panel is to show the floor, not a device, a jack or a room opened on it, which
  // its caller shows once the floor is drawn (if loadFloor says so: true, the floor is drawn and nothing else has been
  // opened meanwhile). The page's first floor is drawn whole, before the page is painted. Another is drawn a frame at
  // a time, so that no frame is long while the panel moves: first its plan in place of the last floor's (the rooms),
  // with all that is kept of the floor, so that the map never shows one floor while holding another's; then the
  // panel, set moving; then the rooms' names, each fitted to its room before it is seen; then the devices, a share in
  // each frame, each camera with what it sees; and last the wall jacks and the cables.
  //   What the person chooses last wins. A floor asked for that has not come is no longer wanted once something else is
  // chosen (guard, guardAll) or another floor asked for, nor once the floor on screen has been changed meanwhile; what
  // is only drawn again meanwhile (Edit switched, a layer) is no choice. One that has come is drawn whole: only a floor
  // that comes after it, drawn in its place, stops it where it is.
  const nextFrame = () => new Promise((done) => requestAnimationFrame(() => setTimeout(done)));        // (once the next frame is painted)
  const SHARE = 200;                // the devices drawn in one frame (a floor's hundreds of markers take tens of milliseconds)
  let drawn = Promise.resolve();    // the floor on screen, drawn
  let laying = false;               // while a floor's plan is being laid: its names and views wait for all of its rooms (fitLabels)
  let asking = 0;                   // the floor asked for that has not come yet (its load's number), if any
  let drawing = 0;                  // the floor on screen, or being drawn there (its load's number)
  // The floor on screen, drawn whole (and the next, if another has begun to be drawn meanwhile): what the server says
  // of it is taken in after that (refresh, tryOn), never between the frames it is drawn in.
  const whole = async () => { for (let now = drawn; ; now = drawn) { await now; if (now === drawn) return; } };
  // The floor last looked at in each building with several: a building chosen opens on it, or (none looked at there
  // yet, or that one gone) on its first. Kept by the browser in the cookie "mapfloors", the floors' numbers, so that a
  // building asked for by its address (/?building=2) is opened on it by the server too (map_view).
  const keptFloors = () => cookie('mapfloors').match(/^[\d.]*/)[0].split('.').map(Number).filter(Boolean);
  const lastIn = (buildingId) => {
    const its = cfg.floors.filter((f) => f.building_id === buildingId);
    const kept = keptFloors();
    return (its.find((f) => kept.includes(f.id)) || its[0])?.id || 0;
  };
  const keepLast = (id) => {
    const here = cfg.floors.find((f) => f.id === id);
    if (!here || cfg.floors.filter((f) => f.building_id === here.building_id).length < 2) return;          // (one floor: nothing to keep)
    const others = keptFloors().filter((k) => cfg.floors.some((f) => f.id === k && f.building_id !== here.building_id));          // (and none gone, or not shown)
    setCookie('mapfloors', [...others, id].join('.'), 31536000);
  };
  // A floor deleted elsewhere since this page was drawn (asked for, it is no longer there): forgotten here and among the
  // floors kept for each building, so that its building's row, a building found and its floors' row lead to its other
  // floors from now on. What it was, where this page knew it.
  const floorGone = (id) => {
    const was = cfg.floors.find((f) => f.id === id);
    cfg.floors = cfg.floors.filter((f) => f.id !== id);
    setCookie('mapfloors', keptFloors().filter((k) => k !== id).join('.'), 31536000);
    return was;
  };
  // again: a floor asked for to be seen that is no longer there is followed by the floor its building would open on
  // now, once (floorGone).
  async function loadFloor(id, focusDevice, given = null, summary = !focusDevice, again = true) {
    opening();
    loading += 1;
    const mine = loading;
    const since = choices;          // (anything chosen after this is the person's later choice)
    const first = !floor;
    let fetched = given?.rooms ? given : null;
    if (!fetched) {
      asking = mine;
      let coming = false;                         // (slower than a row takes to open: the panel moves ahead of it, showComing)
      const slow = summary && !first ? setTimeout(() => { if (asking === mine) coming = showComing(id); }, ms('--t-2')) : 0;
      let gone = null;                            // (no longer there: deleted elsewhere since this page was drawn)
      try { fetched = (await given) || await call('GET', `/api/floors/${id}/`, undefined, { gone: true }); } catch (e) { fetched = null; if (e.status === 404) gone = floorGone(id) || {}; }
      clearTimeout(slow);
      if (fetched && coming) await coming;        // (its stack done moving first)
      if (asking !== mine) return false;          // something else was chosen meanwhile, and is shown
      asking = 0;
      // No longer there: asked for to be seen, its building opens on the floor it would open on now, and the map says
      // why; where there is none (its building deleted too), or something on it was asked for, that is said.
      const other = gone && summary && again && lastIn(gone.building_id);
      if (other) {
        say(`${gone.name ? `${gone.building} · ${gone.name}` : gone.building} is no longer there. Someone else may have deleted it.`);
        return loadFloor(other, null, null, true, false);
      }
      if (gone) window.tell('That is no longer there. Someone else may have deleted it.', 'Could not load');
      // It could not be fetched (it has been said), or the floor on screen has been changed meanwhile: that one stays,
      // and the panel says so again where it had moved ahead (or drawn again without what is gone, where it shows
      // the floor).
      if (!fetched || panelDirty() || unsavedOnMap()) { if ((coming || (gone && panel.querySelector(':scope > .tiles'))) && !panelDirty()) showFloorSummary(); return false; }
    }
    let done;
    drawn = new Promise((resolve) => { done = resolve; });
    drawing = mine;
    const next = async () => { if (!first) await nextFrame(); return drawing === mine; };         // (false: a floor that came after this one is drawn in its place)
    try {
      if (measuring) setMeasuring(false); else measureGroup.clearLayers();
      endZoom();
      fanOut(null);                                 // (a holder's column goes with its floor)
      if (floor?.id !== fetched.id) came = null;    // (and so does the list something was opened from: the next floor's is another list)
      floor = fetched;
      roomsMoved();
      undoSteps.length = 0;
      store.set('floor', id);
      setCookie('mapfloor', id, 31536000);        // (so the page comes with it next time: map_view)
      keepLast(id);
      for (const kind of ['rooms', 'devices', 'jacks', 'cables']) floor[kind].forEach((o) => { if (o.stamp) stamps.set(kind + o.id, o.stamp); placeSeen.set(kind + o.id, placeOf(kind, o)); });
      types = new Map(floor.types.map((t) => [t.id, t]));
      floor.devices = floor.devices.map(pick);
      floor.jacks = floor.jacks.map(pickJack);
      floor.cables = floor.cables.map(pickCable);
      savedShot = snapshot();
      syncDirty();
      offerToPlace();
      reopen = () => showFloorSummary();            // (what the panel shows is of the last floor: drawn again, it is this one)
      roomGroup.clearLayers(); deviceGroup.clearLayers(); routeGroup.clearLayers(); jackGroup.clearLayers(); handleGroup.clearLayers(); viewGroup.clearLayers();
      roomLayers.clear(); markers.clear(); routeLines.clear(); jackMarkers.clear(); cones.clear(); selectedKey = null; related = new Set();
      document.querySelectorAll('radialGradient[id^="view"]').forEach((gone) => gone.remove());        // (the last floor's cameras' shading)
      dropUnderlay();
      pictureShown = null;
      turn = turns[id] || 0;                        // each floor remembers which way it was last turned
      map.options.crs = turnedCrs(turn);
      // The floor is put in view first, where it is to stay, and then drawn there: nothing is laid out twice, and
      // nothing moves once it is seen. (The view is fitted beside what floats over the map, so that is set out
      // first: the Layers box and its legend, the edit tools. The tracing picture's place is known before the
      // picture itself has come.)
      if (floor.underlay) addUnderlay(floor.underlay).then((late) => { if (late && mine === drawing) renderLayers(); });       // (late: a turned copy, made once the picture came)
      unframed(() => { renderLayers(); applyEditMode(); });
      laying = true;
      limitView(true);
      if (homeView) goHome(true); else map.setView([100, 100], 1, { reset: true });
      floor.rooms.forEach((room) => addRoom(room, first));
      laying = false;
      if (!await next()) return false;
      if (summary && choices === since) showFloorSummary();
      if (!await next()) return false;
      if (!first) floor.rooms.forEach((room) => nameRoom(room, roomLayers.get(room.id)));
      fitLabels(false);
      wallsNow();                                   // (each camera's view is drawn with it)
      for (let at = 0; at < floor.devices.length; at += SHARE) {
        if (!await next()) return false;
        floor.devices.slice(at, at + SHARE).forEach(addDevice);
      }
      if (!await next()) return false;
      drawJacks();
      drawRoutes(floor.cables);
      showTurn(false);                            // (the legend was drawn for this floor with the Layers box)
      fitLabels();
      if (selectedKey) { holderMarks(selectedKey); raiseOpen(); }          // (what was opened while the floor was drawn is marked on all of it)
      if (focusDevice && choices === since) focus(focusDevice, true);
      return choices === since;
    } finally { laying = false; done(); }
  }

  let turnedCopy = '';              // the address of the turned copy of the tracing picture, while there is one
  function dropUnderlay() {
    if (underlayLayer) underlayLayer.remove();
    if (turnedCopy) URL.revokeObjectURL(turnedCopy);
    underlayLayer = null; turnedCopy = '';
  }
  // The tracing picture, laid under the floor: at once, unless the map is turned (a turned copy of it is made first,
  // once it has come) or the server could not tell its height (it is measured as it comes, and the view fitted again).
  // Resolves when it is on the map: true if that was later.
  function addUnderlay(u) {
    const mine = drawing; const facing = turn;
    const place = (url) => {
      if (mine === drawing && facing === turn) {        // (if another floor has been drawn since, or the floor turned again, this picture is not wanted)
        dropUnderlay();
        if (url !== u.url) turnedCopy = url;
        underlayLayer = L.imageOverlay(url, [[u.y, u.x], [u.y + u.height, u.x + u.width]], { opacity: 0.35 });
        underlayLayer.addTo(map).bringToBack();
      } else if (url !== u.url) URL.revokeObjectURL(url);
    };
    if (!turn && u.height) { place(u.url); return Promise.resolve(false); }
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => {
        const measured = !u.height;
        u.height = u.width * (img.naturalHeight / img.naturalWidth);
        const done = (url) => { place(url); if (measured && mine === drawing) reframe(); resolve(true); };
        if (!turn) { done(u.url); return; }
        // A picture cannot be turned by the map, so a turned copy is drawn once and shown in its place.
        const c = document.createElement('canvas');
        [c.width, c.height] = sideways() ? [img.naturalHeight, img.naturalWidth] : [img.naturalWidth, img.naturalHeight];
        const g = c.getContext('2d');
        g.translate(c.width / 2, c.height / 2);
        g.rotate((turn * Math.PI) / 2);
        g.drawImage(img, -img.naturalWidth / 2, -img.naturalHeight / 2);
        c.toBlob((blob) => (blob ? done(URL.createObjectURL(blob)) : resolve(false)), 'image/jpeg', 0.85);
      };
      img.onerror = () => resolve(false);
      img.src = u.url;
    });
  }

  // How close the map comes when it is sent to one device or jack: a clear step in from the whole floor (which
  // on a small floor is itself a close view), or as close as it is already.
  const closeUp = () => Math.max(map.getZoom(), 2, Math.min((homeView?.zoom ?? map.getMinZoom()) + 1, map.getMaxZoom()));
  // The view that has a place in the middle of what the map leaves clear, as the whole floor's view does (not
  // under the buttons along the top). now: at once, as when the page or the floor has just opened on it.
  const centerOn = (latlng, zoom) => map.unproject(map.project(latlng, zoom).add(clear.br.subtract(clear.tl).divideBy(2)), zoom);
  // (Where to is worked out from where the map is and for the room it has: so a zoom under way is ended first, and a
  // phone's sheet that is down to its line comes up first, as it would to show what is gone to.)
  const ready = () => { endZoom(); raiseSheet(); };
  const goTo = (latlng, now) => { ready(); const zoom = closeUp(); map.setView(centerOn(latlng, zoom), zoom, now ? { animate: false } : moved()); };
  // A room likewise: all of it, over half of the view, what stands next to it in sight around it: a gym fills the map
  // as a classroom does. (A small room comes no closer than zoom 3, where its markers and their names have room.)
  const ROOM_AIR = 0.35;            // (the plan shown on each side of a room, as a share of the room)
  const roomView = (layer) => ({ around: layer.getBounds().pad(ROOM_AIR), fit: { maxZoom: 3, paddingTopLeft: clear.tl, paddingBottomRight: clear.br } });
  // Clicked on the map itself, a device, a wall plate or a room is come in on as its row in the panel comes in on it,
  // where the map shows it from farther off than that; a cable likewise, about the place on it that was clicked (on a
  // phone's whole floor none is: the tap is the room's, map.css). As close already, or closer, the map stays where it is: a click
  // brings what is clicked nearer, and never takes it from under the pointer. Nor with a tool in hand: a room drawn
  // against the one clicked, a cable routed past it, a distance measured, what is being placed, each is set out on
  // the map as it stands, and the click is the tool's too.
  const SAME = 0.01;            // (zooms no further apart than this are the one zoom)
  let nearedAt = -Infinity;     // when a click last brought the map in (performance.now())
  const nearing = () => { nearedAt = performance.now(); };
  const comeTo = (o) => { if (toolInHand()) return; ready(); if (closeUp() > map.getZoom() + SAME) { nearing(); goTo([o.y, o.x]); } };
  const comeToRoom = (id) => {
    const layer = roomLayers.get(id);
    if (!layer || toolInHand()) return;
    ready();
    const { around, fit } = roomView(layer);
    if (Math.min(fit.maxZoom, map.getBoundsZoom(around, false, clear.tl.add(clear.br))) > map.getZoom() + SAME) { nearing(); map.fitBounds(around, moved(fit)); }
  };
  // A double-click that begins with such a click is that click, and no more: the map has moved under the pointer, so
  // its second click would open whatever has come to lie there, and its step in would be taken from there too. (Caught
  // on the way down to the map, before it or anything on it hears of them.) A finger's second tap likewise, where
  // the browser counts its taps one at a time: each is then a click like the first (detail 1) with no dblclick of
  // the browser's own, and Leaflet makes the double-click of two such clicks itself, from anything but a mouse.
  const DOUBLE = 500;           // ms: no system takes two clicks further apart than this for a double-click
  const byMouse = (e) => e.pointerType === 'mouse' || Boolean(e.sourceCapabilities && !e.sourceCapabilities.firesTouchEvents);
  ['click', 'dblclick'].forEach((kind) => map.getContainer().addEventListener(kind, (e) => {
    if (performance.now() - nearedAt < DOUBLE && (kind === 'dblclick' || e.detail > 1 || (e.detail === 1 && !byMouse(e)))) e.stopPropagation();
  }, true));
  function focus(deviceId, now = false) {
    const d = floor.devices.find((x) => x.id === deviceId);
    if (!d) return;
    bringOut(d);
    goTo([d.y, d.x], now);
    showDevice(deviceId);
  }

  // ---------- side panel ----------
  const panel = $('panel');
  const input = (name, label, value, type = 'text', extra = '') =>
    `<label>${esc(label)}<input name="${name}" type="${type}" value="${esc(value)}" ${extra}></label>`;
  const options = (list, value) => list.map(([v, text]) =>
    `<option value="${esc(v)}" ${String(v) === String(value) ? 'selected' : ''}>${esc(text)}</option>`).join('');
  const select = (name, label, list, value) => `<label>${esc(label)}<select name="${name}">${options(list, value)}</select></label>`;
  const suggestions = (values) => (values || []).map((v) => `<option value="${esc(v)}">`).join('');       // what a text box offers as you type
  const datalist = (id, values) => `<datalist id="${id}">${suggestions(values)}</datalist>`;
  const formData = (form) => Object.fromEntries(new FormData(form).entries());
  const initials = (name) => name.split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase();      // for a name just typed; people already known come with theirs
  // A switch port is enabled, disabled or not known: true, false or null in the data; 'on', 'off' or '' in a form.
  const onOff = (v) => (v === 'on' ? true : v === 'off' ? false : null);
  const asOnOff = (enabled) => (enabled === true ? 'on' : enabled === false ? 'off' : '');
  // One line of what a cart holds, edited where it reads (heldList): its picture, how many × which model, then its
  // small print (memory, storage, notes) where that line goes, or a way to add it there. A line that held a model
  // has × to take it off (its model emptied: hidden while it is, back with Undo); the last line is always empty,
  // and what is picked into it is added. kinds: what the model picker opens on. (Its model is sent by its number,
  // which the picker puts in the hidden box beside it: c_model.)
  const itemRow = (i, kinds) => {
    const more = Boolean(i.memory || i.storage || i.notes);
    return `<div class="held edit"${i.name ? ' data-had' : ''}>${i.picture ? `<img class="thumb" src="${esc(i.picture)}" alt="">` : '<span class="nopic"></span>'}
      <div class="grow"><div class="itemline"><input type="text" name="c_qty" inputmode="numeric" value="${esc(i.quantity ?? '')}" placeholder="1" aria-label="Quantity"><span>×</span>
        <input type="text" name="c_what" value="${esc(i.name || '')}" data-pick="model" data-kinds="${kinds}" readonly placeholder="Add a model" aria-label="Model"${i.name ? ` title="${esc(i.name)}"` : ''}><input type="hidden" name="c_model" value="${esc(i.model_id ?? '')}">
        <button type="button" class="x" data-unhold title="Take this off" aria-label="Take ${esc(i.name || 'this')} off">×</button></div>
        <div class="itemmore"${more && details ? '' : ' hidden'}><input type="text" name="c_mem" value="${esc(i.memory || '')}" list="memsizes" placeholder="Memory" aria-label="Memory">
          <input type="text" name="c_sto" value="${esc(i.storage || '')}" list="stosizes" placeholder="Storage" aria-label="Storage">
          ${notesBox('c_notes', i.notes, { hint: 'Notes', label: 'Notes', most: 200, small: true })}</div>
        ${more || !details ? '' : '<button type="button" class="link more" data-more>Add memory, storage or notes</button>'}<input type="hidden" name="c_id" value="${esc(i.id ?? '')}"></div></div>`;
  };
  // One person in a room's Occupants while editing: who they are, and a way to take them out.
  const whoRow = (value, name, note, short) => `<div class="whorow"><input type="hidden" name="who" value="${esc(value)}">
    <span class="avatar">${esc(short || initials(name))}</span>
    <b>${esc(name)}</b>${note ? `<em>${esc(note)}</em>` : ''}<button type="button" class="x" data-remove title="Remove from this room" aria-label="Remove ${esc(name)} from this room">×</button></div>`;
  // Names lead somewhere: a model to its page, a person to theirs (for logins that may open those pages).
  const modelLink = (id, name) => (id && cfg.seesInventory ? `<a href="/inventory/models/${id}/" title="Model details">${esc(name)}</a>` : esc(name));
  const personLink = (id, name) => (id && cfg.seesPeople ? `<a href="/people/${id}/" title="About ${esc(name)}">${esc(name)}</a>` : esc(name));
  // Which kinds of model a device of this type most likely is, or holds: the picker opens on those.
  const likelyKinds = (t, holds) => {
    const name = `${t.name} ${t.icon}`.toLowerCase();
    if (holds) return /ipad|tablet/.test(name) ? 'Tablet' : /chromebook/.test(name) ? 'Chromebook' : /laptop|mac/.test(name) ? 'Laptop' : '';
    if (/apple ?tv|appletv/.test(name)) return 'Apple TV';
    if (/printer|copier/.test(name)) return 'Printer';
    if (/wifi|access point/.test(name)) return 'Access Point';
    if (/projector/.test(name)) return 'Projector';
    if (/display|screen|tv/.test(name) && !/apple/.test(name)) return 'Display / TV';
    if (/computer|laptop|desktop/.test(name)) return 'Laptop,Desktop';
    return t.name || '';           // a switch's model: the switches, when the catalog has that kind (the picker shows everything when it has not)
  };
  // The type of device a model is, by its kind: the type of that name, else the one that does what it does (a laptop
  // or a Chromebook is a computer, a recorder a server: the type so named, or else any that holds computers; the
  // server's DeviceType.ALIKE); null where none is, and the type is chosen by hand.
  const ALIKE = cfg.alike || {};
  const typeNamed = (name) => floor.types.find((t) => t.name.toLowerCase() === name.toLowerCase());
  const typeOfKind = (kind) => (!kind ? null : typeNamed(kind)
    || (ALIKE[kind] && (typeNamed(ALIKE[kind]) || floor.types.find((t) => t.role === 'computer'))) || null);
  const SIZE_LISTS = datalist('memsizes', cfg.sizes.memory) + datalist('stosizes', cfg.sizes.storage);       // what the memory and storage boxes offer
  // What is held somewhere, for reading: a small picture, how many, what, and the small print.
  const heldList = (items) => items.map((i) => `<div class="held ${items.some((x) => x.picture) ? '' : 'plain'}">${i.picture ? `<img class="thumb" src="${esc(i.picture)}" alt="">`
    : items.some((x) => x.picture) ? '<span class="nopic"></span>' : ''}
    <div><b>${i.quantity}</b> × ${modelLink(i.model_id, i.name)}<small>${esc([i.memory, i.storage, i.notes].filter(Boolean).join(' · '))}</small></div></div>`).join('');
  // A box for notes: as tall as its words, on the lines they are typed on (.grows, core.css), as the pages' are ({% grows %}).
  // o: { hint, label, most, small (among small boxes) }
  const notesBox = (name, value, o = {}) => `<span class="grows${o.small ? ' small' : ''}" data-said="${esc(value)}"${o.hint ? ` data-hint="${esc(o.hint)}"` : ''}><textarea name="${name}" rows="1"${o.hint ? ` placeholder="${esc(o.hint)}"` : ''}${
    o.label ? ` aria-label="${esc(o.label)}"` : ''}${o.most ? ` maxlength="${o.most}"` : ''}>\n${esc(value)}</textarea></span>`;
  // One labeled line of a panel. Looking: shown when there is something to show. Editing: the same line,
  // in the same place, typed into. o: { options, notes, type, extra, value (what to edit, if not what is shown), html }
  const line = (label, name, shown, o = {}) => {
    if (!editing) return shown ? `<div class="line"><span>${esc(label)}</span><div class="v">${o.html || esc(shown)}</div></div>` : '';
    const value = o.value ?? shown;
    const control = o.options ? `<select name="${name}">${options(o.options, value)}</select>`
      : o.notes ? notesBox(name, value)
        : `<input name="${name}" type="${o.type || 'text'}" value="${esc(value)}" ${o.extra || ''}>`;
    return `<label class="line"><span>${esc(label)}</span>${control}</label>`;
  };
  // Save and Undo for whatever is open here are the bar's (see ui.js). These two stay out of sight: the bar's Undo
  // presses the one here, and the Save here is what lets Enter in a box save, once something has really changed.
  const saveBar = (extra = '') => `<div class="savebar"><button type="submit" hidden disabled>Save</button>
    <button type="button" class="undo" hidden disabled>Undo</button>${extra}
    <span class="hint savehint">Save and Undo are in the bar at the top.</span></div>`;
  // Of what a form says, only what differs from what it said when it was opened: a form that has been open a
  // while does not put back, in a part of it nobody touched, what someone else has changed since.
  const changedOnly = (now, first) => Object.fromEntries(Object.entries(now).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(first[key])));
  // A form's wiring is sent whole when any of it was changed, but for a switch port's state and its VLAN, which are
  // the port's own (set in the switch's table of ports too): each is said only where it was changed in this form,
  // and otherwise stays as the port has it (wiring.find_port).
  const portsOwn = (data, first) => {
    ['enabled', 'vlan'].forEach((key) => { if (data.wiring && first.wiring && key in first.wiring && data.wiring[key] === first.wiring[key]) delete data.wiring[key]; });
    return data;
  };
  // Every box of a form and what is in it: "name 1" (the first of that name), "name 2"...
  const boxesOf = (form) => {
    const count = {};
    return new Map([...form.elements].filter((box) => box.name && box.type !== 'file').map((box) => {
      count[box.name] = (count[box.name] || 0) + 1;
      return [`${box.name} ${count[box.name]}`, box];
    }));
  };
  const typedIn = (form) => new Map([...boxesOf(form)].map(([key, box]) => [key, box.type === 'checkbox' ? box.checked : box.value]));
  // The hidden box a model box keeps its model's number in, just after it (picker.js): none for any other box.
  const twinOf = (box) => (box?.dataset?.pick === 'model' && box.nextElementSibling?.matches('input[type=hidden]') ? box.nextElementSibling : null);
  // The panel is about to be drawn again. When it is the same thing drawn afresh (it was saved, moved, undone),
  // the cursor goes back into the box it was in, and whatever was typed while a save was on its way is typed
  // into the new form: a save takes a moment, and nobody stops typing for it. Call it before drawing; what it
  // returns is called once the new form is in place.
  function keepPlace() {
    const old = panel.querySelector('form[data-of]');
    if (!old) return () => {};
    const key = (box) => [...boxesOf(old)].find(([, b]) => b === box)?.[0];
    const at = old.contains(document.activeElement) ? document.activeElement : null;
    const cursor = at && key(at) ? { key: key(at), from: at.selectionStart, to: at.selectionEnd } : null;
    const since = old.sent ? [...typedIn(old)].filter(([k, value]) => old.sent.has(k) && old.sent.get(k) !== value) : [];
    return () => {
      const form = panel.querySelector(`form[data-of="${old.dataset.of}"]`);
      if (!form) return;
      const boxes = boxesOf(form);
      since.forEach(([k, value]) => {
        const box = boxes.get(k);
        if (!box) return;
        box.fill?.();                         // (a list filled when it is first used: see everyone)
        if (typeof value === 'boolean') box.checked = value; else box.value = value;
        box.dispatchEvent(new Event('input', { bubbles: true }));
      });
      showGlow(form);
      const box = cursor && boxes.get(cursor.key);
      if (!box) return;
      box.focus({ preventScroll: true });
      try { box.setSelectionRange(cursor.from, cursor.to); } catch { /* not a box with a cursor in it */ }
    };
  }
  function watchChanges(form) {
    // What the form says, to tell whether it has changed. The empty lines at the foot of a list that grows as it is
    // typed into (what a cart holds, a device's links) say nothing: one more of them is no change.
    const picture = () => {
      const spare = new Set();
      form.querySelectorAll('.itemrows, .linkrows').forEach((rows) => {
        for (let row = rows.lastElementChild; row && [...row.querySelectorAll('input, textarea')].every((box) => !box.value.trim()); row = row.previousElementSibling) {
          row.querySelectorAll('input, textarea').forEach((box) => spare.add(box));
        }
      });
      return JSON.stringify([...form.elements].filter((box) => box.name && box.type !== 'file' && !spare.has(box))
        .map((box) => [box.name, box.type === 'checkbox' ? box.checked : box.value]));
    };
    let start = picture();
    form.addEventListener('saved', () => { start = picture(); show(); });        // its boxes were set from the map (a camera's view dragged there, which is the map's to save): what they hold now is where the form starts from
    const show = () => {
      const changed = picture() !== start;
      form.classList.toggle('dirty', changed);
      form.querySelector('button[type=submit]').disabled = form.querySelector('.undo').disabled = !changed;
      // (A box that is not as it was drawn takes the highlight, as a changed box does on every page.)
      [...form.elements].forEach((box) => { if (box.name && !['hidden', 'file', 'submit', 'button'].includes(box.type)) box.toggleAttribute('data-changed', !asDrawn(box)); });
      told();
    };
    form.addEventListener('input', show);
    form.addEventListener('change', show);
    form.querySelector('.undo').addEventListener('click', () => { form.sent = null; reopen(); });       // (nothing typed is carried over: it is being let go of)
    // Each box changed is a step that Undo takes back, in its turn among what was done on the map: what the box
    // held goes back into it. (A box is changed when it is left, or chosen from: not at every letter.)
    let held = typedIn(form);
    form.held = () => { held = typedIn(form); };           // boxes were filled from the map, or lines added: that is what they hold now
    form.addEventListener('change', (e) => {
      const now = typedIn(form);
      const boxes = boxesOf(form);
      const beside = e.target.closest('.cablerow, .row, .head .sub') || e.target;       // (a choice may empty or set the box beside it: the two go back together)
      const number = twinOf(e.target);          // (and a model's number, wherever its box stands: picker.js)
      const changes = form.undoing || !e.target.name ? [] : [...now].filter(([key, value]) => held.has(key) && held.get(key) !== value
        && (boxes.get(key) === e.target || boxes.get(key) === number || beside.contains(boxes.get(key)))).map(([key]) => [key, held.get(key)]);
      held = now;
      if (!changes.length) return;
      // (Its name: its own label; in a line, the words before the box, not the choices of a list or the explanation beside a tick.)
      const label = e.target.closest('label');
      const words = label && [...label.childNodes].find((part) => part.textContent.trim() && part !== e.target && !part.contains(e.target));
      const named = (e.target.getAttribute('aria-label') || words?.textContent || e.target.name).trim().split('\n')[0].slice(0, 40).toLowerCase();
      // (A model's number goes back before its name: what follows the name, its picture, goes by the number.)
      const numberFirst = (key) => (twinOf(boxesOf(form).get(key)?.previousElementSibling) ? 0 : 1);
      changes.sort(([a], [b]) => numberFirst(a) - numberFirst(b));
      typedStep(form, `changing ${named}`, () => {
        form.undoing = true;
        const lit = [];
        changes.forEach(([key, before]) => {
          const box = boxesOf(form).get(key);
          if (!box) return;
          if (box.type === 'hidden') {          // (a number: said on its model's box too, as the picker says it)
            box.value = before;
            if (box.previousElementSibling?.dataset.pick === 'model') box.previousElementSibling.dataset.picked = before;
            return;
          }
          if (typeof before === 'boolean') box.checked = before; else box.value = before;
          box.dispatchEvent(new Event('input', { bubbles: true }));        // what follows a box (the choices beside it, a camera's cone, the size its name is set at) follows it back
          box.dispatchEvent(new Event('change', { bubbles: true }));
          lit.push(showsOf(box));
        });
        form.undoing = false;
        held = typedIn(form);
        form.dispatchEvent(new Event('input', { bubbles: true }));
        lit[0]?.scrollIntoView({ block: 'nearest' });
        lightUp(lit);
      });
    });
  }

  // ---------- a photo of the real thing ----------
  // A room, a device or a wall jack can carry one, for reference: shown at the top of its panel. While editing,
  // the photo itself is pressed to replace it and the × at its corner takes it off (the design core's label.pic);
  // where there is none yet, a button adds one. It is saved the moment it is chosen, apart from the rest of the form.
  const photoInner = (url) => (!url ? (editing ? `<label class="filepick">${ui('image')} Add a photo<input type="file" accept="image/*" aria-label="Photo"></label>` : '')
    : editing ? `<span class="picked wide"><label class="pic photo" title="Replace the photo"><img src="${esc(url)}" alt="Photo"><span class="sign">${ui('image')}</span><input type="file" accept="image/*" aria-label="Replace the photo"></label>
        <button type="button" class="drop" data-nophoto title="Remove the photo" aria-label="Remove the photo">×</button></span>`
      : `<a class="photo" href="${esc(url)}" target="_blank" rel="noopener" title="Open the photo"><img src="${esc(url)}" alt="Photo"></a>`);
  const photoBox = (kind, o) => (!details ? '' : `<div class="photobox" data-kind="${kind}" data-id="${o.id}">${photoInner(o.photo)}</div>`);
  async function sendPhoto(box, file) {
    const body = new FormData();
    if (file) body.append('photo', file);
    box.classList.add('busy');
    let res; let out = {};
    try {
      res = await fetch(`/api/photos/${box.dataset.kind}/${box.dataset.id}/`, { method: file ? 'POST' : 'DELETE', headers: { 'X-CSRFToken': csrf() }, body: file ? body : undefined });
      out = await res.json().catch(() => ({}));
    } catch { /* no answer: said below */ } finally {
      box.classList.remove('busy');
    }
    if (!res || !res.ok) { window.tell(out.error || 'The photo could not be saved.', 'Not saved'); return; }
    const kept = floor[box.dataset.kind].find((o) => o.id === Number(box.dataset.id));
    if (kept) kept.photo = out.photo;
    box.innerHTML = photoInner(out.photo);
  }
  panel.addEventListener('change', (e) => {
    const box = e.target.closest('.photobox');
    if (box && e.target.type === 'file' && e.target.files[0]) sendPhoto(box, e.target.files[0]);
    if (e.target.matches?.('input[data-pick=model]')) e.target.title = e.target.value;          // (a model's box, shorter than many a model's name, says the whole of it under the pointer)
  });
  panel.addEventListener('click', async (e) => {       // (taken off at once, not with the next Save: so it asks)
    const box = e.target.closest('[data-nophoto]')?.closest('.photobox');
    if (box && await window.ask('The photo is deleted immediately, not at the next Save.', { title: 'Remove the photo?', ok: 'Remove photo', danger: true })) sendPhoto(box, null);
  });

  // Only devices on a cable have an uplink to trace; Wi-Fi and off-network ones do not.
  const needsCable = (d) => d.connection === 'wired';

  // Where am I: the layers above what is open, from the top down: the place (the building, and its floor where it has
  // several), then the room. Each is a line that leads back up to it, and with the heading of what is open under them
  // they make one stack. A layer and a heading of the same thing carry the same name (data-layer: "b2" a building, at
  // the head of its floor's summary and in the place's line), so that going down a level the heading is seen to shrink
  // into its line, and going back up to grow out of it (fill).
  const whereNow = (id = floor.id) => {
    const here = cfg.floors.find((f) => f.id === id) || { building: floor.label, building_id: 0, name: '' };
    return { here, floorsHere: cfg.floors.filter((f) => f.building_id === here.building_id) };
  };
  const layer = (key, link, icon, name, sub, tint) => `<a href="#" class="layer" data-layer="${key}" ${link} ${tint ? `style="--tint:${tint}"` : ''}
    title="Back to ${esc(name)}"><span class="tile-icon${tint ? ' tinted' : ''}">${ui(icon)}</span><span class="grow"><b>${esc(name)}</b>${sub ? ` <small>${esc(sub)}</small>` : ''}</span>
    <span class="up">${ui('chevron')}</span></a>`;
  // The place's line, one for the building and its floor ("High School · 2nd floor"; a building with one floor is its
  // floor, by its own name): back to the floor's summary, its heading grown out of the line.
  // (The dot stays with the building where the line folds, a line that begins with it reads as a list's bullet; and a
  // short floor's name, "1st floor", stays whole.)
  const placeLine = (here, several) => layer(`b${here.building_id}`, 'data-home', 'building', several ? `${here.building}\u00A0· ${here.name.length > 16 ? here.name : here.name.replaceAll(' ', '\u00A0')}` : here.building);
  // (opened: what the trail leads to, by its key. Something opened from a list of the floor's, "Devices: Camera", has
  // that list's line over it, under the place's: back to the list, for the next of them. via: lines of a list's own.)
  const trail = (roomId, holder = null, opened = '', via = '') => {
    const { here, floorsHere } = whereNow();
    const room = floor.rooms.find((r) => r.id === roomId);
    const ht = holder && (types.get(holder.type) || {});
    if (came) {          // (the list as it now is: something else is open, or what is open has left it, by a type changed or a cable traced)
      const kind = kindsOf(came.list).find((k) => k.key === came.key);
      const now = kind && cameFrom(kind);
      came = now && now.keys.has(opened) ? now : null;
    }
    return `<nav class="trail" aria-label="Location">${placeLine(here, floorsHere.length > 1)}${via}${came ? layer(came.key, `data-listed="${came.key}"`, came.icon, came.name, came.of, came.tint) : ''}${room
      ? layer(`r${room.id}`, `data-room="${room.id}"`, 'door', room.label || 'Room', (KINDS.get(room.kind) || {}).name || '', (KINDS.get(kindOf(room)) || {}).color || 'var(--of-nothing)') : ''}${holder
      ? layer(`d${holder.id}`, `data-device="${holder.id}"`, ht.icon || 'other', holder.name, ht.name || '', safeColor(ht.color, tone('of-device'))) : ''}</nav>`;
  };
  // What the map's help says: how the map is used, and (for those who edit it) the forms a device's links can take.
  const BUILDINGS = new Set(cfg.floors.map((f) => f.building_id)).size;
  const STOREYS = cfg.floors.length > BUILDINGS;          // (a building with several floors, at least)
  // (What Layers shows or hides for this login, as its help says it: "each device type, wall jacks, camera views and each
  // cable type, and "; nothing of what the login is not shown.)
  const layersSaid = () => {
    const parts = [floor.types.length > 0 && 'each device type', wiring && 'wall jacks', floor.types.length > 0 && details && 'camera views', wiring && 'each cable type'].filter(Boolean);
    return !parts.length ? '' : `${parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]}, and `;
  };
  const mapHelp = () => `<dl>
        ${BUILDINGS > 1 ? `<dt>Buildings</dt><dd>The building shown heads this panel, with the others ${BUILDINGS > FOLD ? 'listed when its name is pressed' : 'around it'}.${STOREYS ? ' Each opens on the floor last viewed there.' : ''}</dd>` : ''}
        ${STOREYS ? `<dt>Floors</dt><dd>A building's floors are the buttons under its name. From the keyboard, Tab to them: <kbd>←</kbd> <kbd>→</kbd> move between them,
          <kbd>Home</kbd> and <kbd>End</kbd> go to the first and the last, and <kbd>Enter</kbd> or <kbd>Space</kbd> opens one.</dd>` : ''}
        <dt>Select</dt><dd>Click a room${wiring ? ', device, wall jack or cable' : floor.types.length ? ' or device' : ''} to show it here. The lines above its name lead back up to its ${floor.types.length || wiring ? 'room and floor' : 'floor'}.
          ${wiring || floor.types.length ? `Click a selected device${wiring ? ' or wall jack' : ''} again to go up a level. ` : ''}Clicked from farther out, the map comes in on it.</dd>
        <dt>Lists</dt><dd><b>Rooms</b>${floor.types.length ? ' and <b>Devices</b>' : ''}, under the building's name, list this floor's by type${floor.types.length && editor ? ', wall plates among the devices' : ''}. A type
          opened is ringed on the map, and what is opened from its list has a line back to the list.${editor ? ' <b>Wiring traced</b> lists the devices still to trace.' : ''}</dd>
        <dt>Pan and zoom</dt><dd>Drag, or swipe with two fingers on a trackpad, to pan. Zoom with the mouse wheel, a pinch, or the + and − buttons.
          Double-click zooms in and <kbd>Shift</kbd>+double-click zooms out; <kbd>Shift</kbd>+drag zooms to an area. The compass rotates the map 90°.</dd>
        ${floor.types.length ? `<dt>Zoomed out</dt><dd>Devices get smaller, and on a large floor become dots in their type's color${wiring ? ', with wall jacks hidden' : ''}. Racks, and switches and patch panels outside a rack, keep their icons.
          Zoom in for icons; a dot shows its name on hover and opens on a click.</dd>` : ''}
        <dt>Panel</dt><dd>Drag its edge to make it wider or narrower; double-click the edge to reset it. On a phone, drag the sheet by its grip
          or its heading to any height: let go near the bottom and it folds to one line. Tap the grip, or the folded line, to fold or unfold it.</dd>
        <dt>Keys</dt><dd><kbd>/</kbd> jumps to the search. After a click on the map, the arrow keys pan it and <kbd>+</kbd> <kbd>-</kbd> zoom. <kbd>Esc</kbd> steps back.</dd>
        <dt>Layers</dt><dd>Shows or hides ${layersSaid()}the outdoor
          areas, tracing image, legend${floor.types.length || wiring ? ', labels' : ''} and room sizes.${floor.types.length || wiring ? ` <b>Hide all</b> at the head of Devices${wiring ? ' and of Cables' : ''} switches the whole list.` : ''}</dd>
        <dt>Print</dt><dd>Asks for the paper and what goes on it: the legend, the room list${floor.types.length ? ', devices' : ''}${wiring ? ', cables' : ''} and so on. It starts with what Layers shows, without the tracing
          image. Every room's name is on it: a room too small for its name has its number or a letter, which the room list explains, under the plan or on a page after it.</dd>
        ${floor.types.length || wiring ? `<dt>Labels</dt><dd>A card with each marker's name${cfg.addresses ? ' and address' : ''}, where there is room (zoom in for more). <b>Aa</b> beside a type in Layers turns that type's labels off.</dd>` : ''}
        <dt>Room sizes</dt><dd>A dashed outline marks an estimated size.</dd>
        <dt>Measure</dt><dd>Click two points. <kbd>Esc</kbd> stops.</dd>
        ${floor.types.length ? `<dt>Racks and stacks</dt><dd>A rack, cart or shelf is a square that stands for what is in it, with how many on its corner; open one to see its
          devices spread under it, and a rack's front, unit by unit from U1 at the bottom, here. A stack (a display with its Apple TV and soundbar) is a
          square in its top device's icon and color, counting every device in it: open, its devices are the rows about the one open here, as a wall
          plate's jacks are. Click the square again to go up a level.</dd>` : ''}
        ${editor ? `</dl><h3>Editing</h3><dl>
        <dt>Edit</dt><dd>Turn on <b>Edit</b> (the pencil, top right) to place devices, draw rooms and record wiring. Moves, reshapes, routes and what
          you type here wait for <b>Save</b> (<kbd>${MOD}</kbd>+<kbd>S</kbd>). Placing, deleting, photos, ${cfg.deviceFiles ? 'files, ' : ''}a switch port's status and
          <b>Record port</b> are saved immediately.</dd>
        <dt>Undo</dt><dd><kbd>${MOD}</kbd>+<kbd>Z</kbd> undoes unsaved changes one at a time; hover over <b>Undo</b> to see the next one.
          Leaving with unsaved changes asks first.</dd>
        <dt>Move</dt><dd>Drag a device or a wall jack, or click <b>Move</b> in a device's panel and then where it should go. Near the map's edge the map
          moves along; let go off the map and it goes back. <kbd>Esc</kbd> cancels a drag.</dd>
        <dt>Snapping</dt><dd>A device or a wall jack dropped within a foot of another's line, across or up and down, snaps into line with the
          nearest one: in its room, or just across a wall. Hold <kbd>${ALT}</kbd> as you let go to turn off snapping.</dd>
        <dt>Stack</dt><dd>Drag a device onto another device's marker and hold it there a moment, until the marker is ringed: let go, and it goes under
          it, at the bottom of its stack. Let go sooner, or beside a marker, and it just moves there. A stack's top let go on a device takes its whole
          stack with it. Or, while placing something new (or while <b>Move</b> waits), click a device's marker, ringed as the pointer comes onto it.</dd>
        <dt>Order</dt><dd>A stack's devices are rows about the one open here: drag a row onto another, or onto the heading, to trade their places;
          onto the stack's square on the map to make it the top; or press <kbd>${ALT}</kbd>+<kbd>↑</kbd> or <kbd>${ALT}</kbd>+<kbd>↓</kbd> on a row. The first is
          the top, whose icon the stack's square takes. A row dragged onto open map is taken out there. In a rack's column, a device moves to the free
          units at that spot.</dd>
        <dt>Put in</dt><dd>Drag a device onto a rack, cart or shelf: its marker (ringed while it would take it), its column while it is open,
          its row in the panel, or the one open there (on a rack's front, an empty unit places it). Or click one while placing something new. In a
          device's panel, <b>In</b> changes what it is in or takes it out; in a rack, <b>Position</b> and <b>Height</b> place it. <b>Add a device
          here</b>, under a rack's front (a stack's last row: <b>Add a device</b>), makes one of the model picked; on a rack's front, click an empty unit to add one there.</dd>
        <dt>Take out</dt><dd>Drag a device off a column onto the map, or a band of a rack's front or a row of a list (by finger, press and hold it
          first). A band dragged onto an empty unit moves there. All of these wait for <b>Save</b>, as moves do, except adding, which is saved
          immediately.</dd>
        <dt>Rooms</dt><dd><b>Draw a room</b> (the second edit button) draws a rectangle by two corners or, chosen with the arrow beside it, any shape corner
          by corner; it keeps the last choice. Press it again, or <kbd>Esc</kbd>, to stop. With Edit on, a room you open is in hand: drag it to move it,
          a corner to reshape it, a wall's handle to slide that wall, the round handle to rotate it.</dd>
        <dt>Corners</dt><dd>On a room that is not an upright rectangle, click or drag the mark between two corners to add a corner, and right-click a
          corner (press and hold, by finger) to remove one.</dd>
        <dt>Shared walls</dt><dd>Corners and edges snap to neighboring rooms, and moving a shared wall moves the other rooms' side of it too. Hold <kbd>${ALT}</kbd> while dragging (even
          mid-drag) to turn off snapping and move only this room's side. <kbd>Esc</kbd> cancels a drag. A room shown red would overlap; released there, it goes back.</dd>
        <dt>Occupants</dt><dd>The people based in a room, in its panel: select a name, or type a new one to add that person (their other details are
          edited on the People page). Someone is based in one building: added to a room of another, they move to this one on Save, their rooms in
          the other let go, and the map says so.</dd>
        <dt>Photos</dt><dd>A room, device or wall jack can have a reference photo, added in its panel.</dd>
        <dt>Cameras</dt><dd>Turn on <b>Show a view cone on the map</b> in a camera's panel, then drag the handle at the end of the cone to aim it. Views stop at walls,
          except between hallways, entrances and rooms marked <b>Open area</b> (a kitchen's stations, a dining room). A view is faint until its camera is selected or pointed at. <b>Camera views</b> in Layers hides them all.</dd>
        <dt>Type</dt><dd>With Edit on, a device's icon at the head of its panel is its type: click it to choose another. Who it is assigned to is the box under its model.</dd>
        <dt>Wiring</dt><dd>Device → wall jack → patch panel port → switch port. Anything incomplete is listed under <b>Wiring traced</b>, in the floor's panel. Where the network enters
          the building (a modem, for example), set that device's connection to <b>Not networked</b>.</dd>
        <dt>Other cables</dt><dd>HDMI, phone, USB and other cables are added under <b>Other cables</b> in a device's panel, to another device or to a wall jack
          of that type (a jack's type is set in its own panel).</dd>
        <dt>Cable routes</dt><dd>Each cable has <b>Draw</b> (click corner by corner, then what it connects to), <b>Auto-route</b>, and <b>Erase</b> (the drawing
          only: the connection stays). Drag a square handle to move a stretch. Auto-route draws a typical route: out of the room, along the hallways, to the
          wiring closet (straight across within one room); redraw any that runs another way. <b>Auto-route … cables</b> in the floor's panel does it for every
          cable on the floor that has no route yet, traced or not. Routes wait for Save.</dd>`
          : cfg.deviceFiles === 'edit' ? `</dl><h3>Editing</h3><dl><dt>Files</dt><dd><b>Add files</b>, under <b>Files</b> in a device's panel, adds them for the device or its model, Edit on or not; with <b>Edit</b> on (the pencil, top right), each can be deleted. Each is added or deleted immediately.</dd>` : ''}</dl>`
    + (editor ? `<h3>A device's links</h3><dl>
      <dt><code>http</code> &nbsp;<code>https</code> &nbsp;<code>ssh</code></dt><dd>The device's own IP address, over that (also <code>telnet</code>, <code>sftp</code>, <code>ftp</code>,
        <code>smb</code>, <code>vnc</code>, <code>rdp</code>). The link follows the address when it changes. At another port: <code>https:8443</code>, <code>ssh:2222</code>.</dd>
      <dt><code>:8080</code> &nbsp;<code>/admin</code></dt><dd>A web page at a port, a path, or both, at that address: <code>:8443/ui</code>. A port ending in 443 opens over https.</dd>
      <dt>A whole address</dt><dd>A web page elsewhere: <code>printer.example.org</code>, <code>10.0.0.9:9090</code>, <code>https://console.example.org/site</code>.
        Any other kind as it is: <code>ssh://admin@10.0.0.9</code>, <code>smb://files/share</code>, <code>rtsp://10.0.0.7/live</code>, <code>mailto:it@example.org</code>.</dd>
      <dt>Anything else</dt><dd>Kept as text, to copy: <code>\\\\files\\share</code>, <code>ssh admin@10.0.0.5 -p 2222</code>.</dd>
      <dt>Opening and copying</dt><dd>A web page opens in a new tab; SSH, a share or mail opens in the program this computer has for it. Each link has a copy button.
        A password is never kept in a link.</dd>
      <dt>Several</dt><dd>One line per link, each named to tell them apart.</dd>
      <dt>None</dt><dd>A new device starts with its type's link (Settings → Types). Clear the line if the device has none.</dd></dl>` : '');
  // Everything the panel shows is put into it here, as the stack moves (stack.js, restack): what is the same layer
  // before and after keeps its place by changing size rather than by being swapped; what is new slides in under it.
  // top: what is shown is something else (not the same thing again), so the panel is read from its top: scrolled
  // there as the new content goes in, so that the stack moves from where things stood to where they now stand.
  // stack: html is the stack alone, drawn in place of the one there; what is under it stays as it is (showComing).
  function fill(html, { top = false, stack = false } = {}) {
    // The keyboard was on something in here, which is about to be gone: it goes back onto the same thing if that is
    // drawn again (a port's button, a route's), onto the heading a choice of the stack pressed is now, and otherwise
    // stays in the panel rather than falling back to the top of the page. (Help, in the foot, is drawn again with it.)
    const on = [panel, $('foot')].some((part) => part.contains(document.activeElement)) ? document.activeElement : null;
    const again = on && (on.closest('#help') ? '#help > summary' : on.matches('.layer.pick[data-layer], .head[data-layer]') ? `.head[data-layer="${CSS.escape(on.dataset.layer)}"], .layer.pick[data-layer="${CSS.escape(on.dataset.layer)}"]`
      : on.id ? `#${CSS.escape(on.id)}` : ['port', 'route'].map((k) => (k in on.dataset ? `[data-${k}="${CSS.escape(on.dataset[k])}"]` : '')).find(Boolean));
    const marked = panel.querySelector('.floors [aria-current]');
    const was = marked && { row: marked.closest('.floors').dataset.layer, floor: marked.dataset.floor };
    const heading = panel.querySelector('.head[data-layer]')?.dataset.layer;
    window.UI.restack(panel, () => {
      if (stack) panel.firstElementChild.outerHTML = html; else { panel.innerHTML = html; $('foot').innerHTML = helpBlock(mapHelp()); }
      if (top) panel.parentElement.scrollTop = 0;
      const to = on && ((again && (panel.querySelector(again) || $('foot').querySelector(again))) || panel);
      if (to?.matches('div.head')) to.tabIndex = -1;           // (a heading is not pressed, but can hold the keyboard; one that is pressed, a fold's, stays where Tab reaches it)
      to?.focus({ preventScroll: true });
      refit();
      told();                                   // (a form that was here, with what was typed into it, is gone)
    });
    tinted(heading);
    markMoves(was);
  }
  // Another building at the head of the panel, grown out of its row: the block it stands in with its floors takes the
  // heading's color as the heading does, so that the floors opening out under it are never of another color than it.
  function tinted(heading) {
    const place = panel.querySelector('.levels > .place');
    const head = place?.querySelector('.head[data-layer]');
    const taking = head && head.dataset.layer !== heading && head.getAnimations().find((a) => a.effect.getKeyframes().some((k) => k.backgroundColor));
    if (taking) place.animate(taking.effect.getKeyframes().map(({ offset, backgroundColor }) => ({ offset, backgroundColor })), taking.effect.getTiming());
  }
  // Another floor of the building shown: where its floors' row stands as it stood, the mark of the floor shown goes from
  // the one it was on to this one (each taking the other's look as it gives up its own, as a chosen tab's does), rather
  // than leaping there. (A movement the stack waits for, as for its own: showComing.)
  function markMoves(was) {
    const row = was && !calm.matches ? panel.querySelector(`.floors[data-layer="${CSS.escape(was.row)}"]`) : null;
    const [to, from] = [row?.querySelector('[aria-current]'), row?.querySelector(`[data-floor="${CSS.escape(was.floor)}"]`)];
    if (!to || !from || to === from) return;
    const look = (a) => { const s = getComputedStyle(a); return { backgroundColor: s.backgroundColor, boxShadow: s.boxShadow, color: s.color }; };
    const [chosen, plain] = [look(to), look(from)];
    const how = { duration: ms('--t-2'), easing: token('--ease') };
    to.animate([plain, chosen], how);
    from.animate([chosen, plain], how);
  }
  panel.addEventListener('input', (e) => { if (e.target.matches('.head input.title:not(.num)')) fitName(e.target); });       // (a name fits its box as it is typed, too)
  // ...and again when the panel has changed width under them: its edge dragged, the window resized, a phone turned round.
  function refit() { panel.querySelectorAll('.head h2, .head input.title:not(.num)').forEach((name) => fitName(name)); }
  let wide = 0;
  new ResizeObserver(([now]) => { const width = Math.round(now.contentRect.width); if (width !== wide) { wide = width; refit(); } }).observe(panel);
  // A small colored type badge, so lists of devices can be read at a glance (a holder's square, and a stack's top's, as on the map).
  const mini = (d) => {
    const here = floor.devices.find((x) => x.id === d.id) || d;
    const t = types.get(here.type) || {};
    return `<span class="minidev${HOLDERS.includes(t.role) || isTop(here) ? ' holder' : ''}" style="--tint:${safeColor(t.color, tone('of-device'))}">${iconSvg(t.icon)}</span>`;
  };
  const miniJack = (jacks) => `<span class="minidev jackmini ${jacks[0].state || ''}">${iconSvg(jackIcon(jacks.map((j) => j.cable)))}</span>`;       // one jack, or the jacks of a plate

  // The top of the panel says which building and floor this is, and is also where another is picked, as every page's
  // stack has a level's choices (stack.py): the buildings, the one open full size where it stands among the others,
  // which stand about it as small rows in their order; more than a few fold away behind it, which unfolds them under it
  // when pressed and folds them again when pressed again. There is always a building and a floor: a building chosen
  // opens on the floor last looked at there, else its first (lastIn), and its floors, where it has several, are a row
  // of their own in its heading, under its name (floorRow). Another floor pressed there is drawn with the stack standing
  // as it stood: only the mark moves, and the map. Each choice is fetched as the pointer or the keyboard comes onto it
  // (early).
  const { fold: FOLD, find: FIND } = cfg.stack;          // (stack.py's, as every page's stack has them)
  const buildingChoices = () => cfg.floors.filter((f, i) => cfg.floors.findIndex((x) => x.building_id === f.building_id) === i)        // each building, by the floor it opens on
    .map((f) => ({ key: `b${f.building_id}`, floor: lastIn(f.building_id), name: f.building, icon: 'building' }));
  const choiceRow = (c) => `<a class="layer pick" href="#" data-floor="${c.floor}" data-layer="${c.key}"><span class="tile-icon">${ui(c.icon)}</span><span class="grow"><b>${esc(c.name)}</b></span></a>`;
  // A building's floors, under its name in its heading, where it has more than one: one of a few side by side (the
  // design core's .viewswitch), each leading to its floor, the one shown marked as chosen; many go on onto another line.
  // A part of the stack of its own (data-layer), going with its building's heading: it opens out under the heading as
  // that comes, and closes up as it goes (stack.js), so that what stands under it moves rather than jumps. The
  // keyboard comes onto the row once, on the floor shown, and goes along it by the arrow keys (as along tabs, below).
  const floorRow = (here, list, id) => (list.length < 2 ? '' : `<div class="floors" data-layer="floors${here.building_id}" data-opens-out>
    <div class="viewswitch" role="group" aria-label="Floors of ${esc(here.building)}">${list.map((f) => `<a href="#" id="tofloor${f.id}" data-floor="${f.id}"${f.id === id ? ' aria-current="true"' : ' tabindex="-1"'}>${esc(f.name)}</a>`).join('')}</div></div>`);
  // One level of the stack, as _levels.html draws a page's: the choices, the one open as the heading where it stands
  // among them, or with the others folded away behind it, and under the heading what is part of it (under: its
  // floors). what: what they are. The heading and what is under it stand in one block of the heading's color (.place):
  // what is under it opens out and closes up over that color, and what closes up round it closes up round all of it,
  // not between the two (stack.js, by the block a part stands in). (Folded, the others are listed after what is under
  // the heading, not in the heading's fold, whose content is out of sight while it is shut, as the floors are not: the
  // fold opens and shuts them all the same, map.css, and its box to find one in behaves as a fold's own, below.)
  // (row: how a choice is drawn where the choices are not buildings: the floor's lists and their kinds, kindRow. A
  // choice with a color of its own, tint, heads the level in it.)
  function level(choices, key, what, under = '', row = choiceRow) {
    const chosen = choices.find((c) => c.key === key) || choices[0];
    const tint = chosen.tint ? ` style="--tint:${chosen.tint}"` : '';
    const title = `<div class="tile-icon${chosen.tint ? ' tinted' : ''}">${ui(chosen.icon)}</div><div class="grow"><h2>${esc(chosen.name)}</h2></div>`;
    if (choices.length > FOLD) {
      return `<div class="levels"><div class="place"${tint}><details class="folds"><summary class="head" data-layer="${chosen.key}"${tint} title="Show the other ${what}s">${title}<span class="chev">${ui('chevron')}</span></summary></details>${under}
        <div class="picks">${choices.length > FIND ? `<input type="search" class="pickfind" placeholder="Find a ${what}" aria-label="Find a ${what}" autocomplete="off">` : ''}${choices.filter((c) => c !== chosen).map(row).join('')}</div></div></div>`;
    }
    const at = choices.indexOf(chosen);
    const head = `<div class="head" data-layer="${chosen.key}"${tint}>${title}</div>`;
    return choices.length > 1 || under ? `<div class="levels">${choices.slice(0, at).map(row).join('')}<div class="place"${tint}>${head}${under}</div>${choices.slice(at + 1).map(row).join('')}</div>` : head;
  }
  function placeHead(id = floor.id) {
    const { here, floorsHere } = whereNow(id);
    return level(buildingChoices(), `b${here.building_id}`, 'building', floorRow(here, floorsHere, id));
  }
  // A floor chosen that is slow to come: the panel does not wait for it. Its stack moves to the floor, and what is under
  // the stack stays as it was, to be brought up to date in its place once the floor has come and the stack has done
  // moving (showFloorSummary). Over a floor's summary whose stack stands still only (not one still moving: restack).
  // Resolves once its stack has done moving; false where it did not move.
  function showComing(id) {
    const moving = () => panel.getAnimations({ subtree: true }).filter((a) => !(a instanceof CSSTransition || a instanceof CSSAnimation));
    if (!panel.querySelector(':scope > .tiles') || moving().length) return false;
    fill(placeHead(id), { stack: true });
    reopen = () => fill(placeHead(id), { stack: true });         // (drawn again, Edit switched meanwhile, it is still the floor coming)
    return Promise.all(moving().map((a) => a.finished.catch(() => {})));
  }
  // The buildings folded away behind the heading (level), unfolded: their box to find one in is emptied and has the
  // keyboard, and Esc there folds them again, the keyboard back on the heading, as ui.js has it in a fold of its own.
  panel.addEventListener('toggle', (e) => {
    const find = e.target.matches?.('.place > details.folds[open]') && e.target.parentElement.querySelector(':scope > .picks > .pickfind');
    if (find) { find.value = ''; find.dispatchEvent(new Event('input', { bubbles: true })); find.focus(); }
  }, true);
  panel.addEventListener('keydown', (e) => {
    const fold = e.key === 'Escape' && e.target.matches?.('.place > .picks > .pickfind') && e.target.closest('.place').querySelector(':scope > details.folds');
    if (!fold) return;
    e.stopPropagation();
    fold.open = false;
    fold.querySelector('summary').focus();
  });
  // A building's floors from the keyboard, as a row of tabs: one stop of Tab (the floor shown, or the one the keyboard
  // was last on there), the arrow keys along it (round its ends), Home and End to its first and its last; Enter or the
  // space bar opens the floor the keyboard is on (each fetched as the keyboard comes onto it: early).
  panel.addEventListener('keydown', (e) => {
    const on = e.target.closest?.('.floors a[data-floor]');
    if (!on || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === ' ') { e.preventDefault(); on.click(); return; }
    const step = { ArrowLeft: -1, ArrowRight: 1, Home: 'first', End: 'last' }[e.key];
    if (!step) return;
    e.preventDefault();
    const all = [...on.parentElement.querySelectorAll('a[data-floor]')];
    const to = step === 'first' ? all[0] : step === 'last' ? all.at(-1) : all[(all.indexOf(on) + step + all.length) % all.length];
    all.forEach((a) => { a.tabIndex = a === to ? 0 : -1; });
    to.focus();
  });
  // Everything in the panel that leads somewhere on the map is answered here, however the panel was drawn: links
  // to a device, a jack, a room, another floor or building, and back to the floor.
  panel.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-device], a[data-jack], a[data-room], a[data-home], a[data-floor]');
    const button = e.target.closest('button[data-allports], button[data-port]');
    if (a) {
      e.preventDefault();
      const at = a.dataset;
      if (at.device && 'stack' in at) guard(() => showDevice(Number(at.device)));          // (another of its stack: the map is where it was)
      else if (at.device) goToDevice(Number(at.device), Number(at.floor || floor.id));
      else if ('plate' in at) guard(() => showJack(Number(at.jack)));          // (another of its plate: the map is where it was)
      else if (at.jack) goToJack(Number(at.jack), Number(at.floor || floor.id));
      else if (at.room) goToRoom(Number(at.room), floor.id);
      else if ('home' in at) guard(showFloorSummary);
      else if (Number(at.floor) === floor.id) guard(showFloorSummary);         // (the floor shown, pressed in its building's row: its summary)
      else guardAll(() => { const id = Number(at.floor); const ahead = early.get(id); early.delete(id); loadFloor(id, null, ahead || null); });
    } else if (button && 'allports' in button.dataset) {        // port tables: all of them, or only those in use
      allPorts = !allPorts;
      store.set('allPorts', allPorts);
      panel.querySelectorAll('table.ports').forEach((t) => t.classList.toggle('brief', !allPorts));
      panel.querySelectorAll('button[data-allports]').forEach((b) => { b.textContent = allPortsLabel(b.dataset.allports); });
    } else if (button) {                                         // a switch port's state: unknown, enabled, disabled, round again
      guard(async () => {
        await call('PATCH', `/api/ports/${button.dataset.port}/`, { enabled: { unknown: true, enabled: false, disabled: null }[button.dataset.state] });
        reopen();
      });
    }
  });
  // What a held device is in, and where in its rack, changed in its panel (heldFact); and a holder's last row,
  // where a model picked is made in it (holdsHtml).
  panel.addEventListener('change', (e) => {
    const box = e.target.closest('[data-putin], [data-slot], [data-units], [data-addheld]');
    if (!box || !floor) return;
    if ('addheld' in box.dataset) {
      const h = floor.devices.find((x) => x.id === Number(box.dataset.addheld));
      const model = box.value.trim();
      const picked = Number(box.dataset.picked) || null;          // (the model picked, by its number; none for a name used as typed)
      const t = typeOfKind(box.dataset.kind) || floor.types.find((x) => x.name === 'Other') || floor.types[0];
      box.value = '';
      delete box.dataset.picked;
      if (h && model && t) {
        // (At a unit of a rack: made there, unless the map has changes not saved yet, which may be what freed that
        // unit, as the server does not have it yet. It is then made in the rack and put at that unit in the same
        // step, as the map has the rack: shown there at once, and saved there with the rest.)
        const at = box.dataset.at ? Number(box.dataset.at) : null;
        const later = Boolean(at) && changedIn(unsaved());
        guard(() => tracked(`adding ${model} to ${h.name}`, async () => {
          const made = await call('POST', '/api/devices/', { floor: floor.id, type: t.id, x: h.x, y: h.y, holder: h.id, model, model_id: picked, name: '', ...(at && !later ? { slot: at } : {}) });
          await refresh();
          if (later) await tryOn({ device: made.id, slot: at });
          if (!holds(h)) await atTheBottom(made.id, h);
          showWhatHid([made.id], true);
          showDevice(h.id);
        }).catch(() => {}));
      }
      return;
    }
    const form = box.closest('form[data-of]');
    const d = floor.devices.find((x) => form && `d${x.id}` === form.dataset.of);
    if (!d) return;
    if ('putin' in box.dataset) { putIn(d, floor.devices.find((x) => x.id === Number(box.value)) || null); return; }
    const number = (input) => (input?.value ? Number(input.value) : null);
    tracked(`placing ${d.name} in its rack`, async () => {
      if (await tryOn({ device: d.id, slot: number(form.querySelector('[data-slot]')), units: number(form.querySelector('[data-units]')) })) showAgain(d.id);
    });
  });
  // A band of a rack's front, or a row of what a holder holds or a stack is (under that holder's or top's own heading),
  // is carried wherever it is dragged: onto an empty unit, up or down a stack, out onto the map, onto another holder
  // (see takeUp).
  panel.addEventListener('pointerdown', (e) => {
    const el = e.target.closest?.('.rack .band[data-device], .levels a.layer[data-device]');
    const d = el && floor?.devices.find((x) => x.id === Number(el.dataset.device));
    const open = el?.closest('form[data-of]')?.dataset.of;
    if (d && ('stack' in el.dataset || `d${d.holder}` === open)) takeUp(e, { device: d, from: 'panel', el });
  });
  // ...or, from the keyboard, a row of a stack moved up or down it with Alt+↑ or Alt+↓ (Option on a Mac), as a
  // drag would (to the top: the top). The keyboard stays on its row.
  panel.addEventListener('keydown', (e) => {
    if (!editing || !e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !['ArrowUp', 'ArrowDown'].includes(e.key)) return;
    const row = e.target.closest?.('.levels a.layer[data-stack]');
    const d = row && floor?.devices.find((x) => x.id === Number(row.dataset.device));
    const top = stackTop(d);
    if (!top) return;
    e.preventDefault();
    const now = inOrder(top);
    const from = now.indexOf(d);
    const at = from + (e.key === 'ArrowUp' ? -1 : 1);
    if (from < 0 || at < 0 || at >= now.length) return;
    const order = now.filter((x) => x !== d);
    order.splice(at, 0, d);
    tracked(`moving ${d.name} in the stack`, async () => {
      if (!await tryOn({ stack: top.id, order: order.map((x) => x.id) })) return;
      const open = panel.querySelector('form[data-of]');
      const shown = Number(open?.dataset.of?.slice(1)) || order[0].id;          // (the panel stays on what it showed)
      if (!open || !panelHolds(open)) await showDevice(floor.devices.some((x) => x.id === shown) ? shown : order[0].id); else panelFollows(false);
      panel.querySelector(`.levels a.layer[data-device="${d.id}"]`)?.focus();
    });
  });
  // (A band and a row are links: the browser would drag one as a link, its own way.)
  panel.addEventListener('dragstart', (e) => { if (e.target.closest?.('.rack .band, .levels a.layer')) e.preventDefault(); });
  // Another building or floor, its choice under the pointer (or the keyboard), is asked for at once: pressed, it is
  // drawn as soon as it is pressed, not a moment after. (Kept a little while only: it would go stale.)
  const early = new Map();
  const STALE = 15000;              // (how long one asked for early is kept, ms)
  const fetchEarly = (e) => {
    const id = Number(e.target.closest?.('a[data-floor]')?.dataset.floor);
    if (!id || id === floor?.id || early.has(id)) return;
    early.set(id, call('GET', `/api/floors/${id}/`, undefined, { quiet: true }).catch(() => null));
    setTimeout(() => early.delete(id), STALE);
  };
  panel.addEventListener('pointerover', fetchEarly);
  panel.addEventListener('focusin', fetchEarly);
  function showFloorSummary() {
    opening();
    reopen = () => showFloorSummary();
    choose(null);
    const cabled = floor.devices.filter(needsCable);
    const todo = cabled.filter((d) => !d.traced);
    const uncabled = cabled.filter((d) => !d.route.length && !isGear(d)).length          // what Auto-route would draw: see autoroute.missing
      + floor.jacks.filter((j) => mates(j)[0] === j && !j.route.length && (wire(j).toPanel || j.panel)).length
      + floor.cables.filter((c) => !c.route.length && c.from && c.far).length;
    const gear = floor.devices.filter((d) => (isGear(d) && !held(d)) || roleOf(d) === 'rack');        // (a rack stands for the gear in it, a level down)
    const done = cabled.length - todo.length;
    // (Rooms are the building's: the lawns, walks and lots around it are its grounds, and not counted. Devices are
    // all of the floor's unless Layers leaves some off, what is in a rack, a cart or a shelf along with it, and then the
    // tile says that it counts those shown.)
    const indoors = floor.rooms.filter((r) => !outdoor(r)).length;
    const inSight = (d) => { const h = holderOf(d); return !h || ((!holds(h) || deviceShown(h)) && inSight(h)); };
    const shown = floor.devices.filter((d) => deviceShown(d) && inSight(d)).length;
    // Each count opens what it counts, a level down (showList): the rooms by their types, the devices by theirs, the
    // wall plates among them. One that counts nothing there is to list is a figure only. The wiring's count opens the
    // devices still to trace (showKind) while there are any.
    came = null;
    const tile = (list, n, said) => (kindsOf(list).length ? `<button type="button" data-listed="${list}" title="List the ${LISTS[list].name.toLowerCase()}"><b>${n}</b><span>${said}</span></button>` : `<div><b>${n}</b><span>${said}</span></div>`);
    const traced = `<div><span>Wiring traced</span> <b>${done} of ${cabled.length}</b></div><div class="bar"><i style="--part:${cabled.length ? Math.round((done / cabled.length) * 100) : 0}%"></i></div>`;
    fill(`${placeHead()}
      <div class="tiles">${tile('rooms', indoors, `room${indoors === 1 ? '' : 's'}`)}
        ${floor.types.length ? tile('devices', shown, `device${shown === 1 ? '' : 's'}${shown < floor.devices.length ? ' shown' : ''}`) : ''}</div>
      ${!cabled.length || !editor ? '' : todo.length ? `<a href="#" class="progress" data-listed="k-untraced" data-layer="k-untraced" title="List the devices not traced yet">${traced}</a>` : `<div class="progress full">${traced}</div>`}
      ${editing && uncabled ? `<p><button type="button" id="autoall">${ui('wand')} Auto-route ${howMany(uncabled, 'cable')}</button></p>
        <p class="hint">A typical route for each cable not drawn yet.</p>` : ''}
      <p class="hint" id="autodone"></p>
      ${gear.length ? `<h3>Network equipment <em>${gear.length}</em></h3>${deviceLinks(byName(gear), 'Network equipment')}` : ''}
      <p class="hint">${floor.rooms.length ? `Select a room${!wiring ? (floor.types.length ? ' or device' : '') : ', device or cable'} on the map to see its details.`
    : editor ? `Nothing has been drawn on this floor yet. ${editing ? 'Use' : 'With Edit on (the pencil, top right), use'} Draw a room, the second edit button, to add the first room.` : 'Nothing has been drawn on this floor yet.'}</p>`);
    $('autoall')?.addEventListener('click', async (e) => {
      e.currentTarget.disabled = true;           // (the button itself, wherever on it the click landed)
      const here = floor;
      const drew = await autoRoute({});
      if (floor !== here) return;                // (another floor is on the map now: nothing was drawn here)
      showFloorSummary();
      $('autodone').textContent = `Drew ${howMany(drew.drawn, 'cable')}.`
        + (drew.guessed ? ` ${drew.guessed} routed to the nearest patch panel because no connection is recorded.` : '')
        + (drew.skipped ? ` ${drew.skipped} could not be routed.` : '') + (hiddenCables.has('network') ? ' Turn on Network under Cables in Layers to see them together.' : '');
    });
  }

  // Ask the server for ceiling routes: one device, one jack (its whole plate), one cable, or everything without a
  // route. Like any change on the map they are shown at once and saved with Save.
  const autoRoute = (what) => tracked('drawing cables automatically', async () => {
    const drew = await tryOn({ autoroute: what }) || { drawn: 0, skipped: 0, guessed: 0, refused: true };
    if (!drew.drawn && !drew.refused) {
      window.tell(drew.skipped ? 'No route could be drawn. What it connects to is on another floor or cannot be reached from here, or this floor has no patch panel or switch to route to.'
        : 'Nothing on this floor is waiting for a cable.', 'No cable drawn');
    }
    return drew;
  });

  function showCables(list) {
    opening();
    reopen = () => showFloorSummary();
    choose(null, list.map((o) => o.key));
    fill(`${trail(null)}<div class="head" data-layer="cables"><div class="tile-icon">${ui('plug')}</div><div class="grow"><h2>${list.length} cables run here</h2>
      <p class="sub">Select a cable to trace it.</p></div></div><div class="levels" role="group" aria-label="Cables">${list.map((o) => (o.kind === 'j'
    ? `<a class="layer pick" href="#" data-jack="${o.id}" data-layer="j${o.id}">${miniJack(mates(o))}<span class="grow"><b>${esc(ownerName(o))}</b></span></a>`
    : o.kind === 'c' ? `<a class="layer pick" href="#" data-device="${o.device}">${wireSample(wire(o), true)}<span class="grow"><b>${esc(ownerName(o))}</b></span></a>`
      : deviceRow(o))).join('')}</div>`);
  }

  // Devices as rows of the stack, a level down from what is open, as every page lists what is a level down
  // (_rows.html): each opens its device, which grows out of its row. A rack, a cart or a shelf says how many it holds,
  // if any, a stack how many it is; what is in one is listed in it, a level further down.
  // (sub: what is said after its name, small: the room it is in, where the list is of a whole floor.)
  const deviceRow = (d, sub = '') => {
    const t = types.get((floor.devices.find((x) => x.id === d.id) || d).type) || {};
    const here = floor.devices.find((x) => x.id === d.id);
    const n = here ? countOf(here) : 0;
    return `<a class="layer pick" href="#" data-device="${d.id}" ${d.floor ? `data-floor="${d.floor}"` : ''} data-layer="d${d.id}" style="--tint:${safeColor(t.color, tone('of-device'))}">
      <span class="tile-icon tinted">${ui(t.icon || 'other')}</span><span class="grow"><b>${esc(d.name)}</b>${sub ? ` <small>${esc(sub)}</small>` : ''}</span>${n ? `<span class="n" title="${holds(here) ? `${howMany(n, 'device')} in it` : `A stack of ${n}`}">${n}<span class="sr"> ${holds(here) ? 'in it' : 'stacked'}</span></span>` : ''}</a>`;
  };
  function deviceLinks(list, said = 'Devices') {
    if (!list.length) return '<p class="hint">No devices.</p>';
    return `<div class="levels" role="group" aria-label="${esc(said)}">${list.map((d) => deviceRow(d)).join('')}</div>`;
  }

  // ---------- what the floor holds, listed ----------
  // The summary's counts each open what they count, a level down: Rooms, by their types (the building's, then the
  // grounds'), and Devices, by theirs, the wall plates one kind more among them. A kind opens the list of what there is
  // of it on this floor, by name, and the map shows where they are (pulse: twice, and nothing moves). Each row opens
  // its room, device or plate as any row does, and what was opened from a list keeps the list's line over it (trail,
  // came), so that the next of them is two presses away. An editor's count of the wiring opens the devices still to
  // trace in the same way. Each is a level of the stack as a building is: its choices about its heading, or folded
  // away behind it (level).
  const LISTS = { rooms: { name: 'Rooms', icon: 'door', what: 'room type' }, devices: { name: 'Devices', icon: 'shapes', what: 'device type' } };
  const sortedBy = (list, said) => list.slice().sort((m, n) => said(m).localeCompare(said(n), undefined, { numeric: true }));
  const labelOf = (roomId) => floor.rooms.find((r) => r.id === roomId)?.label || '';
  const plateName = (group) => (group.length > 1 ? `Jacks ${byName(group).map((j) => j.label).join(' · ')}` : jackName(group[0]));
  // The kinds of a list that have anything on this floor: [{ key, list, name, icon, tint, grounds, things, row, keys, marks }].
  const kindsOf = (list) => (list === 'rooms' ? [...KINDS.values()].map((k) => ({
    key: `k-r${k.key}`, list, name: k.name, icon: 'door', tint: k.color, grounds: k.role === 'outdoor', things: sortedBy(floor.rooms.filter((r) => kindOf(r) === k.key), (r) => r.label || ''),
    row: (r) => {
      const who = (r.occupants || []).map((o) => o.name);
      return `<a class="layer pick" href="#" data-room="${r.id}" data-layer="r${r.id}" style="--tint:${k.color}"><span class="tile-icon tinted">${ui('door')}</span><span class="grow"><b>${esc(r.label || 'Room')}</b>${
        who.length ? ` <small>${esc(who.slice(0, 2).join(', '))}${who.length > 2 ? ` +${who.length - 2}` : ''}</small>` : ''}</span></a>`;
    },
    keys: (r) => [`r${r.id}`], marks: (r) => (roomShown(r) ? [ring(r.points)] : []) }))
    : list === 'devices' ? [...floor.types.map((t) => ({
      key: `k-t${t.id}`, list, name: t.name, icon: t.icon || 'other', tint: safeColor(t.color, tone('of-device')), things: byName(floor.devices.filter((d) => d.type === t.id)),
      row: (d) => deviceRow(d, labelOf(d.room)), keys: (d) => [d.key], marks: (d) => (deviceShown(d) ? [spot(d)] : []) })),
    ...(editor ? [{
      key: 'k-plates', list, name: 'Wall plates', icon: 'jack', things: sortedBy(plates(), plateName),
      row: (group) => `<a class="layer pick" href="#" data-jack="${group[0].id}" data-layer="j${group[0].id}">${miniJack(group)}<span class="grow"><b>${esc(plateName(group))}</b>${
        labelOf(group[0].room) ? ` <small>${esc(labelOf(group[0].room))}</small>` : ''}</span></a>`,
      keys: (group) => group.map((j) => j.key), marks: (group) => [spot(group[0])] }] : [])]
      : !editor ? [] : [{
        key: 'k-untraced', list: '', name: 'Untraced', icon: 'plug', things: byName(floor.devices.filter((d) => needsCable(d) && !d.traced)),
        row: (d) => deviceRow(d, labelOf(d.room)), keys: (d) => [d.key], marks: (d) => (deviceShown(d) ? [spot(d)] : []) }]).filter((k) => k.things.length);
  const kindRow = (c) => `<a class="layer pick" href="#" data-listed="${c.key}" data-layer="${c.key}"${c.tint ? ` style="--tint:${c.tint}"` : ''}>
    <span class="tile-icon${c.tint ? ' tinted' : ''}">${ui(c.icon)}</span><span class="grow"><b>${esc(c.name)}</b></span>${c.n === undefined ? '' : `<span class="n">${c.n}</span>`}</a>`;
  const asChoice = (k) => ({ key: k.key, name: k.name, icon: k.icon, tint: k.tint, n: k.things.length });
  // The list something was opened from, as the trail keeps it (came): its line, and what is of it now, by key.
  const cameFrom = (kind) => ({ key: kind.key, list: kind.list, name: kind.name, of: kind.list ? LISTS[kind.list].name : '', icon: kind.icon, tint: kind.tint, keys: new Set(kind.things.flatMap(kind.keys)) });
  const rowsOf = (title, rows, find) => (!rows.length ? '' : `<h3>${esc(title)} <em>${rows.length}</em></h3><div class="levels" role="group" aria-label="${esc(title)}">${
    rows.length > FIND ? `<input type="search" class="pickfind" placeholder="${esc(find)}" aria-label="${esc(find)}" autocomplete="off">` : ''}${rows.join('')}</div>`);
  // Rooms, or Devices: the other of the two beside its heading, and its kinds as rows that lead down, each with how many.
  function showList(list, again = false) {
    const kinds = LISTS[list] ? kindsOf(list) : [];
    if (!kinds.length) { showFloorSummary(); return; }           // (nothing of it is left to list)
    opening();
    reopen = () => showList(list, true);
    choose(null);
    came = null;
    const both = Object.keys(LISTS).filter((key) => kindsOf(key).length).map((key) => ({ key, ...LISTS[key] }));
    const [inside, outside] = [kinds.filter((k) => !k.grounds), kinds.filter((k) => k.grounds)];
    fill(`${trail(null)}${level(both, list, 'list', '', kindRow)}
      ${rowsOf(list === 'rooms' ? 'Room types' : 'Device types', inside.map((k) => kindRow(asChoice(k))), `Find a ${LISTS[list].what}`)}
      ${rowsOf('Grounds', outside.map((k) => kindRow(asChoice(k))), 'Find a type')}`, { top: !again });
  }
  // One kind of them: the others of its list about its heading (level), and under it everything of that kind here.
  function showKind(key, again = false) {
    const kind = [...kindsOf('rooms'), ...kindsOf('devices'), ...kindsOf('')].find((k) => k.key === key);
    if (!kind) { showFloorSummary(); return; }           // (the last of them is gone, or the floor is another)
    opening();
    reopen = () => showKind(key, true);
    choose(null);
    came = null;
    const [title, find] = key === 'k-plates' ? ['Plates', 'Find a plate'] : kind.list === 'rooms' ? ['Rooms', 'Find a room'] : ['Devices', 'Find a device'];
    fill(`${trail(null, null, '', kind.list ? layer(kind.list, `data-listed="${kind.list}"`, LISTS[kind.list].icon, LISTS[kind.list].name) : '')}${
      level(kind.list ? kindsOf(kind.list).map(asChoice) : [asChoice(kind)], key, kind.list ? LISTS[kind.list].what : '', '', kindRow)}
      ${rowsOf(title, kind.things.map(kind.row), find)}`, { top: !again });
    came = cameFrom(kind);
    if (!again) pulse(kind.things.flatMap(kind.marks));
  }
  // (data-listed: a list's key, or a kind's. A name of its own: data-kind is a photo box's and a picked model's.)
  panel.addEventListener('click', (e) => {
    const at = e.target.closest('a[data-listed], button[data-listed]');
    if (!at) return;
    e.preventDefault();
    const key = at.dataset.listed;
    guard(() => (LISTS[key] ? showList(key) : showKind(key)));
  });

  const leaving = (floorId) => (floorId !== floor.id ? guardAll : guard);        // (another floor: the question is about everything not saved on this one)
  const goToDevice = (id, floorId) => leaving(floorId)(() => { if (floorId !== floor.id) loadFloor(floorId, id); else focus(id); });

  // (now: at once, as on a floor just opened; see goTo.)
  const goToJack = (id, floorId, now = false) => leaving(floorId)(async () => {
    const fresh = floorId !== floor.id;
    if (fresh && !await loadFloor(floorId, null, null, false)) return;
    const j = floor.jacks.find((x) => x.id === id);
    bringOut(j);
    if (j) goTo([j.y, j.x], fresh || now);
    showJack(id);
  });

  const goToRoom = (id, floorId, now = false) => leaving(floorId)(async () => {
    const fresh = floorId !== floor.id;
    if (fresh && !await loadFloor(floorId, null, null, false)) return;
    bringOut(floor.rooms.find((r) => r.id === id), true);
    const layer = roomLayers.get(id);
    ready();
    if (layer) map.fitBounds(roomView(layer).around, fresh || now ? { ...roomView(layer).fit, animate: false } : moved(roomView(layer).fit));
    showRoom(id);
  });

  const roomSize = (room) => { const [w, h] = size(room.points); return `${grouped(w)} × ${grouped(h)} ft, ${grouped(Math.round(area(room.points)))} sq ft`; };

  // ---------- a room ----------
  // Who this login may put in a room: not someone based in a building it is not shown, whom it may not move (elsewhere).
  const placeable = () => (floor.people || []).filter((p) => !p.elsewhere);
  // The same layout looking and editing: the occupants come first, then notes, what is in it, and its size as small print.
  function roomHtml(room, devicesHere, jacksHere) {
    const kindName = (KINDS.get(room.kind) || {}).name || '';
    const tint = (KINDS.get(kindOf(room)) || {}).color || 'var(--of-nothing)';
    const rect = rectOf(room.points);
    const ways = sideways() ? ['top to bottom', 'left to right'] : ['left to right', 'top to bottom'];       // which way its width and its depth lie on the screen, as the map is turned
    const platesHere = plates().filter((group) => group[0].room === room.id);
    const head = `<div class="head" data-layer="r${room.id}" style="--tint:${tint}"><div class="tile-icon tinted">${ui('door')}</div><div class="grow">${editing
      ? `<div class="titlerow"><input type="text" class="title num" name="number" value="${esc(room.number)}" placeholder="No." aria-label="Room number">
          <input type="text" class="title" name="name" value="${esc(room.name)}" placeholder="Room name" aria-label="Room name"></div>`
      : `<h2>${esc(room.label || 'Room')}</h2>`}<p class="sub">${editing ? `<select name="kind" class="inline" aria-label="Type">${options([...KINDS.values()].map((kind) => [kind.key, kind.name]), kindOf(room))}</select>`
        : `${esc(kindName) || 'Room'}${room.open && !roleOfRoom(room) ? ' · open area' : ''}`}</p></div></div>`;
    const who = editing ? `<div class="facts"><div class="fact"><span>${ui('user')} Occupants</span>
          <div id="who" class="wholist">${room.occupants.map((o) => whoRow(`id:${o.id}`, o.name, o.note, o.initials)).join('')}</div>
          <input type="text" id="whoadd" list="everyone" autocomplete="off" placeholder="Add a person" aria-label="Add a person to this room">
          ${datalist('everyone', placeable().map((p) => p.label || p.name))}
          <div class="via">Select a name, or type a new one.</div></div></div>`
      : room.occupants.length ? `<div class="facts"><div class="fact"><span>${ui('user')} Occupants</span>
          ${room.occupants.map((o) => `<div class="person"><span class="avatar">${o.photo ? `<img src="${esc(o.photo)}" alt="">` : esc(o.initials)}</span>
            <div><b>${personLink(o.id, o.name)}</b>${o.note ? ` <em>${esc(o.note)}</em>` : ''}
            ${o.email ? `<a class="mail" href="mailto:${encodeURIComponent(o.email).replace('%40', '@')}">${esc(o.email)}</a>` : ''}
            ${o.phone ? `<a class="mail" href="tel:${esc(o.phone.replace(/[^\d+]/g, ''))}">${esc(o.phone)}</a>` : ''}</div></div>`).join('')}
          ${cfg.seesPeople ? `<div class="via"><a class="goto" href="/people/">All people ${ui('arrow')}</a></div>` : ''}</div></div>` : '';
    const sizeLine = editing ? `<div class="smallprint sizeedit"><span>Size</span>${rect
      ? `<input name="width" type="number" step="any" min="0.1" value="${rect.w}" aria-label="Width in feet, ${ways[0]}" title="Width, ${ways[0]}"> ×
          <input name="depth" type="number" step="any" min="0.1" value="${rect.h}" aria-label="Depth in feet, ${ways[1]}" title="Depth, ${ways[1]}"> ft`
      : '<span>Drag its corners on the map</span>'}
          <label class="check"><input type="checkbox" name="measured" ${room.measured ? 'checked' : ''}> Measured</label></div>`
      : `<p class="smallprint">${roomSize(room)} · ${room.measured ? 'measured' : 'not measured'}</p>`;
    const body = `${head}${photoBox('rooms', room)}${who}
      <div class="lines">
        ${editing ? `<label class="line" id="openline" title="No walls where it meets a hallway, an entrance or another open area: camera views cross there. Its other sides stay walls."><span>Open area</span><span class="v pick"><input type="checkbox" name="open" ${room.open ? 'checked' : ''}><span>Open to hallways</span></span></label>` : ''}
        ${details ? line('Notes', 'notes', room.notes, { notes: true }) : ''}
      </div>
      ${floor.types.length ? `<h3>Devices here <em>${devicesHere.filter((d) => !held(d)).length}</em></h3>${deviceLinks(byName(devicesHere.filter((d) => !held(d))), 'Devices here')}` : ''}
      ${platesHere.length ? `<h3>Wall jacks <em>${jacksHere.length}</em></h3><div class="levels" role="group" aria-label="Wall jacks">${platesHere.map((group) =>
    `<a class="layer pick" href="#" data-jack="${group[0].id}" data-layer="j${group[0].id}">${miniJack(group)}<span class="grow"><b>${
      esc(group.length > 1 ? `Jacks ${byName(group).map((j) => j.label).join(' · ')}` : jackName(group[0]))}</b></span></a>`).join('')}</div>` : ''}
      ${sizeLine}`;
    return trail(null, null, `r${room.id}`) + (editing ? `<form id="roomform" data-of="r${room.id}">${body}${
      saveBar(`<button type="button" id="delroom" class="danger">${ui('trash')} Delete</button>`)}</form>` : body);
  }

  // A room reshaped on the map while its form is open, with something typed in it: the form's size boxes are
  // brought up to the outline as it now is (as what they start from, so they do not count as typed in).
  function syncRoomSize() {
    const form = $('roomform');
    const room = form && floor.rooms.find((r) => r.id === Number(form.dataset.of.slice(1)));
    const rect = room && rectOf(room.points);
    if (!rect || !form.width) return;
    if (Number(form.width.defaultValue) === rect.w && Number(form.depth.defaultValue) === rect.h) return;         // its outline is as it was (something else moved): what is typed there stays
    [[form.width, rect.w], [form.depth, rect.h]].forEach(([box, feet]) => { box.value = box.defaultValue = feet; });
  }

  // What the room form says, as the server wants it. Null when the save should not go ahead.
  function roomAnswers(form, room) {
    const data = formData(form);
    const rect = rectOf(room.points);
    data.measured = form.measured.checked;
    data.open = form.open.checked;
    // Occupants: someone already known by their id, someone new by the name typed.
    data.occupants = [...form.querySelectorAll('[name=who]')].map((i) => (i.value.startsWith('id:') ? { id: Number(i.value.slice(3)) } : i.value.slice(4)));
    delete data.who;
    // Its size is sent only when its boxes were changed: it may have been reshaped on the map since the form was opened.
    if (rect && form.width && (form.width.value !== form.width.defaultValue || form.depth.value !== form.depth.defaultValue)) {
      const w = round(parseFloat(data.width)); const h = round(parseFloat(data.depth));
      if (!(w > 0 && h > 0)) { window.tell('Width and depth must be greater than zero.', 'Not saved'); return null; }
      if (w !== rect.w || h !== rect.h) {         // it keeps its top left corner and grows or shrinks from there
        const top = rect.y + rect.h;
        data.points = [[rect.x, round(top - h)], [round(rect.x + w), round(top - h)], [round(rect.x + w), top], [rect.x, top]];
      }
    }
    delete data.width; delete data.depth;
    return data;
  }

  function wireRoomForm(room) {
    const { id } = room;
    const form = $('roomform');
    watchChanges(form);
    // (A hallway, an entrance and ground outdoors are open by what they are: the box is for rooms.)
    const showOpen = () => { $('openline').hidden = Boolean((KINDS.get(form.kind.value) || {}).role); };
    form.kind.addEventListener('change', showOpen);
    showOpen();
    const first = roomAnswers(form, room);
    // Occupants: people are picked from those already known; only a name nobody has makes a new person.
    const changed = () => { form.dispatchEvent(new Event('input', { bubbles: true })); form.held(); };
    $('who').addEventListener('click', (e) => {
      const row = e.target.closest('[data-remove]')?.closest('.whorow');
      if (!row) return;
      const after = row.nextElementSibling;
      row.remove();
      changed();
      typedStep(form, 'taking someone out of the room', () => { $('who').insertBefore(row, after?.isConnected ? after : null); changed(); lightUp([row]); });
    });
    const addWho = () => {
      const typed = $('whoadd').value.trim();
      if (!typed) return;
      // (Two people of one name are offered with what tells them apart, their role: the name alone is a question.)
      const same = placeable().filter((p) => p.name.toLowerCase() === typed.toLowerCase());
      const known = placeable().find((p) => (p.label || p.name).toLowerCase() === typed.toLowerCase()) || (same.length === 1 ? same[0] : null);
      if (!known && same.length > 1) { window.tell(`${same.length} people are called ${typed}. Select the one you mean from the list.`, 'Which one?'); return; }
      const value = known ? `id:${known.id}` : `new:${typed}`;
      if (![...$('who').querySelectorAll('[name=who]')].some((i) => i.value.toLowerCase() === value.toLowerCase())) {
        $('who').insertAdjacentHTML('beforeend', whoRow(value, known ? known.label || known.name : typed.split(' - ')[0], known ? '' : 'new person'));
        const row = $('who').lastElementChild;
        typedStep(form, 'adding someone to the room', () => { row.remove(); changed(); });
      }
      $('whoadd').value = '';
      changed();
    };
    $('whoadd').addEventListener('change', addWho);
    $('whoadd').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); addWho(); } });
    // What Save sends for it (see saveEverything): what the form now says that it did not say when it was opened.
    form.answers = async () => {
      addWho();                                  // a name typed and not yet entered counts
      const data = roomAnswers(form, room);
      return data && { kind: 'rooms', id, data: changedOnly(data, first) };
    };
    form.saved = () => store.set('roomKind', form.kind.value);         // (the next room drawn starts as this type)
    form.addEventListener('submit', submitted);
    $('delroom').addEventListener('click', async () => {
      const based = room.occupants.length;            // (who is based in it stays in People, with this room no longer theirs)
      if (!await window.ask(`${based ? `${based === 1 ? `${room.occupants[0].name} is` : `${based} people are`} based in it, and will no longer have this room. ` : ''}Devices in it will stay on the map.`,
        { title: `Delete ${room.label || 'this room'}?`, ok: 'Delete', danger: true })) return;
      await call('DELETE', `/api/rooms/${id}/`);
      forget('rooms', id);
      roomGroup.removeLayer(roomLayers.get(id)); roomLayers.delete(id);
      floor.rooms = floor.rooms.filter((r) => r.id !== id);
      hand();                             // (it was in hand: its handles go with it)
      drawViews();
      await refresh();
      renderLayers();
      showFloorSummary();
    });
  }

  function showRoom(id) {
    const room = floor.rooms.find((r) => r.id === id);
    if (!room) return;
    const again = roomOpen === id;        // (the same room, shown afresh: the panel keeps its place)
    bringOut(room, true);
    opening();
    roomOpen = id;
    ringRoom(room);
    raiseSheet();
    reopen = () => showRoom(id);
    const devicesHere = floor.devices.filter((d) => d.room === id);
    const jacksHere = floor.jacks.filter((j) => j.room === id);
    choose(null, [...devicesHere, ...jacksHere].map((o) => o.key).concat(cableKeys(devicesHere.map((d) => d.id), jacksHere.map((j) => j.id))));
    const carry = keepPlace();
    fill(roomHtml(room, devicesHere, jacksHere), { top: !again });
    if (editing) wireRoomForm(room);
    carry();
    arrived();
    hand();                             // (with Edit on, the room that is open is in hand)
  }

  // ---------- pieces the device and jack panels share ----------
  const portState = (enabled) => (enabled === true ? 'enabled' : enabled === false ? 'disabled' : 'unknown');
  // (A port's status, with Edit on, is pressed to step it to the next: it says so with a small cycle beside its word.)
  const stateTag = (enabled, portId) => {
    const cls = `tag ${enabled === true ? 'good' : enabled === false ? 'off' : ''}`;
    const label = { enabled: 'Enabled', disabled: 'Disabled', unknown: 'Unknown' }[portState(enabled)];
    return portId ? `<button type="button" class="${cls}" data-port="${portId}" data-state="${portState(enabled)}"
      title="Click to change">${label}${ui('cycle')}</button>` : `<span class="${cls}">${label}</span>`;
  };
  // "SW-1 port 12 [on] VLAN 20" (as a panel's port is written: "PP-1 port 12"), or the official placeholder when the port
  // has not been identified. (One to gear this login may not see says that, and no more: access.hide_unseen.)
  const NOT_SHOWN = 'A switch not shown to your account';
  const uplinkHtml = (up) => (up.hidden ? `<b>${NOT_SHOWN}</b>` : `<b>${deviceLink({ id: up.switch_id, floor: up.switch_floor, name: up.switch })} ${up.unknown
    ? '<span class="tag warn">Port unknown</span></b>'
    : `port ${esc(up.port)}</b> ${stateTag(up.enabled)} ${up.vlan ? `<em>VLAN ${esc(up.vlan)}</em>` : ''}`}`);
  const deviceLink = (c) => (c.id ? `<a href="#" data-device="${c.id}" data-floor="${c.floor}">${esc(c.name)}</a>` : esc(c.name));        // (no id: gear this login may not see)
  // The role of a device's type (set in Settings): 'switch', 'panel', 'cart', 'storage', 'camera', 'computer' or nothing special.
  const roleOf = (d) => (types.get(d?.type) || {}).role || '';
  const isGear = (d) => GEAR.includes(roleOf(d));

  // What is known of a cable's path: the note about it, and its length if it is drawn.
  const cableNotes = (o) => (o.route_notes ? `<div class="via">Cable: ${esc(o.route_notes)}</div>` : '')
    + (o.route.length ? `<div class="via">Drawn on the map${aboutLong(o)}</div>` : '');

  // The line people open a device for: where it is plugged in.
  function connectionFact(d) {
    if (!wiring) return '';           // (only a login shown how things are wired is told where it is plugged in)
    const w = d.wiring; const up = w.uplink;
    const jack = w.jack && w.jack !== d.name ? w.jack : '';      // same name = a cable with no labeled jack
    const via = [jack && (w.jack_id ? `<a href="#" data-jack="${w.jack_id}" data-floor="${w.jack_floor}">jack ${esc(jack)}</a>` : `jack ${esc(jack)}`), w.panel && `${esc(w.panel)}${w.panel_port ? ` port ${esc(w.panel_port)}` : ''}`]
      .filter(Boolean).join(' → ');
    const cable = cableNotes(d);
    if (up) {
      return `<div class="fact ${up.unknown && !up.hidden ? 'untraced' : ''}"><span>Connection</span>
        ${uplinkHtml(up)}
        ${via ? `<div class="via">via ${via}</div>` : ''}${cable}</div>`;
    }
    if (via && w.jack_state === 'off') return `<div class="fact"><span>Connection</span> <b>${via}</b>
      <span class="tag off">Off at panel</span>
      <div class="via">Wired to the panel but not patched to a switch</div>${cable}</div>`;
    if (via) return `<div class="fact untraced"><span>Connection</span> <b>${via}</b>
      <div class="via">Not verified as patched to a switch</div>${cable}</div>`;
    if (roleOf(d) === 'panel') return '';
    if (d.connection === 'wifi') return `<div class="fact"><span>Connection</span><b class="wifiline">${iconSvg('wifi')} Wi-Fi</b></div>`;
    if (d.connection === 'none') return '<div class="fact"><span>Connection</span> <b>Not networked</b></div>';
    return `<div class="fact untraced"><span>Connection</span> <b>Not traced</b>${cable}</div>`;
  }

  // What else is plugged into a device, read from either end: the cables recorded on it, those recorded on other
  // devices that run to it, and the wall jacks that run straight to it.
  function cablesFact(d) {
    if (!wiring) return '';
    const row = (kind, what) => `<div class="cableline">${wireSample(kindOfCable(kind), true)}<div><b>${esc(kindOfCable(kind).label)}</b> ${what}</div></div>`;
    const jackLink = (id, floorId, label) => `<a href="#" data-jack="${id}" data-floor="${floorId}">jack ${esc(label)}</a>`;
    const rows = [
      ...d.cables.map((c) => {
        const via = c.via || {};
        const chain = [via.panel && `${deviceLink({ id: via.panel_id, floor: via.panel_floor, name: via.panel })}${via.panel_port ? ` port ${esc(via.panel_port)}` : ''}`,
          via.uplink && `${deviceLink({ id: via.uplink.switch_id, floor: via.uplink.switch_floor, name: via.uplink.switch })}${via.uplink.unknown ? '' : ` port ${esc(via.uplink.port)}`}`]
          .filter(Boolean).join(' → ');
        const drawn = floor.cables.find((x) => x.id === c.id && x.route.length);
        return row(c.kind, `to ${c.to_jack ? jackLink(c.to_jack, c.floor, c.name) : deviceLink({ id: c.to_device, floor: c.floor, name: c.name })}
          ${c.notes ? `<em>${esc(c.notes)}</em>` : ''}${chain ? `<div class="via">then ${chain}</div>` : ''}
          ${drawn ? `<div class="via">Drawn on the map${aboutLong(drawn)}</div>` : ''}`);
      }),
      ...d.cables_in.map((c) => row(c.kind, `from ${deviceLink({ id: c.device, floor: c.floor, name: c.name })}`)),
      ...d.runs_here.map((j) => row(j.kind, `from ${jackLink(j.jack_id, j.floor, j.label)}${j.port ? ` <em>input ${esc(j.port)}</em>` : ''}`)),
    ];
    return rows.length ? `<div class="fact"><span>Other cables</span>${rows.join('')}</div>` : '';
  }

  // A device's links (a printer's settings page, a switch over SSH, a share), each with a button that copies it. The
  // server works out where each leads and how it opens (link_to in models.py) from what is said of the device, or of
  // its type: a web page opens in a new tab; SSH, a share or mail, in whatever program the computer has for it; what
  // is no address (\\files\share, a command) is only copied. A link with no name of its own goes by its address.
  const linksFact = (d) => (d.pages.length ? `<div class="fact"><span>Links</span><ul class="linklist weblinks">${d.pages.map((page) => {
    const words = `<span>${page.label ? `<b>${esc(page.label)}</b>` : ''}<code>${esc(page.url)}</code></span>`;
    const what = page.how === 'web' ? `<a href="${esc(page.url)}" target="_blank" rel="noopener noreferrer" title="Open in a new tab">${words}${ui('external')}</a>`
      : page.how === 'app' ? `<a href="${esc(page.url)}" rel="noopener noreferrer" title="Open in the program this computer has for it">${words}${ui('arrow')}</a>`
        : `<div class="text">${words}</div>`;
    return `<li>${what}<button type="button" class="small icon copies" data-copy="${esc(page.url)}" data-said="Link copied." data-ask="Copy this link" title="Copy"
      aria-label="Copy ${esc(page.label || page.url)}"><span class="swap">${ui('copy')}${ui('check')}</span></button></li>`;
  }).join('')}</ul></div>` : '');
  // Editing them: a line for each, and an empty one for the next. What a line says is as short as will do: many
  // links are to the device's own address, and those follow it.
  const linkRow = (link) => `<div><input type="text" name="w_label" value="${esc(link.label || '')}" placeholder="Name" aria-label="Link name" maxlength="40">
    <input type="text" name="w_at" value="${esc(link.at || '')}" placeholder="http, ssh or an address" aria-label="Link address" maxlength="200" autocapitalize="off" autocomplete="off" spellcheck="false"></div>`;
  const linksSaid = (rows) => [...rows.children].map((row) => ({ label: row.querySelector('[name=w_label]').value.trim(), at: row.querySelector('[name=w_at]').value.trim() }))
    .filter((link) => link.at);
  const typeLinks = (id) => { const { web } = types.get(Number(id)) || {}; return web ? [{ label: '', at: web }] : []; };        // what a type says of its devices' links
  const linksFormHtml = (d) => `<div class="fact"><span>Links</span>
    <div class="linkrows" id="linkrows">${[...d.links, {}].map(linkRow).join('')}</div>
    <div class="via">A name (optional) and the link: <code>http</code> or <code>ssh</code> for this device's own address, or any address or path (see Help). Clear a line to remove it.</div></div>`;

  // Editing them: a line for each cable recorded on this device. What kind it is, what it is plugged into (a wall
  // jack of that kind, a new one made beside the device, or another device on the floor), and a note.
  const CABLE_CHOICES = [...CABLES.values()].filter((w) => w.key !== 'network').map((w) => [w.key, w.label]);
  const byName = (list) => list.slice().sort((m, n) => (m.name ?? m.label).localeCompare(n.name ?? n.label, undefined, { numeric: true }));
  const optionGroup = (label, list) => (list.length ? `<optgroup label="${label}">${list.join('')}</optgroup>` : '');       // a heading in a list of choices, when there is anything under it
  function cableEnds(kind, d, chosen) {
    const room = (id) => (floor.rooms.find((r) => r.id === id) || {}).label || '';
    const option = (value, text) => `<option value="${value}" ${value === chosen ? 'selected' : ''}>${esc(text)}</option>`;
    const jacks = byName(floor.jacks.filter((j) => j.cable === kind));
    const others = byName(floor.devices.filter((x) => x.id !== d.id));
    return option('', 'Select')
      + optionGroup('Wall jacks', jacks.map((j) => option(`j${j.id}`, `Jack ${j.label}${j.room === d.room ? '' : ` · ${room(j.room) || 'no room'}`}`)))
      + option('new', `New ${kindOfCable(kind).label} jack next to this device`)
      + optionGroup('In this room', others.filter((x) => x.room === d.room).map((x) => option(`d${x.id}`, x.name)))
      + optionGroup('Elsewhere on this floor', others.filter((x) => x.room !== d.room).map((x) => option(`d${x.id}`, `${x.name}${room(x.room) ? ` · ${room(x.room)}` : ''}`)));
  }
  const cableRow = (c, d) => `<div class="cablerow" data-id="${c.id || ''}">
    <div class="ends"><select name="k_kind" aria-label="Cable type">${options(CABLE_CHOICES, c.kind)}</select><span>to</span>
      <select name="k_to" aria-label="Connected to">${cableEnds(c.kind, d, c.to_jack ? `j${c.to_jack}` : c.to_device ? `d${c.to_device}` : '')}</select>
      <label class="remove" title="Delete this cable"><input type="checkbox" name="k_remove" aria-label="Delete this cable">${ui('trash')}</label></div>
    <input type="text" name="k_new" placeholder="New jack label (empty: the next letter)" aria-label="New jack label" maxlength="50" hidden>
    ${notesBox('k_notes', c.notes, { hint: 'Notes', label: 'Notes', most: 200, small: true })}
    ${routeBar(c.id && floor.cables.find((x) => x.id === c.id), c.kind)}
    <div class="via going">This cable is deleted when you save.</div></div>`;
  // What a new cable on a device of this type most likely is.
  const likelyCable = (t) => {
    const name = `${t.name} ${t.icon}`.toLowerCase();
    return /phone/.test(name) ? 'phone' : /apple ?tv|appletv|display|screen|projector|tv|computer|laptop|desktop/.test(name) ? 'hdmi' : /speaker|intercom/.test(name) ? 'audio' : 'usb';
  };
  const cablesFormHtml = (d) => `<div class="fact"><span>Other cables</span>
    <div class="via">A phone line, HDMI, USB or any other cable from this device to another device, or to a wall jack of that type.</div>
    <div id="cablerows">${d.cables.map((c) => cableRow(c, d)).join('')}</div>
    <button type="button" id="addcable">${ui('plus')} Add a cable</button>
    ${[...d.cables_in.map((c) => `${esc(kindOfCable(c.kind).label)} from ${deviceLink({ id: c.device, floor: c.floor, name: c.name })}`),
    ...d.runs_here.map((j) => `${esc(kindOfCable(j.kind).label)} from <a href="#" data-jack="${j.jack_id}" data-floor="${j.floor}">jack ${esc(j.label)}</a>`)]
    .map((line) => `<div class="via">${line} (recorded there)</div>`).join('')}</div>`;

  // "Panel 1 port 3 → Switch port 12", from what a jack on the map already records.
  function jackChain(j, choices) {
    const name = (list, id) => (list.find((o) => o[0] === id) || [0, '?'])[1];
    const parts = [];
    if (j.panel) parts.push(`${esc(name(choices.panels, j.panel))}${j.panel_port ? ` port ${esc(j.panel_port)}` : ''}`);
    if (j.switch) parts.push(`${esc(name(choices.switches, j.switch))}${j.port && j.port !== 'n/a' ? ` port ${esc(j.port)}` : ', port unknown'}`);
    else if (j.state === 'off') parts.push('off at the panel');
    return parts.join(' → ') || 'not connected to a panel or switch';
  }

  // A cable's route on the map, the same wherever a cable is edited: a device's connection, a wall jack, each of
  // a device's other cables. It says whether a route is drawn and has the three things to do about it. Nothing is
  // drawn until Draw or Auto-route is used; Erase takes the drawing away, never the connection. o: the cable as
  // the map holds it (nothing, for one not saved yet); kind: its kind of cable.
  function routeBar(o, kind) {
    if (!o) return `<div class="routebar"><div class="routestate">${wireSample(kindOfCable(kind), false)}<span>Save this cable, then draw its route.</span></div></div>`;
    const drawn = Boolean(o.route.length);
    return `<div class="routebar" data-of="${o.key}" data-cable="${kind}">
      <div class="routestate">${wireSample(kindOfCable(kind), drawn)}<span>${drawn ? `<b>Drawn on the map</b>${aboutLong(o)}` : '<b>Not drawn</b> on the map'}</span></div>
      <div class="routebtns"><button type="button" class="small" data-route="draw" title="Draw the route on the map, corner by corner">${ui('pencil')} ${drawn ? 'Redraw' : 'Draw'}</button>
        <button type="button" class="small" data-route="auto" title="Draw a typical route: out of the room, along the hallways, to what it connects to">${ui('wand')} Auto-route</button>
        ${drawn ? `<button type="button" class="small danger" data-route="erase" title="Take the drawing off the map. The connection stays recorded.">${ui('eraser')} Erase</button>` : ''}</div>
      ${drawn ? '<div class="via">Drag a square handle on the map to move a stretch of it.</div>' : ''}</div>`;
  }
  // The route bars of the open panel, said again as the map now has those cables.
  function syncRouteBars() {
    panel.querySelectorAll('.routebar[data-of]').forEach((bar) => {
      const o = routed().find((x) => x.key === bar.dataset.of);
      if (o) bar.outerHTML = routeBar(o, bar.dataset.cable);
    });
  }
  // What a device's network cable runs to, when that is on this floor: its wall jack, else its panel, else its
  // switch. (What Draw rings on the map, and where a click finishes the route.)
  const goalOfDevice = (w) => floor.jacks.find((j) => j.id === w.jack_id) || floor.devices.find((x) => x.id === w.panel_id)
    || floor.devices.find((x) => x.id === (w.uplink || {}).switch_id) || null;
  // The three buttons of a route bar. Like anything done on the map, what they do is shown at once and saved with Save.
  async function routeDo(what, o, goal, auto) {
    if (what === 'draw') { startRouting(o, goal); return; }
    if (what === 'auto') await autoRoute(auto);
    else await setRoute(o, [], `erasing the route of ${ownerName(o)}`);
    syncRouteBars();
  }

  // Suggest the unused ports of the switch and the panel chosen in a wiring form.
  function offerFreePorts(form, choices) {
    $('freeports').innerHTML = suggestions(choices.free[form.switch.value]);
    $('freepanel').innerHTML = suggestions(choices.free_panel[form.panel.value]);
  }

  // Edit-mode form for what a device is plugged into. First question: a wall jack, a switch, or a panel?
  // A jack already knows where it goes, so choosing one asks for nothing else.
  function wiringFormHtml(d) {
    const w = d.wiring; const up = w.uplink;
    const none = [['', 'Select']];
    const into = w.jack_id ? 'jack' : w.panel_id ? 'panel' : up ? 'switch' : '';
    const roomName = (id) => { const r = floor.rooms.find((x) => x.id === id); return r ? [r.number, r.name].filter(Boolean).join(' ') : ''; };
    const network = floor.jacks.filter((j) => j.cable === 'network');           // (a phone jack or an HDMI plate is for a cable of that kind: Other cables)
    const here = network.filter((j) => j.room === d.room); const others = network.filter((j) => j.room !== d.room);
    const option = (j, far) => `<option value="${j.id}" ${j.id === w.jack_id ? 'selected' : ''}>${esc(j.label)}${far ? ` · ${esc(roomName(j.room) || 'no room')}` : ''}${j.panel_port ? ` · panel port ${esc(j.panel_port)}` : ''}</option>`;
    return `<div>
      ${select('into', 'Connected to', [['', 'Not traced'], ['jack', 'Wall jack'], ['switch', 'Switch (direct)'], ['panel', 'Patch panel, no jack']], into)}
      <div data-for="jack">
        <label>Jack<select name="jack_id">
          ${here.length ? `<optgroup label="In this room">${here.map((j) => option(j)).join('')}</optgroup>` : ''}
          ${others.length ? `<optgroup label="Elsewhere on this floor">${others.map((j) => option(j, true)).join('')}</optgroup>` : ''}
          <option value="new">New jack next to this device</option></select></label>
        <div id="newjack">${input('jack', 'New jack label', '', 'text', 'autocomplete="off" placeholder="e.g. A"')}</div>
        <p class="hint" id="jackgoes"></p>
      </div>
      <div data-for="panel">
        <div class="row">${select('panel', 'Patch panel', none.concat(d.choices.panels), w.jack_id ? '' : w.panel_id || '')}
          ${input('panel_port', 'Panel port', w.jack_id ? '' : w.panel_port, 'text', 'list="freepanel" autocomplete="off"')}</div>
        ${datalist('freepanel')}
      </div>
      <div data-for="switch panel">
        <div class="row">${select('switch', 'Switch or router', [['', 'Unknown']].concat(d.choices.switches), up && !w.jack_id ? up.switch_id : '')}
          ${input('port', 'Switch port', up && !up.unknown && !w.jack_id ? up.port : '', 'text', 'list="freeports" autocomplete="off" placeholder="Unknown"')}</div>
        ${datalist('freeports')}
        <div class="row">${select('enabled', 'Switch port status', [['', 'Unknown'], ['on', 'Enabled'], ['off', 'Disabled']], up && !w.jack_id ? asOnOff(up.enabled) : '')}
          ${input('vlan', 'VLAN', up && !w.jack_id ? up.vlan : '')}</div>
      </div>
      <div class="sublabel">Cable route</div>
      ${routeBar(floor.devices.find((x) => x.id === d.id) || { ...d, key: `d${d.id}` }, 'network')}
      <label>Route notes ${notesBox('route_notes', d.route_notes, { hint: 'e.g. above the hallway ceiling, down the conduit in the lab wall' })}</label>
    </div>`;
  }

  // Port tables show only the ports in use until asked for the full list.
  let allPorts = store.get('allPorts', false);
  const allPortsLabel = (n) => (allPorts ? 'Hide free ports' : `Show all ${n} ports`);
  // A list of ports is laid out as every list is: what it lists and how many over it, with what acts on the whole
  // list at the right, and headings that sort it (ui.js).
  const portsBar = (what, said, n) => `<div class="listbar"><h3>${what} <em>${said}</em></h3>${n
    ? `<div class="tools"><button type="button" class="small" data-allports="${n}">${allPortsLabel(n)}</button></div>` : ''}</div>`;
  const sorters = (...headings) => `<thead><tr>${headings.map((heading) =>
    `<th><a href="#" role="button" class="sort" title="Sort by ${heading.toLowerCase()}">${heading}</a></th>`).join('')}</tr></thead>`;

  function portsHtml(d) {
    if (!wiring) return '';
    let html = '';
    if (d.ports.length || (editing && roleOf(d) === 'switch')) {
      const real = d.ports.filter((p) => !p.unknown);
      const used = real.filter((p) => p.devices.length || p.jacks.length).length;
      const rows = d.ports.map((p) => {
        const what = p.devices.map((c) => `${deviceLink(c)} <em>${esc(c.ip)}</em>`).join('<br>')
          || (p.jacks.length ? `<span class="hint">jack ${p.jacks.map(esc).join(', ')}</span>` : '');
        if (p.unknown) {         // devices known to be on this switch, port still to be found
          return what ? `<tr><td>?</td><td><span class="tag warn">Port unknown</span></td><td>${what}</td></tr>` : '';
        }
        return `<tr class="${what ? '' : 'free'}"><td>${esc(p.port)}</td><td>${stateTag(p.enabled, editing && p.id)}</td>
          <td>${what || 'Free'}</td></tr>`;
      }).join('');
      html += portsBar('Ports', `${used} of ${real.length} in use`, d.ports.length && used < real.length && real.length);          // (all in use: nothing more to show)
      if (d.ports.length) {
        html += `<table class="ports ${allPorts ? '' : 'brief'}">${sorters('Port', 'Status', 'Connected')}
          <tbody>${rows}</tbody></table>
          ${cfg.seesInventory ? `<p><a class="goto" href="/inventory/?switch=${d.id}">List or export everything on this switch ${ui('arrow')}</a></p>` : ''}`;
      }
      if (!d.ports.length) html += '<p class="hint">Set the number of ports (with Edit on) to list them here.</p>';
    }
    if (d.panel_ports.length || roleOf(d) === 'panel') {
      const inUse = d.panel_ports.filter((j) => j.jack || j.devices.length || j.uplink || j.state !== 'unknown').length;
      html += portsBar('Panel ports', `${inUse} of ${d.panel_ports.length} in use`, inUse < d.panel_ports.length && d.panel_ports.length);          // (as a switch's: all in use, nothing more to show)
      if (!d.panel_ports.length) html += '<p class="hint">Set the number of ports (with Edit on) to list them here.</p>';
      else {
        html += `<table class="ports ${allPorts ? '' : 'brief'}" id="panelports">${sorters('Port', 'Jack or device', 'Patched to')}<tbody>
        ${d.panel_ports.map((j, n) => {
    const runs = (j.jack_id ? `<a href="#" data-jack="${j.jack_id}" data-floor="${j.jack_floor}">jack ${esc(j.jack)}</a> ` : '')
            + (j.devices.map(deviceLink).join('<br>') || (j.jack && !j.jack_id ? `<span class="hint">${esc(j.jack)}</span>` : ''));
    const to = j.uplink?.hidden ? `<span class="hint">${NOT_SHOWN}</span>` : j.uplink ? `${esc(j.uplink.switch)} ${j.uplink.unknown ? '<span class="tag warn">Port unknown</span>' : `port ${esc(j.uplink.port)}`}`
      : j.state === 'off' ? '<span class="tag off">Off</span>' : j.state === 'on' ? '<span class="tag good">On</span>'
        : (runs ? '<span class="tag warn">Not checked</span>' : '');
    return `<tr class="${runs || to ? '' : 'free'}"><td>${editing ? `<button type="button" class="link" data-row="${n}">${esc(j.port)}</button>` : esc(j.port)}</td>
          <td>${runs || (to ? '<span class="hint">Jack unknown</span>' : 'Free')}</td><td>${to}</td></tr>`;
  }).join('')}
        </tbody></table>`;
        if (editing) {
          html += `<form id="ppform"><h3>Record a panel port</h3>
            <p class="hint">Record a port as it appears at the panel, even if its jack is unknown. Click a port number above to load it.</p>
            <div class="row">${input('port', 'Panel port', '', 'text', 'required autocomplete="off"')}
              ${select('state', 'Status', [['unknown', 'Not checked'], ['off', 'Off – not patched'], ['on', 'On – patched']], 'on')}</div>
            <div class="row" id="pponfields">${select('switch', 'Switch or router', [['', 'Unknown']].concat(d.choices.switches), '')}
              ${input('switch_port', 'Switch port', '', 'text', 'list="freeports2" autocomplete="off" placeholder="Unknown"')}</div>
            ${datalist('freeports2')}
            <div class="row"><button class="primary" type="submit">Record port</button></div></form>`;
        }
      }
    }
    return html;
  }

  // ---------- what a rack, a cart, a shelf or a stack holds ----------
  // Its devices are a level down from it, each a row that opens the device (its holder is then the line over it),
  // with what it is beside or under its name (whatIs). A rack's are drawn as its front: each device a band across
  // the units it takes, numbered from the bottom, with long empty runs folded to one line, and what has no position
  // yet listed under it. A stack's are listed in its order, its top first (this device: marked as the top). With Edit
  // on, the last row is where another is added: a model picked there is made in it (at the bottom of a stack).
  const RUN = 3;                    // an empty run of more units than this folds to one line
  // (With Edit on, each says how it is dragged: see takeUp.)
  const heldRow = (x) => {
    const h = holderOf(x) || x;
    const how = roleOf(h) === 'rack' ? 'onto an empty unit to place it, or onto the map to take it out' : 'onto the map to take it out';
    return `<a class="layer pick" href="#" data-device="${x.id}" data-layer="d${x.id}"${editing ? ` title="${esc(x.name)}: drag it ${how}"` : ''}>${mini(x)}<span class="grow"><b>${esc(x.name)}</b>${
      whatIs(x) ? ` <small>${esc(whatIs(x))}</small>` : ''}</span>${x.slot && roleOf(h) === 'rack' ? `<span class="n">${unitsOf(h, x)}</span>` : ''}</a>`;
  };
  function rackHtml(h, inside) {
    const size = tallOf(h);
    const placed = [...inside.filter((x) => x.slot), ...(h.taken || []).map(([slot, units]) => ({ slot, units, unseen: true }))].sort((a, b) => b.slot - a.slot);
    const rows = [];
    // (With Edit on, an empty unit is where a device is added, by model, or where a band dragged onto it goes:
    // into an empty run, at its top.)
    const addAt = (at, said) => (editing ? `<input type="text" data-pick="model" data-new="1" data-addheld="${h.id}" data-at="${at}" readonly
      aria-label="Add a device at U${at}" title="Add a device at U${at}, or drag one here">` : '') + said;
    const empty = (top, bottom) => {
      if (top < bottom) return;
      if (top - bottom + 1 > RUN) rows.push(`<div class="u gap${editing ? ' free' : ''}" data-at="${top}" style="--units:1">${addAt(top, `<span>U${bottom}–U${top}</span><small>empty</small>`)}</div>`);
      else for (let n = top; n >= bottom; n -= 1) rows.push(`<div class="u${editing ? ' free' : ''}" data-at="${n}" style="--units:1">${addAt(n, `<span>U${n}</span>`)}</div>`);
    };
    let free = size;                // (the highest unit not drawn yet)
    placed.forEach((x) => {
      const top = Math.min(x.slot + tallOf(x) - 1, free);
      if (top < x.slot) return;      // (one overlapping another, as no save would let it: left to the list under the rack)
      empty(free, top + 1);
      if (x.unseen) {                 // (taken by something this login is not shown: taken, and nothing more said)
        rows.push(`<div class="u taken" style="--units:${top - x.slot + 1}"><span>U${x.slot}${top > x.slot ? `–U${top}` : ''}</span><small>in use</small></div>`);
        free = x.slot - 1;
        return;
      }
      const tt = types.get(x.type) || {};
      const more = top > x.slot && cfg.addresses && x.ip ? `<code>${esc(x.ip)}</code>` : '';         // (a band two units tall or more has room for its address too)
      rows.push(`<a class="band" href="#" data-device="${x.id}" data-layer="d${x.id}" style="--units:${top - x.slot + 1};--tint:${safeColor(tt.color, tone('of-device'))}"
        title="${esc(x.name)}, U${x.slot}${top > x.slot ? `–U${top}` : ''}${editing ? ': drag it to an empty unit to move it, or onto the map to take it out' : ''}">${mini(x)}<span class="grow"><b>${esc(x.name)}</b>${
        whatIs(x) ? `<small>${esc(whatIs(x))}</small>` : ''}${more}</span><small>U${x.slot}${top > x.slot ? `–U${top}` : ''}</small></a>`);
      free = x.slot - 1;
    });
    empty(free, 1);
    const loose = inside.filter((x) => !x.slot || !rows.some((r) => r.includes(`data-device="${x.id}"`)));
    return `<div class="rack" role="group" aria-label="${esc(h.name)}, ${size} units, from the top">${rows.join('')}</div>${loose.length
      ? `<h3>Not placed in the rack <em>${loose.length}</em></h3><div class="levels" role="group" aria-label="Not placed in the rack">${loose.map(heldRow).join('')}</div>` : ''}`;
  }
  function holdsHtml(h) {
    const inside = byName(heldIn(h));
    const isRack = roleOf(h) === 'rack';
    // (A cart or a shelf is first what it holds counted, its Contents: devices of their own in it are listed when
    // there are any, put in from the map or from their own panel.)
    if (['cart', 'storage'].includes(roleOf(h))) return inside.length ? `<section class="holds"><h3>Devices in it <em>${inside.length}</em></h3>
      <div class="levels" role="group" aria-label="Devices in ${esc(h.name)}">${inside.map(heldRow).join('')}</div></section>` : '';
    const add = editing ? `<label class="addheld"><span class="ico">${iconSvg('plus')}</span><input type="text" data-pick="model" data-new="1" data-addheld="${h.id}" readonly
      placeholder="Add a device here" aria-label="Add a device to ${esc(h.name)}"></label>` : '';
    if (!inside.length && !editing) return `<p class="hint">Nothing in it yet.${editor ? ' With Edit on, add a device here, or drag one onto it on the map.' : ''}</p>`;
    const size = isRack && editing ? `<label class="sizeedit">Size (U)<input type="number" data-units min="1" max="60" step="1" value="${h.units ?? ''}" placeholder="42"></label>` : '';
    return `<section class="holds"><h3>${size ? 'Rack' : isRack ? `${tallOf(h)}U rack` : 'Holds'} <em>${howMany(inside.length, 'device')}</em></h3>${size}${isRack ? rackHtml(h, inside)
      : `<div class="levels" role="group" aria-label="What ${esc(h.name)} holds">${inside.map(heldRow).join('')}</div>`}${add}</section>`;
  }
  // Where a held device is, said and (with Edit on) changed: what it is in (a rack, a cart, a shelf, a stack by its
  // top; or nothing, to take it out), and in a rack its position and height. Each change is a step, shown at once and
  // saved with Save, as a move is. A stack's top is in nothing: it is moved, or stacked on another, on the map.
  function heldFact(d) {
    const here = floor.devices.find((x) => x.id === d.id) || d;
    const h = holderOf(here);
    const tops = new Set(floor.devices.map((x) => x.holder));
    const holders = byName(floor.devices.filter((x) => holds(x) && x.id !== d.id));
    const stacks = byName(floor.devices.filter((x) => !holds(x) && !x.holder && tops.has(x.id) && x.id !== d.id));
    if (holds(here) || tops.has(here.id) || (!h && !(editing && holders.length + stacks.length))) return '';
    const inRack = roleOf(h) === 'rack';
    if (!editing && h && !holds(h)) return '';          // (in a stack: the level's rows say which, and where)
    if (!editing) {
      const all = h && !holds(h) ? inOrder(h) : [];
      return `<div class="fact" data-in><span>In</span><b>${deviceLink({ id: h.id, floor: floor.id, name: h.name })}</b>${inRack
        ? ` <em>${here.slot ? unitsOf(h, here) : 'Not placed in the rack yet'}</em>` : all.length ? ` <em>stack, ${all.indexOf(here) + 1} of ${all.length}</em>` : ''}</div>`;
    }
    const option = (x) => `<option value="${x.id}" ${h && x.id === h.id ? 'selected' : ''}>${esc(x.name)}</option>`;
    return `<div class="fact" data-in><span>In</span><select data-putin aria-label="What it is in"><option value="">On the map by itself</option>${
      holders.length ? `<optgroup label="Racks, carts and shelves">${holders.map(option).join('')}</optgroup>` : ''}${
      stacks.length ? `<optgroup label="Stacks, by their top">${stacks.map(option).join('')}</optgroup>` : ''}</select>${inRack ? `<div class="row">
        <label>Position (U)<input type="number" data-slot min="1" max="${tallOf(h)}" step="1" value="${here.slot ?? ''}" placeholder="Not placed"></label>
        <label>Height (U)<input type="number" data-units min="1" max="60" step="1" value="${here.units ?? ''}" placeholder="1"></label></div>
        <div class="via">Counted from the bottom of the rack: U1 is the lowest.</div>` : ''}</div>`;
  }

  // A row of a stack, about the heading of the one of it open (see deviceHtml): what it is, the top marked; with Edit on,
  // how it is dragged.
  const stackRow = (x, top) => `<a class="layer pick" href="#" data-device="${x.id}" data-stack data-layer="d${x.id}" title="${esc(x.name)}${x === top ? ', the top of the stack' : ''}${editing
    ? `: drag it onto another row, or onto the heading, to trade places; onto the stack's square to make it the top; onto the map to take it out (${ALT}+↑ or ${ALT}+↓ moves it too)` : ''}">${mini(x)}<span class="grow"><b>${esc(x.name)}</b>${whatIs(x) ? ` <small>${esc(whatIs(x))}</small>` : ''}</span>${x === top ? '<span class="tag">Top</span>' : ''}</a>`;
  // With Edit on, the last row of a stack's: a device added at its bottom (picked by model).
  const stackAddRow = (top) => `<label class="layer pick addrow"><span class="tile-icon">${ui('plus')}</span><span class="grow"><b>Add a device</b> <small>to this stack</small></span>
      <input type="text" data-pick="model" data-new="1" data-addheld="${top.id}" readonly aria-label="Add a device to the stack"></label>`;
  // The stack's rows drawn again in its order, about the heading as it stands (with what is typed into it), where the
  // panel is held by something typed and is not drawn again whole (see panelFollows): the heading itself is moved, never
  // drawn again, so what is typed stays. A device that has come into a stack gets its rows; one no longer in any, none;
  // and the Add row adds to the stack's top as it now is.
  function stackRowsFollow() {
    const here = floor.devices.find((x) => x.key === panel.querySelector('form[data-of]')?.dataset.of);
    const head = here && panel.querySelector(`form[data-of] .head[data-layer="d${here.id}"]`);
    if (!head) return;
    let level = head.parentElement.matches('.levels[data-stackrows]') ? head.parentElement : null;
    const top = stackTop(here);
    const stack = top ? inOrder(top) : [];
    const at = stack.indexOf(here);
    if (at < 0) {                       // (in no stack now: the heading stands by itself again)
      if (level) { level.before(head); level.remove(); }
      return;
    }
    if (!level) {
      level = document.createElement('div');
      level.className = 'levels';
      level.dataset.stackrows = '';
      level.setAttribute('role', 'group');
      level.setAttribute('aria-label', 'The stack, from its top');
      head.before(level);
      level.append(head);
    }
    level.querySelectorAll(':scope > a.layer[data-stack], :scope > .addrow').forEach((row) => row.remove());
    head.insertAdjacentHTML('beforebegin', stack.slice(0, at).map((x) => stackRow(x, top)).join(''));
    head.insertAdjacentHTML('afterend', stack.slice(at + 1).map((x) => stackRow(x, top)).join(''));
    if (editing) level.insertAdjacentHTML('beforeend', stackAddRow(top));
  }
  // Likewise what it is in, said in its In box and the trail above it (a rack, a cart or a shelf there): drawn again as
  // the map now has it, nothing typed being in either. The In box is drawn again where it stands (drawn whole, the
  // panel puts it first among its facts when it is in something, last when it is in nothing: deviceHtml).
  const nodeOf = (html) => { const t = document.createElement('template'); t.innerHTML = html; return t.content.firstElementChild; };
  function heldFollows() {
    const form = panel.querySelector('form[data-of]');
    const here = floor.devices.find((x) => x.key === form?.dataset.of);
    if (!here) return;
    const h = holderOf(here);
    const nav = panel.querySelector('nav.trail');
    const trailNow = nodeOf(trail(here.room, holds(h) ? h : null, here.key));
    if (nav && trailNow && !nav.isEqualNode(trailNow)) nav.replaceWith(trailNow);
    const was = form.querySelector('.fact[data-in]');
    const now = nodeOf(heldFact(here));
    const keyed = was?.contains(document.activeElement) ? document.activeElement : null;
    if ((was && now && was.isEqualNode(now)) || (!was && !now) || (keyed?.matches('input') && keyed.value !== keyed.defaultValue)) return;     // (as it was; or a number being typed into it)
    if (was && now) was.replaceWith(now);           // (where it stands: the panel does not move under it, nor under the keyboard)
    else if (was) was.remove();
    else {
      let facts = form.querySelector('.facts');
      if (!facts) {                                 // (nothing else said of it: the facts begun, where deviceHtml puts them)
        facts = Object.assign(document.createElement('div'), { className: 'facts' });
        (form.querySelector('.lines') || form.lastElementChild)?.before(facts);
      }
      facts.insertAdjacentElement(h ? 'afterbegin' : 'beforeend', now);
    }
    if (keyed) now?.querySelector(['[data-putin]', '[data-slot]', '[data-units]'].find((which) => keyed.matches(which)) || '[data-putin]')?.focus({ preventScroll: true });      // (the keyboard where it was: its own choice is what changed it)
  }

  // ---------- a device ----------
  // Who a device is assigned to is one of everyone this login is shown (thousands, in a district): its list is drawn
  // with that one alone, and filled when it is first used (wireDeviceForm), so that the panel does not wait on laying
  // out a list nobody has opened.
  const everyone = () => [['', 'Unassigned'], ...(floor.people || []).map((x) => [x.id, x.label || x.name])];
  const assignee = (d) => { const p = (floor.people || []).find((x) => x.id === d.person); return p ? p.label || p.name : d.person_name; };
  // A device's mark as the button that chooses its type: the mark itself, an arrow under it, and the types it opens,
  // each by its own marker and name as the Add button's menu has them. (Opened in the browser's top layer, where the
  // heading's edge cannot cut the list off: .pop[popover], as a type's badge opens its icons in Settings.)
  const typeSaid = (t) => `Type: ${t.name || 'none'}. Click to change.`;
  const typeMark = (d, t) => `<button type="button" class="badge" id="typemark" popovertarget="typepop" title="${esc(typeSaid(t))}" aria-label="Type: ${esc(t.name || 'none')}">${badge(t)}<span class="chev">${ui('chevron')}</span></button>
      <div class="pop choices" id="typepop" popover role="group" aria-label="Type">${floor.types.map((x) => `<button type="button" data-type="${x.id}"${x.id === d.type ? ' aria-current="true"' : ''}>${badge(x, ' mini')}<span>${esc(x.name)}</span></button>`).join('')}</div>`;
  // The same layout looking and editing: name, then what it holds, its address, how it connects, then the small print.
  function deviceHtml(d, t) {
    const net = [d.subnet && `Subnet ${esc(d.subnet)}`, d.gateway && `Gateway ${esc(d.gateway)}`].filter(Boolean).map((said) => `<span class="keep">${said}</span>`).join(' · ');
    const isPanel = t.role === 'panel';
    const isShelf = ['storage', 'rack'].includes(t.role);       // a storage shelf, a rack: a name, what it holds, notes; nothing else applies
    const isCart = t.role === 'cart';                      // a cart: what it holds, who has it; never on the network
    const keeps = ['cart', 'storage'].includes(t.role) || d.contents.length;         // (counted things: 30 × a Chromebook)
    const noNet = isPanel || isShelf || isCart;
    const hasSpecs = t.role === 'computer' || d.memory || d.storage;
    // Its mark, with Edit on, is how its type is chosen, as the map's own Add button has it: pressed, it opens the types,
    // each by its marker (typeMark). The box that keeps the type stands out of sight in the line under the name, beside
    // the model's: a model picked brings its type, and Undo puts the two back together (watchChanges). Who it is
    // assigned to is the head's last line, read or edited: the one thing about a device changed most often.
    const mayAssign = !isShelf && equipment;
    const head = `<div class="head" data-layer="d${d.id}" style="--tint:${safeColor(t.color, tone('of-device'))}">${editing ? typeMark(d, t) : badge(t)}
      <div class="grow">${editing ? `<input type="text" class="title" name="name" value="${esc(d.name)}" aria-label="Name" placeholder="Name (leave empty to use the model name)">` : `<h2>${esc(d.name)}</h2>`}
      <p class="sub">${editing ? `${isShelf && t.role !== 'rack' ? '' : `<input type="text" name="model" class="inline" value="${esc(d.model)}" data-pick="model" data-new="1" data-kinds="${esc(likelyKinds(t, false))}" readonly placeholder="Select a model" aria-label="Model" title="${esc(d.model)}"><input type="hidden" name="model_id" value="${esc(d.model_id ?? '')}">`}
        <select name="type" aria-label="Type" hidden>${options(floor.types.map((x) => [x.id, x.name]), d.type)}</select>`
        : d.model && d.model !== d.name ? `${modelLink(d.model_id, d.model)}\u00A0· <span class="keep">${esc(t.name)}</span>` : esc(t.name)}</p>
      ${!mayAssign ? '' : editing ? `<p class="sub">${ui('user')}<select name="person" class="inline" aria-label="Assigned to" title="Assigned to">${options([['', 'Unassigned'], ...(d.person ? [[d.person, assignee(d)]] : [])], d.person || '')}</select></p>`
        : d.person_name ? `<p class="sub" title="Assigned to ${esc(d.person_name)}">${ui('user')} <span class="sr">Assigned to</span> ${personLink(d.person, d.person_name)}</p>` : ''}</div>
      <img class="headshot" src="${esc(d.picture || '')}" alt="" title="${esc(d.model)}"${d.picture ? '' : ' hidden'}></div>`;
    // (What a cart or a shelf holds is what it is for: that comes first, read or edited.)
    const holding = !keeps || !cfg.seesInventory ? '' : editing ? `<div class="fact"><span>Contents</span><div class="itemrows" id="holds">${[...d.contents, {}].map((i) => itemRow(i, likelyKinds(t, true))).join('')}</div></div>`
      : `<div class="fact ${d.contents.length ? '' : 'untraced'}"><span>Contents</span>${d.contents.length ? heldList(d.contents) : '<b>Nothing recorded</b>'}</div>`;
    const facts = holding + (editing
      ? (noNet || !cfg.addresses ? '' : `<div class="fact" id="secnet"><span>IP address</span>
          <input type="text" class="ip" name="ip" value="${esc(d.ip)}" placeholder="Unknown" aria-label="IP address">
          <label class="check"><input type="checkbox" name="dhcp" ${d.dhcp ? 'checked' : ''}> Assigned automatically (DHCP)</label>
          <div class="row">${input('subnet', 'Subnet mask', d.subnet, 'text', 'list="subnets" autocomplete="off" placeholder="255.255.255.0"')}
            ${input('gateway', 'Gateway', d.gateway, 'text', 'list="gateways" autocomplete="off"')}</div>
          ${datalist('subnets', d.known.subnets)}${datalist('gateways', d.known.gateways)}</div>`)
        + (noNet || !cfg.addresses ? '' : linksFormHtml(d))
        + (noNet || !wiring ? '' : `<div class="fact"><span>Connection</span>
          ${select('connection', 'Connection type', cfg.connections, d.connection)}
          <div id="wiredfields">${wiringFormHtml(d)}</div></div>`)
        + (isShelf || t.role === 'cart' || !wiring ? '' : cablesFormHtml(d))         // (a shelf or a cart holds things: nothing is plugged into it)
      : (!noNet && (d.ip || net || d.dhcp) ? `<div class="fact"><span>IP address${d.dhcp && d.ip ? ' · last seen' : ''}</span>
          <b class="ip">${esc(d.ip) || (d.dhcp ? 'Automatic' : '—')}</b> ${d.dhcp ? '<span class="tag">DHCP</span>' : ''}
          ${net ? `<div class="via">${net}</div>` : ''}</div>` : '')
        + (noNet ? '' : linksFact(d))
        + (isShelf || isCart ? '' : connectionFact(d) + cablesFact(d)));
    // (Its view as the map has it: one dragged and not yet saved is what the boxes say, as the cone on the map does.)
    const seen = (editing && floor.devices.find((x) => x.id === d.id)) || d;
    const view = t.role !== 'camera' || !details ? '' : editing
      ? `<div class="fact"><span>Field of view</span>
          <label class="check"><input type="checkbox" name="fov" ${seen.aim == null ? '' : 'checked'}> Show a view cone on the map</label>
          <div id="fovfields"><div class="row three">${input('aim', 'Aim (°)', seen.aim == null ? '' : compass(seen.aim), 'number', 'min="0" max="360" step="1" title="Compass direction: 0 is north, 90 is east"')}
            ${input('spread', 'Width (°)', d.spread, 'number', `min="${VIEW.narrowest}" max="${VIEW.widest}" step="1"`)}
            ${input('reach', 'Range (ft)', seen.reach ?? d.reach, 'number', `min="${VIEW.nearest}" max="${VIEW.farthest}" step="any"`)}</div>
            <div class="via">Drag the handle at the end of the cone to aim it, or type a compass direction: 0 is north, 90 is east.</div></div></div>`
      : (d.aim == null ? '' : `<div class="fact"><span>Field of view</span> <b>${d.spread}° wide</b> <em>reaching ${d.reach} ft</em></div>`);
    const lines = `<div class="lines">
      ${isShelf || isCart || (isPanel && editing) || !cfg.addresses ? '' : line('MAC address', 'mac', d.mac)}
      ${editing ? SIZE_LISTS : ''}
      ${hasSpecs && details ? line('Memory', 'memory', d.memory, { extra: 'list="memsizes" autocomplete="off" placeholder="e.g. 8 GB"' }) : ''}
      ${hasSpecs && details ? line('Storage', 'storage', d.storage, { extra: 'list="stosizes" autocomplete="off" placeholder="e.g. 256 GB"' }) : ''}
      ${(isShelf && t.role !== 'rack') || !details ? '' : line('Serial', 'serial', d.serial)}
      ${editing && isGear(d) && wiring ? line('Port count', 'port_count', '', { type: 'number', value: d.port_count, extra: 'min="0" max="96"' }) : ''}
      ${details ? line('Notes', 'notes', d.notes, { notes: true }) : ''}</div>`;
    const where = heldFact(d);
    const here = floor.devices.find((x) => x.id === d.id) || d;
    const inside = Boolean(holderOf(here));            // (what it is in comes first; for one in nothing, the box to put it in comes last)
    // A stack is as a wall plate with several jacks is: its devices are this level's choices, small rows standing about
    // the one open, in the stack's order (its top first, marked), each opened where it stands with the map left as it is;
    // with Edit on, one more row adds a device at its bottom. (Dragged onto another, a row trades places with it, and
    // Alt+↑ or Alt+↓ moves the one the keyboard is on: see takeUp, and the panel's keys.)
    const top = stackTop(here);
    const stack = top ? inOrder(top) : [];
    const choice = (x) => stackRow(x, top);
    const at = stack.indexOf(here);
    const add = editing && top ? stackAddRow(top) : '';
    const level = at >= 0 ? `<div class="levels" data-stackrows role="group" aria-label="The stack, from its top">${stack.slice(0, at).map(choice).join('')}${head}${stack.slice(at + 1).map(choice).join('')}${add}</div>` : head;
    const body = `${level}${photoBox('devices', d)}${facts || view || where ? `<div class="facts">${inside ? where : ''}${facts}${view}${inside ? '' : where}</div>` : ''}${holds(here) ? holdsHtml(here) : ''}${lines}`;
    return trail(here.room, holds(holderOf(here)) ? holderOf(here) : null, `d${d.id}`) + (editing ? `<form id="deviceform" data-of="d${d.id}">${body}${
      saveBar(`<button type="button" id="movedevice" title="Click where it should go on the map">${ui('move')} Move</button>
        <button type="button" id="deldevice" class="danger">${ui('trash')} Delete</button>`)}</form>` : body) + filesHtml(d) + portsHtml(d);
  }

  // ---------- a device's files ----------
  // Its own (a configuration, its own firmware image) and those for every device of its model (a driver, the model's
  // firmware), for the roles given device and model files: to any other role the panel says nothing of files at all.
  // Each is downloaded as it is. A role that manages them adds files here, Edit on or not, and with Edit on deletes
  // either kind, at once, as a photo is put on: apart from the device's form, and outside it. Add files, at the end of the Files line,
  // asks each time where they go (this device alone, or every device of its model) where there is a choice.
  // (A file's size is said by the server, as every page says it: downloads.as_json.)
  // (Its name opens it in Downloads, where what is known of it is, and what is in it; the arrow downloads it. By its
  // name, its mark where its access is not its place's: links.mark; one kept in the network, listed while the reader is
  // outside it, is muted, its mark saying so, with no arrow: away.)
  const reachTag = (m) => `<span class="tag reach"${m.open ? ' data-open' : ''}${m.away ? ' data-away' : ''} title="${esc(m.does)}">${ui(m.icon)}<span>${esc(m.said)}</span></span>`;
  const fileRow = (f) => `<li${f.away ? ' class="away"' : ''}><a class="filemark" href="${esc(f.page)}" title="Open ${esc(f.filename)}" tabindex="-1" aria-hidden="true">${f.thumb ? `<img src="${esc(f.thumb)}" alt="" loading="lazy">` : ''}${ui(f.icon || 'file')}</a>
      <span class="grow"><a href="${esc(f.page)}">${esc(f.filename)}</a><small>${esc(f.size_said)}${f.notes ? ` · ${esc(f.notes)}` : ''}</small>${
        f.away ? reachTag(f.away) : f.mark ? reachTag(f.mark) : ''}</span>
      ${f.away ? '' : `<a class="btn icon" href="${esc(f.take)}" title="Download ${esc(f.filename)} (${esc(f.size_said)})" aria-label="Download ${esc(f.filename)}">${ui('download')}</a>`}
      ${filing ? `<button type="button" class="icon" data-unfile="${f.id}" title="Delete ${esc(f.filename)}" aria-label="Delete ${esc(f.filename)}">${ui('trash')}</button>` : ''}</li>`;
  let filed = null;                 // the device whose files are listed in the panel
  // Files on their way to a device: its id -> how far they have got (0 to 1). Kept here, not in the panel, so that the
  // panel drawn again (a Save, another thing opened and this one again) shows them still going, and no second lot is
  // begun for the same device until the first has landed. Leaving the page while any is going asks first.
  const sending = new Map();
  window.addEventListener('beforeunload', (e) => { if (sending.size) e.preventDefault(); });
  const progressHtml = (part) => `<div class="progress" role="progressbar" aria-label="Uploading" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.floor(part * 100)}">
      <div><span>Uploading</span> <b>${part < 1 ? `${Math.floor(part * 100)}%` : 'Saving'}</b></div><div class="bar"><i style="--part:${Math.floor(part * 100)}%"></i></div></div>`;
  // Add files: one way in for a device with no model; for one with a model, a menu of the two places they can go.
  const addFiles = (d, going) => {
    const pick = (to, words, said) => `<label class="filepick"${to === 'model' ? ` title="Every ${esc(d.model)}, wherever it is"` : ''}>${ui('upload')} <span>${words}</span><input type="file" multiple
      data-filefor="${to}" aria-label="${said}" ${going === undefined ? '' : 'disabled'}></label>`;
    return d.model_id ? `<details class="menu" id="addfiles"><summary ${going === undefined ? '' : 'aria-disabled="true"'}>${ui('upload')} <span>Add files</span> <span class="chev">${ui('chevron')}</span></summary>
        <div class="pop choices">${pick('device', `For ${esc(d.name)} alone`, `Add files for ${esc(d.name)} alone`)}${pick('model', `For every ${esc(d.model)}`, `Add files for every ${esc(d.model)}`)}</div></details>`
      : pick('device', 'Add files', `Add files to ${esc(d.name)}`);
  };
  function filesHtml(d) {
    filed = d;
    if (!cfg.deviceFiles) return '';
    const own = d.files || [];
    const every = d.model_files || [];
    if (!own.length && !every.length && !adding) return '';
    const going = sending.get(d.id);
    return `<section class="files" id="devfiles"><div class="listbar"><h3>Files ${own.length + every.length ? `<em>${own.length + every.length}</em>` : ''}</h3>
        ${adding ? `<div class="tools">${addFiles(d, going)}</div>` : ''}</div>
      ${own.length ? `<ul class="filelist">${own.map(fileRow).join('')}</ul>` : ''}
      ${every.length ? `<div class="sublabel">For every ${esc(d.model)}</div><ul class="filelist">${every.map(fileRow).join('')}</ul>` : ''}
      ${adding && !own.length && !every.length ? '<p class="hint">No files yet, such as a configuration, a firmware image or a manual.</p>' : ''}
      ${going === undefined ? '' : progressHtml(going)}</section>`;
  }
  // The list drawn again, for the device it is of (another thing opened since lists its own). told: what the server
  // says the device's files now are ({files, model_files}). Whatever is typed in the form above stays as it is; the
  // keyboard, if it was in the list, stays in it.
  const filesNow = (told, of) => {
    if (!filed || filed.id !== of) return;
    if (told) Object.assign(filed, { files: told.files, model_files: told.model_files });
    const box = $('devfiles');
    if (!box) return;
    const inside = box.contains(document.activeElement) || document.activeElement === document.body;
    box.outerHTML = filesHtml(filed);
    if (inside) ($('devfiles')?.querySelector('#addfiles > summary, input[type=file]:not(:disabled), [data-unfile], a'))?.focus({ preventScroll: true });
  };
  // Up they go, the progress shown as they do: an installer, a firmware image or an OS image is hundreds of megabytes or more.
  async function sendFiles(input, chosen) {
    const of = filed.id;                    // (the device they go to, whatever is open by the time they get there)
    const everyOne = input.dataset.filefor === 'model' && Boolean(filed.model_id);
    const letGo = () => { input.value = ''; input.closest('label')?.removeAttribute('data-chosen'); };
    if (sending.has(of)) { letGo(); return; }
    const tooLarge = window.tooLarge(chosen, { each: cfg.fileRoom.each, ...(cfg.fileRoom.left === null ? {} : { left: cfg.fileRoom.left }) });
    if (tooLarge) { letGo(); window.tell(tooLarge, 'Too large to add'); return; }
    if (!await window.stillIn()) { letGo(); window.tell('You have been logged out. Log in again in another tab, then add the files again.', 'Not added'); return; }
    const body = new FormData();
    body.append('device', of);
    body.append('for', everyOne ? 'model' : 'device');
    for (const file of chosen) body.append('file', file);
    const said = (part) => {
      sending.set(of, part);
      const bar = filed?.id === of ? $('devfiles')?.querySelector('.progress') : null;
      if (!bar) return;
      bar.setAttribute('aria-valuenow', Math.floor(part * 100));
      bar.querySelector('b').textContent = part < 1 ? `${Math.floor(part * 100)}%` : 'Saving';
      bar.querySelector('i').style.setProperty('--part', `${Math.floor(part * 100)}%`);
    };
    sending.set(of, 0);
    filesNow(null, of);                     // (the list as it is, with the progress under it and no second lot to begin)
    window.announce?.(`Uploading ${chosen.length === 1 ? chosen[0].name : `${chosen.length} files`}.`);
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/files/');
    xhr.setRequestHeader('X-CSRFToken', csrf());
    xhr.responseType = 'json';
    xhr.upload.addEventListener('progress', (e) => { if (e.lengthComputable) said(e.loaded / e.total); });
    const done = (problem) => {
      sending.delete(of);
      filesNow(problem ? null : xhr.response, of);
      if (problem) { window.tell(problem, 'Not added'); return; }
      window.announce?.(`${chosen.length === 1 ? 'The file was' : `${chosen.length} files were`} added.`);
    };
    xhr.addEventListener('load', () => done(xhr.status === 201 && xhr.response?.files ? '' : xhr.response?.error || `The server answered with an error (${xhr.status}). Nothing was added.`));
    xhr.addEventListener('error', () => done('The upload did not get through: the connection was lost, or the server refused it (disk full, or you were logged out). Nothing was added.'));
    xhr.send(body);
  }
  panel.addEventListener('change', (e) => {
    if (e.target.closest('#devfiles') && e.target.type === 'file' && e.target.files.length) {
      e.target.closest('details')?.removeAttribute('open');      // (the menu it was chosen from has done its work)
      sendFiles(e.target, [...e.target.files]);
    }
  });
  panel.addEventListener('click', (e) => {                       // (no second lot while one is on its way: Add files waits)
    if (e.target.closest('#addfiles > summary[aria-disabled]')) e.preventDefault();
  });
  panel.addEventListener('click', async (e) => {
    const button = e.target.closest('[data-unfile]');           // (deleted at once, not with the next Save: so it asks)
    if (!button || button.disabled) return;
    const of = filed?.id;
    const id = Number(button.dataset.unfile);
    const own = filed?.files.find((x) => x.id === id);
    const f = own || filed?.model_files.find((x) => x.id === id);
    if (!f || !await window.ask(own ? `${f.filename} is deleted from the server immediately, not at the next Save.`
      : `${f.filename} is for every ${filed.model}: it is deleted for all of them, immediately, not at the next Save.`,
    { title: own ? 'Delete the file?' : `Delete it for every ${filed.model}?`, ok: 'Delete file', danger: true })) return;
    button.disabled = true;                 // (pressed once: not twice)
    try {
      filesNow(await call('DELETE', `/api/files/${f.id}/?device=${of}`), of);
      window.announce?.(`${f.filename} was deleted.`);
    } catch { button.disabled = false; }    // (it has been said)
  });

  // What the device form says, as the server wants it. Null when the save should not go ahead.
  function deviceAnswers(form) {
    const f = formData(form);
    const data = { name: f.name, type: Number(f.type), model: f.model, serial: f.serial, notes: f.notes };     // (a box the form does not show is not sent)
    if ('model_id' in f) data.model_id = Number(f.model_id) || null;        // (the model picked, by its number: none for a name used as typed)
    if ('memory' in f) Object.assign(data, { memory: f.memory, storage: f.storage });
    if ('port_count' in f) data.port_count = Number(f.port_count) || 0;
    if ('person' in f) data.person = Number(f.person) || null;
    const holdsRows = form.querySelector('#holds');
    if (holdsRows) {
      // (Each line says which it is, "id", or nothing for a new one: the server then changes a line where it stands,
      // and it stays the line it was for a list of them open somewhere else.)
      data.contents = [...holdsRows.children].map((row) => {
        const [id, quantity, name, model, memory, storage, notes] = ['c_id', 'c_qty', 'c_what', 'c_model', 'c_mem', 'c_sto', 'c_notes'].map((box) => row.querySelector(`[name=${box}]`).value.trim());
        return { id, quantity: quantity || 1, name, model_id: Number(model) || null, memory, storage, notes };
      }).filter((i) => i.name);          // (a line with no model named holds nothing, whatever number its hidden box holds)
    }
    if (form.fov) Object.assign(data, { aim: form.fov.checked ? compass(f.aim) : null, spread: Number(f.spread) || VIEW.spread, reach: Number(f.reach) || VIEW.reach });
    const linkRows = form.querySelector('#linkrows');
    if (linkRows) data.links = linksSaid(linkRows);
    const cableRows = form.querySelector('#cablerows');
    if (cableRows) {
      data.cables = [...cableRows.children].filter((row) => !row.querySelector('[name=k_remove]').checked).map((row) => {
        const box = (name) => row.querySelector(`[name=${name}]`);
        const to = box('k_to').value;
        return { ...(row.dataset.id ? { id: Number(row.dataset.id) } : {}), kind: box('k_kind').value, notes: box('k_notes').value.trim(),
          ...(to === 'new' ? { new_jack: box('k_new').value.trim() } : to[0] === 'j' ? { to_jack: Number(to.slice(1)) } : { to_device: Number(to.slice(1)) || null }) };
      });
      const open = [...cableRows.querySelectorAll('[name=k_to]')].find((pick) => !pick.value && !pick.closest('.cablerow').querySelector('[name=k_remove]').checked);
      if (open) { open.focus(); window.tell('Select what the cable connects to, or delete the cable.', 'Not saved'); return null; }
    }
    // Its address, for a login shown addresses; its connection, for one shown the wiring (a panel or a shelf has neither).
    if (form.ip) Object.assign(data, { ip: f.connection === 'none' ? '' : f.ip, dhcp: form.dhcp.checked, subnet: f.subnet, gateway: f.gateway });
    if (form.mac) data.mac = f.mac;
    if (!form.connection) return data;
    data.connection = f.connection;
    if (f.connection !== 'wired') return data;
    if (f.into === 'jack' && f.jack_id === 'new' && !f.jack.trim()) { form.jack.focus(); return null; }
    const direct = { switch: Number(f.switch) || null, port: f.port, enabled: onOff(f.enabled), vlan: f.vlan };
    data.wiring = f.into === 'jack' ? (f.jack_id === 'new' ? { jack: f.jack } : { jack_id: Number(f.jack_id) })
      : f.into === 'panel' ? { ...direct, panel: Number(f.panel) || null, panel_port: f.panel_port }
        : f.into === 'switch' ? direct : {};
    data.route_notes = f.route_notes;
    return data;
  }

  // The device form's moving parts: fields that come and go with the kind of connection, and the suggestions.
  function wireConnectionFields(form, d) {
    if (!form.connection) return;
    const showKind = () => {            // Wi-Fi has no cable to describe; off the network has no address either
      $('wiredfields').hidden = form.connection.value !== 'wired';
      if ($('secnet')) $('secnet').hidden = form.connection.value === 'none';          // (for a login shown addresses)
    };
    const offerPorts = () => offerFreePorts(form, d.choices);
    const showInto = () => {            // only the fields that belong to the chosen kind of connection
      form.querySelectorAll('[data-for]').forEach((el) => { el.hidden = !el.dataset.for.split(' ').includes(form.into.value); });
      const j = floor.jacks.find((x) => String(x.id) === form.jack_id.value);
      $('newjack').hidden = form.jack_id.value !== 'new';
      $('jackgoes').innerHTML = j ? `Connects to: ${jackChain(j, d.choices)}. <a href="#" data-jack="${j.id}">Open the jack</a> to change this.`
        : 'The new jack is placed next to this device. Open it afterward to record where it connects.';
    };
    form.showConnection = showKind;
    form.connection.addEventListener('change', showKind);
    form.panel.addEventListener('change', offerPorts);
    form.switch.addEventListener('change', offerPorts);
    form.into.addEventListener('change', showInto);
    form.jack_id.addEventListener('change', showInto);
    showKind(); offerPorts(); showInto();
  }

  // "Record a panel port", under a patch panel's table of ports.
  function wirePanelPortForm(pf, d, patch) {
    const sync = () => {
      $('pponfields').hidden = pf.state.value !== 'on';
      $('freeports2').innerHTML = suggestions(d.choices.free[pf.switch.value]);
    };
    pf.state.addEventListener('change', sync);
    pf.switch.addEventListener('change', sync);
    sync();
    pf.addEventListener('input', () => { pf.classList.toggle('dirty', Boolean(pf.port.value.trim())); told(); });       // (so leaving it is asked about, and the bar's Save and Undo act on it)
    pf.addEventListener('reset', () => setTimeout(() => { pf.classList.remove('dirty'); if (pf.isConnected) sync(); told(); }));          // (emptied on the way to somewhere else, the panel may have been drawn again by now)
    $('panelports').addEventListener('click', (e) => {          // a port number in the table loads that port
      const b = e.target.closest('button[data-row]');
      if (!b) return;
      const row = d.panel_ports[Number(b.dataset.row)];
      pf.port.value = row.port;
      pf.state.value = row.state === 'unknown' && !row.jack ? 'on' : row.state;
      pf.switch.value = row.uplink ? row.uplink.switch_id : '';
      pf.switch_port.value = row.uplink && !row.uplink.unknown ? row.uplink.port : '';
      sync();
      pf.scrollIntoView({ block: 'nearest' });
      (pf.state.value === 'on' ? pf.switch : pf.state).focus();
    });
    // What it says of a port, as the server takes it. Its own button records that at once (and the floor is read
    // again: a jack on that port is now on, or off; false if it was refused); the bar's Save sends it with the rest.
    pf.said = () => { const f = formData(pf); return { port: f.port, state: f.state, switch: Number(f.switch) || null, switch_port: f.switch_port }; };
    pf.record = async () => {
      if (pf.recording) return false;           // (pressed twice: the first is on its way)
      pf.recording = true;
      try {
        await patch({ panel_port: pf.said() });
      } catch { return false; } finally { pf.recording = false; }
      pf.classList.remove('dirty');
      told();
      return true;
    };
    pf.addEventListener('submit', (e) => {
      // Its own button records the port and nothing else. The bar's Save (or Ctrl+S, or "Save and leave") saves
      // everything, this port with it, as it does from any form of the map.
      if (!e.submitter) { submitted(e); return; }
      e.preventDefault();
      window.afterSave = null;
      const go = async () => { if (pf.classList.contains('dirty') && await pf.record()) reopen(); };        // (not a second time, if "Save and leave" has just recorded it with the rest)
      // The panel is drawn again afterward, and its own form above may have something typed and not saved: that is asked about first.
      if (window.askToLeave && [...panel.querySelectorAll('form.dirty')].some((form) => form !== pf)) window.askToLeave(go); else go();
    });
  }

  function wireDeviceForm(d) {
    const { id } = d;
    const local = floor.devices.find((x) => x.id === id);
    const patch = async (data) => { await call('PATCH', `/api/devices/${id}/`, data); await refresh(); };        // (a panel's port, recorded at once)
    const form = $('deviceform');
    wireConnectionFields(form, d);
    watchChanges(form);
    const who = form.elements.namedItem('person');
    if (who?.tagName === 'SELECT') {          // (see everyone: filled as it is pressed, reached with the keyboard, or set from elsewhere)
      let full = false;
      who.fill = () => {
        if (full) return;
        full = true;
        const now = who.value;
        who.innerHTML = options(everyone(), d.person || '');
        who.value = now;
      };
      ['pointerdown', 'focus', 'keydown'].forEach((type) => who.addEventListener(type, who.fill));
    }
    if (form.fov) {                 // a camera: the cone on the map follows its boxes as they are changed, and the handle aims it
      const follow = () => {
        if (form.fov.checked && form.aim.value === '') form.aim.value = compass(aimAtRoom(local));
        $('fovfields').hidden = !form.fov.checked;
        const shown = { ...local, aim: form.fov.checked ? compass(form.aim.value) : null, spread: Number(form.spread.value) || VIEW.spread, reach: Number(form.reach.value) || VIEW.reach };
        previewed = local;
        drawCone(shown);
        showAimHandle(local, shown);
      };
      ['fov', 'aim', 'spread', 'reach'].forEach((name) => form[name].addEventListener('input', follow));
      form.mapAim = `${local.aim} ${local.reach}`;          // (where the map has its view, as this form last knew it: see syncAim)
      aimFollow = follow;
      follow();
    }
    // Always one empty line to type the next thing into, and only one: a line emptied again (by hand, or by Undo)
    // does not leave a second one under it.
    const oneSpare = (rows) => {
      const empty = (row) => Boolean(row) && !row.hasAttribute('data-had') && [...row.querySelectorAll('input, textarea')].every((box) => !box.value.trim());
      while (empty(rows.lastElementChild) && empty(rows.lastElementChild.previousElementSibling) && !rows.lastElementChild.contains(document.activeElement)) rows.lastElementChild.remove();
    };
    const itemRows = $('holds');          // (what a cart or a shelf holds, line by line: not the helper that asks whether a device holds devices)
    // (A line taken off is one whose model is empty: hidden while it is, so Undo, which puts the model back, brings it back.)
    const shown = (row) => { row.hidden = row.hasAttribute('data-had') && !row.querySelector('[name=c_what]').value.trim(); };
    const after = (row) => { for (let at = row.nextElementSibling; at; at = at.nextElementSibling) if (!at.hidden) return at; return itemRows.lastElementChild; };
    // The picture of each model the form has shown or been given, by its number (in the hidden box beside the model's):
    // a model put back (Undo) shows its own again.
    const pictures = new Map([[d.model_id, d.picture], ...d.contents.map((i) => [i.model_id, i.picture])].filter(([id, pic]) => id && pic).map(([id, pic]) => [String(id), pic]));
    const pictureOf = (box) => {
      const id = box.nextElementSibling?.value || '';
      if (box.dataset.picture !== undefined) {         // (just picked: the picker says what it looks like)
        if (id && box.dataset.picture) pictures.set(id, box.dataset.picture);
        delete box.dataset.picture;
      }
      return (id && pictures.get(id)) || '';
    };
    itemRows?.addEventListener('input', (e) => {
      const rows = e.currentTarget;
      if (rows.lastElementChild.querySelector('[name=c_what]').value.trim()) rows.insertAdjacentHTML('beforeend', itemRow({}, likelyKinds(types.get(d.type) || {}, true)));
      oneSpare(rows);
      const row = e.target.closest('.held');
      if (row) shown(row);
    });
    itemRows?.addEventListener('change', (e) => {       // a model picked or put back: its picture, where the line's picture is
      if (e.target.name !== 'c_what') return;
      const row = e.target.closest('.held');
      const pic = pictureOf(e.target);
      row.firstElementChild.outerHTML = pic ? `<img class="thumb" src="${esc(pic)}" alt="">` : '<span class="nopic"></span>';
      if (e.target.value) row.toggleAttribute('data-had', true);          // (picked here: taken off as any other line is)
      const had = row.contains(document.activeElement);
      shown(row);
      if (row.hidden && had) after(row).querySelector('[name=c_what]').focus();          // (the keyboard is not left in a line put away)
    });
    itemRows?.addEventListener('click', (e) => {
      const row = e.target.closest('.held');
      if (e.target.closest('[data-unhold]')) {          // taken off: its model emptied, a step for Undo as any box changed is
        if (e.detail > 1) return;                       // (a second click of a double one would take off the line moved up under it)
        const what = row.querySelector('[name=c_what]');
        what.value = '';
        row.querySelector('[name=c_model]').value = '';
        what.dispatchEvent(new Event('input', { bubbles: true }));
        what.dispatchEvent(new Event('change', { bubbles: true }));
      } else if (e.target.closest('[data-more]')) {      // its small print, where it goes
        row.querySelector('.itemmore').hidden = false;
        e.target.closest('[data-more]').remove();
        row.querySelector('[name=c_mem]').focus();
      }
    });
    form.model?.addEventListener('change', () => {         // its model's picture, at the head, as it will be once saved
      const shot = form.querySelector('.head .headshot');
      const pic = pictureOf(form.model);
      shot.src = pic;
      shot.hidden = !pic;
    });
    $('linkrows')?.addEventListener('input', (e) => {    // likewise for its links
      const rows = e.currentTarget;
      if (rows.lastElementChild.querySelector('[name=w_at]').value.trim()) rows.insertAdjacentHTML('beforeend', linkRow({}));
      oneSpare(rows);
    });
    // A device goes by its type until it says otherwise. So when its type is changed here, lines that are still
    // as the old type has them become as the new one has them: what the form shows is what Save will keep.
    // (Heard on the form, after the form's own listeners: the change of type is a step for Undo before the lines
    // follow it, and Undo, putting the type back, brings the lines back the same way.)
    let typeWas = form.type.value;
    // (Its connection likewise, while it is the type's own: not one chosen here or before, nor where an address or
    // wiring is recorded, which a type's usual connection does not take off it.)
    const usual = (id) => (types.get(Number(id)) || {}).connection;
    const usualDhcp = (id) => Boolean((types.get(Number(id)) || {}).dhcp);
    let asType = Boolean(form.connection) && d.connection === usual(d.type) && !d.wiring.uplink && !d.wiring.jack;
    let dhcpAsType = Boolean(form.dhcp) && d.dhcp === usualDhcp(d.type);
    form.connection?.addEventListener('change', () => { asType = false; });
    form.dhcp?.addEventListener('change', () => { dhcpAsType = false; });
    const plugged = () => (form.connection.value === 'wired' && form.into.value) || form.ip?.value.trim();
    const mark = $('typemark');
    const showType = () => {
      const now = types.get(Number(form.type.value)) || {};
      mark.firstElementChild.outerHTML = badge(now);
      mark.title = typeSaid(now);
      mark.setAttribute('aria-label', `Type: ${now.name || 'none'}`);
      mark.toggleAttribute('data-changed', !asDrawn(form.type));
      mark.closest('.head').style.setProperty('--tint', safeColor(now.color, tone('of-device')));
      $('typepop').querySelectorAll('button[data-type]').forEach((choice) => { if (choice.dataset.type === form.type.value) choice.setAttribute('aria-current', 'true'); else choice.removeAttribute('aria-current'); });
    };
    $('typepop').addEventListener('click', (e) => {
      const chosen = e.target.closest('button[data-type]');
      if (!chosen) return;
      $('typepop').hidePopover();
      mark.focus({ preventScroll: true });
      if (chosen.dataset.type === form.type.value) return;
      form.type.value = chosen.dataset.type;
      form.type.dispatchEvent(new Event('input', { bubbles: true }));        // (as a box chosen from says it: the form's Save and Undo, and the lines that go by the type, follow)
      form.type.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const followType = () => {
      showType();
      const rows = $('linkrows');
      if (rows && JSON.stringify(linksSaid(rows)) === JSON.stringify(typeLinks(typeWas))) {
        rows.innerHTML = [...typeLinks(form.type.value), {}].map(linkRow).join('');
        form.dispatchEvent(new Event('input', { bubbles: true }));
        form.held();
      }
      const now = usual(form.type.value);
      const lease = usualDhcp(form.type.value);
      const leased = dhcpAsType && lease !== form.dhcp.checked;
      if (asType && now && (now !== form.connection.value || leased) && !plugged()) {
        form.connection.value = now;
        if (leased) form.dhcp.checked = lease;
        form.showConnection();
        form.dispatchEvent(new Event('input', { bubbles: true }));
        form.held();
      }
      typeWas = form.type.value;
    };
    form.addEventListener('change', (e) => { if (e.target === form.type) followType(); });
    form.addEventListener('input', (e) => { if (e.target === form.type) showType(); });          // (set without a choice made here: put back after a save that came between, keepPlace)
    // A model picked is a kind of device already: its type comes with it, in the same step for Undo (the two stand in
    // one line, which Undo puts back together), and the lines follow the type once that step has been taken.
    form.model?.addEventListener('change', () => {
      const kind = form.model.dataset.kind;
      delete form.model.dataset.kind;
      const t = typeOfKind(kind);
      if (t && String(t.id) !== form.type.value) { form.type.value = String(t.id); queueMicrotask(followType); }
    });
    // Other cables: lines come and go, and what a line can be plugged into follows its kind.
    const cableRows = $('cablerows');
    if (cableRows) {
      const changed = () => form.dispatchEvent(new Event('input', { bubbles: true }));
      const fit = (row) => { row.querySelector('[name=k_new]').hidden = row.querySelector('[name=k_to]').value !== 'new'; };
      cableRows.querySelectorAll('.cablerow').forEach(fit);
      cableRows.addEventListener('change', (e) => {
        const row = e.target.closest('.cablerow');
        if (e.target.name === 'k_kind') row.querySelector('[name=k_to]').innerHTML = cableEnds(e.target.value, d, '');
        fit(row);
      });
      $('addcable').addEventListener('click', () => {
        const kind = likelyCable(types.get(local.type) || {});
        cableRows.insertAdjacentHTML('beforeend', cableRow({ kind }, d));
        const row = cableRows.lastElementChild;
        // The likeliest thing in the room is offered: a phone's jack, the projector or screen a player is shown on.
        const likely = kind === 'phone' ? floor.jacks.find((j) => j.cable === 'phone' && j.room === local.room)
          : kind === 'hdmi' ? floor.devices.find((x) => x.id !== id && x.room === local.room && ['projector', 'display'].includes((types.get(x.type) || {}).icon)) : null;
        if (likely) row.querySelector('[name=k_to]').value = likely.key;
        fit(row);
        changed();
        form.held();
        typedStep(form, 'adding a cable', () => { row.remove(); changed(); form.held(); });
        row.querySelector('[name=k_to]').focus();
      });
    }
    // What Save sends for it (see saveEverything): what the form now says that it did not say when it was opened.
    const first = deviceAnswers(form) || {};
    form.answers = async () => {
      const now = deviceAnswers(form);
      if (!now) return null;
      const data = portsOwn(changedOnly(now, first), first);
      if (data.connection && data.connection !== 'wired' && (d.wiring.uplink || d.wiring.jack)
        && !await window.ask('This clears the recorded connection (jack, switch and port).', { title: 'Clear the connection?', ok: 'Clear and save' })) return null;
      return { kind: 'devices', id, data };
    };
    form.addEventListener('submit', submitted);
    // A route bar's buttons: under Other cables they are that line's cable's, elsewhere the network cable's.
    form.addEventListener('click', (e) => {
      const button = e.target.closest('button[data-route]');
      const o = button && routed().find((x) => x.key === button.closest('.routebar').dataset.of);
      if (!o) return;
      if (o.kind === 'c') routeDo(button.dataset.route, o, o.far, { cable: o.id }); else routeDo(button.dataset.route, o, goalOfDevice(d.wiring), { device: id });
    });
    $('movedevice').addEventListener('click', () => startMoving(local));
    $('deldevice').addEventListener('click', async () => {
      // What goes with it, or is left hanging by it, is said before it is deleted.
      const also = [d.feeds.length && `${howMany(d.feeds.length, 'device')} recorded as plugged into it will become untraced`,
        d.feeds_jacks.length && `${howMany(d.feeds_jacks.length, 'wall jack')} wired to it will lose that wiring`,
        d.cables.length + d.cables_in.length && `the ${howMany(d.cables.length + d.cables_in.length, 'other cable')} recorded to or from it will be deleted with it`,
        d.contents.length && `the ${howMany(d.contents.length, 'item')} recorded in it will be deleted with it`,
        d.files.length && `its ${howMany(d.files.length, 'file')} (${d.files.slice(0, 3).map((f) => f.filename).join(', ')}${d.files.length > 3 ? ` and ${d.files.length - 3} more` : ''}) will be deleted with it`,
        heldIn(local).length && (holds(local) ? `the ${howMany(heldIn(local).length, 'device')} in it will stay where it stands, each with a marker of its own`
          : `the next device in its stack, ${inOrder(local)[1].name}, will be its top`)].filter(Boolean).join(', and ');
      if (!await window.ask(`${also ? `${also[0].toUpperCase()}${also.slice(1)}. ` : ''}This cannot be undone.`, { title: `Delete ${d.name}?`, ok: 'Delete', danger: true })) return;
      await call('DELETE', `/api/devices/${id}/`);
      forget('devices', id);
      if (markers.get(id)) deviceGroup.removeLayer(markers.get(id));
      markers.delete(id);
      previewed = aimFollow = null;
      drawCone({ id, aim: null });
      forgetRoute(local);
      floor.devices = floor.devices.filter((x) => x.id !== id);
      await refresh();       // what was plugged into it is no longer traced, and its ports are gone
      showFloorSummary();
    });
    if ($('ppform')) wirePanelPortForm($('ppform'), d, patch);
  }

  async function showDevice(id) {
    bringOut(floor.devices.find((x) => x.id === id));
    const mine = opening();
    raiseSheet();
    let d;
    try { d = await call('GET', `/api/devices/${id}/${editing ? '?edit=1' : ''}`); } catch { return; }       // (it has been said)
    if (mine !== wanted) return;         // something else was opened while this was on its way
    reopen = () => showDevice(id);
    const again = selectedKey === `d${id}`;       // the same device, shown afresh (saved, moved, undone): the panel keeps its place
    // Lit with it: what lands on it, the jack it is plugged into, its other cables and the jacks those lead to.
    const jacksOfIt = [...d.feeds_jacks, ...(d.wiring.jack_id ? [d.wiring.jack_id] : []), ...d.cables.map((c) => c.to_jack).filter(Boolean)];
    choose(`d${id}`, [...d.feeds.map((x) => `d${x}`), ...jacksOfIt.map((x) => `j${x}`), ...cableKeys([id], d.feeds_jacks)]);
    // (Another device: the panel follows in the next frame, once the browser has laid out what marking it changed on
    // the map, a holder fanned out about its marker, rather than in the same moment, asked as the panel is measured.)
    if (!again) { await nextFrame(); if (mine !== wanted) return; }
    const t = types.get(d.type) || { name: '', color: tone('of-device') };
    const carry = keepPlace();
    fill(deviceHtml(d, t), { top: !again });
    if (editing && floor.devices.some((x) => x.id === id)) wireDeviceForm(d);
    carry();
    arrived();
  }

  // ---------- a wall jack ----------
  // Another jack on the same wall plate: same spot, same cable path, next letter.
  const addToPlate = (sibling) => tracked('adding a jack to a wall plate', async () => {
    const made = await call('POST', '/api/jacks/', {
      floor: floor.id, kind: sibling.cable, x: sibling.x, y: sibling.y, route: sibling.route, route_notes: sibling.route_notes,
      wiring: { state: 'unknown', panel: sibling.panel },
    });
    await refresh();
    showJack(made.id);
  });

  // A plate opens on its first jack; its other jacks stand about it in the panel's stack.
  const showPlate = (first) => showJack(byName(plateOf(first))[0].id);

  // The same layout looking and editing: label, where it is wired, whether it is on, notes, what is plugged in.
  function jackHtml(j, group) {
    const up = j.uplink;
    const w = kindOfCable(j.kind);                // (what the server calls its kind: the kind of cable it is for)
    const none = [['', 'None / not traced']];
    const mine = floor.jacks.find((x) => x.id === j.id) || {};
    // What a jack that is not building wiring could run to: the devices on this floor, those in its room first.
    const devices = byName(floor.devices);
    const ends = (list) => list.map((x) => `<option value="${x.id}" ${x.id === j.panel && !w.toPanel ? 'selected' : ''}>${esc(x.name)}</option>`);
    const elsewhere = !w.toPanel && j.panel && !devices.some((x) => x.id === j.panel) ? `<option value="${j.panel}" selected>${esc(j.panel_name)}</option>` : '';
    // On = patched to a switch at the panel. Off = wired to the panel but left unpatched.
    const patched = !w.toPanel ? '' : up ? `<div class="fact ${up.unknown && !up.hidden ? 'untraced' : ''}"><span>On · patched to</span>
        ${uplinkHtml(up)}</div>`
      : j.state === 'on' ? '<div class="fact untraced"><span>On</span> <b>Patched, switch unknown</b></div>'
        : j.state === 'off' ? `<div class="fact"><span>Off</span> <b>Not patched at the panel</b>
          <div class="via">The cable is still in place. Patch it at the panel to activate it.</div></div>`
          : '<div class="fact untraced"><span>Status</span> <b>Not checked</b></div>';
    // The other jacks of its plate are this level's choices, as a level's choices are on every page (stack.py): each
    // stands about the one open as a small row, in their order; with Edit on, one more row adds a jack to the plate.
    const pick = (x) => `<a class="layer pick" href="#" data-jack="${x.id}" data-plate data-layer="j${x.id}" title="${esc(jackName(x))}, ${jackState(x.cable, x.state)}">
      <span class="tile-icon">${iconSvg(jackIcon([x.cable]))}</span><span class="grow"><b>Jack ${esc(x.label)}</b>
      <small>${x.cable !== 'network' ? esc(kindOfCable(x.cable).label) : x.panel_port ? `port ${esc(x.panel_port)}` : 'no port'}</small></span></a>`;
    const at = group.findIndex((x) => x.id === j.id);
    const head = `<div class="head neutral" data-layer="j${j.id}"><div class="jack big ${j.state}">${iconSvg(jackIcon([j.kind]))}</div>
      <div class="grow">${editing ? `<div class="titlerow"><span class="titlepre">Jack</span>
        <input type="text" class="title" name="label" value="${esc(j.label)}" aria-label="Jack label"></div>` : `<h2>Jack ${esc(j.label)}</h2>`}
      <p class="sub">${group.length > 1 ? `Wall plate with ${group.length} jacks` : 'Wall jack'}${j.kind === 'network' ? '' : ` · ${esc(w.label)}`}
        · <span class="tag ${{ on: 'good', off: 'off', unknown: 'warn' }[j.state]}">${jackState(j.kind, j.state)}</span></p></div></div>`;
    const facts = editing ? `<div class="fact"><span>Wired to</span>
          ${select('kind', 'Jack type', [...CABLES.values()].map((x) => [x.key, x.label]), j.kind)}
          <div data-kinds="panel">
            <div class="row"><label><span id="panelword">Patch panel</span><select name="panel">${options(none.concat(j.choices.panels), w.toPanel ? j.panel || '' : '')}</select></label>
              ${input('panel_port', 'Panel port', w.toPanel ? j.panel_port : '', 'text', 'list="freepanel" autocomplete="off"')}</div>
            ${datalist('freepanel')}
          </div>
          <div data-kinds="device">
            <div class="row"><label>Runs to<select name="runs_to"><option value="">Not traced</option>${elsewhere}
              ${optionGroup('In this room', ends(devices.filter((x) => x.room === mine.room)))}${optionGroup('Elsewhere on this floor', ends(devices.filter((x) => x.room !== mine.room)))}</select></label>
              ${input('input', 'Input', w.toPanel ? '' : j.panel_port, 'text', 'autocomplete="off" placeholder="e.g. HDMI 1"')}</div>
          </div>
          <div class="sublabel">Cable route</div>
          ${routeBar(mine.key ? mine : { ...j, key: `j${j.id}` }, j.kind)}
          <label>Route notes ${notesBox('route_notes', j.route_notes, { hint: 'e.g. up the wall, above the hall ceiling, into the lab' })}</label></div>
        <div class="fact" data-kinds="panel"><span>Status</span>
          ${select('state', 'Jack status', [['unknown', 'Not checked'], ['off', 'Off – not patched'], ['on', 'On – patched']], w.toPanel ? j.state : 'unknown')}
          <div id="onfields">
            <div class="row">${select('switch', 'Switch or router', none.concat(j.choices.switches), up ? up.switch_id : '')}
              ${input('port', 'Switch port', up && !up.unknown ? up.port : '', 'text', 'list="freeports" autocomplete="off" placeholder="Unknown"')}</div>
            ${datalist('freeports')}
            <div class="row">${select('enabled', 'Switch port status', [['', 'Unknown'], ['on', 'Enabled'], ['off', 'Disabled']], up ? asOnOff(up.enabled) : '')}
              ${input('vlan', 'VLAN', up ? up.vlan : '')}</div>
          </div></div>`
      : `<div class="fact ${j.panel_name ? '' : 'untraced'}"><span>${w.toPanel ? 'Wired to' : 'Runs to'}</span>
          <b>${j.panel_name ? `${deviceLink({ id: j.panel, floor: j.panel_floor, name: j.panel_name })}${j.panel_port ? ` ${w.toPanel ? 'port' : 'input'} ${esc(j.panel_port)}` : ''}` : 'Not traced'}</b>${cableNotes(j)}</div>
        ${patched}`;
    const add = editing ? `<button type="button" class="layer pick" id="addtoplate"><span class="tile-icon">${ui('plus')}</span><span class="grow"><b>Add a jack</b> <small>to this plate</small></span></button>` : '';
    const before = at < 0 ? [] : group.slice(0, at);
    const others = at < 0 ? group.filter((x) => x.id !== j.id) : group.slice(at + 1);
    const level = before.length || others.length || editing ? `<div class="levels">${before.map(pick).join('')}${head}${others.map(pick).join('')}${add}</div>` : head;
    const body = `${level}${photoBox('jacks', j)}<div class="facts">${facts}</div>
      ${details ? `<div class="lines">${line('Notes', 'notes', j.notes, { notes: true })}</div>` : ''}
      <h3>Connected devices</h3>${j.devices.length ? deviceLinks(j.devices) : `<p class="hint">None recorded. To connect a device, open it and ${j.kind === 'network'
    ? 'set Connected to: Wall jack' : `add ${/^[aeiou]/i.test(w.label) || w.key === 'hdmi' ? 'an' : 'a'} ${esc(w.label)} cable under Other cables`}.</p>`}`;
    return trail(mine.room ?? j.room, null, `j${j.id}`) + (editing ? `<form id="jackform" data-of="j${j.id}">${body}${
      saveBar(`<button type="button" id="deljack" class="danger">${ui('trash')} Delete</button>`)}</form>` : body);
  }

  // Wires the jack form: which of its boxes show follows the jack type and whether it is on, and the ports offered follow the panel chosen.
  function wireJackForm(j) {
    const { id } = j;
    const local = floor.jacks.find((x) => x.id === id);
    const jf = $('jackform');
    watchChanges(jf);
    const offerPorts = () => offerFreePorts(jf, j.choices);
    const showOn = () => { $('onfields').hidden = jf.state.value !== 'on'; };
    const showKind = () => {            // building wiring runs to a panel port and is patched on from there; any other jack runs to a device
      const wall = kindOfCable(jf.kind.value).toPanel;
      jf.querySelectorAll('[data-kinds]').forEach((el) => { el.hidden = (el.dataset.kinds === 'panel') !== wall; });
      $('panelword').textContent = jf.kind.value === 'network' ? 'Patch panel' : 'Panel or block';
    };
    jf.panel.addEventListener('change', offerPorts);
    jf.switch.addEventListener('change', offerPorts);
    jf.state.addEventListener('change', showOn);
    jf.kind.addEventListener('change', showKind);
    offerPorts(); showOn(); showKind();
    const answers = () => {
      const f = formData(jf);
      return { label: f.label, kind: f.kind, notes: f.notes, route_notes: f.route_notes, wiring: kindOfCable(f.kind).toPanel ? {
        state: f.state, panel: Number(f.panel) || null, panel_port: f.panel_port,
        switch: Number(f.switch) || null, port: f.port, enabled: onOff(f.enabled), vlan: f.vlan,
      } : { panel: Number(f.runs_to) || null, panel_port: f.input } };
    };
    const first = answers();
    jf.answers = async () => ({ kind: 'jacks', id, data: portsOwn(changedOnly(answers(), first), first) });       // what Save sends for it (see saveEverything)
    jf.addEventListener('submit', submitted);
    jf.addEventListener('click', (e) => {            // the route bar
      const button = e.target.closest('button[data-route]');
      if (button) routeDo(button.dataset.route, local, floor.devices.find((x) => x.id === local.panel) || null, { jack: id });
    });
    $('addtoplate').addEventListener('click', () => guard(() => addToPlate(local)));
    $('deljack').addEventListener('click', async () => {
      if (!await window.ask(j.kind === 'network' ? 'Devices connected to it will become untraced.' : 'Cables recorded as plugged into it will be deleted with it.',
        { title: `Delete jack ${j.label}?`, ok: 'Delete', danger: true })) return;
      await call('DELETE', `/api/jacks/${id}/`);
      forget('jacks', id);
      await refresh();
      showFloorSummary();
    });
  }

  async function showJack(id) {
    bringOut(floor.jacks.find((x) => x.id === id));
    const mine = opening();
    raiseSheet();
    let j;
    try { j = await call('GET', `/api/jacks/${id}/${editing ? '?edit=1' : ''}`); } catch { return; }          // (it has been said)
    if (mine !== wanted) return;         // something else was opened while this was on its way
    reopen = () => showJack(id);
    const again = selectedKey === `j${id}`;
    choose(`j${id}`, [...j.devices.filter((d) => d.by === 'network').map((d) => `d${d.id}`), ...cableKeys([], [id])]);
    const carry = keepPlace();
    fill(jackHtml(j, byName(plateOf(floor.jacks.find((x) => x.id === id) || j))), { top: !again });
    if (editing && floor.jacks.some((x) => x.id === id)) wireJackForm(j);
    carry();
    arrived();
  }

  // ---------- walls ----------
  // A wall is a straight run, level or upright, that two or more rooms have an edge on: the wall between two
  // classrooms, or the long side of a hall with rooms along it. Dragging its handle moves that edge of every
  // room on it at once, so one room grows as the other shrinks and nothing is left overlapping or apart.
  function findWalls() {
    const lines = new Map();
    floor.rooms.forEach((room) => room.points.forEach((a, i) => {
      const b = room.points[(i + 1) % room.points.length];
      const upright = a[0] === b[0];
      if (upright === (a[1] === b[1])) return;                 // slanted, or no length
      const at = upright ? a[0] : a[1];
      const span = upright ? [Math.min(a[1], b[1]), Math.max(a[1], b[1])] : [Math.min(a[0], b[0]), Math.max(a[0], b[0])];
      const key = `${upright ? 'x' : 'y'}:${at}`;
      if (!lines.has(key)) lines.set(key, []);
      lines.get(key).push({ room, i, upright, at, span });
    }));
    const found = [];
    lines.forEach((edges) => {
      edges.sort((p, q) => p.span[0] - q.span[0]);
      let run = [];
      let end = -Infinity;
      const close = () => {
        if (new Set(run.map((e) => e.room.id)).size > 1) {
          found.push({ upright: run[0].upright, at: run[0].at, span: [run[0].span[0], end], edges: run });
        }
      };
      edges.forEach((e) => {
        if (run.length && e.span[0] < end - 0.01) { run.push(e); end = Math.max(end, e.span[1]); return; }      // overlaps the run so far
        if (run.length) close();
        run = [e]; end = e.span[1];
      });
      if (run.length) close();
    });
    return found;
  }
  const wallLine = (w, at) => (w.upright ? [[w.span[0], at], [w.span[1], at]] : [[at, w.span[0]], [at, w.span[1]]]);     // as [lat, lng] pairs
  // The outlines of the rooms along a wall once the wall is moved to a new place: a Map of room to outline.
  function wallMoved(w, to) {
    const outlines = new Map();
    w.edges.forEach(({ room, i }) => {
      const pts = outlines.get(room) || room.points.map((p) => [...p]);
      [i, (i + 1) % pts.length].forEach((k) => { pts[k][w.upright ? 0 : 1] = to; });
      outlines.set(room, pts);
    });
    return outlines;
  }
  async function moveWall(w, to) {
    const outlines = wallMoved(w, to);
    const why = to === w.at ? '' : wontFit(outlines);
    if (why) say(why);
    if (why || to === w.at) { hand(); return; }
    roomSteps += 1;
    try {
      await tracked('moving a wall', async () => {       // every room along it together: all of them, or (the message has been shown) none
        if (await tryOn({ rooms: Object.fromEntries([...outlines].map(([room, points]) => [room.id, points])) })) panelFollows(false);
      });
    } finally {                     // (however it came out, the room is taken in hand again: see resting)
      roomSteps -= 1;
      hand();
    }
  }

  // ---------- a room in hand ----------
  // With Edit on, the room that is open in the panel is in hand: it is changed where it stands, by what is taken
  // hold of, and there is no tool to pick up first.
  //   the room itself    dragged, it moves, and is pulled flush with the rooms beside it (snapMove)
  //   a corner           dragged, it reshapes the room, and only that room; it snaps to what is near. (The
  //                      library's own corners: an upright rectangle stays one. Any other shape has a mark
  //                      between each two that gives it one more there, clicked or dragged out, and loses the
  //                      corner that is right-clicked.)
  //   a wall             dragged by the handle on it, it slides across itself. A wall that other rooms have an
  //                      edge on takes them along, so that one grows as the other shrinks and nothing is left
  //                      overlapping or apart.
  //   the round handle   dragged, it rotates the room about its middle, five degrees at a time.
  // Alt held (Option, on a Mac) means one thing throughout, this room alone: it is not pulled flush, its corner
  // does not snap, and only its own side of a shared wall moves. The key counts from the moment it is pressed,
  // so it can be pressed once the thing is held (a desktop that keeps Alt and a drag for moving windows never
  // sees it that way). Esc under a drag stops the drag.
  // Each change is a step for Undo like any other on the map, and waits for Save. Nothing here is known only to
  // those who have been told: the line at the foot of the map names what can be dragged, and the key, for as long
  // as a room is in hand; every handle and mark says what it is for in its title; the wall that is being dragged
  // says who moves with it; and the help block has all of it at length.
  const handGroup = L.layerGroup().addTo(map);
  const ALT = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? 'Option' : 'Alt';
  const MOD = ALT === 'Option' ? '⌘' : 'Ctrl';           // (Ctrl+S and Ctrl+Z are ⌘S and ⌘Z there, as ui.js takes them)
  const TURN = Math.PI / 36;        // five degrees
  let inHand = null;                // { room, layer, held, off }: the room in hand, what of it is being dragged, and how it is let go of
  let roomSteps = 0;                // how many steps of a room in hand are being worked out
  const byFinger = () => window.matchMedia('(pointer: coarse)').matches;        // (no keys to hold)
  const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);
  // How a tool in hand (placing, moving, drawing a room, measuring) is let go of, as the end of what the foot of the
  // map says of it: Esc, or by finger its button pressed again. (A move has no button: by finger it is let go of by
  // opening something else, and nothing is said.)
  const stopSaid = (button = true) => (!byFinger() ? ' Press Esc to stop.' : button ? ' Tap the button again to stop.' : '');
  const handSays = () => (byFinger() ? 'Drag the room, a corner, a wall handle, or the round handle.'
    : `Drag the room to move it, a corner to reshape it, a wall handle to slide that wall, or the round handle to rotate it. Hold ${ALT} to turn off snapping and move only this room's side.`);
  // What a press is not to be taken for where it is let go, by the map or by whatever lies there: the press that
  // only brought the outdoor areas back (see hand), and the letting go of something that did not stay under the
  // pointer (a wall's handle slides only across its wall, a corner snaps away, a room is dragged as a whole). A
  // mouse is clicked as it is let go, a finger's tap a moment later; a right-click's menu is an event of its own;
  // and under a finger the touch itself is kept from the map library, which would drag the map by it. The next
  // press is a new one.
  let hush = false;
  let hushPress = false;            // the press that asked for it is still on
  let hushEnds = 0;
  let pressOn = null;               // the pointer that is down on the map, while one is
  const hushFor = (ms) => { hush = true; hushPress = false; clearTimeout(hushEnds); hushEnds = setTimeout(() => { hush = false; }, ms); };
  map.getContainer().addEventListener('pointerdown', (e) => {
    hush = hushPress = false;
    clearTimeout(hushEnds);
    if (e.isPrimary) pressOn = e.pointerId;
    if (inHand && !inHand.held && inHand.pressed) {           // (a press on the room in hand whose letting go never came: the map is given back)
      inHand.pressed();
      if (inHand.stale) hand();
    }
  }, true);
  ['pointerup', 'pointercancel'].forEach((kind) => window.addEventListener(kind, (e) => {
    if (e.pointerId === pressOn) pressOn = null;
    if (hushPress) hushFor(e.pointerType === 'mouse' ? 0 : 400);
  }, true));
  ['click', 'contextmenu', 'touchstart'].forEach((kind) => map.getContainer().addEventListener(kind, (e) => {
    if (!hush) return;
    e.stopPropagation();
    if (e.type === 'contextmenu') e.preventDefault();
  }, true));
  // The outdoor areas are part of what a room is moved against: left off in Layers, they come back first.
  function groundsOut() {
    if (showGrounds) return false;
    const here = floor.rooms.some(outdoor);
    groundsSwitched(true);
    renderLayers();
    if (here) say('Outdoor areas are shown again: rooms are drawn and moved against them.');
    return here;
  }
  function hand() {
    handGroup.clearLayers();
    if (inHand) { inHand.off(); inHand = null; }
    const room = editing && floor && roomOpen ? floor.rooms.find((r) => r.id === roomOpen) : null;
    const layer = room && roomLayers.get(room.id);
    if (!layer || !map.hasLayer(layer) || routing || placing || measuring || drawingRoom()) { toolSays(); return; }
    const el = layer.getElement();
    const box = map.getContainer();
    // held: while something of it is being dragged, what the end of that takes back, however it ends. Under a
    // drag the map keeps still (no wheel or swipe: see mapGestures; no second finger's pinch), since a handle
    // would no longer be under the pointer; the handles are not drawn again (see the zoom, below); and a room
    // let go of in the middle of one is as it was. pressed: the same for a press on the room that is not yet a drag.
    // resting: what was just done to it is being worked out (see tracked), and until the last such step has landed,
    // and taken it in hand again as it then stands, a press on anything of it does nothing: no step is begun on
    // what a step is changing.
    const mine = { room, layer, held: null, pressed: null, resting: roomSteps > 0, stale: false };
    mine.rest = () => { mine.resting = true; };
    const pinches = map.touchZoom?.enabled();
    // (Under a drag, three things are kept from the map library and the browser. The other button: the library
    // takes any press for the start of a new drag and any letting go for the end of this one, and then ends it
    // without a word; and its menu would have the button that is down let go of into it. The keys that move the
    // map. Should a drag end unsaid all the same, the letting go of its pointer finds it still held a moment
    // later, and it is as it was.)
    const MAP_KEYS = Object.values(map.keyboard?.keyCodes || {}).flat();          // (the library's own table: it goes by the keys' numbers)
    const others = (e) => {
      if (e.type === 'contextmenu') e.preventDefault();
      if (e.type === 'contextmenu' || (e.type === 'keydown' ? MAP_KEYS.includes(e.keyCode) : e.button)) e.stopPropagation();
    };
    let by = null;                      // the pointer that is dragging
    const MOMENT = 250;                 // (the moment later at which a drag that ended unsaid is found still held, ms)
    const unsaid = (e) => {
      if (e.pointerId !== by) return;
      const was = mine.held;
      setTimeout(() => { if (inHand === mine && mine.held && mine.held === was) hand(); }, MOMENT);
    };
    const watch = (on) => {
      ['mousedown', 'mouseup', 'contextmenu', 'keydown'].forEach((kind) => window[on ? 'addEventListener' : 'removeEventListener'](kind, others, true));
      ['pointerup', 'pointercancel'].forEach((kind) => window[on ? 'addEventListener' : 'removeEventListener'](kind, unsaid, true));
    };
    const hold = (undo = () => {}) => { mine.held = undo; by = pressOn; if (pinches) map.touchZoom.disable(); watch(true); };
    const letGo = () => { const undo = mine.held; mine.held = null; undo?.(); if (pinches) map.touchZoom.enable(); watch(false); };
    const only = (keep) => handGroup.eachLayer((one) => { if (one !== keep) handGroup.removeLayer(one); });       // while one thing is dragged, the rest are out of the way
    // Alt, pressed or let go of while something is held, counts from that moment (told); and it is kept from the
    // browser, which takes Alt pressed and let go of by itself as a call for its own menu.
    const altKeys = (told) => {
      const key = (e) => { if (e.key !== 'Alt') return; e.preventDefault(); told(e.type === 'keydown'); };
      const keys = (on) => ['keydown', 'keyup'].forEach((kind) => window[on ? 'addEventListener' : 'removeEventListener'](kind, key, true));
      keys(true);
      return (held) => {
        keys(false);
        if (held) window.addEventListener('keyup', (e) => { if (e.key === 'Alt') e.preventDefault(); }, { capture: true, once: true });      // (let go of after what it was held for: still no call for the menu)
      };
    };

    // ---- a press on anything of it that is not to do what it otherwise would. While it rests, a press does
    // nothing at all (it is taken, not let through to the map under it). And with the outdoor areas left off in
    // Layers, the first press brings them back, and that is all it does: rooms are moved against every area
    // there is, and the view may change as they come.
    const hidden = !showGrounds && floor.rooms.some(outdoor);
    const first = (e) => {             // (a finger lands on a handle's whole square, not always on what is drawn in it)
      if (!mine.resting && !hidden) return;
      if (!e.target.closest?.('.marker-icon, path.inhand') && !handGroup.getLayers().some((one) => one.getElement()?.contains(e.target))) return;
      e.stopPropagation();
      e.preventDefault();                  // (no mouse press follows it, for the map library to take as the start of a drag)
      hush = hushPress = true;             // (nor a click, a menu or a touch: see hush)
      if (!mine.resting) groundsOut();     // (which takes the room in hand afresh, with them in view)
    };
    box.addEventListener('pointerdown', first, true);

    // ---- its corners: the library's, on this room alone. (Its own Alt: a corner dragged with it held does not
    // snap to what is near.) Unless the room is an upright rectangle, each side has a mark at its middle that
    // gives it one corner more, and a right-click on a corner takes that corner away: but not from under a drag,
    // which the library would end without a word. The marks say what they are for, as the handles do.
    const dotted = !(layer instanceof L.Rectangle);
    layer.pm.enable({ snapDistance: SNAP, removeVertexValidation: () => !mine.held });
    map.getPane('markerPane').querySelectorAll('.marker-icon').forEach((mark) => {
      mark.title = mark.matches('.marker-icon-middle') ? 'Click or drag to add a corner here' : !dotted ? 'Drag to reshape' : `Drag to reshape. ${byFinger() ? 'Press and hold' : 'Right-click'} to remove this corner.`;
    });
    const corner = () => {
      let alt = false;
      const keys = altKeys((held) => { alt = held; });          // (the library asks after the key itself: this keeps it from the browser)
      hold(() => { keys(alt); layer.pm._cleanupSnapping(); });
      handGroup.clearLayers();
    };
    const cornered = () => { letGo(); hushFor(0); };
    layer.on('pm:markerdragstart', corner);
    layer.on('pm:markerdragend', cornered);

    // ---- the room itself, dragged by one pointer. (A second finger makes it a pinch, which is the map's, and the
    // room is as it was. Shift and a drag is the map's too, a box to zoom in on, and so is any button but the first.)
    const grab = (down) => {
      if (mine.held || down.button || !down.isPrimary || down.shiftKey) return;
      mine.pressed?.();                       // (a press whose letting go never came)
      const from = map.mouseEventToLatLng(down);
      const outline = layer.getLatLngs()[0].map((at) => [at.lat, at.lng]);
      let at = from;
      let moved = false;
      let free = down.altKey;                 // Alt: it is not pulled flush with the rooms beside it
      let keys = null;
      const draw = () => {
        layer.setLatLngs([outline.map(([lat, lng]) => [lat + at.lat - from.lat, lng + at.lng - from.lng])]);
        layer.fire('pm:change', { latlngs: layer.getLatLngs(), free });
      };
      const move = (e) => {
        if (e.pointerId !== down.pointerId) return;
        if (e.pointerType === 'mouse' && !(e.buttons & 1)) { end({ type: 'pointerup', pointerId: down.pointerId }); return; }       // (the first button let go of while another is still down: that is the letting go)
        if (!moved && Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) < 5) return;       // a click, not yet a drag
        if (!moved) {
          moved = true;
          hold(stop);
          layer.pm.disable();
          handGroup.clearLayers();
          layer.fire('pm:dragstart');
          keys = altKeys((held) => { free = held; draw(); });
        }
        at = map.mouseEventToLatLng(e);
        free = e.altKey;
        draw();
      };
      const ours = (e) => { if (e.cancelable) e.preventDefault(); };       // (a finger's moves stay for the page to answer: the map library's turn comes, if a second one makes it a pinch)
      const stop = () => {
        ['pointermove', 'pointerup', 'pointercancel', 'contextmenu'].forEach((kind) => el.removeEventListener(kind, kind === 'pointermove' ? move : end));
        el.removeEventListener('touchmove', ours);
        box.removeEventListener('pointerdown', pinch, true);
        keys?.(free);
        keys = null;
        map.dragging.enable();
        mine.pressed = null;
      };
      const end = (e) => {              // let go of (pointerup), or taken away: the pointer lost, a second finger, a mouse's menu opened by the press
        // (A finger held still brings a menu's event too, and may yet drag: that one is let pass. Under a drag there is none: see hold.)
        if (e.type === 'contextmenu' ? moved || down.pointerType !== 'mouse' : e.pointerId !== down.pointerId) return;
        if (!moved) { stop(); if (mine.stale) hand(); return; }
        letGo();
        if (e.type !== 'pointerup') { layer.fire('hand:back'); hand(); return; }
        hushFor(0);                               // (the click that follows is no click on the room)
        mine.rest();
        layer.fire('pm:dragend', { free });
      };
      const pinch = (e) => { if (e.pointerId !== down.pointerId) end({ type: 'pointercancel', pointerId: down.pointerId }); };
      mine.pressed = stop;
      map.dragging.disable();                   // (the map stays where it is while a room is dragged across it)
      el.setPointerCapture?.(down.pointerId);
      el.addEventListener('pointermove', move);
      ['pointerup', 'pointercancel', 'contextmenu'].forEach((kind) => el.addEventListener(kind, end));
      el.addEventListener('touchmove', ours, { passive: false });
      box.addEventListener('pointerdown', pinch, true);
    };
    el.addEventListener('pointerdown', grab);
    el.classList.add('inhand');

    // ---- its walls: a handle on each that runs level or upright (a slanted one has its corners to take hold of)
    const walls = findWalls();
    // (Where the markers stand on the screen: a handle is set clear of them, so that a marker on a wall is seen, and takes its own press.)
    const marks = [...markers.values(), ...jackMarkers.values()].filter((m) => map.hasLayer(m)).map((m) => map.latLngToContainerPoint(m.getLatLng()));
    const reach = halfMark() + 12;          // (a marker's half and a handle's, with a little air)
    room.points.forEach((a, i) => {
      const b = room.points[(i + 1) % room.points.length];
      const upright = a[0] === b[0];
      if (upright === (a[1] === b[1])) return;                 // slanted, or no length
      const span = upright ? [Math.min(a[1], b[1]), Math.max(a[1], b[1])] : [Math.min(a[0], b[0]), Math.max(a[0], b[0])];
      const own = { upright, at: upright ? a[0] : a[1], span, edges: [{ room, i }] };
      const shared = walls.find((w) => w.edges.some((edge) => edge.room === room && edge.i === i));
      // Who else has an edge on it, as a sentence begins: "Room 12 shares", "Room 12 and the gym share".
      const beside = shared ? [...new Set(shared.edges.map((edge) => edge.room))].filter((other) => other !== room) : [];
      const named = beside.map((other) => other.label).filter(Boolean);
      const names = [...named, ...(beside.length > named.length ? [beside.length - named.length > 1 ? `${beside.length - named.length} unnamed rooms` : 'an unnamed room'] : [])];
      const listed = names.length > 3 ? [...names.slice(0, 3), `${beside.length - 3} more`] : names;       // (the first three are rooms with names: what has none is named last)
      const share = !beside.length ? '' : `${cap(listed.length > 2 ? `${listed.slice(0, -1).join(', ')}, and ${listed[listed.length - 1]}` : listed.join(' and '))} share${beside.length > 1 ? '' : 's'}`;
      // The handle stands at the wall's middle: beside the library's mark, where there is one and the wall is long
      // enough on the screen for both (zoomed out too far for that, the handle is the one that shows). A wall
      // too short on the screen to hold it between its corners has none, or it would lie over them and be taken
      // in their place: closer in, it is there.
      const [from, till] = wallLine(own, own.at).map((at) => map.latLngToContainerPoint(at));
      const long = from.distanceTo(till);
      if (long < 44) return;
      // ...and clear of the markers that stand on the wall (the display at the middle of a classroom's front wall): the
      // nearest place along the wall to where it would stand that is clear of each of them, and no nearer a corner than
      // it ever stands. With no such place, where it would stand all the same.
      const want = 0.5 + (dotted && long >= 88 ? 20 / long : 0);
      const taken = marks.map((m) => partNear(from, till, m, reach)).filter(Boolean);
      const clear = (t) => t >= 22 / long && t <= 1 - 22 / long && taken.every(([lo, hi]) => t <= lo || t >= hi) && (!dotted || long < 88 || t === want || Math.abs(t - 0.5) >= 20 / long);
      const tries = [want, ...taken.flatMap(([lo, hi]) => [lo - 1 / long, hi + 1 / long])].filter(clear).sort((p, q) => Math.abs(p - want) - Math.abs(q - want));
      const along = span[0] + (tries.length ? tries[0] : want) * (span[1] - span[0]);
      const place = (at) => (upright ? [along, at] : [at, along]);
      const preview = L.polyline(wallLine(own, own.at), { color: tone('main'), weight: 3, dashArray: '6 5', interactive: false, pmIgnore: true });       // where it would go
      const handle = L.marker(place(own.at), {
        draggable: true, keyboard: false, pmIgnore: true, zIndexOffset: 3000,
        title: !share ? 'Drag to slide this wall' : `Drag to slide this wall. ${share} it and will move too${byFinger() ? '' : `: hold ${ALT} to move this room's side alone`}.`,
        icon: L.divIcon({ className: '', html: '<div class="wallhandle"></div>', iconSize: [18, 18], iconAnchor: [9, 9] }),
      }).addTo(handGroup);
      let to = own.at;
      let wall = shared || own;
      let alone = false;
      const aim = () => {
        wall = shared && !alone ? shared : own;
        preview.setLatLngs(wallLine(wall, to));
        preview.setStyle({ color: wontFit(wallMoved(wall, to)) ? WONT_FIT.color : tone('main') });        // red: it cannot go there
        if (share) say(alone ? "Only this room's side of the wall is moving." : `${share} this wall and will move too.${byFinger() ? '' : ` Hold ${ALT} to move this room's side alone.`}`, true);
      };
      handle.on('dragstart', () => {
        const keys = altKeys((held) => { alone = held; aim(); });
        hold(() => { keys(alone); if (share) say(''); });
        layer.pm.disable();
        only(handle);
        preview.addTo(handGroup);
      });
      handle.on('drag', (e) => {
        const at = e.target.getLatLng();
        to = round(upright ? at.lng : at.lat);
        alone = !!e.originalEvent?.altKey;
        e.target.setLatLng(place(to));          // it slides across the wall, never along it
        aim();
      });
      handle.on('dragend', () => {
        letGo();
        hushFor(0);                             // (it is seldom under the pointer when it is let go of: that is no click on what is)
        mine.rest();
        moveWall(wall, to);
      });
    });

    // ---- the round handle: over the room as the screen has it, a little off its edge
    const ring = layer.getLatLngs()[0];
    const middle = layer.getBounds().getCenter();
    const top = Math.min(...ring.map((at) => map.latLngToContainerPoint(at).y));
    // (Clear of a marker there, likewise: a little to one side or the other of the room's middle, by steps.)
    const over = map.latLngToContainerPoint(middle).x;
    const aside = [0, 1, -1, 2, -2, 3, -3, 4, -4].map((n) => over + n * reach).find((x) => marks.every((m) => Math.hypot(m.x - x, m.y - (top - 34)) >= reach)) ?? over;
    const stands = map.containerPointToLatLng([aside, top - 34]);
    const angle = (at) => Math.atan2(at.lat - middle.lat, at.lng - middle.lng);
    const turner = L.marker(stands, {
      draggable: true, keyboard: false, pmIgnore: true, zIndexOffset: 3000, title: 'Drag to rotate the room',
      icon: L.divIcon({ className: '', html: `<div class="turnhandle">${iconSvg('rotate')}</div>`, iconSize: [22, 22], iconAnchor: [11, 11] }),
    }).addTo(handGroup);
    const was = ring.map((at) => [at.lng - middle.lng, at.lat - middle.lat]);
    turner.on('dragstart', () => { hold(); layer.pm.disable(); only(turner); });
    turner.on('drag', (e) => {
      const steps = ((Math.round((angle(e.target.getLatLng()) - angle(stands)) / TURN) % 72) + 72) % 72;          // of the seventy-two in a full turn
      // (A quarter turn is exact. Worked out, its cosine is a hair off nothing, and a corner that lands half way
      // between two quarter feet would be rounded one way at one end of a wall and the other way at the other.)
      const [cos, sin] = steps % 18 ? [Math.cos(steps * TURN), Math.sin(steps * TURN)] : [[1, 0], [0, 1], [-1, 0], [0, -1]][steps / 18];
      layer.setLatLngs([was.map(([x, y]) => [middle.lat + x * sin + y * cos, middle.lng + x * cos - y * sin])]);
      layer.fire('pm:change', { latlngs: layer.getLatLngs() });
    });
    turner.on('dragend', () => { letGo(); mine.rest(); layer.fire('pm:rotateend'); });

    mine.off = () => {
      if (mine.held) {                    // let go of with something of it half dragged: it is as it was
        letGo();
        if (map.hasLayer(layer)) layer.fire('hand:back');
        if (pressOn !== null) hush = hushPress = true;          // (and what is left of the press is no click where it ends)
      }
      mine.pressed?.();
      el.removeEventListener('pointerdown', grab);
      el.classList.remove('inhand');
      box.removeEventListener('pointerdown', first, true);
      layer.off('pm:markerdragstart', corner);
      layer.off('pm:markerdragend', cornered);
      if (layer.pm.enabled()) layer.pm.disable();
    };
    inHand = mine;
    toolSays();
  }
  // (The round handle keeps its distance from the room on the screen: but nothing is drawn again under a drag,
  // under a press that may become one, or while a step is being worked out. Whatever ends that draws it all again.)
  map.on('zoomend', () => {
    if (!inHand) return;
    if (inHand.held || inHand.pressed || inHand.resting) inHand.stale = true; else hand();
  });

  // ---------- edit mode ----------
  // (What is dragged with Edit on is carried: see takeUp, which asks whether Edit is on as it is pressed.)
  // What the Edit switch changes on the map, drawn once the switch has shown its press (or at once, by switchedEdit()
  // called from what opens something next): the same thing stays open, now editable (or not), drawn whole.
  let editWaiting = false;
  function switchedEdit() {
    if (!editWaiting) return;
    editWaiting = false;
    let shown;
    try { shown = reopen(); } finally { if (shown?.then) shown.finally(applyEditMode); else applyEditMode(); }
  }
  function applyEditMode() {
    document.body.classList.toggle('editing', editing);
    $('edittools').hidden = !editing;
    if (!editing) {
      stopRoomTools();
      stopPlacing();
    }
    cableHandles();
    hand();
    if (!editing && (openGround || begun) && !atHome()) reframe(true);          // (the ground there was to draw on is let go of, in one movement)
    else reframe();             // (the edit tools have come or gone from over the map)
  }

  // Drawing a room: a rectangle by two opposite corners, or any shape corner by corner. The button draws the way
  // that was last chosen and shows which; the choice is in the menu beside it, and one chosen there is in hand
  // at once. (A room that is there needs no tool: see hand.)
  const DRAWS = {
    Rectangle: { icon: 'draw', name: 'rectangle', says: (press) => `Draw a rectangular room: ${press} one corner, then the opposite corner` },
    Polygon: { icon: 'shape', name: 'corner by corner', says: (press) => `Draw a room corner by corner: ${press} each corner, and the first again to finish` },
  };
  let shape = store.get('roomShape', 'Rectangle') in DRAWS ? store.get('roomShape', 'Rectangle') : 'Rectangle';
  function showShape() {
    $('roombtn').innerHTML = `${ui(DRAWS[shape].icon)}<span class="plus">${iconSvg('plus')}</span>`;
    $('roombtn').title = `${DRAWS[shape].says('click')}.`;
    $('roombtn').setAttribute('aria-label', `Draw a room: ${DRAWS[shape].name}`);
    $('roomshapes').querySelectorAll('button[data-draw]').forEach((b) => { if (b.dataset.draw === shape) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); });
  }
  showShape();
  function stopRoomTools() {           // only switch off what is on; the library complains otherwise
    if (drawingRoom()) map.pm.disableDraw();
  }
  // A line at the foot of the map says how what is in hand is used: what is being placed or moved, the drawing of a
  // room, or the room itself. Each is said as a hand does it, and ends with how it is let go of (stopSaid).
  function toolSays() {
    const drawing = drawingRoom();
    $('roombtn').setAttribute('aria-pressed', String(drawing));
    const press = byFinger() ? 'tap' : 'click';
    const says = moving ? `${cap(press)} where ${moving.name} should go, or drag its marker.${stopSaid(false)}`
      : placing ? `${cap(press)} where the ${placed().name || 'new one'} should go.${stopSaid()}`
        : drawing ? `${DRAWS[shape].says(press)}.${stopSaid()}` : inHand ? handSays() : '';
    $('toolhint').textContent = says;
    $('toolhint').hidden = !says;
    cardFollowsTools();                     // (an open holder's column stands aside while a tool is in hand)
  }
  function startDrawing() {
    if (routing || !map.pm) return;
    guard(() => {                       // (what is drawn will replace what is open in the panel)
      stopPlacing(); if (measuring) setMeasuring(false);
      stopRoomTools();
      groundsOut();                     // (rooms are drawn against every area there is, on whichever floor)
      map.pm.enableDraw(shape);
      hand();
    });
  }
  $('roombtn').addEventListener('click', () => { if (drawingRoom()) { stopRoomTools(); hand(); } else startDrawing(); });
  $('roomshapes').addEventListener('click', (e) => {
    const chosen = e.target.closest('button[data-draw]');
    if (!chosen) return;
    shape = chosen.dataset.draw;
    store.set('roomShape', shape);
    showShape();
    startDrawing();
  });
  map.on('pm:globaldrawmodetoggled pm:drawend pm:create', () => setTimeout(hand));

  function stopPlacing() {
    placing = false;
    ringPlaced(null);
    map.getContainer().classList.remove('placing');
    map.off('click', placeAt);
    map.off('click', moveTo);
    moving = null;
    $('addbtn').setAttribute('aria-pressed', 'false');
    hand();                                  // (a room that is open is in hand again)
  }

  // (What it places is opened in the panel, in place of what is there: with something typed there, that is asked about first.)
  const placeAt = (e) => guard(() => tracked('placing something new', () => placeNow(e)).catch(() => {}));       // (refused: it has been said)
  async function placeNow(e) {
    stopPlacing();
    if (addType === 'jack') {
      const [jx, jy] = neatSnap(e.latlng.lng, e.latlng.lat);
      const jack = await call('POST', '/api/jacks/', { floor: floor.id, x: jx, y: jy });
      showJacks = true; store.set('showJacks', true);
      await refresh();
      showJack(jack.id);
      return;
    }
    const model = inHandModel();
    const typed = addType === 'typed' ? addName : '';
    const t = model || typed ? placedType() : types.get(Number(addType));
    const typeId = t.id;
    const count = floor.devices.filter((d) => d.type === typeId).length + 1;
    const [x, y] = e.holder ? [e.holder.x, e.holder.y] : neatSnap(e.latlng.lng, e.latlng.lat);
    const saved = await call('POST', '/api/devices/', {
      floor: floor.id, type: typeId, x, y, ...(model ? { model_id: model, model: addName, name: '' } : typed ? { model: typed, name: '' } : { name: `${t.name} ${count}` }),       // (one of a model goes by its model's name)
      ...(['switch', 'panel'].includes(t.role) ? { port_count: 48 } : {}),      // a starting point; change it in Details
      ...(e.holder ? { holder: e.holder.id } : {}),         // (clicked onto a rack, a stack, a cart or a shelf: made in it)
    });
    if (typed && saved.model_id) {        // (the model the name made is in hand from now on, by its number)
      keepInHand(`m:${saved.model_id}`, saved.model, addKind);
      named = addType;
      offerToPlace();
    }
    await refresh();
    if (e.holder && !holds(e.holder)) await atTheBottom(saved.id, e.holder);
    showWhatHid([saved.id], true);
    showDevice(saved.id);
  }

  // Moving a device by pointing: the next click on the map is where it goes. Its marker can be dragged instead;
  // this is for when it is far away, or small under a finger. A list's "move on the map" arrives with it on.
  function startMoving(device) {
    stopPlacing(); stopRoomTools();
    if (measuring) setMeasuring(false);
    placing = true;
    moving = device;
    say('');                                 // (what was said before is let go of: the foot of the map now says where to point it, toolSays)
    hand();
    map.getContainer().classList.add('placing');
    map.once('click', moveTo);
  }
  function moveTo(e) {
    const device = moving;
    stopPlacing();
    landDevice(device, e.latlng);
  }

  // What is placed next: a model ('m:' and its number: a model is a kind of device already, and fills in the rest), a
  // type of device with no model (its id), or 'jack'. The button that places it shows that marker, and the menu
  // beside it what there is to place, a model first: one chosen there is in hand at once, to be put down with a click.
  // A model in hand is kept by its number from one visit to the next, with its name and kind only to show it by: what
  // it is called now is asked once a page (api/models/<id>/), so a model renamed meanwhile is the same one under its new
  // name, and one no longer in the catalog says so when it would be placed.
  let addType = String(store.get('addType', '') || '');
  if (addType.startsWith('m:') && !/^m:\d+$/.test(addType)) addType = '';          // (not a model's number: nothing in hand)
  let addKind = String(store.get('addKind', '') || '');
  let addName = String(store.get('addName', '') || '');
  let lost = '';                    // (the name of a model in hand that is no longer in the catalog, to be said when it would be placed)
  const inHandModel = () => (addType.startsWith('m:') ? Number(addType.slice(2)) : null);
  const holdsModel = () => addType.startsWith('m:') || addType === 'typed';       // ('typed': a name used as typed, placed as such once, then in hand as the model it made)
  const placedType = () => typeOfKind(addKind) || floor.types.find((t) => t.name === 'Other') || floor.types[0];       // (a model of no kind the floor has a type for: Other)
  const placed = () => (addType === 'jack' ? { name: 'Wall jack', mark: `<div class="jack">${iconSvg('jack')}</div>` }
    : holdsModel() ? { name: addName, mark: badge(placedType()) }
      : { name: types.get(Number(addType))?.name || '', mark: types.has(Number(addType)) ? badge(types.get(Number(addType))) : '' });
  const keepInHand = (type, name = '', kind = '') => {
    addType = type;
    addName = name;
    addKind = kind;
    store.set('addType', addType);
    store.set('addName', addName);
    store.set('addKind', addKind);
  };
  let named = null;                 // (the model in hand, asked after once a page: see above)
  function nameInHand() {
    if (!inHandModel() || named === addType) return;
    named = addType;
    fetch(`/api/models/${inHandModel()}/`).then(async (res) => {
      if (named !== addType) return;            // (another chosen meanwhile)
      if (res.status === 404) {                 // (gone; anything else, the connection say, leaves it as it was)
        lost = addName || 'The model in hand';
        keepInHand('');
      } else if (res.ok) {
        const m = await res.json();
        keepInHand(addType, m.label, m.kind);
      } else return;
      offerToPlace();
    }).catch(() => {});
  }
  function showPlaced() {             // the button takes the marker of what is in hand, and the menu marks it
    const { name, mark } = placed();
    $('addbtn').innerHTML = `${mark}<span class="plus">${iconSvg('plus')}</span>`;
    $('addbtn').title = `Place: ${name}. Click the map where it goes.`;
    $('addbtn').setAttribute('aria-label', `Place: ${name}`);
    $('addtypes').querySelectorAll('button[data-add]').forEach((b) => { if (b.dataset.add === addType || (b.dataset.add === 'model' && holdsModel())) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); });
  }
  function offerToPlace() {           // a floor has been loaded: the types there are to place
    if (addType !== 'jack' && !holdsModel() && !types.has(Number(addType))) addType = floor.types.length ? String(floor.types[0].id) : 'jack';       // (nothing chosen yet, or its type has gone)
    nameInHand();
    const choice = (value, mark, name, title = name) => `<button type="button" data-add="${value}" title="${esc(title)}">${mark}<span>${esc(name)}</span></button>`;
    $('addtypes').innerHTML = choice('model', `<span class="minidev">${iconSvg('box')}</span>`, holdsModel() ? addName : 'Select a model…', 'Select a model: its type, name and picture come with it')
      + floor.types.map((t) => choice(String(t.id), badge(t, ' mini'), t.name, `${t.name}, with no model`)).join('')
      + choice('jack', `<div class="jack mini">${iconSvg('jack')}</div>`, 'Wall jack');
    showPlaced();
  }
  function startPlacing() {
    if (routing) return;
    if (lost) {                         // (the model that was in hand is gone: said, and another is picked)
      say(`${lost} is no longer in the catalog: it was deleted or merged into another. Select a model to place.`, true);
      lost = '';
      $('addmodel').value = '';
      $('addmodel').click();
      return;
    }
    guard(() => {                       // (the new thing's panel will replace what is open)
      if (measuring) setMeasuring(false);
      stopRoomTools();
      stopPlacing();
      placing = true;
      say('');                               // (likewise: see startMoving)
      hand();
      map.getContainer().classList.add('placing');
      $('addbtn').setAttribute('aria-pressed', 'true');
      map.on('click', placeAt);
    });
  }
  $('addbtn').addEventListener('click', () => { if (placing && !moving) stopPlacing(); else startPlacing(); });
  $('addtypes').addEventListener('click', (e) => {
    const chosen = e.target.closest('button[data-add]');
    if (!chosen) return;
    if (chosen.dataset.add === 'model') { $('addmodel').value = ''; $('addmodel').click(); return; }        // (the pictures of the models, to pick one from: picker.js)
    keepInHand(chosen.dataset.add);
    lost = '';
    showPlaced();                       // (the menu closes itself: a choice was taken. See ui.js)
    startPlacing();
  });
  $('addmodel').addEventListener('change', () => {
    const box = $('addmodel');
    const picked = Number(box.dataset.picked) || null;
    const name = box.value.trim();
    if (!name) return;
    // (A model picked is in hand by its number. A name used as typed is no model yet: it is placed as typed, and the
    // catalog takes it as a new one, as a device's own model box would.)
    if (picked) keepInHand(`m:${picked}`, name, box.dataset.kind || '');
    else keepInHand('typed', name, '');
    named = addType;
    lost = '';
    offerToPlace();
    startPlacing();
  });

  if (editor) {
    $('edittools').hidden = !editing;
    $('editmode').addEventListener('change', (e) => {
      editing = e.target.checked;
      filing = editing && cfg.deviceFiles === 'edit';
      if (!floor) return;     // no buildings yet: nothing to make editable
      if (!editing) { stopRoomTools(); stopPlacing(); }         // (nothing more is drawn, placed or dragged from now on)
      // The switch shows its press first, and what it changes is drawn a frame later: drawing the panel again takes
      // a big floor's device 70 to 85 ms, which came before the switch's own color. (Pressed twice in that frame,
      // it is drawn once, as the switch then stands.)
      if (!editWaiting) requestAnimationFrame(() => setTimeout(switchedEdit));
      editWaiting = true;
    });
  } else if (cfg.deviceFiles === 'edit') {
    $('editmode')?.addEventListener('change', (e) => {
      filing = e.target.checked;
      if (floor) reopen();
    });
  }

  // ---------- measuring ----------
  const measureGroup = L.featureGroup().addTo(map);
  let measureStart = null;
  let measureLine = null;
  const inert = { interactive: false, pmIgnore: true };        // the measuring line is looked at, not clicked

  // Snap a click to the nearest room corner if one is within a few pixels.
  function snapPoint(latlng) {
    const here = map.latLngToContainerPoint(latlng);
    let best = latlng; let bestDist = 12;
    floor.rooms.filter(roomShown).forEach((r) => r.points.forEach(([x, y]) => {
      const d = here.distanceTo(map.latLngToContainerPoint([y, x]));
      if (d < bestDist) { bestDist = d; best = L.latLng(y, x); }
    }));
    return best;
  }

  function measureText(a, b) {
    const dx = Math.abs(b.lng - a.lng); const dy = Math.abs(b.lat - a.lat);
    const [across, up] = sideways() ? [dy, dx] : [dx, dy];           // as it lies on the screen
    return `${round(Math.hypot(dx, dy))} ft` + (dx > 0.05 && dy > 0.05 ? ` (${round(across)} ↔, ${round(up)} ↕)` : '');
  }

  function measureMove(e) {
    if (!measureStart || !measureLine) return;
    const end = snapPoint(e.latlng);
    measureLine.setLatLngs([measureStart, end]);
    measureLine.setTooltipContent(measureText(measureStart, end));
  }

  function measureClick(e) {
    const p = snapPoint(e.latlng);
    if (!measureStart) {
      measureGroup.clearLayers();
      measureStart = p;
      L.circleMarker(p, { radius: 4, className: 'measuredot', ...inert }).addTo(measureGroup);
      measureLine = L.polyline([p, p], { weight: 2, dashArray: '6 4', className: 'measureline', ...inert }).addTo(measureGroup);
      measureLine.bindTooltip('0 ft', { permanent: true, direction: 'top', className: 'measure' });
    } else {
      measureLine.setLatLngs([measureStart, p]);
      measureLine.setTooltipContent(measureText(measureStart, p));
      L.circleMarker(p, { radius: 4, className: 'measuredot', ...inert }).addTo(measureGroup);
      measureStart = null;       // the finished line stays until the next one starts
    }
  }

  function setMeasuring(on) {
    measuring = on;
    measureStart = null;
    if (!on) measureGroup.clearLayers();
    map.getContainer().classList.toggle('measuring', on);
    $('measurebtn').setAttribute('aria-pressed', String(on));
    $('measurebtn').lastElementChild.textContent = on ? 'Stop' : 'Measure';
    $('measurehint').hidden = !on;
    if (on) $('measurehint').textContent = byFinger() ? `Tap two points to measure. Taps snap to room corners.${stopSaid()}`
      : `Click two points to measure. Clicks snap to room corners.${stopSaid()}`;           // (said as a hand does it)
    map[on ? 'on' : 'off']('click', measureClick);
    map[on ? 'on' : 'off']('mousemove', measureMove);
    hand();                                  // (while measuring, a click on a room is a point, and nothing is in hand)
  }
  $('measurebtn').addEventListener('click', () => {
    if (routing) return;
    if (!measuring) { stopPlacing(); stopRoomTools(); }
    setMeasuring(!measuring);
  });

  // ---------- the phone's sheet: drawn up and down (first sized with the map, above) ----------
  // It follows a finger (or the pointer) that takes it by its grip or its head, to any height between its top line and
  // the most that leaves the map's tools and a strip of the map (map.css), and stays where it is let go; a fling
  // carries it on. Below the least it stands open at (--sheet-least) it is drawn as its top line, the name of what is
  // open, and let go there it folds to that line; a press on the line opens it again to where it was, and the grip,
  // pressed, folds and opens it. What scrolls in it scrolls as ever. Meanwhile the map holds still under it, and settles
  // into the room it is left once the sheet is at rest (see hold).
  const HEAD = '.grip, #panel > .trail, #panel .head[data-layer], #panel .floors';          // (the building's floors are its heading's: a press there is still a press)
  const FLING = 200;                // (a fling carries it on as far as it would go in that many milliseconds more)
  const remPx = (name) => parseFloat(token(name)) * parseFloat(getComputedStyle(document.documentElement).fontSize);
  let pull = null;                  // a finger on the sheet's head: {id, y, track: its last moves; once it moves the sheet, from: the height then, at: now, low, most, least}
  let gliding = false;
  let swallow = false;              // (the click a drag's end brings, where it brings one, is not a press on what the drag began on)
  const heightOf = () => side.getBoundingClientRect().height;
  // The sheet glides from one height to another (from where it stands, by default), the map holding still under it, and
  // then is as it is to be (folded, or open at a share of the room), and the map settles.
  function glideSheet(low, at, from = heightOf(), held = false) {
    if (gliding) return;            // (one at a time: the one under way ends where it was going)
    setSheet(low, at);
    const to = heightOf();          // (where that puts it: laid out to answer)
    if (!window.UI.narrow.matches || calm.matches || Math.abs(to - from) < 1) { if (held) letGo(); return; }
    if (!held) hold(false, from, Math.min(from, to));
    gliding = true;
    side.style.flexBasis = `${from}px`;
    const along = new Animation(new KeyframeEffect(null, [], { duration: ms('--t-3'), easing: token('--ease') }));
    along.play();
    const frame = () => {
      if (along.playState !== 'finished') {
        const now = from + (to - from) * (along.effect.getComputedTiming().progress ?? 1);
        side.style.flexBasis = `${now}px`;
        heldBy(now);
        requestAnimationFrame(frame);
        return;
      }
      gliding = false;
      setSheet(low, at);
      letGo();
    };
    requestAnimationFrame(frame);
  }
  side.addEventListener('pointerdown', (e) => {
    if (!window.UI.narrow.matches || pull || gliding || e.button !== 0 || !floor || !e.target.closest(HEAD)) return;
    pull = { id: e.pointerId, y: e.clientY, track: [] };
  });
  side.addEventListener('pointermove', (e) => {
    if (pull?.id !== e.pointerId) return;
    if (pull.from == null) {
      if (Math.abs(e.clientY - pull.y) < 6) return;
      // Taken: from here (no jump for the way it took to tell a drag from a press), between its top line and as tall as
      // the stylesheet lets it stand (asked for all of the room, once, it stops there).
      const from = heightOf();
      const was = side.style.flexBasis;
      side.style.flexBasis = '100%';
      const most = heightOf();
      side.style.flexBasis = was;
      Object.assign(pull, { y: e.clientY, from, at: from, low: parseFloat(getComputedStyle(side).minBlockSize), most, least: remPx('--sheet-least') });
      side.setPointerCapture(e.pointerId);
      // (A menu left open, the Layers box, closes as it would at a press elsewhere: a drag is no click, and what it
      // measured to fit the map is measured no more.)
      document.querySelectorAll('details.menu[open]').forEach((menu) => { menu.open = false; });
      hold(false, from, pull.low);
    }
    pull.track = [...pull.track.filter(([t]) => e.timeStamp - t < 100), [e.timeStamp, e.clientY]];
    pull.at = Math.min(pull.most, Math.max(pull.low, pull.from + pull.y - e.clientY));
    side.style.flexBasis = `${pull.at}px`;
    heldBy(pull.at);
    folded(pull.at < pull.least);
  });
  const letSheetGo = (e) => {
    if (pull?.id !== e.pointerId) return;
    const was = pull;
    pull = null;
    if (was.from == null) return;            // (a press: the grip's own, or whatever was pressed)
    swallow = true;
    // Carried on by a fling: as far again as it would go at the speed it was let go at.
    const [t0, y0] = was.track[0] || [e.timeStamp, e.clientY];
    const speed = e.timeStamp - t0 > 0 ? (y0 - e.clientY) / (e.timeStamp - t0) : 0;           // (pixels a millisecond, upward)
    const to = Math.min(was.most, Math.max(was.low, was.at + (Math.abs(speed) > 0.5 ? speed * FLING : 0)));
    const room = side.parentElement.getBoundingClientRect().height;
    if (to < was.least) glideSheet(true, sheet.at, was.at, true);
    else glideSheet(false, Math.round((to / room) * 1000) / 10, was.at, true);
  };
  ['pointerup', 'pointercancel'].forEach((type) => side.addEventListener(type, letSheetGo));
  // (A mouse's drag ends in a click, a finger's in none: whatever the next press is, it is one of its own.)
  document.addEventListener('pointerdown', () => { swallow = false; }, true);
  // A press on the folded sheet opens it to where it was; the grip folds it or opens it.
  side.addEventListener('click', (e) => {
    if (swallow) { swallow = false; e.preventDefault(); e.stopPropagation(); return; }
    if (!sheet.low || !window.UI.narrow.matches || e.target.closest('.grip')) return;
    e.preventDefault();
    e.stopPropagation();
    glideSheet(false);
  }, true);
  $('grip').addEventListener('click', () => glideSheet(!sheet.low));
  // Something was picked on the map while the sheet was down to its top line: it comes back up to show it, and the map
  // is told at once what room it has left.
  function raiseSheet() { if (sheet.low) { setSheet(false); if (floor) measure(); } }
  // The panel's edge, beside the map on a wider screen (ui.js): the map holds still while it moves, down to the least
  // the panel may be, and settles once it is let go.
  const sizer = document.querySelector('.frame > .sizer');
  sizer?.addEventListener('sizing', (e) => hold(true, e.detail, parseFloat(getComputedStyle(side).minInlineSize)));
  sizer?.addEventListener('size', (e) => heldBy(e.detail));
  sizer?.addEventListener('sized', letGo);

  // ---------- the map's buttons: turn, zoom, print (Layers is a menu like any other: see ui.js) ----------

  // What a button over the map opens (the Layers box, the markers there are to place) may be as tall as the map
  // then leaves room for: on a phone the bar and the tools take one line or several, and the sheet below is high
  // or low. Measured as it opens, and told to the stylesheet (--room), so that all of it can be scrolled into sight.
  // On a phone the Layers box is a sheet itself, drawn up from the foot over the panel's and as tall (popover: the
  // browser lays it over the page): the map stands in sight over it, and what is switched is seen to change.
  [['layersmenu', 'layers'], ['addmenu', 'addtypes']].forEach(([menu, opens]) => {
    const room = () => {
      const box = $(opens); const { open } = $(menu);
      if (box.popover && box.matches(':popover-open') !== open) box.togglePopover(open);
      if (!open) return;
      const foot = document.querySelector('.mapstage').getBoundingClientRect().bottom;
      const top = (box.offsetParent || box).getBoundingClientRect().top + box.offsetTop;        // (where it stands, not where it is on its way in from)
      const most = box.popover ? window.innerHeight - foot : Math.max(foot - top - 8, 96);
      box.style.setProperty('--room', `${Math.round(most)}px`);
    };
    $(menu).addEventListener('toggle', room);
    window.addEventListener('resize', room);
  });

  const layersheet = () => {
    $('layersmenu').open = false;
    if (window.UI.narrow.matches) $('layers').popover = 'manual'; else $('layers').removeAttribute('popover');
  };
  window.UI.narrow.addEventListener('change', layersheet);
  layersheet();

  // The page follows the floor as it is turned, unless Print was asked for one way up: a floor that stands taller than it
  // is wide prints on a portrait page. (Told from its rooms, not from what is drawn of them: the page is chosen before
  // the outdoor areas are put on the paper, or taken off it.)
  function pageIsTall(as = toPrint()) {
    if (as.way) return as.way === 'portrait';
    const b = floor.rooms.filter((room) => as.grounds || !outdoor(room)).reduce((all, room) => all.extend(roomBox(room)), L.latLngBounds([]));
    if (!b.isValid()) return false;
    const w = b.getEast() - b.getWest(); const h = b.getNorth() - b.getSouth();
    return sideways() ? w > h : h > w;
  }
  function pageRule() {           // (the stylesheet says a page on its side, and its margins; this says which paper, and a tall floor's upright)
    let rule = $('pagerule');
    if (!rule) { rule = document.createElement('style'); rule.id = 'pagerule'; document.head.append(rule); }
    const as = floor && toPrint();
    rule.textContent = as && (as.paper || pageIsTall(as)) ? `@media print { @page { size: ${as.paper} ${pageIsTall(as) ? 'portrait' : 'landscape'}; } }` : '';
  }
  function showTurn(legend = true) {           // the needle on its button, the compass in the legend and the print page all follow
    $('turnneedle').style.setProperty('--turn', `${turn * 90}deg`);
    pageRule();
    if (floor && legend) renderLegend();
  }
  let turning = 0; let pictureShown = null;      // turns asked for; while one waits for its picture, whether that is to show
  async function setTurn(q) {
    endZoom();
    const mine = ++turning; const here = floor;
    const center = map.getCenter(); const zoom = map.getZoom(); const home = atHome();
    if (pictureShown === null && floor.underlay && underlayLayer) pictureShown = map.hasLayer(underlayLayer);      // (the tracing picture: laid down again the new way up)
    underlayLayer?.remove();                    // (as it is, it would show the wrong way up until then)
    turn = q;
    turns[floor.id] = q; store.set('turns', turns);
    map.options.crs = turnedCrs(q);
    unframed(showTurn);                         // (the legend says which way is north: the view is fitted beside it as it now reads)
    limitView(true);
    // Stay where you were, at the zoom you had; only a view of the whole floor is fitted again. Either way every
    // layer works out its place again, the new way up, once.
    if (home && homeView) goHome(true);
    else map.setView(center, Math.max(zoom, map.getMinZoom()), { animate: false, reset: true });
    fitLabels();
    labelAll();
    hand();
    if (pictureShown !== null) {
      const shown = pictureShown;
      await addUnderlay(floor.underlay);
      if (mine !== turning || floor !== here) return;        // (turned again, or another floor opened, meanwhile: that lays it down)
      if (!shown) underlayLayer?.remove();
      pictureShown = null;
    }
  }
  $('turnbtn').addEventListener('click', () => { if (floor && !routing) setTurn((turn + 1) % 4); });
  $('zoomin').addEventListener('click', () => map.zoomIn());
  $('zoomout').addEventListener('click', () => map.zoomOut());
  function zoomButtons() {
    $('zoomout').disabled = map.getZoom() <= map.getMinZoom() + 0.01;
    $('zoomin').disabled = map.getZoom() >= map.getMaxZoom() - 0.01;
  }
  map.on('zoomend', zoomButtons);
  // A plus is Shift and = on most keyboards, and the library takes a zoom key with Shift held for three steps: + went
  // in three where - came out one. A plus is one step in, whatever it took to type it.
  map.getContainer().addEventListener('keydown', (e) => {
    if (e.key !== '+' || !e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
    e.stopImmediatePropagation();
    e.preventDefault();
    map.zoomIn();
  }, true);

  // Print asks first (#printbox): the paper, and what goes on it. The paper, and what is only ever on paper (its title,
  // its legend, the list of rooms), are as they were last chosen in this browser. The rest begins as Layers has it, until
  // it is chosen otherwise here, and again once Layers has been changed; of the device types and kinds of cable, those
  // Layers shows (all of them where it shows none). The tracing picture is left off unless it is asked for here: it is
  // there to draw over. A page printed without asking (the browser's own Print) is printed the same way.
  const PAPERS = [['', 'Letter or A4', 816, 1056], ['legal', 'Legal (8.5 × 14 in)', 816, 1344], ['ledger', 'Tabloid (11 × 17 in)', 1056, 1632], ['A3', 'A3 (297 × 420 mm)', 1122, 1587]];          // (its name to the browser; upright, in CSS pixels)
  const ONLY_PAPER = { paper: '', way: '', title: true, legend: true, list: true };
  const asLayers = () => ({
    devices: typesHere().some((id) => !hidden.has(id)), labels: showLabels, jacks: wiring && showJacks, views: showViews,
    cables: [...kindsHere().keys()].some((key) => !hiddenCables.has(key)), sizes: showSizes, grounds: showGrounds, picture: false,
  });
  let chosenFor = ''; let chosen = {};          // (what was chosen here, and what Layers had then)
  let printing = null;              // (what the page being printed was asked for as)
  function toPrint() {
    if (printing) return printing;
    const layers = asLayers();
    if (JSON.stringify(layers) !== chosenFor) chosen = {};
    const kept = store.get('print', {}) || {};
    return { ...ONLY_PAPER, ...kept, paper: PAPERS.some(([key]) => key === kept.paper) ? kept.paper : '', ...layers, ...chosen };
  }
  const printbox = Object.assign(document.createElement('dialog'), { id: 'printbox', className: 'ask' });
  printbox.setAttribute('aria-labelledby', 'printhead');
  document.body.append(printbox);
  function askToPrint() {
    const as = toPrint();
    const told = floor.types.length > 0 || wiring;
    // (What this floor has none of is not offered.)
    const parts = [
      ['title', 'Title and date', 'The floor\'s name and today\'s date, over the plan.'],
      ['legend', 'Legend', 'What the colors and lines stand for, and which way north is.'],
      ['list', 'Room list', 'The names of the rooms too small for them, under the plan or on a second page. Off, those rooms have their number alone, or nothing.'],
      ['sizes', 'Room sizes', 'The size of each room, in place of its name.'],
      floor.rooms.some(outdoor) && ['grounds', 'Outdoor areas', 'The lots, walks and fields around the building.'],
      underlayLayer && ['picture', 'Tracing image', 'The picture this floor was traced from.'],
      floor.devices.length && ['devices', 'Devices', 'The types Layers shows.'],
      floor.jacks.length && wiring && ['jacks', 'Wall jacks', ''],
      told && (floor.devices.length || floor.jacks.length) && ['labels', 'Labels', `A card with each marker's name${cfg.addresses ? ' and address' : ''}, wherever there is room for one.`],
      floor.devices.some((d) => d.aim != null) && ['views', 'Camera views', 'What each camera sees.'],
      wiring && kindsHere().size && ['cables', 'Cables', 'The kinds Layers shows.'],
    ].filter(Boolean);
    printbox.innerHTML = `<h2 id="printhead">Print the map</h2>
      <div class="fields two"><label>Paper<select name="paper">${PAPERS.map(([key, name]) => `<option value="${key}" ${key === as.paper ? 'selected' : ''}>${name}</option>`).join('')}</select></label>
        <label>Orientation<select name="way">${[['', 'Fit the floor'], ['portrait', 'Portrait'], ['landscape', 'Landscape']].map(([key, name]) => `<option value="${key}" ${key === as.way ? 'selected' : ''}>${name}</option>`).join('')}</select></label></div>
      <div role="group" aria-labelledby="printparts"><h3 id="printparts">On the page</h3><div class="parts">${parts.map(([key, name, title]) =>
        `<label class="check" title="${esc(title)}"><input type="checkbox" name="${key}" ${as[key] ? 'checked' : ''}> ${name}</label>`).join('')}</div></div>
      ${floor.devices.length ? `<p class="hint">Of devices${wiring ? ' and cables' : ''}, the types shown in <b>Layers</b> are printed.</p>` : ''}
      <div class="actions"><button type="button" data-close>Cancel</button><button type="button" class="primary" data-go autofocus>${ui('print')} Print</button></div>`;
    const box = (name) => printbox.querySelector(`[name="${name}"]`);
    // (A card is a marker's, and a view a camera's: with those off there is nothing to put them on.)
    const follow = () => {
      if (box('labels')) box('labels').disabled = !(box('devices')?.checked || box('jacks')?.checked);
      if (box('views')) box('views').disabled = !box('devices')?.checked;
    };
    printbox.onchange = follow;
    follow();
    printbox.querySelector('[data-close]').addEventListener('click', () => printbox.close());
    printbox.querySelector('[data-go]').addEventListener('click', () => {
      const asked = { ...as, paper: box('paper').value, way: box('way').value };
      parts.forEach(([key]) => { asked[key] = box(key).checked; });
      store.set('print', Object.fromEntries(Object.keys(ONLY_PAPER).map((key) => [key, asked[key]])));
      const layers = asLayers();
      chosenFor = JSON.stringify(layers);
      chosen = Object.fromEntries(Object.keys(layers).map((key) => [key, asked[key]]));
      printbox.close();
      pageRule();
      window.print();
    });
    printbox.showModal();
  }
  $('printbtn').addEventListener('click', () => { if (floor) askToPrint(); });
  // What is on the map, put on it: as the paper is to have it, then as it was. Nothing of it is kept (store), and nothing
  // counts as open meanwhile: no cable is lit, and no camera's view drawn, because of what the panel shows.
  const worn = () => ({ hidden: [...hidden], cables: [...hiddenCables], jacks: showJacks, views: showViews, labels: showLabels, sizes: showSizes, grounds: showGrounds,
    legend: showLegend, picture: Boolean(underlayLayer && map.hasLayer(underlayLayer)), open: selectedKey, lit: related });
  function wear(now) {
    const was = worn();
    const swap = (kept, to) => { kept.clear(); to.forEach((one) => kept.add(one)); };
    swap(hidden, now.hidden); swap(hiddenCables, now.cables);
    showJacks = now.jacks; showViews = now.views; showLabels = now.labels; showSizes = now.sizes; showGrounds = now.grounds; showLegend = now.legend;
    selectedKey = now.open; related = now.lit;
    underlaySwitched(now.picture);
    if (now.grounds !== was.grounds) [...floor.rooms].reverse().filter(outdoor).forEach((room) => { const layer = roomLayers.get(room.id); if (showGrounds) layer.addTo(roomGroup).bringToBack(); else roomGroup.removeLayer(layer); });
    if (now.sizes !== was.sizes) floor.rooms.forEach((room) => roomLayers.get(room.id).setTooltipContent(roomLabelHtml(room)));
    floor.devices.forEach((d) => { const m = markers.get(d.id); if (m && markShown(d)) m.addTo(deviceGroup); else if (m) deviceGroup.removeLayer(m); });
    holderCounts();
    drawJacks();
    drawViews();
    drawRoutes(routed());
    renderLegend();
  }
  const dressed = (as) => {
    const shown = asLayers();
    return { hidden: !as.devices ? [...types.keys()] : shown.devices ? [...hidden] : [], cables: !as.cables ? [...CABLES.keys()] : shown.cables ? [...hiddenCables] : [],
      jacks: as.jacks, views: as.views, labels: as.labels, sizes: as.sizes, grounds: as.grounds, legend: as.legend, picture: as.picture, open: null, lit: new Set() };
  };
  // The map's box on the printed page: the paper, less its margins, the title's line over the box and a little to spare,
  // in CSS pixels. (Upright, a Letter page leaves 979 of them under its margins, and the title's line takes about 21: a box
  // of 960 ran 2 over, onto a second page, and took the legend at its foot with it.) And a marker on it.
  const PAGE = { across: 96, across_tall: 126, down: 126, down_tall: 120, pad: 0.03, marker: 18 };
  const pageBox = (as, tall) => {
    const [, , short, long] = PAPERS.find(([key]) => key === as.paper);
    return tall ? [short - PAGE.across_tall, long - PAGE.down_tall] : [long - PAGE.across, short - PAGE.down];
  };
  // The page says it is being printed, for map.css, and what stands on the map takes the size it has on paper.
  function toPaper(on) {
    onPaper = on;
    zoomThen = null;
    document.body.classList.toggle('printing', on);
    [...markers.values(), ...jackMarkers.values()].forEach((m) => m.update());
  }
  // The floor on a box so wide and so high: as large as fits, with the legend clear of the plan. Where it would lie over a
  // room, the plan is fitted beside it or above it, whichever leaves the plan larger, as on the screen. (Measured as it is
  // printed: whole, map.css, once the page says it is printing.)
  function layPage(wide, high) {
    const el = map.getContainer();
    Object.assign(el.style, { width: `${wide}px`, height: `${high}px`, flex: 'none' });
    map.invalidateSize({ animate: false });
    if (!roomGroup.getBounds().isValid()) return;
    const bounds = roomGroup.getBounds().pad(PAGE.pad);
    const fit = ([left, foot]) => map.fitBounds(bounds, { animate: false, paddingTopLeft: [left, 0], paddingBottomRight: [0, foot] });
    fit([0, 0]);
    const key = showLegend && legend.getContainer()?.getBoundingClientRect();
    const page = el.getBoundingClientRect();
    const under = key && floor.rooms.filter(roomShown).some((room) => {
      const box = roomLayers.get(room.id).getBounds();
      const [a, b] = [box.getSouthWest(), box.getNorthEast()].map((ll) => map.latLngToContainerPoint(ll));
      return Math.min(a.x, b.x) < key.right - page.left && Math.max(a.y, b.y) > key.top - page.top;
    });
    if (under) {
      const large = (kept) => map.getBoundsZoom(bounds, false, L.point(kept));
      const beside = [Math.round(key.right - page.left) + CLEAR, 0]; const above = [0, Math.round(page.bottom - key.top) + CLEAR];
      fit(large(above) > large(beside) ? above : beside);
    }
    fitLabels();
  }
  let viewBeforePrint = null;
  let foldedBeforePrint = null;
  let wornBeforePrint = null;
  window.addEventListener('beforeprint', () => {
    if (!floor || printing) return;
    endZoom();
    viewBeforePrint = { center: map.getCenter(), zoom: map.getZoom() };
    const as = toPrint();
    const now = dressed(as);
    printing = as;
    onPaper = true;                          // (the map is not fitted again as it is dressed for paper, nor as it is undressed)
    wornBeforePrint = worn();
    wear(now);
    foldedBeforePrint = legend.getContainer()?.querySelector('details:not([open])');      // on paper the legend is whole, however it was left on the screen
    if (foldedBeforePrint) foldedBeforePrint.open = true;
    map.off('resize', onResize);             // the page is smaller than the screen: lift the limits while printing
    limiting = false;
    map.setMinZoom(-5); map.setMaxBounds(null);
    toPaper(true);
    keyed = [];                              // (nothing of what was printed before this)
    $('printkey').classList.remove('apart');
    const [wide, high] = pageBox(as, pageIsTall(as));
    layPage(wide, high);
    // What the rooms too small for their names are called goes under the plan, on the one page, where the plan is hardly
    // smaller for it (ENOUGH); else on a page after the map's, and the plan is as large as without it. (On a smaller plan
    // fewer names fit, so the list may take more height than it was given: it is then given that.)
    const list = $('printkey');
    list.style.width = `${wide}px`;
    const listed = () => {
      list.innerHTML = keyed.length ? `<b>Rooms too small for their names</b><ul>${keyed.map(([mark, name]) => `<li><b>${esc(mark)}</b> <span>${esc(name)}</span></li>`).join('')}</ul>` : '';
      return keyed.length ? Math.ceil(list.getBoundingClientRect().height) : 0;
    };
    const ENOUGH = 0.85;            // (of the size the plan has without the list under it)
    const least = map.getZoom() + Math.log2(ENOUGH);
    let given = 0; let takes = listed();
    while (takes > given && map.getZoom() >= least) { given = takes; layPage(wide, high - given); takes = listed(); }
    const apart = map.getZoom() < least;
    if (apart) { layPage(wide, high); listed(); }
    list.classList.toggle('apart', apart);
    $('printtitle').textContent = !as.title ? '' : `${floor.label} · printed ${new Date().toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}`;
    labelNow();
  });
  window.addEventListener('afterprint', () => {
    if (!floor || !printing) return;
    const el = map.getContainer();
    el.style.width = ''; el.style.height = ''; el.style.flex = '';
    foldedBeforePrint = null;                // (the legend is drawn again, folded or open as it was left)
    wear(wornBeforePrint);
    wornBeforePrint = null;
    printing = null;
    toPaper(false);
    $('printkey').textContent = '';
    floor.rooms.forEach((room) => { const name = roomLayers.get(room.id)?.getTooltip()?.getElement(); name?.classList.remove('fine', 'upright', 'keyed'); if (name) Object.assign(name.style, { maxHeight: '', translate: '' }); });
    map.invalidateSize({ animate: false });
    map.on('resize', onResize);
    limiting = true;
    limitView(true);
    if (viewBeforePrint) map.setView(viewBeforePrint.center, viewBeforePrint.zoom, { animate: false });
    fitLabels();
    labelAll();
  });

  // Clicking empty map lets go of whatever is selected.
  map.on('click', (e) => {
    if (placing || measuring || routing || !floor || drawingRoom()) return;
    if (e.originalEvent.target.closest('.leaflet-interactive, .leaflet-marker-icon, .leaflet-control')) return;
    if (selectedKey || related.size || !panel.querySelector('.tiles')) guard(showFloorSummary);       // (already showing the floor: left as it is)
  });

  // ---------- search ----------
  // The bar's search covers everything; what it finds on a map is opened here, without leaving the page.
  // (A building found is a building chosen: it opens on the floor last looked at there, as from the panel.)
  document.addEventListener('found', (e) => {
    const { kind, id } = e.detail;
    const where = kind === 'building' ? lastIn(id) : e.detail.floor;
    const go = { device: goToDevice, room: goToRoom, jack: goToJack, building: (_, floorId) => guardAll(() => loadFloor(floorId)) }[kind];
    if (!go || !cfg.floors.some((f) => f.id === where)) return;        // people and models: follow the link
    e.preventDefault();
    go(id, where);
  });

  // ---------- keys ----------
  // While a cable is being drawn, Enter finishes it, Backspace takes back a point and Esc cancels. Otherwise Esc
  // backs out one step at a time: a menu that is open (the Layers box is one: ui.js closes it, and the key is
  // then spent), measuring, placing, a room tool, then the selection.
  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || document.querySelector('dialog[open]')) return;      // (a dialog that is open has the keys)
    if (e.key === 'Escape' && document.querySelector('.pop:popover-open')) return;          // (choices that are open, a device's types: Esc closes them, which is the browser's doing, and nothing else)
    const typing = e.target.closest('input, textarea, select');
    if (routing) {
      if (typing || e.target.closest('button')) return;       // (Enter on a button presses that button)
      if (e.key === 'Enter') stopRouting(true);
      if (e.key === 'Escape') stopRouting(false);
      if (e.key === 'Backspace' && routing.points.length) { routing.points.pop(); routeRedraw(); }
    } else if (e.key === 'Escape') {
      if (inHand?.held) hand();                 // (half way through dragging something of a room: it is as it was, and still in hand)
      else if (measuring) setMeasuring(false);
      else if (placing) stopPlacing();
      else if (drawingRoom()) stopRoomTools();
      else if (floor && !typing) guard(showFloorSummary);
    }
  });

  // ---------- start ----------
  if (!cfg.floors.length) {
    $('edittools').hidden = true;                  // nothing to work on: the tools are put away
    $('zoomin').closest('.mapbars').hidden = true;
    document.body.classList.add('nofloors');
    if (!cfg.admin) {
      panel.innerHTML = `<div class="empty">${ui('building')}<b>Nothing here yet</b><span>No buildings have been set up. An admin adds them in Settings → Buildings.</span></div>`;
      return;
    }
    // A new copy, for the admin who has just made it: where to begin, and what else there is to set up.
    const next = (href, icon, what) => `<li><a href="${href}">${ui(icon)} <span>${what}</span>${ui('arrow')}</a></li>`;
    panel.innerHTML = `<div class="head"><div class="tile-icon">${ui('building')}</div><div class="grow"><h2>Welcome</h2>
        <p class="sub">A new installation starts with a building.</p></div></div>
      <form id="firstbuilding" class="facts"><div class="fact"><span>Your first building</span>
        <div class="row"><input type="text" name="newbuilding" maxlength="100" required placeholder="Its name, e.g. Main Office" aria-label="Building name">
          <button type="submit" class="primary">${ui('plus')} Add</button></div>
        <div class="via">It starts with one floor. More floors and more buildings are added in <a href="/settings/buildings/">Settings</a>.</div></div></form>
      <h3>Then, on its map</h3>
      <div class="helpbody"><dl>
        <dt>Draw the rooms</dt><dd>With Edit on (the pencil, top right), use <b>Draw a room</b>, the second edit button. To trace over a satellite picture or a floor plan,
          add it as the floor's tracing image in Settings → Buildings and give its width in feet.</dd>
        <dt>Place devices</dt><dd>Click <b>Place</b>, the first edit button: it shows the marker it will place, and the arrow beside it offers the others. Click the map where it goes, then record what each device is plugged into.</dd>
      </dl></div>
      <h3>At any time</h3>
      <ul class="linklist">${next('/settings/appearance/', 'palette', 'Name, logo and colors')}
        ${next('/settings/types/', 'shapes', 'Device and room types')}
        ${next('/settings/buildings/', 'building', 'Import a building from a map file')}
        ${next('/inventory/', 'box', 'Import models from a catalog file')}
        ${next('/settings/', 'key', 'Users and permissions')}
        ${next('/settings/backups/', 'clock', 'Backups')}
        ${next('/settings/server/', 'server2', 'Server address and HTTPS')}</ul>`;
    $('firstbuilding').addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = new FormData(e.currentTarget);
      body.set('csrfmiddlewaretoken', csrf());
      let out = null;
      try {
        out = await (await fetch('/settings/', { method: 'POST', body, headers: { 'X-Requested-With': 'fetch' } })).json();
      } catch { /* said below */ }
      if (out?.ok) location.reload(); else window.tell(out?.message || 'The server did not respond. Check the connection and that the server is running.', 'Not saved');
    });
    return;
  }
  const remembered = store.get('floor', null);
  const asked = new URLSearchParams(location.search);       // links from other pages: /?floor=1&device=5 (or jack=, room=), /?building=2
  // The floor asked for; else the building asked for, on the floor last looked at there or its first (lastIn); else the
  // last floor looked at; else the first building, likewise. (The address read as the server reads it, map_view, so
  // that the page comes with the floor it opens on, whatever was typed: the last of a name given twice, a floor by its
  // number exactly as it is written, a building by a whole number in digits.)
  const lastAsked = (name) => asked.getAll(name).at(-1) ?? '';
  const known = (id) => (cfg.floors.some((f) => f.id === id) ? id : 0);
  const first = (cfg.floors.find((f) => String(f.id) === lastAsked('floor'))?.id || 0)
    || lastIn(/^\d{1,9}$/.test(lastAsked('building')) ? Number(lastAsked('building')) : 0) || known(remembered) || lastIn(cfg.floors[0].building_id);
  // (The floor the page came with, when it is this one: drawn at once, before the page is painted. map_view picks
  // it as this does, the last floor looked at from the cookie loadFloor keeps.)
  loadFloor(first, null, cfg.opens?.id === first ? cfg.opens.floor : null).then(() => {
    if (asked.get('device')) {
      const device = floor.devices.find((d) => d.id === Number(asked.get('device')));
      const moving = Boolean(asked.get('move') && device && editor);        // from a list's "move on the map": Edit is on and moving has begun
      if (moving && !editing) { $('editmode').click(); switchedEdit(); }       // (first: the switch draws the panel again, and must not draw over what is opened next)
      focus(Number(asked.get('device')), true);
      if (moving) startMoving(device);
    }
    else if (asked.get('jack')) goToJack(Number(asked.get('jack')), floor.id, true);
    else if (asked.get('room')) goToRoom(Number(asked.get('room')), floor.id, true);
  });
})();
