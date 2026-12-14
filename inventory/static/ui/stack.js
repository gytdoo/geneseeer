/* The design core, part five: the panel's stack as it moves, on the map, on every page beside it, and from one page
   to the next; and what is measured, before it is painted. Loaded in the page's head, ahead of everything else (ui.js
   and the map's script build on it), so that a page reached from a choice of the stack moves its stack from what it
   was, and the bar, the panel and the lists are fitted to their room, before any of it is painted.

   UI            token (a value of the core), ms (one of its timings), calm (less movement was asked for), and
                 restack: the stack moved from what it was to what it is now
   drawn again   a page drawn again in place (the Edit switch, a Save) stands where it stood in the window
   as it stands  a row left open is open again, and what only https says shows, as each part is read
   a new page    reached from a choice of the stack, its stack moves from what it was on the page before */

window.UI = (() => {
  // A value of the design core (tokens.css), for the few things a script must be told: how long a movement takes, a color the map draws in.
  const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const ms = (name) => { const said = token(name); return parseFloat(said) * (said.endsWith('ms') ? 1 : 1000); };
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
  return { token, ms, calm };
})();

/* The panel's stack: the layers that lead back up (the trail) and the heading of what is open under them, on the map
   and on every other page. A layer and a heading of the same thing carry the same name (data-layer), so that going down
   a level the heading is seen to shrink into its line, and going back up to grow out of it. Nothing in the panel jumps,
   and each piece moves as what it is:
     a row of the stack      changes size and color where it stands; one that goes closes up where it stood (the others
                             of a level folding into its new heading), one that comes opens out where it stands, so that
                             what stays is seen to move to its new place, the further the longer
     a heading or a line     marked data-opens-out (Downloads' folders, opened from the list on the stage, which is no
                             row of the stack to grow out of) does the same: it opens out where it stands as it comes, and
                             closes up as it goes, rather than coming in, or going, whole, so that what stays under it in
                             the panel (the tags of what is open) is not pushed aside at once
     a list's title          and its box to find a row in come and go with its rows; a list gathered out of the stack's
                             own rows (a level's choices, back under their heading) opens its frame round them
     what stays put          whatever is open (data-fixture: the note that editing is off, a phone's button for the
                             lists) never comes in: it stands still, and opens out or closes up only between a page
                             that has it and one that has not. (The panel's foot, with the page's help, is no part of
                             the panel: it stands where the panel ends.)
     what is open            under the stack, its details (a device's, a model's picture) come in with its heading, but
                             what stood there already (the same words in the same place) stays as it is
     the panel's scroll      a panel scrolled down to what was pressed keeps its place as the change goes in, then glides
                             to the new heading in step with the stack (a phone's sheet, to its top): see keep, below
   restack(box, change): change() puts the new stack in place (box: one part of the page, or several that change
   together). The same thing drawn afresh (a save) has nothing to move;
   the same heading over lists that changed (a filter of the level it is on: Inventory's Location) moves only those
   rows, and the choice in force takes its color as the one before gives it up. A new page moves its stack the same,
   from what the panel was on the page before it (look: kept by ui.js as that page is left; play), but for what is under
   its stack: all of that is new, and stands where it ends from the first frame (play: ends). */
