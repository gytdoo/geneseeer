"""How smoothly the interface moves: what jumps, flickers or stalls as each page comes in and as it is used.

    python3 testing/smoothness.py http://localhost:8000 NAME [--port 9333]

NAME is an admin's login there (its password: GENESEEER_PASSWORD, or it is asked for); --port is the DevTools port of
the Chromium to look through (9333 unless given: see browser.py). It loads every page of the crawl's list the login
has (and the first model's and person's), and presses what moves: the panel's stack on Inventory, People, Downloads
and Settings (a row a level down, a sibling around the heading, a line back up, a long level folded and unfolded; on
People, a person opened from the list and another person of their building), Downloads' collections, a folder opened
from its list (a tag on, and off again), a file opened and the ones after it (from the list, from a card) and a
building, a tag at the fronts of Users and of Buildings (on, a sibling, off; in Users a person opened from under it,
then their building and a tag of its people's), the Edit switch on and off and Help opened and closed on every page, a
heading that sorts, a find box and the bar's search typed into, a phone's width with its sheets and Edit (People's and
the map's), and on the map a device opened from the panel, another floor (pressed, and from the keyboard) and another
building, a device on another floor found by the search, the wheel, a drag, Edit on and off, the panel's edge dragged
beside the floor with the most on it (and put back) and, on a phone, the panel's grip and its sheet drawn up and down,
and another floor tapped. Everything is pressed with a real pointer, keys or a finger. It changes nothing: it only
switches Edit and opens things (and puts back what it dragged).

What it measures, in the page from the moment each document begins (a script given to every new document) and in
Chromium's own accounts of its frames, and the limits a smooth page keeps within (the line of a page or a press says
WRONG and what was over, and the exit code is 1, when one is passed):

    a layout shift      what moved without being moved (CLS: Chromium's sum of layout shifts that came with no press
                        of a key or button in the half second before them): over 0.01 in a page coming in or in a
                        press; and which elements moved, from where to where. After a press, a shift of what is in the
                        panel alone, in a frame in which the panel is moving (its stack's animation: rows closing up by
                        their height move what is under them), is the press's own however late it comes: the stack
                        moves once what was pressed for has come, and a server slow to answer would have it counted
    a long frame        a frame the browser took longer than 50 ms over (long-animation-frame; longtask where that is
                        missing): one over 100 ms answering a press or as a page comes in (after it is first painted),
                        and one over 50 ms while something was moving (three frames of a movement dropped); with the
                        script it was in, as file:line (where the function that was called begins: the work may be in
                        what it calls), and how much of it was drawing. A frame with no script of 5 ms or more in it and
                        under 5 ms of drawing is the browser waiting on its own work off the page's thread (a trace of
                        the map's showed its raster threads, which draw in software in a Chromium with no window, at
                        60 to 120 ms a tile): held to 100 ms. What this check's own sampling took is not counted (2 ms a
                        frame at most, as measured)
    a flicker           in the second after a press, sampled each frame after it is painted: anything in sight that
                        shows and then goes again (or goes and comes back, or is dimmed and undimmed), or jumps in size
                        twice (each key typed is a press of its own); in the second after a page is first painted,
                        anything that comes, goes or jumps in size at all. What the app moves on purpose moves as an
                        animation, and is let be: a change made with an animation of its own or of what holds it, or a
                        size that changes on three frames running
    a scroll jump       the window, the panel or a sheet scrolled by more than 2 px by itself after a press (or after a
                        page is first painted: one drawn again in place is put back before then). A glide that the press
                        itself starts is part of the press (the stack's, as a panel scrolled down to what was pressed
                        moves to the new heading: stack.js), and only that one: the scroller of what was pressed (the
                        panel, or the sheet, it was pressed in; never the window), a glide that begins within 700 ms of
                        the press, goes one way and no other (no step back at all), moves on four frames or more, none
                        of them more than GLIDE's step (what the busiest frame of the stack's 260 to 400 ms glide
                        does, with room for a frame late) nor more than 30% of the way, is over within 900 ms, and ends
                        where the press's glide aims: at the scroller's top (a heading open anew, a sheet back at its
                        top) or at the end its new length allows (the same heading). Anything else that scrolls is a
                        jump: a cut, however long the glide it hides in; a scroll that turns back, even all the way
                        back to where it was; one that starts late, runs on, or stops partway; one of a scroller the
                        press was not in (the window drifting); and a panel or a sheet drawn anew at another place
                        (known by its id, or by its tag and classes, as a sheet drawn again is)
    slow to show        a page first painted more than 1000 ms after it was asked for

It ends with the worst of what it found, and how many presses and pages it measured. The numbers are this machine's:
compare runs on one machine, not across machines. Chromium only (a Firefox has no account of its frames). What it
reports was tried once by making each kind of trouble on purpose in a page (a block hidden for two frames, a block
pushed in over the stage and sized twice, 150 ms of work while something moved, the window scrolled from a script):
each was reported, and the same page left alone reported nothing.
"""
import json
import os
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import Browser, password_for         # noqa: E402  (found beside this file, however it was started)
from crawl import PAGES                            # noqa: E402  (the same pages the crawl visits)

SHIFT, ANSWER, MOVING, SCROLL, PAINT = 0.01, 100, 50, 2, 1000         # the limits above
GLIDE = {'begins': 700, 'frames': 4, 'step': 240, 'share': 0.3, 'lasts': 900}       # a glide the press starts (above): its limits