window.UI.restack = (() => {
  // What the stack is drawn with, in order: its rows, the title and find box of each list of them (a title that heads
  // something else is none of it: a thing's files, standing over a list of rows; and under the last row a form, a
  // note), and what stays put. One folded away out of sight, or in a phone's sheet (drawn over the page, not in it),
  // is not seen; nor is one going.
  const seen = (el) => (!el.checkVisibility || el.checkVisibility()) && !el.closest('[popover]:popover-open, .ghost');
  const parts = (box) => {
    const all = [...box.querySelectorAll('[data-layer], h3, .pickfind, [data-fixture]')]
      .filter((el) => seen(el) && !el.parentElement.closest('[data-fixture]') && (!el.matches('h3') || el.nextElementSibling?.matches('.levels[aria-label]')));
    const last = all.findLastIndex((el) => el.dataset.layer);
    return all.filter((el, i) => i <= last || 'fixture' in el.dataset);
  };
  // What a part is known by from one stack to the next: a row by its name, what stays put by its own; a title by its
  // words, not its count.
  const named = (el) => (el.dataset.layer ? `=${el.dataset.layer}` : el.dataset.fixture ? `+${el.dataset.fixture}`
    : `${el.tagName}:${(el.placeholder || el.textContent).replace(/[\d,]+/g, '#').replace(/\s+/g, ' ').trim()}`);
  // What is under the stack and belongs to what is open: what follows the heading's block, but for what stays put.
  const below = (head) => {
    const out = [];
    for (let el = (head.closest('.levels') || head).nextElementSibling; el; el = el.nextElementSibling) {
      if (!el.matches('[data-layer], [data-fixture], .ghost') && !el.querySelector('[data-layer]') && seen(el)) out.push(el);
    }
    return out;
  };
  const said = (el) => `${el.tagName}.${el.className}:${el.textContent.replace(/\s+/g, ' ').trim().slice(0, 300)}`;
  // A list under the stack (stack.rows: a title, and a block of rows named for it), known by its name.
  const lists = (box) => new Map([...box.querySelectorAll('.levels[aria-label]')].filter(seen).map((block) => [block.getAttribute('aria-label'), block]));
  const listOf = (el) => el.closest('.levels[aria-label]')?.getAttribute('aria-label') || '';
  const titleOf = (block) => (block.previousElementSibling?.matches('h3') ? block.previousElementSibling : null);
  // The stack as it stands: its heading, each part (how tall it is, in what color, whether it stood below the window's
  // edge, and in which list), each list, and what was under the stack. Kept for another page (later), how each is
  // drawn rather than the part itself.
  const look = (box, later = false) => {
    const head = box.querySelector('.head[data-layer]');
    if (!head) return { parts: [] };
    const drawn = (el) => {
      const { top, height } = el.getBoundingClientRect();
      return { name: named(el), height, below: top >= window.innerHeight, ...(later ? { html: el.outerHTML } : { el }) };
    };
    return { head: head.dataset.layer, under: below(head).map(said),
      parts: parts(box).map((el) => ({ ...drawn(el), color: getComputedStyle(el).backgroundColor, head: el.matches('.head'), out: 'opensOut' in el.dataset, list: listOf(el) })),
      lists: [...lists(box)].map(([label, block]) => ({ label, block: drawn(block), title: titleOf(block) && drawn(titleOf(block)) })) };
  };
  // A part that is going, drawn again where it stood: out of reach, unheard, and not taken for a part of the stack, nor
  // for a choice to put the keyboard back on (no address, nothing it sets), nor for a box of the form it closes up in
  // (a device's heading, with its name and model, going from beside the next one's: no name to be sent or found by).
  const ghost = (part) => {
    let el;
    if (part.el) el = part.el.cloneNode(true);
    else { const drawn = document.createElement('template'); drawn.innerHTML = part.html; el = drawn.content.firstElementChild; }
    [el, ...el.querySelectorAll('*')].forEach((x) => ['id', 'name', 'data-layer', 'data-set', ...(x.matches('a') ? ['href'] : [])].forEach((name) => x.removeAttribute(name)));
    el.classList.add('ghost');
    el.inert = true;
    el.setAttribute('aria-hidden', 'true');
    return el;
  };
  const play = (box, before, ends = false) => {
    const { token, ms, calm } = window.UI;
    const head = box.querySelector('.head[data-layer]');
    if (calm.matches || !before.parts.length || !head) return;
    const moved = head.dataset.layer !== before.head;          // what is open is another thing (and not the same, drawn afresh)
    const now = parts(box);
    // (ends: a new page, where all that is under the stack's block is new. The block keeps the height it ends at while it
    // moves, what closes up and opens out in it doing so within that, cut at its edge, so that what is under it stands
    // where it ends from the first frame instead of riding up or down with it: it was never anywhere else. Its rows keep
    // their own heights meanwhile, at its top, rather than being stretched to fill it. In place, what is under the stack
    // was there before, and moves with it.)
    const block = ends ? head.closest('.levels') : null;
    const tall = block?.getBoundingClientRect().height;
    const here = new Map(now.map((el) => [named(el), el]));
    const was = new Map(before.parts.map((p) => [p.name, p]));
    const shut = { height: '0px', minHeight: '0px', paddingBlockStart: '0px', paddingBlockEnd: '0px', borderBlockStartWidth: '0px', borderBlockEndWidth: '0px', marginBlockStart: '0px', marginBlockEnd: '0px', opacity: 0 };
    const whole = (el, height) => {         // a part as it stands, at the height it has (or had)
      const s = getComputedStyle(el);
      return { height: `${height}px`, minHeight: s.minHeight, paddingBlockStart: s.paddingBlockStart, paddingBlockEnd: s.paddingBlockEnd, borderBlockStartWidth: s.borderBlockStartWidth,
        borderBlockEndWidth: s.borderBlockEndWidth, marginBlockStart: s.marginBlockStart, marginBlockEnd: s.marginBlockEnd, opacity: 1 };
    };
    const moves = [];             // [part, its keyframes, what to do once it is done]: set going together, once it is known how far things travel
    let travel = 0;               // how much of what is in sight opens out or closes up
    // What stays changes size and color where it stands (a heading shrinking into its line, a row growing into the
    // heading), what it holds starting at the size it had: each part of it from its own left edge, moved along by what
    // the parts before it took up (the arrow at the end, about its middle).
    now.forEach((el) => {
      const { height: from, color } = was.get(named(el)) || {};
      const to = el.getBoundingClientRect().height;
      const paint = getComputedStyle(el).backgroundColor;
      if (from == null || 'fixture' in el.dataset) return;          // (what stays put stands still, at whatever size it now has)
      if (!moved || Math.abs(from - to) < 2) {      // (the same size, in another color: a line that is a row again, the filter in force)
        if (color !== paint) moves.push([el, [{ backgroundColor: color }, { backgroundColor: paint }]]);
        return;
      }
      moves.push([el, [{ height: `${from}px`, backgroundColor: color }, { height: `${to}px`, backgroundColor: paint }]]);
      const scale = Math.min(1.45, Math.max(0.7, (from / to) ** 0.55));
      let along = 0;
      [...el.children].forEach((part) => {
        const origin = part.matches('.up, .chev') ? 'center' : 'left center';
        moves.push([part, [{ transform: `translateX(${along}px) scale(${scale})`, transformOrigin: origin }, { transform: 'none', transformOrigin: origin }]]);
        along += (scale - 1) * part.offsetWidth;
      });
    });
    // What comes into a list opens out where it stands (seen only once there is room for it, as what goes is gone
    // before it has none: nothing is seen squeezed). A list that comes whole (none of its rows was anywhere in the stack
    // before) opens out as one, its title with it. The heading of what is newly open comes in, with the line of a level
    // passed through on the way down to it (the map: a floor, to a device in one of its rooms).
    const open = (el) => {
      const { top, height } = el.getBoundingClientRect();
      if (top < window.innerHeight) travel += height;
      moves.push([el, [shut, { opacity: 0, offset: 0.65 }, whole(el, height)], () => el.style.removeProperty('overflow')]);
    };
    const listed = lists(box);
    const kept = new Set((before.lists || []).map((l) => l.label));
    const asOne = new Set();          // what moves with its list, and not by itself
    listed.forEach((block, label) => {
      const rows = now.filter((el) => block.contains(el));
      if (kept.has(label)) return;
      // (A list whose rows stood in the stack itself before, a level's choices about its heading gathered into a list
      // under it again (Downloads' tags, a tag let go of): its frame opens out round them from no room at all, as they
      // move into it, rather than pushing them aside at once; and so does what holds the lists under the stack, where no
      // list stood there before, so that it is new too.)
      if (rows.some((el) => was.has(named(el)))) {
        for (let el = block; el && el !== box; el = before.lists?.length ? null : el.parentElement) {
          const gap = getComputedStyle(el).marginBlockStart;
          if (parseFloat(gap)) moves.push([el, [{ marginBlockStart: '0px' }, { marginBlockStart: gap }]]);
        }
        return;
      }
      [...rows, titleOf(block)].forEach((el) => asOne.add(el));
      [titleOf(block), block].filter(Boolean).forEach(open);
    });
    const arriving = [];
    now.forEach((el) => {
      if (was.has(named(el)) || asOne.has(el)) return;
      if (!el.matches('.pick, h3, .pickfind, [data-fixture], [data-opens-out]')) { if (moved) arriving.push(el); return; }
      open(el);
    });
    // What goes closes up where it stood among what stays: each run of rows after the last row before it that stays
    // (at the top, before the first after it; at the top of a list whose title stays, before the first of its rows that
    // stays, inside the list and not between the title and its rows); a list that goes whole (none of its rows left
    // anywhere) as one, its title with it, between the lists that stay (or under the stack's own block); and what stays
    // put before the next of its kind that stays (or after the last). What stood below the window's edge simply goes, and
    // so does a heading replaced by another (another device): one folded away behind its level's new heading closes up,
    // and so does one that opened out as it came (data-opens-out).
    const closing = [];           // (each put in its place first, and only then looked at: the browser works out their styles once, not once each)
    const close = (part, place) => {
      const g = ghost(part);
      place(g);
      travel += part.height;
      closing.push([g, part.height]);
    };
    const rowOf = (name) => here.get(name).closest('.levels > *, .trail > *') || here.get(name);
    let run = [];
    let after = null;
    const underTitle = (next) => after?.name.startsWith('H3:') && next?.list && titleOf(here.get(next.name).closest('.levels[aria-label]')) === here.get(after.name);
    const lay = (next) => {
      let at = !underTitle(next) && after && rowOf(after.name);          // (each after the one before it, in the order they stood)
      if (at || next) run.forEach((gone) => close(gone, (g) => { if (at) { at.after(g); at = g; } else rowOf(next.name).before(g); }));
      run = [];
    };
    const gone = new Set();           // the parts that close up with their list, and not by themselves
    const went = before.lists || [];
    const last = new Map();           // (after a list that stays, the last one closing up there: the next goes after it)
    went.forEach((l, i) => {
      const rows = before.parts.filter((p) => p.list === l.label);
      if (listed.has(l.label) || rows.some((p) => here.has(p.name))) return;
      rows.forEach((p) => gone.add(p));
      const title = l.title && before.parts.find((p) => p.name === l.title.name);
      if (title) gone.add(title);
      if (l.block.below) return;
      const prev = went.slice(0, i).reverse().find((m) => listed.has(m.label));
      const next = went.slice(i + 1).find((m) => listed.has(m.label));
      const anchor = prev ? listed.get(prev.label) : next ? titleOf(listed.get(next.label)) || listed.get(next.label) : head.closest('.levels') || head;
      [l.title, l.block].filter(Boolean).forEach((one) => close(one, (g) => {
        if (next && !prev) { anchor.before(g); return; }
        (last.get(anchor) || anchor).after(g);
        last.set(anchor, g);
      }));
    });
    const fixed = before.parts.filter((p) => p.name.startsWith('+'));
    before.parts.forEach((p) => {
      if (gone.has(p)) return;
      if (p.name.startsWith('+')) {
        if (here.has(p.name) || p.below) return;
        const next = fixed.slice(fixed.indexOf(p) + 1).find((q) => here.has(q.name));
        const prev = fixed.slice(0, fixed.indexOf(p)).reverse().find((q) => here.has(q.name));
        if (next || prev) close(p, (g) => (next ? here.get(next.name).before(g) : here.get(prev.name).after(g)));
        return;
      }
      if (here.has(p.name)) { lay(p); after = p; return; }
      if (p.below || (p.head && !p.out && !box.querySelector(`[data-layer="${CSS.escape(p.name.slice(1))}"]`))) return;
      run.push(p);
    });
    lay(null);
    closing.forEach(([g, height]) => moves.push([g, [whole(g, height), { opacity: 0, offset: 0.35 }, shut], () => g.remove()]));
    const how = { duration: ms('--t-3') * Math.min(1.6, 1 + travel / 2000), easing: token('--ease') };
    moves.forEach(([el, frames, done]) => {
      if (done) el.style.overflow = 'hidden';
      const moving = el.animate(frames, el.matches('.ghost') ? { ...how, fill: 'forwards' } : how);          // (one that goes stays shut until it is taken away: never drawn whole again for a frame between)
      if (done) moving.finished.then(done, done);
    });
    if (block && moves.length) {
      Object.assign(block.style, { blockSize: `${tall}px`, alignContent: 'start' });
      setTimeout(() => ['block-size', 'align-content'].forEach((name) => block.style.removeProperty(name)), how.duration);
    }
    // What is under the stack belongs to what is now open: it comes in with it, as its heading does, but for what stood
    // there already. (What is part of the stack moved above, by its rows; what stays put stands still.)
    if (!moved) return how;
    const stood = new Set(before.under || []);
    [...arriving, ...below(head).filter((el) => !stood.has(said(el)))].forEach((el) => el.animate([{ opacity: 0, translate: `0 calc(${token('--travel')} * -1)` }, { opacity: 1, translate: '0 0' }], how));
    return how;           // (how long it moves, and how: the panel scrolls in step with it, settle)
  };
  // A panel scrolled down to what was pressed (a tag at the foot of a long list, a building far down People's, a device
  // far down a room's on the map) keeps its place as the change goes in: drawn again shorter, it would be put at once
  // where its new end allows (and the map's panel puts itself at its top to read a new thing from there), a cut. So the
  // stack is held at the height it had (keep), the panel put back where it stood (hold), and then, as the stack moves
  // (settle): where what is open is another thing, the panel glides to the stack's top, a frame at a time, never far in
  // one (glide: its easing, as long as the stack moves and longer for a long way); where it is the same thing, it keeps
  // its place, gliding only as far as its new length needs once the stack has done moving (or on to the top, where it
  // was on its way there). A phone's sheet, drawn again open (ui.js), starts where it stood and goes back to its top as
  // it settles to its new height (slide). Where less movement was asked for, each goes there at once. Nothing but a
  // scroll it did not make stops a
  // glide (or the wait before one): a hand that scrolls then has it, and nothing else moves it (yieldTo, slide); a
  // press meanwhile, whatever made it, takes the glide over with its hold, as keep finds it.
  const gliding = new Map();          // (a scroller held: what holds it and how it goes, taken over by the next change there)
  const scrolling = (el) => !!el && ['auto', 'scroll'].includes(getComputedStyle(el).overflowY);
  const curve = (easing) => {         // (an easing token, a curve of four numbers, as the share of the way at a share of the time)
    const four = easing.match(/-?[\d.]+/g)?.map(Number);
    const [x1, y1, x2, y2] = four?.length === 4 ? four : [0, 0, 1, 1];          // (one without them, linear, as it is)
    const at = (a, b, t) => 3 * a * (1 - t) ** 2 * t + 3 * b * (1 - t) * t ** 2 + t ** 3;
    return (p) => {
      if (p <= 0 || p >= 1) return p <= 0 ? 0 : 1;          // (its ends exactly: a scroll back at its top is at 0, not a hair past it)
      let [lo, hi] = [0, 1];
      for (let i = 0; i < 24; i++) { const mid = (lo + hi) / 2; if (at(x1, x2, mid) < p) lo = mid; else hi = mid; }
      return at(y1, y2, (lo + hi) / 2);
    };
  };
  // (How long a glide takes: as long as the stack moves, and longer for a long way, so that no frame moves it far,
  // between 1.3 and 2.5 times the stack's own time, --t-3: from 260 to 500 ms; a way longer than that allows for takes
  // longer still, at no more than STEP px a frame: pace.)
  const timing = (how, way) => {
    const t = window.UI.ms('--t-3');
    return { duration: Math.min(2.5 * t, Math.max(how.duration, 1.3 * t, way * 0.55)), easing: how.easing };
  };
  // (A frame late, as on a busy page, the glide waits for it rather than leaping: its clock goes on by one frame's time
  // at most a frame, 17 ms, a 60 Hz one's, so that no frame moves it more than its busiest would.)
  const clock = () => { let [spent, last] = [0, performance.now()]; return (now) => { spent += Math.max(0, Math.min(now - last, 17)); last = now; return spent; }; };
  // (Where a glide is on its curve at a frame: as far as its clock has gone, but never so far that the frame moves it
  // more than STEP px. Where the curve is steepest on a way longer than its time allows for, it goes no faster than
  // that, and keeps to its curve again where it is gentler: no frame steps far, however long the way.)
  const STEP = 200;
  const pace = (ease, way, duration) => {
    const spent = clock(), far = (from, to) => Math.abs(way) * (ease(to) - ease(from));
    let [p, then] = [0, 0];
    return (now) => {
      const t = spent(now), want = Math.min(1, p + (t - then) / duration);
      then = t;
      if (far(p, want) <= STEP) return (p = want);
      let [lo, hi] = [p, want];
      for (let i = 0; i < 20; i++) { const mid = (lo + hi) / 2; if (far(p, mid) > STEP) hi = mid; else lo = mid; }
      return (p = lo);
    };
  };
  const put = (el, name, value) => (value ? el.style.setProperty(name, value) : el.style.removeProperty(name));
  const release = (h) => h.pins.forEach(([el, name, was]) => put(el, name, was));
  const room = (el) => parseFloat(el.style.getPropertyValue('--held')) || 0;
  const stop = (h) => {               // (what drives it let go of, and nothing else: what holds it stays)
    cancelAnimationFrame(h.frame);
    clearTimeout(h.later);
    (h.ears || []).forEach(([type, fn]) => h.el.removeEventListener(type, fn));
    h.ears = [];
  };
  const done = (h) => {               // (where it is going reached, or given up: what held it given back)
    stop(h);
    if (gliding.get(h.el) === h) gliding.delete(h.el);
    release(h);
  };
  const keep = (all) => {
    // (Everything read before anything is held, so that a step that fails leaves nothing held.)
    const open = all.flatMap((box) => [...box.querySelectorAll('.sheet:popover-open')]);
    const panels = [];
    all.forEach((box) => {
      const el = box.closest('.side');
      if (!el || panels.some((p) => p.el === el)) return;
      const going = gliding.get(el);
      if (!scrolling(el)) { if (going) panels.push({ el, going, gone: true }); return; }          // (folded: no place to keep)
      if (el.scrollTop < 1 && !going) return;
      const boxes = all.filter((b) => el.contains(b));
      panels.push({ el, going, y: el.scrollTop, box: boxes[0], boxes, tall: boxes.map((b) => b.getBoundingClientRect().height) });
    });
    const sheets = open.filter((s) => s.id && (s.scrollTop >= 1 || gliding.has(s))).map((s) => ({ id: s.id, y: s.scrollTop, tall: s.clientHeight, going: gliding.get(s) }));
    // (What was on its way there, whatever made the press, is taken over: its hold carried on as first given, and where
    // it was going, should what is drawn now be the same.)
    panels.filter((p) => p.gone).forEach((p) => done(p.going));
    sheets.forEach(({ going }) => { if (going) { stop(going); gliding.delete(going.el); } });
    const held = panels.filter((p) => !p.gone).map(({ el, going, y, box, boxes, tall }) => {
      if (going) { stop(going); gliding.delete(el); }
      const first = (b, name) => going?.pins.find(([x, n]) => x === b && n === name)?.[2];
      going?.pins.filter(([b]) => b !== el && !boxes.includes(b)).forEach(([b, name, was]) => put(b, name, was));
      return { el, y, box, tall, aim: going?.aim,
        pins: [...boxes.map((b) => [b, 'min-height', first(b, 'min-height') ?? b.style.getPropertyValue('min-height')]),
          [el, 'overflow-anchor', first(el, 'overflow-anchor') ?? el.style.getPropertyValue('overflow-anchor')]] };
    });
    // (The browser's own keeping of a place, which moves a scroll to keep what was in sight where it was, is off till
    // it is done: the panel stays where it stood as what goes is drawn closing up, and nothing pulls against it.)
    try {
      held.forEach((h) => h.pins.forEach(([b, name], n) => b.style.setProperty(name, name === 'min-height' ? `${h.tall[n]}px` : 'none')));
    } catch (e) { held.forEach(release); throw e; }
    return { held, sheets };
  };
  const hold = (kept) => {
    kept.held.forEach((h) => { h.el.scrollTop = h.y; });
    kept.sheets.forEach(({ id, y, tall, going }) => {
      const sheet = document.getElementById(id), open = !!sheet?.matches(':popover-open');
      if (going && (going.el !== sheet || !open)) release(going);          // (one drawn anew, or put away: what held it before let go of)
      if (!open) return;
      // (Drawn again with less in it, it is shorter too: room enough after what it holds (--held, its ::after: frame.css)
      // for it to stand where it stood, as tall as it was. Room in it, not round it: a sheet is as tall as what it holds,
      // up to its most: as tall as one scrolled at all is, or as the one it is drawn again from had it.)
      const first = (name) => (going?.el === sheet ? going.pins.find(([, n]) => n === name)?.[2] : undefined) ?? sheet.style.getPropertyValue(name);
      const pins = [[sheet, '--held', first('--held')], [sheet, 'overflow-anchor', first('overflow-anchor')], [sheet, 'max-block-size', first('max-block-size')]];
      const most = (going?.el === sheet && going.most) || Math.max(tall, sheet.clientHeight);
      sheet.style.setProperty('--held', `${Math.max(0, y + tall - (sheet.scrollHeight - room(sheet)))}px`);
      sheet.style.setProperty('overflow-anchor', 'none');
      sheet.scrollTop = y;
      kept.held.push({ el: sheet, y, sheet: true, most, pins });
    });
  };
  // A hand that scrolls a panel has it: nothing drives it any longer, and nothing moves it but the hand. What holds it
  // is given back at each of its scrolls as far as where the hand has it lets go of it (the stack's height, down to what
  // it needs to stand there), and let go of whole only once the stack has done moving and what it holds is enough: what
  // closes up under the hand would otherwise take the scroll with it. Where the glide was going is no longer where it
  // goes: the same thing drawn again keeps the hand's place. (A sheet's: slide.)
  const yieldTo = (h) => {
    stop(h);
    gliding.set(h.el, h);
    h.aim = undefined;
    const still = () => performance.now() >= (h.still ?? 0) && !h.el.querySelector('.ghost');
    const give = () => {
      if (gliding.get(h.el) !== h) return;
      if (!scrolling(h.el)) { done(h); return; }
      const at = h.el.scrollTop;
      const tall = h.box.getBoundingClientRect().height, need = at + h.el.clientHeight - (h.el.scrollHeight - tall);
      if (at < 1 || need <= 0) { done(h); return; }          // (at its top, any height keeps it there)
      h.box.style.setProperty('min-height', `${need}px`);
      if (still() && h.box.getBoundingClientRect().height > need + 1) done(h);          // (what it holds is enough now: let go)
    };
    const meanwhile = () => {         // (once the stack has done moving, a last look, should the hand be still)
      if (gliding.get(h.el) !== h || !h.ears.length) return;
      if (still()) give(); else h.frame = requestAnimationFrame(meanwhile);
    };
    h.ears = [['scroll', give]];
    h.el.addEventListener('scroll', give, { passive: true });
    give();
    if (h.ears.length) h.frame = requestAnimationFrame(meanwhile);
  };
  const glide = (h, to, how) => {
    stop(h);
    const from = h.el.scrollTop;
    if (window.UI.calm.matches || Math.abs(to - from) < 1) { h.el.scrollTop = to; done(h); return; }
    const moving = timing(how, Math.abs(to - from)), ease = curve(moving.easing), along = pace(ease, to - from, moving.duration);
    h.at = from;
    const step = (now) => {
      if (Math.abs(h.el.scrollTop - h.at) > 1) { yieldTo(h); return; }          // (scrolled by something else: a hand)
      const p = along(now);
      h.el.scrollTop = from + (to - from) * ease(p);
      h.at = h.el.scrollTop;
      if (p < 1) h.frame = requestAnimationFrame(step); else done(h);
    };
    gliding.set(h.el, h);
    h.frame = requestAnimationFrame(step);
  };
  // A sheet goes back to its top and settles to the height of what it now holds, both at once: the scroll in a glide
  // (timing), the height in the stack's own time, so that it has its new height while the press is still being answered
  // (a size that changes later the browser counts as the page shifting by itself). Each frame it is held as tall as it
  // then is (max-block-size), with room after what it holds for it to stand where it then is. A hand that scrolls it has
  // the scroll: the height settles all the same, with room kept for where the hand has it, and once it has settled, the
  // room is given back as far as where the hand has it lets go of it. Put away meanwhile (Show files, a tap behind it),
  // it is let go of there and then: a sheet put away has no place or height to keep, and reads as none.
  function slide(h, how) {
    stop(h);
    gliding.set(h.el, h);
    if (window.UI.calm.matches) { h.el.scrollTop = 0; done(h); return; }
    const natural = () => h.el.scrollHeight - room(h.el);          // (what it holds, as tall as that is)
    const from = h.el.scrollTop, was = h.el.clientHeight, edge = h.el.offsetHeight - was;
    const to = Math.min(h.most, natural()), ease = curve(how.easing), along = pace(ease, from, timing(how, from).duration);
    const start = performance.now();
    const away = (e) => { if (e.newState === 'closed') done(h); };
    h.ears = [['toggle', away]];
    h.el.addEventListener('toggle', away);
    let hand = false;
    h.at = from;
    const step = (now) => {
      if (!scrolling(h.el)) { done(h); return; }          // (put away)
      if (!hand && Math.abs(h.el.scrollTop - h.at) > 1) hand = true;          // (scrolled by something else: a hand has it)
      const p = hand ? 1 : along(now), q = Math.min(1, (now - start) / how.duration);
      const at = hand ? h.el.scrollTop : from * (1 - ease(p)), tall = was + (to - was) * ease(q);
      h.el.style.setProperty('--held', `${Math.max(0, at + tall - natural())}px`);          // (the room first: nothing in it moves as the height changes)
      h.el.style.setProperty('max-block-size', `${tall + edge}px`);
      if (!hand) { h.el.scrollTop = at; h.at = h.el.scrollTop; }
      if (p < 1 || q < 1) { h.frame = requestAnimationFrame(step); return; }
      if (!room(h.el)) { done(h); return; }
      const give = () => {          // (the hand holds it where only the room lets it stand)
        if (gliding.get(h.el) !== h) return;
        if (!scrolling(h.el)) { done(h); return; }
        h.el.style.setProperty('--held', `${Math.max(0, h.el.scrollTop + to - natural())}px`);
        if (!room(h.el)) done(h);
      };
      h.ears.push(['scroll', give]);
      h.el.addEventListener('scroll', give, { passive: true });
    };
    h.frame = requestAnimationFrame(step);
  }
  const settle = (kept, before, all, how) => {
    const { ms, token, calm } = window.UI;
    const moving = how || { duration: ms('--t-3'), easing: token('--ease') };
    kept.held.forEach((h) => {
      h.still = performance.now() + (calm.matches ? 0 : moving.duration);          // (when the stack will have done moving)
      if (h.sheet) { slide(h, moving); return; }
      const head = h.box.querySelector('.head[data-layer]');
      const was = before[all.indexOf(h.box)];
      const another = head && was?.head && head.dataset.layer !== was.head;
      // (Another thing open: read from the stack's top, as a new thing is. And so for the same thing drawn again on its
      // way there: a reopen, Edit switched, a list fetched again.)
      if (head && (another || h.aim === head.dataset.layer)) {
        h.aim = head.dataset.layer;
        const top = h.el.scrollTop + h.box.getBoundingClientRect().top - h.el.getBoundingClientRect().top;          // (where the stack begins in the panel)
        glide(h, top < h.el.clientHeight / 2 ? 0 : Math.min(top, h.el.scrollTop), moving);
        return;
      }
      h.aim = undefined;
      gliding.set(h.el, h);
      const hand = () => { if (Math.abs(h.el.scrollTop - h.y) > 1) yieldTo(h); };          // (scrolled meanwhile: a hand has it)
      h.ears = [['scroll', hand]];
      h.el.addEventListener('scroll', hand, { passive: true });
      h.later = setTimeout(() => {          // (once the stack has done moving: as far as its new length lets it stay)
        const now = h.el.scrollTop, pinned = h.pins.map(([el, name]) => el.style.getPropertyValue(name));
        h.pins.filter(([, name]) => name === 'min-height').forEach(([el, name, was]) => put(el, name, was));
        const most = Math.max(0, h.el.scrollHeight - h.el.clientHeight);
        h.pins.forEach(([el, name], n) => el.style.setProperty(name, pinned[n]));
        h.el.scrollTop = now;
        glide(h, Math.min(now, most), moving);
      }, calm.matches ? 0 : moving.duration);
    });
  };
  // (The movement only shows the change: whatever keeps it from being made, the change is made.) Parts changed at once
  // (a list and the panel beside it) are each looked at before any of them changes, and each set moving once all of
  // them have: the browser lays the page out once for all of it.
  const restack = (boxes, change) => {
    const all = [boxes].flat();
    let before = [], kept = { held: [], sheets: [] };
    try { before = all.map((box) => look(box)); } catch { before = []; /* a browser without what it is made with: the stack is simply drawn anew */ }
    try { kept = keep(all); } catch { kept = { held: [], sheets: [] }; }
    try { change(); } catch (e) { kept.held.forEach(release); throw e; }
    try { hold(kept); } catch { /* where it is */ }
    const how = [];
    before.forEach((was, n) => { try { how.push(play(all[n], was)); } catch { /* likewise */ } });
    try { settle(kept, before, all, how.find(Boolean)); } catch { kept.held.forEach(release); }
  };
  return Object.assign(restack, { look, play });
})();

/* Measured before it is painted. What has to be measured (the bar, where it is crowded; the panel: the room it keeps
   for its scrollbar, and the name at its head; a list too wide for its room) is measured when the browser has just
   laid it out anyway: by a ResizeObserver, at first and whenever its size changes, never by making the browser lay
   the page out to answer. Each is set going as soon as its part of the page has been read (a MutationObserver, as
   the page comes in), and the browser tells an observer a part's size before it paints that part: so the page is
   drawn as it is meant to be from the first, and nothing is redrawn before the reader's eyes. (ui.js, which runs
   once the whole page has been read, does everything else.)

   UI.narrow      a phone: the frame is one column (frame.css)
   UI.coarse      a finger does the pressing
   UI.fitName     a name is never cut short: it is set smaller until it fits, then on two lines
   UI.NAMES       the name at the head of the panel's stack
   UI.slide       Undo and Save slid out from under the Edit switch, or back in (ui.js, as the map's switch is pressed;
                  here, on a page drawn again because it was)
   UI.watchLists  every list on the page measured and watched (ui.js: once all have been read, and when one is swapped)
   UI.fitLists    every list given its form now, a table or cards, and not when the browser next lays the page out
                  (ui.js: where a reader's place in a list is kept as more of it is drawn) */
window.UI.narrow = window.matchMedia('(max-width: 47.99rem)');
window.UI.coarse = window.matchMedia('(pointer: coarse)');
/* A name is never cut short. One too long for its line is set smaller until it fits; one too long even at the
   smallest it may be set (least, as a part of its full size) goes onto two lines, a little larger again. A box to
   type in has only the one line: its name shrinks, and past that it scrolls. Used for this copy's own name in the
   bar and for the heading of whatever is open in the panel. */