# Given to every document as it begins, before any script of the page's: what it records, and how it says it.
RECORDER = r"""(() => {
  if (window.__smooth || !/^https?:$/.test(location.protocol)) return;
  const S = window.__smooth = { id: Math.random().toString(36).slice(2), shifts: [], frames: [], moving: [], stacking: [], scrolls: [], seen: new Map(), painted: 0, until: 0, from: 0 };
  const now = () => performance.now();
  // An element, as a reader of the report finds it: its tag, id, first classes, words, and the nearest id over it.
  const say = (el) => {
    if (el && el.nodeType !== 1) el = el.parentElement;
    if (!el) return '(gone)';
    if (el === document.documentElement || el === document.body) return el.tagName.toLowerCase();
    const id = el.id ? `#${el.id}` : '';
    const classes = [...el.classList].filter((c) => !/^leaflet-(interactive|zoom-animated)$/.test(c)).slice(0, 3).map((c) => `.${c}`).join('');
    const words = (el.getAttribute('aria-label') || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 30);
    let up = el.parentElement;
    while (up && !up.id) up = up.parentElement;
    return `${el.tagName.toLowerCase()}${id}${classes}${words ? ` "${words}"` : ''}${!id && up && up !== document.body ? ` in #${up.id}` : ''}`;
  };
  const box = (r) => r && [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)];
  const observe = (type, take) => { try { new PerformanceObserver((list) => list.getEntries().forEach(take)).observe({ type, buffered: true }); return true; } catch { return false; } };
  const inPanel = (node) => { const el = node && node.nodeType !== 1 ? node.parentElement : node; return Boolean(el?.closest('.side')); };
  observe('layout-shift', (e) => S.shifts.push({ t: e.startTime, v: e.value, input: e.hadRecentInput, panel: (e.sources || []).length > 0 && e.sources.every((s) => inPanel(s.node)),
    from: (e.sources || []).map((s) => ({ what: say(s.node), was: box(s.previousRect), is: box(s.currentRect) })) }));
  S.kind = (PerformanceObserver.supportedEntryTypes || []).includes('long-animation-frame') ? 'long-animation-frame' : 'longtask';
  observe(S.kind, (e) => S.frames.push({ t: e.startTime, d: e.duration, render: e.renderStart ? e.startTime + e.duration - e.renderStart : 0, layout: e.styleAndLayoutStart ? e.startTime + e.duration - e.styleAndLayoutStart : 0,
    scripts: (e.scripts || []).map((s) => ({ d: s.duration, url: s.sourceURL, fn: s.sourceFunctionName, at: s.sourceCharPosition, by: s.invoker, forced: s.forcedStyleAndLayoutDuration || 0 })) }));
  // (A scroller is known by its id, or its tag and classes: a sheet drawn again, open, is the same sheet.)
  const keyOf = S.keyOf = (el) => (el === document.scrollingElement ? 'the window' : el.id ? `#${el.id}` : `${el.tagName}.${[...el.classList].sort().join('.')}`);
  document.addEventListener('scroll', (e) => {
    const el = e.target === document ? document.scrollingElement : e.target;
    S.scrolls.push({ t: now(), el, key: keyOf(el), what: e.target === document ? 'the window' : say(el), y: el.scrollTop, x: el.scrollLeft });
  }, true);
  // What is sampled each frame: the frame's pieces (bar, panel and the rows of its stack, stage, list, sheet, dialog,
  // the map's panes), and whatever had its hidden, class, style or open changed, or was put in, since the last frame.
  const PIECES = '.topbar, .topbar > *, .side, .side > *, .side .panel > *, .side .levels > *, .side .levels .picks > *, #stage, #stage > *, .listbar, #results, #results > *, .tablewrap, .sheet, dialog[open], #findresults, #map, #map .leaflet-pane, .mapbars > *, .maphints > *, #editnote';
  const touched = new Map();
  const notice = new MutationObserver((records) => {
    if (now() > S.until) return;
    const map = document.getElementById('map');
    for (const r of records) {
      for (const n of r.type === 'childList' ? r.addedNodes : [r.target]) {
        if (n.nodeType !== 1 || touched.size > 600 || (map && map !== n && map.contains(n) && !n.matches('.leaflet-pane'))) continue;
        if (!touched.has(n)) touched.set(n, r.type === 'childList');
      }
    }
  });
  const scrollers = () => [document.scrollingElement, ...document.querySelectorAll('.side, .side .panel, .side .picks, .sheet, .tablewrap, #findresults, #panel')].map((el) => ({ el, key: keyOf(el), y: el.scrollTop, x: el.scrollLeft, what: el === document.scrollingElement ? 'the window' : say(el) }));
  const sample = () => {
    const t = now();
    if (!S.painted) {
      S.painted = t;
      S.start = scrollers();
      S.until = S.from ? Math.max(S.until, t + 1300) : t + 1300;          // (watched until a moment after it is first painted)
      notice.observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ['hidden', 'class', 'style', 'open'] });
    }
    const own = new Set(), busy = new Set();          // what moves itself, and what has something moving in it
    for (const a of document.getAnimations()) {
      const el = a.playState === 'running' && a.effect?.target;
      if (!el) continue;
      own.add(el);
      for (let n = el; n && !busy.has(n); n = n.parentElement) busy.add(n);
    }
    if (own.size) S.moving.push(t);
    if ([...own].some((el) => el.closest('.side'))) S.stacking.push(t);          // (the panel's stack moving: see the shifts)
    const els = new Map([...document.querySelectorAll(PIECES)].slice(0, 400).map((el) => [el, false]));
    touched.forEach((born, el) => els.set(el, born));
    S.seen.forEach((_, el) => { if (!els.has(el)) els.set(el, false); });
    touched.clear();
    for (const [el, born] of els) {
      // (The map's box while the map holds still beside a panel whose edge moves, or under a phone's sheet: it reaches on
      // under the panel, out of sight, and takes its new size once that is over: map.js, hold. What shows of it is still.)
      if (el.id === 'map' && el.parentElement?.classList.contains('holding')) continue;
      const on = el.isConnected, r = on ? el.getBoundingClientRect() : null;
      const v = Boolean(on && r.width > 0 && r.height > 0 && el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }));
      let m = busy.has(el);
      for (let n = el.parentElement; n && !m; n = n.parentElement) m = own.has(n);
      const state = { t, v, w: r ? Math.round(r.width) : 0, h: r ? Math.round(r.height) : 0, o: v ? Math.round(parseFloat(getComputedStyle(el).opacity) * 10) / 10 : 0,
        in: Boolean(r && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth), m };
      const past = S.seen.get(el);
      if (!past) { S.seen.set(el, [born ? { ...state, v: false, born: true } : state, ...(born ? [state] : [])]); continue; }
      const last = past[past.length - 1];
      if (last.v !== v || last.m !== m || Math.abs(last.w - state.w) >= 4 || Math.abs(last.h - state.h) >= 4 || Math.abs(last.o - state.o) >= 0.2) past.push(state);
    }
  };
  // Sampled after each frame is painted (a task set going from the frame's own callback runs once it is drawn), for as
  // long as something is being watched.
  const after = new MessageChannel();
  let running = false;
  const tick = () => after.port2.postMessage(0);
  S.cost = 0;
  after.port1.onmessage = () => { const began = now(); sample(); S.cost = Math.max(S.cost, now() - began); if (now() < S.until) requestAnimationFrame(tick); else running = false; };
  const watch = (ms) => { S.until = Math.max(S.until, now() + ms); if (!running) { running = true; requestAnimationFrame(tick); } };
  watch(30000);           // (the first frame is the first painted: the page holds paint until it has been read)
  // A press about to be made: what is known so far is let go of, and the next second and a half watched.
  S.begin = (inside = []) => {       // (inside: the keys of the scrollers what is pressed is in, whose own glide is let be)
    S.inside = inside;
    S.from = now();
    S.seen = new Map();
    S.moving = [];
    S.stacking = [];
    S.scrolls = [];
    S.presses = [S.from];
    S.start = scrollers();
    watch(1500);
    return { id: S.id, t: S.from };
  };
  S.press = () => { S.presses.push(now()); watch(1500); };          // (another press within the same measure: a key typed after the first)
  S.settled = (ms) => new Promise((done) => { const look = () => (S.painted && now() >= Math.max(S.painted, S.from) + ms ? done(true) : setTimeout(look, 50)); look(); });
  // What happened since the press (from: its time), or since the page was first painted (from: null).
  S.report = (from) => {
    const load = from === null;
    const start = load ? S.painted : from;
    const end = start + 1000;
    const shifts = S.shifts.filter((s) => s.t >= (load ? 0 : from))
      .map((s) => (!load && s.panel && S.stacking.some((m) => Math.abs(m - s.t) <= 40) ? { ...s, input: true } : s));         // (the panel's own movement: above)
    const sources = new Map();
    shifts.filter((s) => !s.input).forEach((s) => s.from.forEach((f) => sources.set(f.what, { ...f, v: (sources.get(f.what)?.v || 0) + s.v / Math.max(1, s.from.length) })));
    const moving = (f) => S.moving.some((m) => m <= f.t && m >= f.t - 40) && S.moving.some((m) => m >= f.t + f.d && m <= f.t + f.d + 40);
    const frames = S.frames.filter((f) => f.t + f.d >= (load ? 0 : from)).map((f) => ({ ...f, moving: moving(f), before: load && f.t < S.painted }));
    const flicker = [];
    const presses = load ? [start] : S.presses;
    S.seen.forEach((past, el) => {
      const steps = [];
      for (let i = 1; i < past.length; i++) {
        const a = past[i - 1], b = past[i];
        if (b.t < start || b.t > end || a.m || b.m || (!a.in && !b.in)) continue;
        if (a.v !== b.v) steps.push({ t: b.t - start, did: b.v ? (a.born ? 'came' : 'showed') : 'went' });
        else if (a.v && Math.abs(a.o - b.o) >= 0.2) steps.push({ t: b.t - start, did: b.o < a.o ? 'dimmed' : 'undimmed' });
        else if (a.v && (Math.abs(a.w - b.w) >= 4 || Math.abs(a.h - b.h) >= 4)) steps.push({ t: b.t - start, did: `${a.w}x${a.h} to ${b.w}x${b.h}`, sized: true });
      }
      // (A size that changes on three frames running or more is moving, with something beside it that moves: not a jump.)
      const runs = [];
      steps.filter((s) => s.sized).forEach((s) => { const run = runs[runs.length - 1]; if (run && s.t - run[run.length - 1].t <= 40) run.push(s); else runs.push([s]); });
      const jumps = runs.filter((run) => run.length < 3).flat();
      // (A press is answered by one change; a page, by being painted: what changes after that, changes once too often.
      // Each key typed is a press of its own.)
      const flips = steps.filter((s) => !s.sized), once = load ? 1 : 2;
      const pressOf = (s) => presses.filter((p) => p <= s.t + start).length;
      const most = (list) => Math.max(0, ...[...Map.groupBy(list, pressOf).values()].map((one) => one.length));
      if (most(flips) >= once || most(jumps) >= once) flicker.push({ what: say(el), steps: [...flips, ...jumps].sort((a, b) => a.t - b.t).slice(0, 4).map((s) => `${s.did} at ${Math.round(s.t)} ms`) });
    });
    // Each scroller's way since the press, a frame at a time (by its key), to where it stands now: a glide the press
    // started (GLIDE, in the check) or a jump.
    const scrolled = new Map();
    S.scrolls.filter((s) => s.t >= start).forEach((s) => {
      const was = scrolled.get(s.key) || { what: s.what, y: (S.start || []).find((k) => k.key === s.key)?.y ?? null, t: s.t - start, way: [], pressed: !load && (S.inside || []).includes(s.key) };
      was.way.push([s.t - start, s.y]);
      scrolled.set(s.key, { ...was, to: s.y, last: s.t - start });
    });
    scrollers().forEach((k) => { if (scrolled.has(k.key)) scrolled.get(k.key).end = Math.max(0, k.el.scrollHeight - k.el.clientHeight); });          // (as far as its new length allows)
    if (!load) {
      scrollers().forEach((k) => {           // (where each stands now: one drawn anew at another place sends no scroll of its own)
        const was = (S.start || []).find((s) => s.key === k.key);
        if (was && !scrolled.has(k.key) && Math.abs(k.y - was.y) > 0) scrolled.set(k.key, { what: k.what, y: was.y, to: k.y, t: null, way: [], anew: true });
      });
    }
    const glided = (s) => {
      if (load || s.y === null || s.anew || !s.way.length) return null;
      const at = [s.y, ...s.way.map(([, y]) => y)].filter((y, i, all) => i === 0 || y !== all[i - 1]);
      const steps = at.slice(1).map((y, i) => y - at[i]);
      const by = s.to - s.y, back = steps.filter((d) => Math.sign(d) !== Math.sign(by) && Math.abs(d) > 0.5).length;
      const aimed = Math.abs(s.to) <= 2 || (s.end != null && Math.abs(s.to - s.end) <= 2);          // (at its top, or as far as its new length allows)
      return { frames: steps.length, most: Math.max(0, ...steps.map(Math.abs)), back, began: Math.round(s.way[0][0]), lasted: Math.round(s.last - s.way[0][0]), pressed: !!s.pressed, aimed };
    };
    return {
      painted: load ? S.painted : null, kind: S.kind, cost: S.cost,
      shift: shifts.filter((s) => !s.input).reduce((sum, s) => sum + s.v, 0),
      moved: [...sources.values()].sort((a, b) => b.v - a.v).slice(0, 3),
      frames: frames.map((f) => {         // (less the check's own sampling, where it took 5 ms or more of the frame)
        const own = (s) => !s.url && s.by === 'MessagePort.onmessage';
        return { ...f, d: f.d - f.scripts.filter(own).reduce((sum, s) => sum + s.d, 0), t: f.t - start, scripts: f.scripts.filter((s) => !own(s)).sort((a, b) => b.d - a.d).slice(0, 2) };
      }).sort((a, b) => b.d - a.d).slice(0, 6),
      flicker: flicker.slice(0, 6), flickers: flicker.length,
      scrolled: [...scrolled.values()].filter((s) => s.y === null || Math.abs(s.to - s.y) > 0 || s.way.some(([, y]) => Math.abs(y - s.y) > 0)).map((s) => ({ what: s.what, by: s.y === null ? null : Math.round(s.to - s.y), t: s.t === null ? null : Math.round(s.t), anew: !!s.anew, glide: glided(s) })),
    };
  };
})()"""