window.UI.fitName = (el, least = 0.7, onTwoLines = 0.82) => {
  const typed = el.matches('input');
  el.style.fontSize = '';
  el.classList.remove('wraps');
  const style = getComputedStyle(el);
  const full = parseFloat(style.fontSize);
  // (A box to type in is not made smaller than a phone leaves alone: it zooms in on one whose writing is under 16px.)
  const floor = Math.min(full, Math.max(full * least, typed && window.UI.coarse.matches ? 16 : 0));
  // Writing grows and shrinks with its size: what is too wide is set at once at the size it fits at (in half
  // pixels, rounded down), from how much too wide it is; looked at again, and set a step smaller should the
  // type's own rounding want it. Each look at a name on the page has the browser lay the page out to answer, so
  // there are as few as that: one for a name that fits, two or three for one that does not (never one a step).
  const smaller = (size, need, room) => Math.max(floor, Math.min(size - 0.5, Math.floor((size * room) / need * 2) / 2));
  if (typed) {             // (measured in a drawing of its own, which lays nothing out: its room is the box's, whatever the size of its writing)
    const pen = (window.UI.fitName.pen ||= document.createElement('canvas').getContext('2d'));
    const room = el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const need = (size) => { pen.font = `${style.fontWeight} ${size}px ${style.fontFamily}`; return pen.measureText(el.value || el.placeholder).width; };
    let size = full;
    for (let wide = need(size); wide > room && size > floor; wide = need(size)) size = smaller(size, wide, room);
    if (size < full) el.style.fontSize = `${size}px`;
    return;
  }
  let size = full;
  let [need, room] = [el.scrollWidth, el.clientWidth];
  for (let tries = 0; need > room + 0.5 && size > floor && tries < 4; tries += 1) {
    size = smaller(size, need, room);
    el.style.fontSize = `${size}px`;
    [need, room] = [el.scrollWidth, el.clientWidth];
  }
  if (need <= room + 0.5) return;
  el.classList.add('wraps');
  el.style.fontSize = `${Math.round(full * onTwoLines * 2) / 2}px`;
};

window.UI = Object.assign(window.UI, (() => {
  const { narrow, fitName } = window.UI;
  const NAMES = '.head h1:not(.sr), .head h2';

  // The panel's scrollbar. Where a browser keeps room for a scrollbar, the panel keeps that room always (so nothing
  // shifts when one comes or goes), and what the panel holds gives up as much of its own margin (--gutter, in
  // tokens.css). How much room that is, is the same on every page, so it is kept from one to the next: a page is
  // drawn right the first time. The heading of what a page is about is fitted to its line at the same moments.
  const steady = CSS.supports('scrollbar-gutter', 'stable');         // (the panel keeps a scrollbar's room always: without that, measuring it could make it come and go)
  const kept = () => { try { return localStorage.getItem('gutter'); } catch { return null; } };       // (a private window keeps nothing)
  // The room every page but the map keeps for the page's own scrollbar (core.css), measured on those and kept: the
  // map's bar ends where theirs do (map.css), so that nothing in the bar moves from page to page.
  const pageGutter = () => { try { return localStorage.getItem('page-gutter'); } catch { return null; } };
  if (pageGutter() !== null) document.documentElement.style.setProperty('--page-gutter', `${Number(pageGutter()) || 0}px`);
  // The panel's width, as its edge was last left (ui.js): one for every page, in place before any of it is drawn.
  try { const own = Number(localStorage.getItem('side')); if (own > 0) document.documentElement.style.setProperty('--side', `${own}px`); } catch { /* a private window */ }
  document.addEventListener('DOMContentLoaded', () => {
    if (document.body.classList.contains('mapbody') || narrow.matches) return;
    // (Measured once the browser has laid the page out anyway: asked sooner, it would lay all of it out to answer.)
    new ResizeObserver((_, seen) => {
      seen.disconnect();
      const room = String(Math.max(0, window.innerWidth - document.documentElement.clientWidth));
      if (pageGutter() !== room) try { localStorage.setItem('page-gutter', room); } catch { /* a private window */ }
    }).observe(document.documentElement);
  });
  // (column: the side, which scrolls; its panel is watched too, once it has been read: on a phone the column is no box
  // (frame.css), and the panel alone says how much room the name has.)
  const side = (column) => {
    if (steady && kept() && !narrow.matches) column.style.setProperty('--gutter', `${Number(kept()) || 0}px`);
    let panel = null;
    let wide = -1;                      // (how wide the panel was when its heading was last fitted)
    const fit = (seen) => {
      if (steady && !narrow.matches) {      // (on a phone the panel does not scroll by itself)
        const edges = getComputedStyle(column);
        const room = `${Math.max(0, Math.round(column.offsetWidth - column.clientWidth - parseFloat(edges.borderInlineStartWidth) - parseFloat(edges.borderInlineEndWidth)))}`;
        if (column.style.getPropertyValue('--gutter') !== `${room}px`) column.style.setProperty('--gutter', `${room}px`);
        if (kept() !== room) try { localStorage.setItem('gutter', room); } catch { /* a private window */ }
      }
      // (A panel only taller or shorter, as the page comes in or the window is, leaves its heading the room it had.)
      const room = (panel || column).clientWidth;
      if (seen && room === wide) return;
      wide = room;
      column.querySelectorAll(NAMES).forEach((name) => fitName(name));
    };
    const watching = new ResizeObserver(fit);
    watching.observe(column);
    return Object.assign(() => fit(), { panel: (el) => { panel = el; watching.observe(el); } });
  };

  // The bar. Where it is crowded its pieces give way one at a time, what is missed least first, each staying as its
  // icon. The search narrows first, to where the words in it still fit beside Undo and Save. Then goes the account's
  // name (short-who), then Undo's and Save's, together (snug). Then this copy's name is set smaller, and on two lines
  // (fitName), and after that the search narrows to the least it is used at, saying Search alone. Then that name
  // goes, its logo staying (unnamed): the sections keep their names longer than the place keeps its own. Then the
  // sections' names go (tight), which leaves this copy's name its room again; then that goes too; and last the name
  // of Edit (short-edit). A bar with no room even so is laid out as a phone's is (compact: frame.css), and so is
  // every bar on a screen as narrow as a phone's. Measured, not guessed from the window's width: the room the bar
  // needs depends on the length of the name, on how many sections this login has, and on its username. Undo and Save
  // are counted whether or not they are out, so nothing in the bar shifts as editing begins or ends: the search alone
  // gives them their room (slide, below). Fitted when the bar is laid out, and again once its typeface has arrived.
  // What each form leaves the pieces needing does not depend on how wide the bar is: it is measured once, the first
  // time it is asked for (a bar that fits whole is laid out whole, and no other way), and again only when what it
  // depends on changes (the typeface arriving, a screen of another size, which has rules of its own: frame.css, or the
  // page zoomed). As the window is resized the bar's width alone is read, and the first form that fits it is taken:
  // nothing is measured twice, and nothing is changed that is already right.
  let waiting = null;                         // (a phone's line sliding on a page drawn again: what is under the bar, not yet read, and what it is to do)
  const FORMS = [[], ['short-who'], ['snug'], ['snug', 'unnamed'], ['snug', 'tight'], ['snug', 'tight', 'unnamed'], ['snug', 'tight', 'unnamed', 'short-edit'], ['compact']];
  const NAMED = 2;                            // (the forms before this one keep a small name or more: taken only where this copy's name has its whole room, and the search its words)
  const PHONE = window.matchMedia('(max-width: 30rem)');          // (a phone held upright: no bar has room there but a phone's, and nothing is measured)
  const SIZES = [PHONE, narrow, ...['(max-width: 59.99rem)', '(max-width: 24.24rem)', '(max-width: 22.49rem)', '(pointer: coarse)'].map((q) => window.matchMedia(q))];
  const screen = () => [...SIZES.map((q) => q.matches), window.devicePixelRatio].join();          // (and zoomed in or out: writing is drawn to other pixels)
  const topbar = (bar) => {
    const wordmark = () => bar.querySelector('.wordmark');
    const px = (value) => parseFloat(value) || 0;
    const shown = (el) => el.getClientRects().length > 0;
    const width = (el) => el.getBoundingClientRect().width;
    const gaps = (el, n) => px(getComputedStyle(el).columnGap) * Math.max(0, n - 1);
    const least = (el) => {                     // the least room a piece of the bar can be given, as it is set now
      if (el === wordmark() || el.matches('.find')) return px(getComputedStyle(el).minWidth);
      if (el.matches('.brand')) { const parts = [...el.children].filter(shown); return parts.reduce((sum, part) => sum + least(part), 0) + gaps(el, parts.length); }
      if (el.matches('.editctl')) {             // (with Undo and Save all the way out)
        const acts = el.querySelector('.editacts');
        if (!acts) return width(el);
        const buttons = [...acts.querySelectorAll('button')];
        return width(el) - width(acts) + buttons.reduce((sum, button) => sum + width(button), 0) + (buttons.length ? gaps(buttons[0].parentElement, buttons.length) : 0);
      }
      return width(el);
    };
    const needs = () => {                       // what the bar's pieces need at their least, as it is set now
      const pieces = [...bar.children].filter((el) => shown(el) && getComputedStyle(el).position !== 'absolute');
      const style = getComputedStyle(bar);
      return pieces.reduce((sum, el) => sum + least(el), 0) + gaps(bar, pieces.length) + px(style.paddingLeft) + px(style.paddingRight);
    };
    let known = null;                           // what the pieces need in each form asked for so far; and the name's own least room and full width, and the room the search's words want beyond its least (comfy)
    let set = null;                             // the form and the name's room last set
    const find = bar.querySelector('#find');
    const whole = find && (find.getAttribute('aria-label') || find.placeholder);         // (as the page wrote it: a guest's says what a guest can search)
    const worded = () => {                      // how wide the search's box has to be for its words to fit in it, as they are written (measured in a drawing of its own, which lays nothing out)
      if (!find) return 0;
      const at = getComputedStyle(find), pen = (fitName.pen ||= document.createElement('canvas').getContext('2d'));
      pen.font = `${at.fontWeight} ${at.fontSize} ${at.fontFamily}`;
      // (A browser keeps room at the box's end for the button that clears it, even while it is empty: a letter and a half's.)
      return Math.ceil(pen.measureText(whole).width + px(at.paddingLeft) + px(at.paddingRight) + px(at.borderLeftWidth) + px(at.borderRightWidth) + 1.5 * px(at.fontSize)) + 2;
    };
    // (Only where it is another than the bar has: a class taken off and put back has the browser work out the whole page again.)
    let formed = bar.classList.contains('compact') ? 'compact' : '';
    const form = (named) => {
      if (formed === String(named)) return;
      formed = String(named);
      bar.classList.remove('short-who', 'snug', 'unnamed', 'tight', 'short-edit', 'compact');          // (every class of FORMS, by name)
      if (named.length) bar.classList.add(...named);
    };
    const plain = (named) => {                  // the bar in a form, its name as the stylesheet alone has it
      const name = wordmark();
      form(named);
      if (name) { name.style.inlineSize = ''; name.style.fontSize = ''; name.classList.remove('wraps'); }
      set = null;
    };
    const measure = () => {
      // (A phone's bar stays a phone's: a wider one's for a moment, it would be laid out twice, with what is under it, and the typeface of a name it does not show fetched.)
      plain(PHONE.matches ? ['compact'] : []);
      if (PHONE.matches) return { at: [], full: 0, nameLeast: 0, comfy: 0, as: screen() };
      const name = wordmark();
      const named = name && shown(name);
      const full = named ? Math.min(name.scrollWidth, px(getComputedStyle(name).maxWidth) || Infinity) : 0;
      const nameLeast = named ? least(name) : 0;
      const box = find?.closest('.find');
      const comfy = box && shown(box) ? Math.max(0, worded() - least(box)) : 0;
      return { at: [needs()], full, nameLeast, comfy, as: screen() };
    };
    const wants = (n) => {                      // what the bar wants in a form: what its pieces need and, where the name is there, its whole room and the search's words
      if (known.at[n] === undefined) { plain(FORMS[n]); known.at[n] = needs(); }
      return known.at[n] + (n < NAMED ? known.full - known.nameLeast + known.comfy : 0);
    };
    const fit = (again = false) => {
      if (again || !known || known.as !== screen()) known = measure();
      const room = bar.clientWidth;
      let now = PHONE.matches ? FORMS.length - 1 : 0;
      while (now < FORMS.length - 1 && wants(now) > room + 0.5) now += 1;
      // The name's room: what it asks for at its full size, or what the bar has left for it once the search has room
      // for its words, whichever is less. Set as its width, so that the name, set smaller to fit, does not then ask
      // for less room and get less still.
      const name = wordmark();
      const shows = name && now < FORMS.length - 1 && !FORMS[now].includes('unnamed') && known.full > 0;
      const given = shows ? Math.max(known.nameLeast, Math.min(known.full, known.nameLeast + room - known.at[now] - known.comfy)) : 0;
      if (set && set.now === now && Math.abs(set.given - given) < 0.5) return;
      if (!set || set.now !== now) form(FORMS[now]);
      set = { now, given };
      if (!shows) return;
      name.style.inlineSize = `${given}px`;
      fitName(name, 0.66, 0.72);
      // (Fitted, on two lines or set smaller, it may take less than it was given: it keeps only the room its lines take,
      // and what is left goes back to the search, rather than standing empty beside the name.)
      const lines = document.createRange();
      lines.selectNodeContents(name);
      const wide = Math.ceil(Math.max(0, ...[...lines.getClientRects()].map((line) => line.width)));
      if (wide > 0 && wide < given - 0.5) name.style.inlineSize = `${wide}px`;
    };
    // The search says what it searches (Search everything) where it has room to, and Search where it has not: by the
    // room it has with Undo and Save out, whether or not they are, so that its words are the same before, while and
    // after they slide.
    const compact = () => bar.classList.contains('compact');
    const lends = (box, strip) => {            // how much of its width the search gives Undo and Save once they are out: what they take beyond the room it had to spare
      const at = getComputedStyle(box), its = getComputedStyle(strip);
      const spare = px(at.marginLeft) + px(at.marginRight), takes = strip.offsetWidth + px(its.marginLeft) + px(its.marginRight);
      return { spare, takes, gives: Math.max(0, takes - spare) };
    };
    const words = () => {
      if (!find) return;
      const box = find.closest('.find'), strip = bar.querySelector('.editacts > div');
      let room = bar.dataset.slide ? Number(bar.dataset.rest) : width(find);
      if (!bar.dataset.slide && strip && !compact() && !bar.classList.contains('out')) room -= lends(box, strip).gives;
      const says = compact() || room < worded() ? 'Search' : whole;
      if (find.placeholder !== says) find.placeholder = says;
    };
    // Undo and Save slide out from under the Edit switch as editing begins (out), and back in as it ends, the search
    // giving way to them and taking its room back. The bar is laid out once, as Edit off leaves it (data-slide:
    // frame.css gives Undo and Save no room meanwhile, and they stand over what is beside them), and all that moves
    // is moved by the compositor: the two buttons, carried out from under the switch and uncovered as they come; the
    // search box, a little to one side where it had room to spare round it; and the box's right end, drawn again over
    // it and moved to where it will stand. (Laid out at every step instead, the bar would have the map's hundreds of
    // marks drawn again each time, and lose its pace on a big floor. And only moved: a clip that changes as it goes is
    // the page's own thread's to draw, and falls behind what the compositor moves.) Measured once, as the slide begins:
    // the room the buttons take once out, and the room the box had to spare (a wide window centers it in that): only
    // what they take beyond that comes off its width. Its width once still is kept for its words (data-rest).
    // In a phone's bar (compact) their line hangs under the bar instead (frame.css), and comes down from under it, what is under the
    // bar moving down with it to make room, and goes back up as editing ends: all laid out as it will be from the
    // first, and moved from where it was (on a page drawn again, as soon as it has been read: waiting). Over the map
    // the line comes down as a curtain does: nothing under it moves but the tools along the map's top, which go down
    // before it, and what is on the map stands where it stands (map.js: lineMoved). The map's stage gives the line
    // its room only once the line is down, and has it back from the first as the line sets off back up (map.css).
    // Pressed again before they got there, everything goes back from where it has got to.
    let moves = null;
    const slide = (out) => {
      const { calm, ms, token } = window.UI;
      const box = bar.querySelector(':scope > .find');
      const strip = bar.querySelector('.editacts > div');            // (where Undo and Save stand once out: they are moved into it)
      const was = (moves || []).map(({ effect: { target, pseudoElement } }) => ({ target, pseudoElement, at: getComputedStyle(target, pseudoElement).translate }));
      moves?.forEach((move) => move.cancel());
      moves = waiting = null;
      delete bar.dataset.slide;
      if (strip && !calm.matches && (box || compact())) {
        bar.dataset.slide = out ? 'out' : 'in';
        // (They wait a moment, the switch taking its color meanwhile: what moves is then ready to be drawn where it
        // starts, and its first frame is its first step, not one well on its way.)
        const timing = { duration: ms(out ? '--t-slide' : '--t-slide-back'), delay: was.length ? 0 : ms('--t-1'), easing: token('--ease'), fill: 'both' };
        const go = (el, gone, there, more = {}) => {
          const frames = out ? [gone, there] : [there, gone];
          const from = was.find((w) => w.target === el && (w.pseudoElement || null) === (more.pseudoElement || null))?.at;
          if (from && from !== 'none') frames[0] = { translate: from };
          return el.animate(frames, { ...timing, ...more });
        };
        let these;
        if (compact()) {
          const line = strip.firstElementChild;
          const drop = line.getBoundingClientRect().height - px(token('--rule'));          // (how far the line comes down: its foot is where the bar's was)
          const onMap = document.body.classList.contains('mapbody');
          these = moves = [go(line, { translate: `0 ${-drop}px` }, { translate: '0 0' })];
          const under = (el) => these.push(onMap ? go(el, { translate: '0 0' }, { translate: `0 ${drop}px` })
            : go(el, { translate: `0 ${out ? -drop : 0}px` }, { translate: `0 ${out ? 0 : drop}px` }));
          const what = onMap ? '.mapbars' : '.frame';
          if (document.querySelector(what)) under(document.querySelector(what)); else waiting = { what, then: under };
        } else {
          const { spare, takes, gives } = lends(box, strip);
          const shift = -Math.min(spare, takes) / 2;                  // how far the box moves as a whole...
          const end = shift - gives;                                  // ...and how far its right end does
          bar.dataset.rest = (find ? width(find) : 0) - gives;          // (the width it has with them out, either way: its words keep to that)
          these = moves = [
            go(strip.firstElementChild, { translate: '100% 0' }, { translate: '0 0' }),
            go(box, { translate: '0 0' }, { translate: `${shift}px 0` }),
            ...['::before', '::after'].map((pseudoElement) => go(box, { translate: '0 0' }, { translate: `${end - shift}px 0` }, { pseudoElement })),
          ];
        }
        // (Once there, laid out as it now stands, in the same frame: nothing is drawn at its old place in between.)
        these[0].finished.then(() => { delete bar.dataset.slide; delete bar.dataset.rest; these.forEach((move) => move.cancel()); if (moves === these) moves = null; }, () => {});
      }
      words();
    };
    fit();                                      // (whole now: fitted before it can be painted)
    new ResizeObserver(() => fit()).observe(bar);       // (the window is wider, or narrower)
    if (find) new ResizeObserver(words).observe(find);
    document.fonts?.addEventListener('loadingdone', () => fit(true));       // (told when it has arrived: asking whether it has makes the browser lay the page out to answer)
    window.UI.slide = slide;
    if (document.body?.classList.contains('switched')) slide(bar.classList.contains('out'));          // (a page drawn again because Edit was switched: from how the bar stood)
    return fit;
  };

  // Lists: each is a table where it has the room its table needs, and cards where it has not, which the stylesheet
  // decides by the list's own room, as the window or the panel beside it changes width (core.css: .tablewrap). What a
  // table needs is not known until it is laid out: the least width its columns can be set in. It is read off the table
  // the first time it does not fit (a table is never narrower than that, so it is then that wide), and given to the
  // list (--cards-under): from then on it is cards with less room than that, and a table with more, without anything
  // being measured again. What each list needs is kept for this tab, by its address, Edit on or off, and the window's
  // width (middling or not, and under 1440 or not: each sets its columns closer, core.css), so that a list met again is
  // cards from its first row where it has to be, before any of it is painted (the first time a page is seen, its rows
  // come in first, and are laid out once as a table first). Let go of when what a list holds changes (its rows swapped
  // for others, a fold in it shut, its columns set closer or further apart): it is then a table again for as long as it
  // takes to read it off, before it is painted. (What was kept from another visit is not read again: at the most it
  // needs a little less now, and is a table a little later than it might be.)
  // A list that fits is marked data-fits, and its headings then stay under the bar as its rows scroll past (core.css).
  // One wider than its room whose rows cannot be cards (no table.stack) is never cut off: it scrolls sideways, marked
  // data-wide (it shows at its edge that it runs on).
  const middling = window.matchMedia('(max-width: 95.99rem)'), narrower = window.matchMedia('(max-width: 89.99rem)');
  const neededAt = () => `needs:${location.pathname}${location.search}${document.body?.classList.contains('editing') ? ':editing' : ''}${middling.matches ? ':closer' : ''}${narrower.matches ? ':closest' : ''}`;
  const needs = () => { try { return new Map(JSON.parse(sessionStorage.getItem(neededAt()) || '[]')); } catch { return new Map(); } };
  const place = (wrap) => [...document.querySelectorAll('.tablewrap')].indexOf(wrap);
  const give = (wrap, width) => {
    if (width) wrap.style.setProperty('--cards-under', `${width}px`); else wrap.style.removeProperty('--cards-under');
    if (!width) return;
    const known = needs().set(place(wrap), width);
    try { sessionStorage.setItem(neededAt(), JSON.stringify([...known])); } catch { /* a private window */ }
  };
  const foreseen = (wrap) => {                  // a list met as it begins, or with its rows swapped for others
    const was = needs().get(place(wrap));
    if (was) wrap.style.setProperty('--cards-under', `${was}px`); else wrap.style.removeProperty('--cards-under');
  };
  const watched = new WeakSet();
  const watch = (el) => { if (!watched.has(el)) { watched.add(el); fitting.observe(el); } };
  const fitOne = (wrap) => {
    const table = wrap?.querySelector(':scope > table');
    if (!table || !wrap.isConnected) return;
    watch(table);          // (the table itself, once it has been read: it grows as its rows come in)
    const wide = table.getBoundingClientRect().width;
    const fits = wide <= wrap.clientWidth + 1;
    if (!fits && table.matches('.stack')) { give(wrap, Math.ceil(wide)); return; }          // (cards now: met here again, laid out as such)
    wrap.toggleAttribute('data-fits', fits);
    wrap.toggleAttribute('data-wide', !fits);
  };
  const fitting = new ResizeObserver((seen) => new Set(seen.map(({ target }) => target.closest('.tablewrap'))).forEach(fitOne));
  const fitLists = () => document.querySelectorAll('.tablewrap').forEach(fitOne);
  document.addEventListener('toggle', (e) => {          // (something in a list shut: a help block or a form that was wider than the rest)
    const wrap = !e.target.open && e.target.closest?.('.tablewrap');
    if (wrap) give(wrap, 0);
  }, true);
  [middling, narrower].forEach((width) => width.addEventListener('change', () => document.querySelectorAll('.tablewrap').forEach(foreseen)));
  const watchLists = (swapped = false) => document.querySelectorAll('.tablewrap').forEach((wrap) => {
    if (swapped) foreseen(wrap);
    watch(wrap);
    if (wrap.firstElementChild) watch(wrap.firstElementChild);
  });

  // Each part, as soon as it has been read: the bar once what follows it has begun (its own size does not change as
  // its pieces come in, so it is not watched until they are all there), the panel and each list as they begin (they
  // grow as they come in, and are measured again as they do). (A page that stands alone, a refusal or a wait, has
  // no panel: its heading is fitted the same, once the page is in.)
  const PARTS = '.side, .side > .panel, .tablewrap';
  const met = new WeakSet();
  let panelFit = null;
  const meet = (el) => {
    if (met.has(el)) return;
    met.add(el);
    if (el.matches('.topbar')) topbar(el);
    else if (el.matches('.side')) panelFit = side(el);
    else if (el.matches('.panel')) panelFit?.panel(el);
    else { foreseen(el); watch(el); }
  };
  // (Told of every part as it is read: a long list is thousands of them, so each is asked only what is quick to
  // answer. Whether the bar has been followed by anything yet is asked once for each lot, not of each part: asked
  // of each, it would have the browser look back along all that part's elder siblings, every row of a list again for each.)
  let bar = null;
  const reading = new MutationObserver((records) => {
    // (The bar is met once all of it has been read. On a phone, whose bar is not measured, it is a phone's from the
    // moment it is begun: nothing of it can be painted as a wider window's.)
    if (!bar) { bar = document.querySelector('.topbar'); if (bar && PHONE.matches) bar.classList.add('compact'); if (bar?.nextElementSibling) meet(bar); else bar = null; }
    records.forEach((record) => record.addedNodes.forEach((node) => {
      if (node.nodeType !== 1) return;
      if (node.matches(PARTS)) meet(node);
      if (node.firstElementChild) node.querySelectorAll(PARTS).forEach(meet);
      if (node.id === 'stage' && panelFit) panelFit();           // (the panel is whole as the stage begins: fitted before it can be painted)
      if (waiting && node.matches(waiting.what)) { const { then } = waiting; waiting = null; then(node); }
    }));
  });
  reading.observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('DOMContentLoaded', () => {
    reading.disconnect();
    document.querySelectorAll(`.topbar, ${PARTS}`).forEach(meet);
    watchLists();
    if (!document.querySelector('.side')) document.querySelectorAll('.head').forEach((head) => new ResizeObserver(() => head.querySelectorAll('h1:not(.sr)').forEach((name) => fitName(name))).observe(head));
  });
  // The rows of the lists in a part of the page, and the cards of one, in their order (what a row opens under it is not
  // one of its own, nor is a heading among them); and which of them is read at a height in the window: the first that
  // reaches under it, or -1. (They stand in order: found by halves, not by asking each of thousands.)
  const rowsIn = (part) => [...part.querySelectorAll('tbody > tr, article')].filter((row) => !row.hidden && !row.closest('.under, .part'));
  const rowAt = (rows, edge) => {
    let low = 0, high = rows.length;
    while (low < high) { const mid = (low + high) >> 1; if (rows[mid].getBoundingClientRect().bottom > edge) high = mid; else low = mid + 1; }
    return low < rows.length ? low : -1;
  };
  return { NAMES, watchLists, fitLists, rowsIn, rowAt };
})());