def main():
    args = sys.argv[1:]
    port = None
    if '--port' in args:
        port = int(args[args.index('--port') + 1])
        del args[args.index('--port'):args.index('--port') + 2]
    base, name = args[:2]
    wrong, measured, sources = [], [], {}

    with Browser(base, port) as page:
        if not getattr(page, 'touch', False):
            raise SystemExit('smoothness.py measures in a Chromium: a Firefox gives no account of its frames.')
        page.cmd('Page.addScriptToEvaluateOnNewDocument', source=RECORDER)
        page.login(name, password_for(name))
        q = page.js
        phone = lambda: q('innerWidth') < 800

        def where(script):
            """A script of a long frame as file:line (where the function it was in begins), and what set it going."""
            url = script.get('url') or ''
            if not url.startswith(page.base):
                return script.get('by') or 'the browser'
            if url not in sources:
                sources[url] = q(f"fetch({json.dumps(url)}).then((r) => r.text())") or ''
            path = urlsplit(url).path
            path = 'inventory' + path if path.startswith('/static/') else path.lstrip('/')
            at = script.get('at')
            line = ':%d' % (sources[url].count('\n', 0, at) + 1) if isinstance(at, int) and at >= 0 else ''
            return f"{path}{line} ({script.get('fn') or script.get('by') or '?'})"

        def judge(what, seen):
            measured.append(what)
            said, score = [], 0.0
            if seen['shift'] > SHIFT:
                moved = '; '.join(f"{m['what']} {m['was']}->{m['is']}" for m in seen['moved'])
                said.append(f"shift {seen['shift']:.3f} ({moved})")
                score = max(score, seen['shift'] / SHIFT)
            for f in seen['frames']:
                if f.get('before'):
                    continue
                # (A frame with no script of 5 ms or more in it and under 5 ms of drawing is the browser waiting on work
                # of its own, off the page's thread: held to the longer limit.)
                limit = MOVING if f['moving'] and (f['scripts'] or f.get('render', 0) >= 5) else ANSWER
                if f['d'] > limit:
                    cause = ', '.join(f"{s['d']:.0f} ms in " + where(s) + (f", {s['forced']:.0f} ms of it forced layout" if s['forced'] > 5 else '') for s in f['scripts']) or 'no script over 5 ms'
                    said.append(f"a {f['d']:.0f} ms frame{' while something moved' if f['moving'] else ''} at {f['t']:.0f} ms ({cause}; {f.get('render', 0):.0f} ms drawing, {f['layout']:.0f} of it style and layout)")
                    score = max(score, f['d'] / limit)
                    break
            if seen['flickers']:
                said.append('flicker: ' + '; '.join(f"{x['what']} {', '.join(x['steps'])}" for x in seen['flicker'][:3]) + (f' (and {seen["flickers"] - 3} more)' if seen['flickers'] > 3 else ''))
                score = max(score, 1 + seen['flickers'] / 2)
            def glides(s):
                g = s['glide']
                return bool(g) and s['by'] is not None and g['pressed'] and g['aimed'] and g['began'] <= GLIDE['begins'] and not g['back'] \
                    and g['frames'] >= GLIDE['frames'] and g['most'] <= min(GLIDE['step'], GLIDE['share'] * abs(s['by'])) and g['lasted'] <= GLIDE['lasts']
            moved = [s for s in seen['scrolled'] if s['by'] is None or abs(s['by']) > SCROLL or (s['glide'] and s['glide']['most'] > SCROLL)]
            jumps = [s for s in moved if not glides(s)]
            def how(s):
                if s['by'] is None:
                    return 'somewhere new'
                if s['anew']:
                    return f"by {s['by']} px, drawn anew there"
                g = s['glide']
                return f"by {s['by']} px at {s['t']} ms" + (f" ({g['frames']} frame{'s' if g['frames'] != 1 else ''}, the most {g['most']} px in one"
                                                             f"{', turning back' if g['back'] else ''}{'' if g['aimed'] else ', stopping short'}"
                                                             f"{'' if g['pressed'] else ', not what was pressed in'}, over {g['lasted']} ms)" if g else '')
            if jumps:
                said.append('scrolled by itself: ' + '; '.join(f"{s['what']} {how(s)}" for s in jumps[:3]))
                score = max(score, 1 + max(abs(s['by'] or 50) for s in jumps) / 50)
            if seen['painted'] is not None and seen['painted'] > PAINT:
                said.append(f"first painted after {seen['painted']:.0f} ms")
                score = max(score, seen['painted'] / PAINT)
            longest = max([f['d'] for f in seen['frames'] if not f.get('before')] or [0])
            numbers = f"shift {seen['shift']:.3f}, longest frame {f'{longest:.0f} ms' if longest else 'under 50 ms'}" + (f", painted at {seen['painted']:.0f} ms" if seen['painted'] is not None else '') \
                + ''.join(f", {s['what']} glided {s['by']} px over {s['glide']['frames']} frames" for s in moved if glides(s))
            if said:
                wrong.append((score, f'{what}: ' + '; '.join(said)))
            print(('WRONG ' if said else '  ok  ') + what + (': ' + '; '.join(said) if said else f'  ({numbers})'))

        def loaded(what):
            """The page just gone to (or come to by a press), from its first paint to a second after."""
            q('__smooth.settled(1100)')
            judge(what, json.loads(q('JSON.stringify(__smooth.report(null))')))

        def measure(what, act, wait=1.4, inside=()):
            mark = json.loads(q(f'JSON.stringify(__smooth.begin({json.dumps(list(inside))}))'))
            act()
            page.wait(wait)
            page.settled()
            if q("window.__smooth?.id || ''") != mark['id']:          # (a press that went to another page, or drew this one again)
                loaded(what + ' (a page drawn anew)')
            else:
                judge(what, json.loads(q(f"JSON.stringify(__smooth.report({mark['t']}))")))

        def spot(selector, nth=0):
            """Where the nth shown thing matching selector stands, brought into sight first (before anything is measured):
            on its first line, where a name runs onto two (the gap between them is no part of the link)."""
            got = q("(() => { const el = [...document.querySelectorAll(%s)].filter((e) => e.checkVisibility()).at(%d); if (!el) return 'null';"
                    " el.scrollIntoView({ block: 'nearest', behavior: 'instant' }); const r = el.getClientRects()[0] || el.getBoundingClientRect();"
                    " const inside = []; for (let n = el.parentElement; n; n = n.parentElement) if (['auto', 'scroll'].includes(getComputedStyle(n).overflowY)) inside.push(window.__smooth.keyOf(n));"
                    " return JSON.stringify({ x: r.left + Math.min(r.width / 2, 120), y: r.top + Math.min(r.height / 2, 18), inside, said: (el.getAttribute('aria-label') || el.textContent).replace(/\\s+/g, ' ').trim().slice(0, 40) }); })()" % (json.dumps(selector), nth))
            time.sleep(0.3)
            return json.loads(got)

        def press(what, selector, nth=0, wait=1.4):
            at = spot(selector, nth)
            if not at:
                print(f'  --  {what}: nothing to press ({selector})')
                return False
            hand = page.tap if phone() else page.click
            measure(what.replace('%s', f'"{at["said"]}"'), lambda: hand(at['x'], at['y']), wait, at['inside'])
            return True

        def by_hand(x, y, dx, dy, steps, finger=False):
            """Taken at a point (by the pointer, or a finger), moved a frame at a time as a hand moves it, and let go."""
            if finger:
                page._touch('touchStart', [(x, y)])
            else:
                page.move(x, y)
                page._mouse('mousePressed', x, y, button='left', buttons=1, clickCount=1)
            for step in range(1, steps + 1):
                at = (x + dx * step / steps, y + dy * step / steps)
                if finger:
                    page._touch('touchMove', [at])
                else:
                    page._mouse('mouseMoved', *at, button='left', buttons=1)
                time.sleep(0.012)            # (with the time each move takes to send: about one a frame)
            if finger:
                page._touch('touchEnd', [])
            else:
                page._mouse('mouseReleased', x + dx, y + dy, button='left', clickCount=1)

        def typed(what, selector, text):
            at = spot(selector)
            if not at:
                print(f'  --  {what}: nothing to type in ({selector})')
                return
            page.click(at['x'], at['y'])
            page.wait(0.3)
            keys = lambda letters: [(q('__smooth.press()'), page.key(letter), page.wait(0.15)) for letter in letters]
            measure(f'{what} ("{text}", a key at a time)', lambda: keys(text))
            measure(what + ', and taken back', lambda: keys(['Backspace'] * len(text)))

        # ---- every page, as it comes in; Help opened and closed, and Edit on and off, on each
        answers = lambda path: q(f"fetch({json.dumps(path)}, {{redirect: 'manual'}}).then((r) => r.status)")
        # (Downloads' Users is there only while some login has My files or files are kept for someone: asked of Downloads'
        # own panel, which lists it then, not of its address, whose 404 the page would say as an error.)
        users = 'data-layer="files:people"' in q("fetch('/downloads/').then((r) => r.text())")
        pages = [path for path in PAGES if (users or path != '/downloads/people/') and answers(path) == 200]
        for path, link in (('/inventory/', '/inventory/models/'), ('/people/', '/people/')):         # (and the first model's page and person's, as the crawl does)
            if path in pages:
                page.go(path)
                first = q(f"[...document.querySelectorAll('#stage a[href^=\"{link}\"]')].map((a) => a.getAttribute('href')).find((h) => /\\/\\d+\\/$/.test(h)) || ''")
                if first:
                    pages.append(first)
        page.editing(False)
        page.size(1500, 900)
        for path in pages:
            page.go(path)
            loaded(f'{path} comes in')
            if press(f'{path}: Help opened', '#help > summary'):
                press(f'{path}: Help closed', '#help > summary')
            if press(f'{path}: Edit on', '.editswitch'):
                press(f'{path}: Edit off', '.editswitch')
        page.editing(False)

        # ---- the panel's stack, page by page
        if '/inventory/' in pages:
            page.go('/inventory/')
            press('Inventory: a type a level down, %s', '.side a.pick[data-set^="kind="]', 2)
            if press('Inventory: the other types unfolded behind the heading', '.side details.folds > summary.head'):
                press('Inventory: a sibling from them, %s', '.side details.folds[open] a.pick[data-set^="kind="]', 1)
            press('Inventory: a line back up, %s', '.side .levels > a.layer:not(.pick)')
            if press('Inventory: the long level of buildings unfolded', '.side details.folds > summary.head'):
                press('Inventory: ...and folded again', '.side details.folds > summary.head')
            page.go('/inventory/')
            if press('Inventory: the long level of buildings unfolded again', '.side details.folds > summary.head'):
                typed("Inventory: the buildings' find box typed into", '.side details.folds[open] .pickfind', 'el')
                press('Inventory: a building chosen from it, %s', '.side details.folds[open] a.pick[data-set^="building="]', 3)
            typed("Inventory: the bar's search typed into", '#find', 'ro')
            page.go('/inventory/?view=list')
            press('Inventory list: sorted by a heading, %s', 'th a.sort', 0)
            press('Inventory list: sorted again the other way, %s', 'th a.sort', 0)
            press('Inventory list: sorted by another heading, %s', 'th a.sort', 2)
        if '/people/' in pages:
            page.go('/people/')
            press('People: a building a level down, %s', '.side a.pick[data-set^="building="]', 2)
            if press('People: the other buildings unfolded behind the heading', '.side details.folds > summary.head'):
                press('People: a sibling from them, %s', '.side details.folds[open] a.pick[data-set^="building="]', 0)
            press('People: a line back up, %s', '.side .levels > a.layer:not(.pick)')
            typed("People: the panel's find box typed into", '.side .pickfind', 'har')
            press('People: sorted by a heading, %s', 'th a.sort', 1)
            press('People: sorted by the first heading, %s', 'th a.sort', 0)
            # (A person is a level down from their building: the heading among its people, folded away behind it where
            # there are many, under the lines of All buildings and of their building.)
            page.go('/people/')
            press('People: a building a level down again, %s', '.side a.pick[data-set^="building="]', 1)
            press('People: a person opened from the list, %s', '#results .what a[href^="/people/"]:not([tabindex="-1"])', 0)
            if not press('People: another person of the building about the heading, %s', '.side .levels > a.pick[data-layer^="person:"]', 0):
                if press("People: the building's people unfolded behind the heading", '.side details.folds > summary.head'):
                    press('People: another person of the building, %s', '.side details.folds[open] a.pick[data-layer^="person:"]', 1)
            press('People: a line back up to the building, %s', '.side .levels > a.layer[data-layer^="building:"]:not([data-layer="building:all"]):not(.pick)')
            # (The last building, the panel scrolled down to it: the panel keeps its place, then glides to the heading.)
            page.go('/people/')
            press('People: the last building, far down the panel, %s', '.side a.pick[data-set^="building="]', -1)
        if '/downloads/' in pages:
            page.go('/downloads/')
            press('Downloads: the collection %s', '.side a.pick[data-layer="files:device"]')
            press('Downloads: the collection %s', '.side a.pick[data-layer="files:people"]')
            page.go('/downloads/')
            press('Downloads: a folder a level down, from the list, %s', '#results .what > div > a[data-go]', 0)
            press('Downloads: a line back up, %s', '.side .levels > a.layer:not(.pick)')
            press('Downloads: a tag chosen, %s', '.side a.pick[data-layer^="tag:"]', 0)
            press('Downloads: a sibling around the heading, %s', '.side a.pick[data-layer^="tag:"]', 0)
            press('Downloads: a folder a level down with the tag on, %s', '#results .what > div > a[data-go]', 0)
            press('Downloads: the tag let go of, %s', '.side .levels > a.layer[data-step]:not(.pick)')
            press('Downloads: a line back up, %s', '.side .levels > a.layer:not(.pick)')
            press('Downloads: sorted by a heading, %s', 'th a.sort', 1)
            # (A file opened shows what is in it: the room a picture, a text or a video takes is there before it comes. The
            # arrows and their keys go on to the next. Then the same from a card.)
            page.go('/downloads/')
            press('Downloads: a folder a level down, for its files, %s', '#results .what > div > a[data-go]', 0)
            if press('Downloads: a file opened from the list, %s', '#results a[data-down]:not([tabindex="-1"])', 0):
                press('Downloads: the file after it, by its arrow', '.steps a[rel="next"][href]')
                if spot('.steps a[rel="next"][href]'):
                    measure('Downloads: the one after that, by the arrow key', lambda: page.key('ArrowRight'))
                press('Downloads: up to the folder it is in, %s', '.side .levels > a.layer:not(.pick)', -1)
            if press('Downloads: Cards', '.listbar .viewswitch a', 0):
                press('Downloads: a file opened from its card, %s', '#results a.shot.full', 0)
                press('Downloads: up to its folder again, %s', '.side .levels > a.layer:not(.pick)', -1)
                press('Downloads: List again', '.listbar .viewswitch a', 1)
            page.go('/downloads/')
            if press('Downloads: Buildings, %s', '.side a.pick[data-layer="files:buildings"]'):
                press('Downloads: a building a level down, %s', '.side a.pick[data-layer^="dir:"]', 0)
            # (The tags at the fronts of Users and of Buildings: one chosen, a sibling about it, let go of; a person opened
            # from under one, on their own tag; the line of their building, and a tag of its people's chosen there. Users only
            # where the copy has it, while some login has My files or files are kept for someone: then it is among pages.)
            if '/downloads/people/' in pages:
                page.go('/downloads/people/')
                if press("Downloads: Users, a tag at its panel's foot chosen, %s", '.side a.pick[data-layer^="tagged:"]', 0):
                    press('Downloads: Users, a sibling around the tag, %s', '.side .levels a.pick[data-layer^="tagged:"]', 0)
                    press('Downloads: Users, the tag let go of, %s', '.side .levels > a.layer[data-step]:not(.pick)')
                    for n in range(3):          # (a tag some person's files carry: one of an account's alone has no person under it)
                        if not press('Downloads: Users, a tag chosen again, %s', '.side a.pick[data-layer^="tagged:"]', n) or spot('.side a.pick[data-layer^="person:"]'):
                            break
                        press('Downloads: Users, that tag let go of, %s', '.side .levels > a.layer[data-step]:not(.pick)')
                    press('Downloads: Users, a person opened from under it, %s', '.side a.pick[data-layer^="person:"]', 0)
                    if press('Downloads: Users, the line of their building, %s', '.side .levels > a.layer[data-layer^="building:"]:not(.pick)'):
                        press("Downloads: Users, a tag of its people's chosen, %s", '.side a.pick[data-layer^="tagged:"]', 0)
                        press('Downloads: Users, that tag let go of, %s', '.side .levels > a.layer[data-step]:not(.pick)')
            page.go('/downloads/buildings/')
            if press("Downloads: Buildings, a tag at its panel's foot chosen, %s", '.side a.pick[data-layer^="tagged:"]', 0):
                press('Downloads: Buildings, the tag let go of, %s', '.side .levels > a.layer[data-step]:not(.pick)')
        if '/settings/buildings/' in pages:
            page.go('/settings/buildings/')
            press('Settings: a section around the heading, %s', '.side .levels a.pick', 0)
            press('Settings: another section, %s', '.side .levels a.pick', 3)
            press('Settings: back to Buildings, %s', '.side .levels a.pick[href="/settings/buildings/"]')
            press('Settings: sorted by a heading, %s', 'th a.sort', 0)
            if press('Settings: a building opened to its floors, %s', 'a.opens', 0):
                press('Settings: ...and shut again, %s', 'a.opens', 0)
            page.go('/settings/activity/')
            typed("Activity: its list's search typed into", 'form[data-live] input[type=search]', 'log')

        # ---- the map
        fullest = None              # (the floor with the most on it, and its room with the most devices in it: both measures use them)
        if '/' in pages:
            page.go('/', settle=2.0)
            mid = lambda: json.loads(q("(() => { const r = document.getElementById('map').getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2 }); })()"))
            press('Map: a device opened from the panel, %s', '#panel a[data-device]', 0, wait=2.0)
            press('Map: a line back up to the floor, %s', '#panel .trail .layer[data-home]', 0, wait=2.0)
            press('Map: another floor of the building, %s', '#panel .floors a[data-floor]:not([aria-current])', 0, wait=2.5)
            # (The building's floors from the keyboard: the arrow key along their row, then Enter on the floor it is on.)
            if q("Boolean(document.querySelector('#panel .floors [aria-current]'))"):
                q("document.querySelector('#panel .floors [aria-current]').focus()")
                measure("Map: the arrow key along the building's floors", lambda: page.key('ArrowRight'), wait=1.0)
                measure('Map: ...and Enter on the floor the keyboard is on', lambda: page.key('Enter'), wait=2.5)
            # (A device on the building's other floor, found by the bar's search: its name typed, then Enter.)
            other = q("(async () => { const cfg = JSON.parse(document.getElementById('config').textContent); const shown = Number(document.querySelector('#panel .floors [aria-current]')?.dataset.floor);"
                      " const here = cfg.floors.find((f) => f.id === shown); const mate = here && cfg.floors.find((f) => f.building_id === here.building_id && f.id !== shown); if (!mate) return '';"
                      " const names = (await (await fetch(`/api/floors/${mate.id}/`)).json()).devices.map((d) => d.name); return names.find((n) => n.length > 5 && names.indexOf(n) === names.lastIndexOf(n)) || ''; })()")
            if other:
                box = spot('#find')
                page.click(box['x'], box['y'])
                page.type(other)
                page.wait(1.5)
                measure("Map: a device on the building's other floor, found by the search (Enter)", lambda: page.key('Enter'), wait=3.0)
                press("Map: ...and the place's line, back to that floor, %s", '#panel .trail .layer[data-home]', 0, wait=2.0)
            centre = mid()
            measure('Map: zoomed in with the wheel', lambda: [page.wheel(centre['x'], centre['y'], -240) for _ in range(3)], wait=1.5)
            measure('Map: zoomed out with the wheel', lambda: [page.wheel(centre['x'], centre['y'], 240) for _ in range(3)], wait=1.5)
            measure('Map: dragged about', lambda: page.drag(centre['x'], centre['y'], 160, 90, steps=12), wait=1.5)
            press('Map: Edit on', '.editswitch', wait=2.0)
            press('Map: a device opened from the panel while editing, %s', '#panel a[data-device]', 0, wait=2.0)
            press('Map: Edit off', '.editswitch', wait=2.0)
            press('Map: a line back up to the floor, %s', '#panel .trail .layer[data-home]', 0, wait=2.0)
            if press('Map: the buildings unfolded behind the heading', '#panel details.folds > summary.head'):
                press('Map: another building, %s', '#panel .place > details.folds[open] ~ .picks a.pick', 2, wait=3.0)
            else:
                press('Map: another building, %s', '#panel .levels > a.pick[data-layer^="b"]', 0, wait=3.0)
            # The panel's edge, dragged beside the floor with the most on it: the map holds still under it, and settles once.
            # (And the room there with the most devices in it, whose list in the panel is long: the last of them is pressed.)
            fullest = json.loads(q("(async () => { let most = null; for (const f of JSON.parse(document.getElementById('config').textContent).floors) {"
                                   " const devices = (await (await fetch(`/api/floors/${f.id}/`)).json()).devices; if (!most || devices.length > most.devices.length) most = { id: f.id, devices }; }"
                                   " if (!most) return 'null'; const rooms = {}; most.devices.forEach((d) => { if (d.room) rooms[d.room] = (rooms[d.room] || 0) + 1; });"
                                   " const room = Object.entries(rooms).sort((a, b) => b[1] - a[1])[0]; return JSON.stringify({ floor: most.id, room: room ? room[0] : null }); })()"))
            biggest = fullest and fullest['floor']
            if biggest:
                page.go(f'/?floor={biggest}', settle=2.5)
                edge = q("(() => { const r = document.querySelector('.frame > .sizer').getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + 300 }); })()")
                edge = json.loads(edge)
                measure("Map: the panel's edge dragged wider, on the largest floor", lambda: by_hand(edge['x'], edge['y'], 180, 0, steps=30), wait=1.5)
                measure("Map: ...and narrower again", lambda: by_hand(edge['x'] + 180, edge['y'], -240, 0, steps=40), wait=1.5)
                measure("Map: ...and put back with a double-click", lambda: (page.click(edge['x'] - 60, edge['y']), page.click(edge['x'] - 60, edge['y'], times=2)), wait=1.5)
            if fullest and fullest['room']:          # (the panel scrolled down to it: it keeps its place, then glides to the heading)
                page.go(f"/?floor={fullest['floor']}&room={fullest['room']}", settle=2.5)
                press("Map: the last device of a long room's list, %s", '#panel a.layer.pick[data-device]', -1, wait=2.0)

        # ---- a phone: its sheets, and the map's grip
        page.size(390, 844)
        if '/inventory/' in pages:
            page.go('/inventory/')
            loaded('Phone: /inventory/ comes in')
            if press("Phone: Inventory's sheet drawn up, %s", '.sheetbtn'):
                press('Phone: a type chosen in the sheet, %s', '.sheet:popover-open a.pick[data-set^="kind="]', 1)
                press('Phone: the sheet let down, %s', '.sheet:popover-open .sheethead button.primary')
        if '/people/' in pages:
            page.go('/people/')
            loaded('Phone: /people/ comes in')
            if press("Phone: People's buildings unfolded", '.levels[data-compact] > .head'):
                press('Phone: ...and folded again', '.levels[data-compact] > .head')
            # (Undo and Save's line comes down from under the bar, the page under it moved down with it, and goes back up.)
            if press('Phone: /people/: Edit on', '.editswitch'):
                press('Phone: /people/: Edit off', '.editswitch')
        if '/downloads/' in pages:
            page.go('/downloads/')
            loaded('Phone: /downloads/ comes in')
            press('Phone: Downloads, the collection %s', '.side a.pick[data-layer="files:device"]')
            if press("Phone: Downloads' sheet drawn up, %s", '.sheetbtn'):
                press('Phone: the sheet let down, %s', '.sheet:popover-open .sheethead button.primary')
            page.go('/downloads/')
            press('Phone: Downloads, a folder a level down, from the list, %s', '#results .what > div > a[data-go]', 0)
            press('Phone: Downloads, a line back up, %s', '.side .levels > a.layer:not(.pick)')
            press('Phone: Downloads, a folder a level down, for its files, %s', '#results .what > div > a[data-go]', 0)
            if press('Phone: Downloads, a file opened, %s', '#results a[data-down]:not([tabindex="-1"])', 0):
                press('Phone: Downloads, the file after it', '.steps a[rel="next"][href]')
            # (A tag at the fronts of Users and of Buildings, chosen in the sheet and let go of; in Users, a person opened
            # from under it, then their building's line, and a tag of its people's. Each only where the copy has it.)
            for front, said in (('/downloads/people/', 'Users'), ('/downloads/buildings/', 'Buildings')):
                if front not in pages:
                    continue
                page.go(front)
                if press(f"Phone: {said}' sheet drawn up, %s", '.sheetbtn') and press(f'Phone: {said}, a tag chosen in the sheet, %s', '.sheet:popover-open a.pick[data-layer^="tagged:"]', 0):
                    press(f'Phone: {said}, the tag let go of, %s', '.side .levels > a.layer[data-step]:not(.pick)')
            if '/downloads/people/' in pages:
                for n in range(3):              # (a tag some person's files carry, as above)
                    page.go('/downloads/people/')
                    if not (press("Phone: Users' sheet drawn up again, %s", '.sheetbtn') and press('Phone: Users, a tag chosen again, %s', '.sheet:popover-open a.pick[data-layer^="tagged:"]', n)):
                        break
                    if spot('.sheet:popover-open a.pick[data-layer^="person:"]') or (press("Phone: Users, the tag's people drawn up, %s", '.sheetbtn') and spot('.sheet:popover-open a.pick[data-layer^="person:"]')):
                        break
                if press('Phone: Users, a person opened from under it, %s', '.sheet:popover-open a.pick[data-layer^="person:"]', 0) \
                        and press('Phone: Users, the line of their building, %s', '.side .levels > a.layer[data-layer^="building:"]:not(.pick)'):
                    if press("Phone: Users, the building's sheet drawn up, %s", '.sheetbtn') and press("Phone: Users, a tag of its people's chosen, %s", '.sheet:popover-open a.pick[data-layer^="tagged:"]', 0):
                        press('Phone: Users, that tag let go of, %s', '.side .levels > a.layer[data-step]:not(.pick)')
        if '/' in pages:
            page.go('/', settle=2.0)
            loaded('Phone: the map comes in')
            for n in range(3):
                press(f'Phone: the map panel\'s grip pressed ({n + 1} of 3)', '#grip', wait=1.5)
            if q("document.body.classList.contains('sheet-low')"):          # (the grip's last press left the sheet folded to its name: opened again, unmeasured)
                at = spot('#grip')
                page.tap(at['x'], at['y'])
                page.wait(1.0)
            press("Phone: another floor of the building, in the sheet's heading, %s", '#panel .floors a[data-floor]:not([aria-current])', 0, wait=2.5)
            press('Phone: a device opened from the panel, %s', '#panel .levels a.layer.pick[data-device]', 0, wait=2.0)
            grip = spot('#grip')
            if grip:
                measure("Phone: the map's sheet drawn up by its grip", lambda: by_hand(grip['x'], grip['y'], 0, -220, steps=30, finger=True), wait=1.5)
                grip = spot('#grip')
                measure("Phone: ...and down until it folds", lambda: by_hand(grip['x'], grip['y'], 0, 600, steps=40, finger=True), wait=1.5)
                press('Phone: the folded sheet tapped open, %s', '#panel .head', wait=1.5)
                q("localStorage.removeItem('sheet')")          # (as tall as it starts, the next time)
            # (The line comes down from under the bar with the map's stage, the sheet staying where it stands, and goes back up.)
            if press('Phone: the map, Edit on', '.editswitch', wait=2.0):
                press('Phone: the map, Edit off', '.editswitch', wait=2.0)
            if fullest and fullest['room']:
                page.go(f"/?floor={fullest['floor']}&room={fullest['room']}", settle=2.5)
                press("Phone: the last device of a long room's list, %s", '#panel a.layer.pick[data-device]', -1, wait=2.0)
        page.size(1500, 900)

        for problem in page.problems:
            print('WRONG the page said:', problem)
            wrong.append((0, f'the page said: {problem}'))

    if wrong:
        print('\nThe worst first:')
        for _, line in sorted(wrong, key=lambda w: -w[0])[:15]:
            print('  ' + line)
    print(f'{len(measured)} pages and presses measured as {name}: ' + (f'{len(wrong)} over their limits.' if wrong else 'all of them smooth.'))
    sys.exit(1 if wrong else 0)


if __name__ == '__main__':
    main()