/* A page drawn again in place (the Edit switch, a Save: ui.js, redraw) stands where it stood in the window: the row of a
   list that was being read (by its number: rows have no ids of their own), or the nearest thing with an id, is put back
   where it was as soon as it has been read, however much taller the rows over it are with boxes in them, and again as
   the rest of the page comes in (until the page is tall enough to scroll that far), so that it is never painted from
   its top. (A list that came back shorter than that: its last row.) A
   browser that holds paint until the page has been read (base.html: #painted) paints none of it before then: there
   it is put back once, when the page is whole, rather than laid out again at every part of it that comes in. */
(() => {
  let was = null;
  try {
    was = JSON.parse(sessionStorage.getItem('redrawn') || 'null');
    sessionStorage.removeItem('redrawn');
  } catch { return; }                       // (a private window: drawn from its top)
  if (!was || was.path !== location.pathname + location.search) return;
  const held = 'blocking' in HTMLLinkElement.prototype;
  // (A page that stood at its top stays there: what the last save said comes in at the top of its stage, in sight, and
  // is not scrolled out of it by what was under it being put back where it stood.)
  const stood = (whole) => {
    const home = was.id && document.getElementById(was.id);
    if (!home || !(was.row >= 0)) return home;
    const rows = window.UI.rowsIn(home);
    return rows[was.row] || (whole && (rows.at(-1) || home));
  };
  const goal = () => { const at = was.y >= 1 && stood(true); return at ? scrollY + at.getBoundingClientRect().top - was.top : was.y; };
  const place = () => { const y = goal(); if (Math.abs(scrollY - y) > 0.5) scrollTo(0, y); return Math.abs(scrollY - y) <= 0.5; };
  const watch = new MutationObserver(() => {
    if (held) { if (document.getElementById('painted')) { watch.disconnect(); place(); } return; }
    if ((!was.id || stood()) && document.getElementById('stage') && place()) watch.disconnect();
  });
  watch.observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('DOMContentLoaded', () => { watch.disconnect(); place(); });
})();

/* Drawn as it stands from the first, in every browser, as each part is read (a browser that does not hold paint until
   the page has been read paints as it comes in, and ui.js runs only once all of it has been):
     a row left open      (ui.js: a row that opens what is under it, kept for this tab by the page's address) is open
                          again, and does not arrive as one opened by hand does (data-kept)
     what only https says (data-if-browser-https: a page loaded over https, which the server may not know) shows */
(() => {
  document.documentElement.classList.toggle('https', location.protocol === 'https:');
  let open = null;
  try { open = new Set(JSON.parse(sessionStorage.getItem(`opened:${location.pathname}`) || '[]')); } catch { return; }       // (a private window keeps nothing)
  if (!open.size) return;
  const reopen = (row) => {
    row.hidden = false;
    row.setAttribute('data-kept', '');
    document.querySelectorAll(`a.opens[aria-controls="${CSS.escape(row.id)}"]`).forEach((control) => control.setAttribute('aria-expanded', 'true'));
  };
  const watch = new MutationObserver((records) => records.forEach((record) => record.addedNodes.forEach((node) => {
    if (node.nodeType === 1 && node.id && node.hidden && open.has(node.id)) reopen(node);
  })));
  watch.observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('DOMContentLoaded', () => watch.disconnect());
})();

/* A page reached from a choice of the stack (ui.js keeps what the stack was as the page before it is left): its panel
   is kept out of sight from the first, and its stack is set moving from what it was, and shown, as the first frame
   of it is drawn, so that the movement is seen whole: a frame is asked for once the panel has been read (the stage
   begins after it), and a browser that holds paint until the page has been read (base.html: #painted) draws none
   before then, nor runs what waits for one. (The bar and the panel are laid out to measure them then. Shown whatever
   happens: a movement that cannot be made is not waited for.) */
(() => {
  let was = null;
  try {
    was = JSON.parse(sessionStorage.getItem('stacked'));
    sessionStorage.removeItem('stacked');
  } catch { return; }                       // (a private window keeps nothing)
  if (!was || was.to !== location.pathname + location.search || !(Date.now() - was.at < 10000) || window.UI.calm.matches) return;
  const root = document.documentElement;
  root.classList.add('restacking');
  let watch = null;
  const go = () => {
    if (!root.classList.contains('restacking')) return;
    watch?.disconnect();
    try {
      const box = document.querySelector('.side .panel');
      box?.querySelectorAll(window.UI.NAMES).forEach((name) => window.UI.fitName(name));         // (its heading as it will stand: the movement lands where it ends)
      if (box) window.UI.restack.play(box, was, true);
    } catch { /* the stack is simply shown as it is */ } finally { root.classList.remove('restacking'); }
  };
  const drawn = () => requestAnimationFrame(go);
  watch = new MutationObserver(() => { if (document.getElementById('stage')) { watch.disconnect(); drawn(); } });
  watch.observe(root, { childList: true, subtree: true });
  document.addEventListener('DOMContentLoaded', drawn);
})();
