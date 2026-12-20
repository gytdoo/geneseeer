/* The design core, part four: how the pieces behave. One script for every page.

   UI            what other scripts build with: esc, csrf, cookie and setCookie (this copy's cookies, by what each is),
                 asDrawn (whether a box is as the page drew it); with what
                 stack.js, loaded before it, gives: token, ms, calm, restack (the panel's stack, moved), narrow,
                 fitName (a name is never cut short), and the measuring of the bar, the panel and the lists, set
                 going there as each is read, so that each is drawn right before it is first painted
   the search    one box over everything, in the bar ("/" jumps to it); the map takes a result from here without reloading
   waiting       the page shown while the server restarts goes on to the new one once it answers
   Back          a page Back brings back whole asks the server for itself first (after Log out, it is the login page);
                 a link marked data-goes-back goes back in the browser's history
   ask, tell     the app's own dialog, for anything it has to ask or say; button[data-ask] asks before it acts
   files         label.filepick says which file was chosen; label.pic, a picture pressed to replace it, shows the one
                 chosen in its place; a file too large to send says so at once (data-most); a file dropped on a
                 label.filepick.dropzone is chosen in it
   menus         details.menu closes at a press elsewhere, or Esc; a box over a long level of the stack (.pickfind) narrows it
   help          the page's help (#help, in the panel's foot) left open is open on every page, until it is closed
   the edge      .sizer, the panel's edge, dragged or moved with the keys, makes the panel wider or narrower: one width,
                 kept, for every page
   rows          a.opens shows or hides the row under its own (a building's floors), and it stays as it was left
   drawn again   redraw: the page drawn again in place (the Edit switch, a Save), with what was open still open
   tabs          the arrow keys move along a row of tabs, or of choices of which one is taken
   icons         .icons offers the icons a type can have
   rows          [data-more]: rows of boxes that always end with an empty one, for the next
   boxes         .grows is as tall as the words typed in it, and folds a name that is one line
   lists         form[data-live] narrows and sorts a list in place; a heading marked .sort sorts a list that is all on the
                 page; a list that fits its box keeps its headings in sight
   the stack     what it was is kept for the page a choice of it (or a link marked data-down) leads to (stack.js moves it there)
   copying       button[data-copy] puts a checksum or a file's address on the clipboard (Share, in My files, too), or
                 shows it, to copy by hand
   permissions   a permissions window ([data-perms]) shows the role chosen in it; a permission changed makes it Custom
   Edit          the bar's switch, with Undo and Save: one set of controls for whatever is being changed
   forms         form[data-track] is watched, and saved by sending only what was changed in it; form[data-once] is sent once;
                 form[data-answer] is sent where it stands, and what comes back is said in the app's dialog
   said aloud    what a save, a sort or a narrowed list did is written where a screen reader speaks it
   Every part looks for its own markup and does nothing on a page without it. */

window.UI = Object.assign(window.UI, (() => {       // (with what stack.js gives it: token, ms, calm, restack)
  const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  // This copy's cookies, by what each is (editing, mapfloor...): every name begins as the page says (data-cookies),
  // because a browser keeps the cookies of every copy on one machine together, and each copy names its own apart.
  // cookie reads one ('' where there is none); setCookie keeps one, for the seconds given or while the browser is open,
  // and on a page that came over https, for https only, as the server keeps its own (security.Headers).
  const prefix = document.documentElement.dataset.cookies || '';
  const cookie = (name) => document.cookie.split('; ').find((c) => c.startsWith(`${prefix}${name}=`))?.slice(prefix.length + name.length + 1) ?? '';
  const setCookie = (name, value, seconds) => {
    document.cookie = `${prefix}${name}=${value}; path=/${seconds === undefined ? '' : `; max-age=${seconds}`}; samesite=lax${location.protocol === 'https:' ? '; secure' : ''}`;
  };
  // The token this browser holds now: logging in again in another tab gives it a new one.
  const csrf = () => cookie('csrftoken');
  // Whether a box is as the page drew it.
  const asDrawn = (c) => (c.tagName === 'BUTTON' ? true                // (a button is pressed, not changed: one with a name says, as it is pressed, what it is for)
    : c.type === 'checkbox' || c.type === 'radio' ? c.checked === c.defaultChecked
      : c.type === 'file' ? !c.files.length
        : c.tagName === 'SELECT' ? c.value === ([...c.options].find((o) => o.defaultSelected) || c.options[0] || {}).value       // (drawn with none marked, a list shows its first)
          : c.type === 'color' ? c.value.toLowerCase() === c.defaultValue.toLowerCase()       // (a color box says its color in small letters, however it was written for it)
            : c.value === c.defaultValue);
  // How many boxes of a form are not as the page drew them: a set of radio buttons is one choice, however many of its
  // buttons changed with it (one pressed, the one that was let go of).
  const changed = (form) => new Set([...form.elements].filter((c) => c.name && c.type !== 'hidden' && !asDrawn(c)).map((c) => (c.type === 'radio' ? `radio ${c.name}` : c))).size;
  return { esc, cookie, setCookie, csrf, asDrawn, changed };
})());


(() => {
  const { esc, cookie, setCookie, csrf, asDrawn, changed, narrow, fitName, NAMES } = window.UI;
  const $ = (id) => document.getElementById(id);
  // What the page has to say to someone who cannot see it change: written into a place that is always there, which
  // a screen reader speaks.
  const announce = (text) => { const live = $('livestatus'); if (live) { live.textContent = ''; setTimeout(() => { live.textContent = text; }, 50); } };
  window.announce = announce;           // (for the page's own script: the map says what it has done, where nothing else shows it)
  // Whether this login is still good, asked before something large is sent: a login that ran out is then said as
  // such, and not as a server that hung up on a body it would not take.
  window.stillIn = async () => {
    try { return (await fetch('/api/search/?q=', { cache: 'no-store' })).status !== 401; } catch { return true; }
  };
  // What the keyboard can be on.
  const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled, [type=hidden]), select:not(:disabled), textarea:not(:disabled), summary, [tabindex]:not([tabindex="-1"])';

  // (What is measured, the bar, the panel and the lists, is set going in stack.js as each part is read: see there.)

  // ---------- the search ----------
  const box = $('find');
  const list = $('findresults');
  if (box && list) {
    const status = $('findstatus');             // said aloud by a screen reader: how many were found
    let timer;
    let latest = 0;
    let at = -1;
    let shown = '';                             // what the list on screen was found for
    let rest = () => '';                        // the rows of a kind that are not listed yet (Show 12 more)
    const body = list.querySelector('.found');
    const PARTS = { building: 'Buildings', room: 'Rooms', device: 'Devices', person: 'People', model: 'Models', jack: 'Jacks', file: 'Files' };
    const FEW = 5;                              // how many of a kind are listed where several kinds were found; the rest are a press away
    const options = () => [...list.querySelectorAll('[role=option]:not([hidden])')];
    // The result the arrow keys are on is marked for the eye and named for a screen reader, by the one attribute.
    const mark = () => {
      options().forEach((a, n) => { a.id = `found${n}`; a.setAttribute('aria-selected', String(n === at)); });
      if (at >= 0) box.setAttribute('aria-activedescendant', `found${at}`); else box.removeAttribute('aria-activedescendant');
    };
    const close = () => { latest += 1; list.hidden = true; body.innerHTML = ''; at = -1; mark(); box.setAttribute('aria-expanded', 'false'); status.textContent = ''; };          // (and what is still on its way does not open it again)
    // The list hangs from the box's far end, and may be wider than the box: never wider than there is window before
    // that end, nor taller than what is in sight under it (on a phone, down to its keyboard).
    const reach = () => {
      const stands = box.closest('.find').getBoundingClientRect();
      list.style.setProperty('--reach', `${Math.round(stands.right)}px`);
      list.style.setProperty('--below', `${Math.round((window.visualViewport?.height ?? window.innerHeight) - stands.bottom)}px`);
    };
    for (const seen of [window, window.visualViewport]) seen?.addEventListener('resize', () => { if (!list.hidden) reach(); });
    const look = async () => {
      const q = box.value.trim();
      if (q.length < 2) { close(); return; }
      const mine = ++latest;
      let results = [];
      let more = [];
      let problem = '';
      try {
        const res = await fetch(`/api/search/?q=${encodeURIComponent(q)}`);
        if (res.status === 401 || res.redirected) problem = 'You have been logged out. Reload the page to log in again.';
        else if (!res.ok) problem = 'Search is not available right now.';
        else ({ results, more } = await res.json());
      } catch { problem = 'The server did not respond.'; }
      if (mine !== latest) return;
      at = -1;
      shown = q;
      // What was typed is marked where it was found: in the name, or in what else the thing was found by. (As much of it
      // as is searched: pages.words.)
      const typed = new RegExp(`(${q.slice(0, 200).split(/\s+/).slice(0, 8).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).sort((a, b) => b.length - a.length).join('|')})`, 'i');
      const told = (text) => text.split(typed).map((piece, n) => (n % 2 ? `<mark>${esc(piece)}</mark>` : esc(piece))).join('');
      // A result: its mark and its name, with what it is beside the name and an address or a count at the line's end; under
      // them what it was found by, where it is, and who is in it. (Where it is wraps between its parts.)
      const under = (r) => [told(r.by), r.where && r.where.split(', ').map((part) => `<span>${esc(part)}</span>`).join(', '), told(r.who)].filter(Boolean).join(' · ');
      const row = (r) => `<a class="what" role="option" tabindex="-1" href="${esc(r.url)}" data-kind="${esc(r.kind)}" data-id="${esc(r.id)}" data-floor="${esc(r.floor ?? '')}">${r.mark}
        <div><div><span><b>${told(r.name)}</b>${r.type ? ` <em>${typed.test(r.name) ? esc(r.type) : told(r.type)}</em>` : ''}</span>${r.detail ? `<span class="n${r.kind === 'device' ? ' mono' : ''}">${told(r.detail)}</span>` : ''}</div>${under(r) && `<small>${under(r)}</small>`}</div></a>`;
      const kinds = [...new Set(results.map((r) => r.kind))];          // (in the server's order: what answers best comes first)
      const of = (kind) => results.filter((r) => r.kind === kind);
      const count = (kind) => `${of(kind).length}${more.includes(kind) ? '+' : ''}`;
      const part = (kind) => {
        const all = of(kind);
        const few = kinds.length > 1 && all.length > FEW + 1 ? all.slice(0, FEW) : all;
        return `<div class="part" role="group" aria-labelledby="part-${kind}"><h3 role="presentation" id="part-${kind}">${PARTS[kind]} <em${more.includes(kind) ? ` title="The first ${all.length}: type more to narrow them down"` : ''}>${count(kind)}</em></h3>${
          few.map(row).join('')}${few.length < all.length ? `<button type="button" class="rest" role="option" tabindex="-1" data-kind="${kind}">Show ${all.length - few.length} more</button>` : ''}</div>`;
      };
      body.innerHTML = kinds.map(part).join('') || `<p>${esc(problem || 'No results')}</p>`;
      body.scrollTop = 0;
      rest = (kind) => of(kind).slice(FEW).map(row).join('');
      // The whole list of what matches, with its filters and exports, is one step on. (Inventory looks in more than this
      // does: notes, specs, rooms and who is in them. So it is offered too when nothing was found here.)
      for (const a of list.querySelectorAll('.allin a')) {
        const to = new URL(a.href);
        to.searchParams.set('q', q);
        a.setAttribute('href', to.pathname + to.search);
        a.hidden = Boolean(problem) || (a.dataset.for !== undefined && !kinds.includes(a.dataset.for));
      }
      const all = list.querySelector('.allin');
      if (all) {
        all.hidden = !all.querySelector('a:not([hidden])');
        all.firstElementChild.textContent = results.length ? 'See all in' : 'Search in';
      }
      reach();
      list.hidden = false;
      box.setAttribute('aria-expanded', 'true');
      mark();
      status.textContent = problem || (results.length ? `${kinds.map((kind) => `${PARTS[kind]} ${count(kind)}`).join(', ')}. Use the arrow keys to move through them.` : 'No results.');
    };
    box.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(look, window.UI.ms('--t-suggest')); });
    box.addEventListener('focus', () => { if (box.value.trim().length > 1 && list.hidden) look(); });
    box.addEventListener('keydown', async (e) => {
      const all = options();
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const step = e.key === 'ArrowDown' ? 1 : -1;
        at = !all.length ? -1 : at < 0 ? (step > 0 ? 0 : all.length - 1) : (at + step + all.length) % all.length;       // (from the box, Up goes to the last line and Down to the first)
        mark();
        all[at]?.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        if (box.value.trim() !== shown) {          // the list is of what was typed before: this one's results are waited for
          clearTimeout(timer);
          await look();
          if (box.value.trim() !== shown) return;
        }
        (options()[at] || options()[0])?.click();
      } else if (e.key === 'Escape') {          // lets go of what was typed; the keyboard stays in the box
        if (box.value || !list.hidden) e.preventDefault();       // (the key has done its work: the map does not also put its tool away. With nothing here to let go of, it is the map's.)
        box.value = '';
        close();
      }
    });
    list.addEventListener('mousedown', (e) => { if (e.target.closest('.rest')) e.preventDefault(); });          // (the keyboard stays in the box)
    list.addEventListener('click', (e) => {
      const button = e.target.closest('.rest');
      if (button) {          // the rest of a kind, where the button stood: the arrow keys go on from the first of them
        button.outerHTML = rest(button.dataset.kind);
        mark();
        return;
      }
      const a = e.target.closest('a');
      if (!a) return;
      // The map page may take it from here (same floor or another) without a reload.
      const found = new CustomEvent('found', { cancelable: true, detail: { kind: a.dataset.kind, id: Number(a.dataset.id), floor: Number(a.dataset.floor) } });
      if (!document.dispatchEvent(found)) { e.preventDefault(); close(); ($('panel') || box).focus({ preventScroll: true }); }        // (the keyboard goes where the thing was opened)
    });
    document.addEventListener('click', (e) => { if (!e.composedPath().includes(box.closest('.find'))) close(); });        // (the bar's own box: pages have boxes to find things in too. By the way the press came: what was pressed may be gone, Show more)
    const GRACE = 150;            // how long what was found stays once the keyboard has left the box (ms): a press on one of them, which takes the keyboard first, still lands on it
    box.closest('.find').addEventListener('focusout', (e) => { if (!e.relatedTarget?.closest?.('.topbar .find')) setTimeout(() => { if (!box.matches(':focus') && !list.matches(':hover')) close(); }, GRACE); });
    // (Its words, Search everything or Search, are fitted to its room with the rest of the bar: stack.js.)
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) { e.preventDefault(); box.focus({ preventScroll: true }); }          // (the bar is always in sight: the page stays where it is)
    });
  }

  // ---------- waiting for the server ----------
  // The page shown while the server restarts (data-back: where to go once it has; data-started: when the server
  // that sent this page started) asks until another server answers, however long that takes, and then goes
  // there. It knows the new one by its having stopped answering in between, or, when the restart was quicker
  // than a look, by its saying it started at another time. (It asks the Server page for that alone, ?started:
  // the page itself would use up what it has to say once it is shown.) Where the page cannot ask (the server is
  // coming back on another port, which a page may not reach from here) it goes after the time a restart
  // usually takes. A minute without the server, and it says where to find out why (data-late): it has not answered
  // (systemd may have given up starting it), and going to its address would only show the browser's own error.
  const waiting = document.querySelector('[data-back]');
  if (waiting) {
    const late = document.querySelector('[data-late]');
    const asked = Date.now();
    const there = new URL(waiting.dataset.back, location.href);
    const here = there.origin === location.origin;
    // What answers now: when that server started ('' if it does not say), or null if nothing answers. A proxy in front
    // answers 502, 503 or 504 for the server while it is down: that is nothing answering too. Any other answer is the
    // server's own, an error among them, and is shown.
    const answers = () => fetch('/settings/server/?started', { cache: 'no-store', signal: AbortSignal.timeout(4000) })
      .then((r) => ([502, 503, 504].includes(r.status) ? Promise.reject(r) : r.text())).then((said) => (/^[0-9.]+$/.test(said) ? said : ''), () => null);
    let gone = false;
    let looks = 0;
    const FIRST = 1500, AGAIN = 1000;         // when it first looks whether the server is back, and how long after each look it looks again (ms)
    const look = async () => {
      const started = here ? await answers() : null;
      gone = gone || started === null;
      looks += 1;
      const another = started !== null && (gone || (started && started !== waiting.dataset.started) || looks >= 10);
      if (late && !another && Date.now() - asked > 60000) late.hidden = false;
      if (here ? another : looks >= 8) location.replace(there.href); else setTimeout(look, AGAIN);
    };
    setTimeout(look, FIRST);
  }

  // ---------- a page Back brings back, after Log out ----------
  // Back can show a page the browser kept whole as it was left (its back/forward cache) without asking the server:
  // after Log out, People or the map would come back as they were, for whoever uses the computer next. A page brought
  // back so asks the server for itself, and reloads (which shows the login page) if it is sent to log in instead, or
  // if someone has logged in since (each login gives the browser a new form token). Hidden as it goes.
  {
    const token = csrf();
    const again = () => { document.documentElement.style.visibility = 'hidden'; location.reload(); };
    addEventListener('pageshow', (e) => {
      if (!e.persisted) return;
      if (csrf() !== token) again();
      else fetch(location.href, { redirect: 'manual', cache: 'no-store' }).then((r) => { if (r.type === 'opaqueredirect') again(); }, () => {});
    });
    // (And the other way: a page that sends someone back where they came from, to try again (a link marked
    // data-goes-back), goes back in the browser's history, where the page is as it was left, with what was typed.)
    document.addEventListener('click', (e) => {
      const back = e.target.closest?.('a[data-goes-back]');
      if (back && history.length > 1) { e.preventDefault(); history.back(); }
    });
  }

  // ---------- the app's dialog ----------
  // Anything the app has to ask or say is put in its own dialog rather than the browser's. ask() answers true or
  // false once a button is pressed (Esc is "no"); tell() only says something. One at a time: a second waits its turn.
  // password: the question also takes the admin's own password (what it guards asks for it), and the answer is
  // what was typed rather than true.
  // also: a box to tick in it, with what ticking it means; window.ask.also() is whether it was, in the question just answered.
  // stay: OK leaves the dialog up, waiting (its buttons off), for what the server says back: the answer is asked in
  // it, where it stands (form[data-answer]), and the page behind is never un-dimmed between the two.
  const askbox = $('askbox');
  const spot = () => {          // (what is in sight, a third of the way down the window: the nearest thing with an id, and which row of it is read there. See redraw)
    const down = innerHeight / 3;
    const home = document.elementFromPoint(innerWidth / 2, down)?.closest('[id]');
    const rows = home ? window.UI.rowsIn(home) : [];
    const row = window.UI.rowAt(rows, down);
    return { home, row, at: rows[row] || home };
  };
  let behind = null;                    // what was in sight as it opened: while it is up, the page under it cannot be pointed at (redraw)
  if (askbox) {
    let asked = Promise.resolve();
    let pending = null;                 // the answer of the question showing, until it is given
    const show = (text, { title = 'Are you sure?', ok = 'OK', cancel = 'Cancel', danger = false, password = false, also = '', stay = false }) => new Promise((answer) => {
      const yes = askbox.querySelector('[data-do=ok]');
      const no = askbox.querySelector('[data-do=cancel]');
      const typed = askbox.querySelector('#askpass input');
      askbox.querySelector('h2').textContent = title;
      askbox.querySelector('p').textContent = text;
      askbox.querySelector('#askpass').hidden = !password;
      askbox.querySelector('#askalso').hidden = !also;
      askbox.querySelector('#askalso span').textContent = also;
      askbox.querySelector('#askalso input').checked = false;
      typed.value = '';
      yes.textContent = ok;
      yes.className = danger ? 'danger sure' : 'primary';
      no.textContent = cancel;
      no.hidden = !cancel;
      [yes, no].forEach((button) => { button.disabled = false; });
      askbox.toggleAttribute('data-stay', stay);
      askbox.removeAttribute('aria-busy');
      askbox.returnValue = '';
      pending = (how) => { pending = null; answer(how === 'ok' && (password ? typed.value : true)); };
      if (!askbox.open) { behind = spot(); askbox.showModal(); }            // (one waiting for its answer is open already: it is said in it, where it stands)
      (password ? typed : danger && cancel ? no : yes).focus();            // Enter does the safe thing
    });
    askbox.addEventListener('close', () => pending?.(askbox.returnValue));
    // (Where a password is asked for, OK with the box empty does nothing but send the keyboard to the box.)
    const answered = (how) => {
      const typed = askbox.querySelector('#askpass input');
      if (how === 'ok' && !askbox.querySelector('#askpass').hidden && !typed.value) { typed.focus(); return; }
      if (how !== 'ok' || !askbox.hasAttribute('data-stay')) { askbox.close(how); return; }
      askbox.setAttribute('aria-busy', 'true');         // (up, dimmed, until the answer is said in it)
      askbox.querySelectorAll('[data-do]').forEach((button) => { button.disabled = true; });
      askbox.querySelector('p').textContent = 'Working…';
      askbox.querySelector('#askpass').hidden = askbox.querySelector('#askalso').hidden = true;
      pending?.('ok');
    };
    askbox.addEventListener('click', (e) => { const pressed = e.target.closest('[data-do]'); if (pressed) answered(pressed.dataset.do); });
    askbox.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches('input')) { e.preventDefault(); answered('ok'); } });
    window.ask = (text, how = {}) => { asked = asked.then(() => show(text, how)); return asked; };
    window.ask.also = () => askbox.querySelector('#askalso input').checked;
    window.ask.done = () => { if (askbox.hasAttribute('aria-busy')) askbox.close(); };          // (one left up for what the server says, when there is nothing more to ask in it)
    window.tell = (text, title = 'Something went wrong') => window.ask(text, { title, cancel: '' });
  }
  // A file chosen with label.filepick says which it is, on the label (the box itself is out of sight); several, how many
  // first, as their names run out of the room there is. One that sends
  // what is chosen (data-sends: Add files on a page whose Edit is off) saves its form as soon as files are chosen; so
  // does a model picked in a box that sends what is picked (the People list's Add with Edit off).
  document.addEventListener('change', (e) => {
    if (e.target.matches?.('input[data-pick][data-sends]') && e.target.value) e.target.form?.requestSubmit();
    const picked = e.target.matches?.('label.filepick input[type=file]') ? e.target : null;
    if (picked) picked.closest('label').toggleAttribute('data-chosen', false);
    if (picked?.files.length) picked.closest('label').setAttribute('data-chosen', `${picked.files.length > 1 ? `${picked.files.length} files: ` : ''}${[...picked.files].map((f) => f.name).join(', ')}`);
    // (Sent once every other look at what was chosen has been taken, its size among them: one too large is said, let
    // go of, and not sent.)
    if (picked?.files.length && 'sends' in picked.dataset) {
      setTimeout(() => {
        if (picked.checkValidity()) picked.form?.requestSubmit();
        else { picked.value = ''; picked.dispatchEvent(new Event('change', { bubbles: true })); }
      });
    }
  });
  document.addEventListener('reset', (e) => e.target.querySelectorAll?.('label.filepick[data-chosen]').forEach((label) => label.removeAttribute('data-chosen')), true);
  // A picture that is pressed to replace it (label.pic: a photo, a model's picture, the logo) shows the one chosen
  // at once, where the old one stood, before any Save; Undo puts the old one back. (One that is saved as it is
  // chosen, as the map's photos are, has no name in a form and is its own script's business.)
  const shown = new WeakMap();                // label -> what it showed before another was chosen
  const showPicture = (label, file) => {
    const frame = label.firstElementChild;
    if (!shown.has(label)) shown.set(label, frame.innerHTML);
    if (frame.dataset.shows) URL.revokeObjectURL(frame.dataset.shows);
    delete frame.dataset.shows;
    if (file) {
      if (file.type.startsWith('image/')) {
        frame.dataset.shows = URL.createObjectURL(file);
        frame.innerHTML = `<img src="${frame.dataset.shows}" alt="">`;
      } else frame.innerHTML = shown.get(label);          // (no picture to show: the sign still says a file was chosen, and Save says why it will not do)
      label.setAttribute('data-chosen', file.name);
    } else {
      frame.innerHTML = shown.get(label);
      label.removeAttribute('data-chosen');
    }
  };
  document.addEventListener('change', (e) => {
    const picked = e.target.matches?.('label.pic input[type=file][name]') ? e.target : null;
    if (picked) showPicture(picked.closest('label'), picked.files[0] || null);
  });
  document.addEventListener('reset', (e) => e.target.querySelectorAll?.('label.pic[data-chosen]').forEach((label) => showPicture(label, null)), true);
  // A file too large to be sent says so when it is chosen, not after minutes of uploading: data-each, the largest one
  // file may be; data-left, what the login's files may still take in all (downloads.room); data-most, the most all
  // the files chosen in the box may come to together, since they go in one request, and data-most-said what to say.
  const sizeSaid = (n) => (n >= 1024 ** 3 ? `${+(n / 1024 ** 3).toFixed(1)} GB` : n >= 1024 ** 2 ? `${+(n / 1024 ** 2).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);       // (5 GB, not 5.0 GB)
  window.tooLarge = (files, { each, left, most, mostSaid } = {}) => {
    const all = files.reduce((n, f) => n + f.size, 0), big = each !== undefined && files.find((f) => f.size > Number(each));
    if (big) return `"${big.name}" is ${sizeSaid(big.size)}; your max file size is ${sizeSaid(Number(each))}.`;
    if (left !== undefined && all > Number(left)) return `These files total ${sizeSaid(all)}, and only ${sizeSaid(Number(left))} of your storage quota is left.`;
    return most !== undefined && all > Number(most) ? mostSaid : '';
  };
  document.addEventListener('change', (e) => {
    const chosen = e.target.matches?.('input[type=file][data-most], input[type=file][data-each]') ? e.target : null;
    if (!chosen) return;
    const said = window.tooLarge([...chosen.files], chosen.dataset);
    chosen.setCustomValidity(said);                       // (kept from being sent)
    if (said) window.tell?.(said, 'Too large to add');      // (and said at once, in the app's own way, not by the browser at Save)
  });
  // A file box a file can be dropped on (label.filepick.dropzone): a file let go of there is chosen in it, as though
  // picked (a change: it says which, and whether it is too large to send), and while one is held over it, it is marked
  // (data-over). One let go of anywhere else on the page is not opened by the browser in its place. (A file carried over
  // the page comes onto and leaves each thing it crosses: it has left the page once it has left as many as it came onto.)
  if (document.querySelector('label.filepick.dropzone')) {
    let held = null;
    let crossed = 0;
    const mark = (zone) => {
      if (zone === held) return;
      held?.removeAttribute('data-over');
      zone?.setAttribute('data-over', '');
      held = zone;
    };
    const files = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
    const under = (e) => {
      const zone = e.target.closest?.('label.filepick.dropzone');
      return zone && !zone.closest('[inert]') && !zone.querySelector('input[type=file]:disabled') ? zone : null;
    };
    addEventListener('dragenter', (e) => { if (files(e)) crossed += 1; });
    addEventListener('dragleave', (e) => { if (files(e) && (crossed -= 1) <= 0) { crossed = 0; mark(null); } });
    addEventListener('dragover', (e) => {
      if (!files(e)) return;
      e.preventDefault();
      mark(under(e));
      e.dataTransfer.dropEffect = held ? 'copy' : 'none';
    });
    addEventListener('drop', (e) => {
      if (!files(e)) return;
      e.preventDefault();
      const box = under(e)?.querySelector('input[type=file]');
      crossed = 0;
      mark(null);
      if (!box || !e.dataTransfer.files.length) return;
      const chosen = new DataTransfer();
      [...e.dataTransfer.files].slice(0, box.multiple ? undefined : 1).forEach((file) => chosen.items.add(file));
      box.files = chosen.files;
      box.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }
  // A button that does something drastic asks first: data-ask is what it says, data-ask-title the question, and
  // data-ask-ok what the button that goes ahead is called (the button's own words, if not given). With
  // data-ask-password the question takes the admin's password too, and sends it along as "confirm-password"; with
  // data-ask-also it has a box to tick (data-ask-also-said: what ticking it means), sent along by that name.
  document.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-ask]');
    if (!b || b.dataset.sure || !window.ask) return;
    e.preventDefault();
    if (b.form && !b.form.reportValidity()) return;         // (a form with something missing says so before any question)
    const password = 'askPassword' in b.dataset;
    const answers = Boolean(b.form?.matches('[data-answer]'));        // (its answer is said in this same dialog)
    window.ask(b.dataset.ask, { title: b.dataset.askTitle, ok: b.dataset.askOk || b.textContent.trim(), danger: b.classList.contains('danger'), password, also: b.dataset.askAlsoSaid, stay: answers }).then((yes) => {
      if (!yes) return;
      const sent = [password && ['confirm-password', yes], b.dataset.askAlso && window.ask.also() && [b.dataset.askAlso, 'on']].filter(Boolean)
        .map(([name, value]) => Object.assign(document.createElement('input'), { type: 'hidden', name, value }));
      b.form?.append(...sent);                              // (they go with the form, for this one press)
      b.dataset.sure = '1';
      b.click();
      delete b.dataset.sure;
      setTimeout(() => sent.forEach((box) => box.remove()));
    });
  });

  // ---------- menus ----------
  // details.menu closes on a press elsewhere, or Esc; closed from the keyboard, the keyboard stays where the menu was.
  // (What happens in a dialog is the dialog's own: a menu that opened it, and waits behind it, stays as it is.)
  const closeMenus = (keep) => document.querySelectorAll('details.menu[open]').forEach((d) => {
    const over = keep?.closest?.('dialog');           // (whether or not that press has just closed it)
    if (keep && (d.contains(keep) || (over && !over.contains(d)))) return;
    const within = d.contains(document.activeElement);
    d.open = false;
    if (within && !keep) d.querySelector('summary').focus();
  });
  document.addEventListener('click', (e) => { if (e.target.isConnected) closeMenus(e.target); });       // (something a menu drew again as it was pressed is not "elsewhere")
  document.addEventListener('keydown', (e) => {            // (Esc that closes a menu has done its work: nothing else answers it)
    if (e.key === 'Escape' && !e.target.closest?.('dialog') && document.querySelector('details.menu[open]')) { closeMenus(); e.preventDefault(); }
  });
  // A link that is a button (role="button": a heading that sorts, a choice that is on or off) answers the space bar as a button does.
  document.addEventListener('keydown', (e) => { if (e.key === ' ' && e.target.matches?.('a[role=button]')) { e.preventDefault(); e.target.click(); } });
  // A box that is wrong but out of sight (inside something folded shut) is brought into sight. What is wrong with it is
  // said where a refused Save is said (the note under the bar), the keyboard put in it: not in the browser's own bubble.
  let saidWrong = false;            // (one note for one Save, however many boxes are wrong: the first is the one said)
  document.addEventListener('invalid', (e) => {
    const under = e.target.closest?.('[hidden][id]');              // (in a row under a row that is shut: see "a row that opens what is under it")
    if (under) setOpen(under.id, true);
    for (let fold = e.target.closest?.('details:not([open])'); fold; fold = fold.parentElement?.closest('details:not([open])')) fold.open = true;
    if (!$('editnote') || !e.target.form?.matches('[data-track]')) return;           // (elsewhere, a form says so the browser's way)
    e.preventDefault();
    if (saidWrong) return;
    saidWrong = true;
    setTimeout(() => { saidWrong = false; });
    // (What a box is called: its label's own words, not the hint that stands under the box inside the same label.)
    const label = e.target.labels?.[0];
    const words = label && ([...label.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim()) || label.querySelector(':scope > span, :scope > b'))?.textContent;
    const called = (e.target.getAttribute('aria-label') || words || e.target.placeholder || 'A box').replace(/\s+/g, ' ').trim();
    window.sayNotSaved?.(e.target.validity.valueMissing ? `${called} is required.` : `${called}: ${e.target.validationMessage}`);
    e.target.focus();
  }, true);
  // A menu of choices lets go once one is taken (a button has done its work; a link may be answered by the page
  // itself, as the map does for a building, without going anywhere). But a list taken away as a file is made before
  // it comes, which for a whole district's list takes a while: until it begins to download, the choice says so in
  // its place, and its menu stays open. It is asked for with a mark (made=), which the file comes back with as a
  // cookie (exports.out_of_turn); what is said stays a second at least, never a flash, and goes after ten minutes
  // whatever came.
  const MAKING = 'Making the file…';
  const making = (taken) => {
    const mark = Math.random().toString(36).slice(2, 12);
    if (taken.matches('a')) {
      const url = new URL(taken.href);
      url.searchParams.set('made', mark);
      taken.href = url;
    } else {
      const form = taken.form;
      (form.elements.made || form.appendChild(Object.assign(document.createElement('input'), { type: 'hidden', name: 'made' }))).value = mark;
    }
    const words = [...taken.childNodes].findLast((n) => n.nodeType === Node.TEXT_NODE);
    const was = words.textContent;
    words.textContent = ` ${MAKING}`;
    taken.setAttribute('aria-busy', 'true');
    announce(MAKING);
    const began = Date.now();
    const EVERY = 250;            // how often it looks whether the file has come (ms)
    const watch = setInterval(() => {
      const come = cookie('made') === mark;
      if ((!come || Date.now() - began < 1000) && Date.now() - began < 600000) return;
      clearInterval(watch);
      if (come) setCookie('made', '', 0);
      words.textContent = was;
      taken.removeAttribute('aria-busy');
      taken.closest('details.menu').open = false;
    }, EVERY);
  };
  document.addEventListener('click', (e) => {
    const taken = e.target.closest('.pop.choices > :is(button, a)');
    if (!taken) return;
    if (!taken.matches('a[href*="export="], button[form=asvcard]')) { setTimeout(() => closeMenus()); return; }
    if (taken.getAttribute('aria-busy')) e.preventDefault();          // (being made already: it is on its way)
    else making(taken);
  });
  // A list with a box to find things in (.pickfind, standing first among them): a long level of the panel's stack
  // unfolded, a long list under it. Typing narrows its choices, Enter takes the first left; Esc shuts what opened it.
  document.addEventListener('toggle', (e) => {
    const find = e.target.matches?.('details.folds[open]:not([data-kept])') && e.target.querySelector('.pickfind');
    if (find) { find.value = ''; find.dispatchEvent(new Event('input', { bubbles: true })); find.focus(); }
  }, true);
  // A box to type in, in the heading of a fold (a folder's name, or a tag's, with Edit on: Downloads): pressed, or typed
  // in, it is a box, and the fold stays as it is. (A space or an Enter typed there is, to the browser, a press of the
  // heading the box stands in: that press, a click with no pointer, is let go of, as a click on the box is.)
  document.addEventListener('click', (e) => {
    const head = e.target.closest?.('summary');
    const box = document.activeElement;
    const TYPED = 'input[type=text], textarea';
    if (head && (e.target.matches(TYPED) || (e.detail === 0 && box?.matches?.(TYPED) && head.contains(box)))) e.preventDefault();
  });
  const choicesOf = (find) => [...find.parentElement.querySelectorAll(':scope > a')];
  document.addEventListener('input', (e) => {
    if (!e.target.matches?.('.pickfind')) return;
    const words = e.target.value.toLowerCase().split(/\s+/).filter(Boolean);
    choicesOf(e.target).forEach((a) => { a.hidden = !words.every((word) => a.textContent.toLowerCase().includes(word)); });
    // (With nothing left, a quiet line says so, where the list would otherwise just go; a list the server finds in
    // says it itself: _rows.html.)
    const none = !e.target.name && !choicesOf(e.target).some((a) => !a.hidden);
    let said = e.target.parentElement.querySelector(':scope > .left[data-none]');
    if (none && !said) { said = Object.assign(document.createElement('p'), { className: 'left', textContent: 'No matches' }); said.dataset.none = ''; e.target.after(said); }
    if (said) said.hidden = !none;
  });
  document.addEventListener('keydown', (e) => {
    if (!e.target.matches?.('.pickfind')) return;
    if (e.key === 'Enter') { e.preventDefault(); choicesOf(e.target).find((a) => !a.hidden)?.click(); }
    if (e.key === 'Escape' && e.target.closest('details')) { e.stopPropagation(); e.target.closest('details').open = false; e.target.closest('details').querySelector('summary').focus(); }
    if (e.key === 'Escape' && e.target.closest('.levels.unfolded')) { e.stopPropagation(); fold(e.target.closest('.levels.unfolded').querySelector(':scope > .head'), false); }
  });
  // A level's choices about its heading, or a long level listed open under it (.levels[data-compact]: the buildings
  // about Inventory's, People's buildings), are folded away behind it on a phone (core.css): there the heading is what
  // unfolds them, and folds them again, as a folded level's is; on a computer it is a heading like any other. Turned
  // or resized past the line, it is simply the one or the other.
  const fold = (head, open, keyed = true) => {         // (keyed: from the keyboard, which then goes to its find box; a tap there would raise a phone's keyboard over the list)
    head.parentElement.classList.toggle('unfolded', open);
    head.setAttribute('aria-expanded', open);
    if (!open) head.focus();
    else if (keyed) head.parentElement.querySelector('.pickfind')?.focus();
  };
  const folding = () => document.querySelectorAll('.levels[data-compact] > .head').forEach((head) => {
    if (narrow.matches) {
      Object.assign(head, { tabIndex: 0, title: 'Show the others' });
      head.setAttribute('role', 'button');
      head.setAttribute('aria-expanded', head.parentElement.classList.contains('unfolded'));
      head.toggleAttribute('data-folds', true);
    } else if (head.hasAttribute('data-folds')) ['role', 'tabindex', 'title', 'aria-expanded', 'data-folds'].forEach((name) => head.removeAttribute(name));     // (only what was set here: a heading the keyboard was just put on keeps it)
  });
  folding();
  narrow.addEventListener('change', () => {           // (past the line, each is as it starts there: a phone's folded again)
    document.querySelectorAll('.levels[data-compact].unfolded').forEach((level) => level.classList.remove('unfolded'));
    folding();
  });
  document.addEventListener('swapped', folding);
  document.addEventListener('click', (e) => {
    const head = narrow.matches && !e.target.closest('input, select, textarea, button, label, a') && e.target.closest('.levels[data-compact] > .head');          // (not a box or a button the heading holds, while it is edited)
    if (head) fold(head, !head.parentElement.classList.contains('unfolded'), e.detail === 0);
  });
  document.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && narrow.matches && e.target.matches?.('.levels[data-compact] > .head')) { e.preventDefault(); e.target.click(); }
  });

  // ---------- help: one in the foot of every panel, open everywhere or nowhere ----------
  // The page's help (#help: {% help %}, or the map's own) left open is open on the next page too, on the page drawn
  // again as Edit is switched, and in the map's panel drawn again, until it is closed: for as long as the browser is
  // open, in the cookie "help", which the server reads as it draws a page (templatetags/assets.py).
  window.helpOpen = () => cookie('help') === 'open';
  // The way to it from the account's menu (data-help: a phone, where it stands after the stage; not offered on a page that
  // has none): opened, brought into sight at once (the page may be long), and given the keyboard. The address stays as it
  // is: no step is added to go back over.
  const offerHelp = () => document.querySelectorAll('a[data-help]').forEach((way) => { way.hidden = !$('help'); });
  offerHelp();
  document.addEventListener('swapped', offerHelp);
  document.addEventListener('click', (e) => {
    const way = e.target.closest?.('a[data-help]'), help = way && $('help');
    if (!help) return;
    e.preventDefault();
    way.closest('details.menu').open = false;
    help.open = true;
    help.scrollIntoView({ block: 'start' });
    help.querySelector('summary').focus({ preventScroll: true });
  });
  document.addEventListener('toggle', (e) => {
    if (e.target.id !== 'help') return;
    if (!e.target.open) delete e.target.dataset.kept;       // (closed by hand: opened again, it opens as anything does. A browser also says "toggle" of one drawn open: left so)
    setCookie('help', e.target.open ? 'open' : '');
  }, true);

  // ---------- the theme: as this device has it, light, or dark ----------
  // Chosen in the menu under the login's name, and kept by this browser for a year (the cookie "theme", which the
  // server reads, so that the pages after come as chosen; Auto is having none). The page it is chosen on changes
  // at once: its head asks for the dark values under a condition (what is marked data-theme: {% look %}), and each
  // choice holds the condition that is its own. What draws in colors a script asked the core for (the map's tools)
  // is told, "themed", and also when the device itself goes dark or light under a page that follows it.
  const themed = () => document.dispatchEvent(new Event('themed'));
  document.addEventListener('change', (e) => {
    const box = e.target;
    if (box.name !== 'theme' || !box.dataset?.media || !box.checked) return;
    setCookie('theme', box.value, box.value ? 31536000 : 0);
    document.querySelectorAll('[data-theme]').forEach((sheet) => { sheet.media = box.dataset.media; });
    document.querySelector('meta[name=color-scheme]')?.setAttribute('content', box.dataset.scheme);
    themed();
  });
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', themed);
  // Chosen on another page since, this one takes it as it is come back to: by Back, the browser having kept it whole as
  // it was left, or by the tab it is in.
  const asChosen = () => {
    const now = [...document.querySelectorAll('input[name=theme][data-media]')].find((box) => box.value === cookie('theme'));
    if (!now || now.checked) return;
    now.checked = true;
    now.dispatchEvent(new Event('change', { bubbles: true }));
  };
  addEventListener('pageshow', (e) => { if (e.persisted) asChosen(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) asChosen(); });

  // ---------- the panel's edge: dragged, or moved with the arrow keys, it makes the panel wider or narrower ----------
  // <div class="sizer" role="separator">, astride the line between the panel and the stage (base.html). The width is one
  // for every page (it is the same panel on each), kept by this browser and put in place by stack.js before anything is
  // drawn; the stylesheet holds it between the least everything in the panel fits and the most that leaves the stage its
  // share. Only a press on the strip itself takes it, and it moves once the pointer has: a click, or the first of a
  // double-click, moves nothing. A double-click (Enter, from the keyboard) puts it back as it starts. While it moves,
  // what is beside it keeps its size and its place (a margin takes up what the panel gives or takes): the panel covers
  // it or uncovers it, and it is laid out once, when the edge is let go. Laid out at every step, a long list shown
  // whole took 300 to 450 ms a step (People's 1,883 rows), and over 800 where its rows became cards. The page is told so on the
  // strip: "sizing" as it begins, "size" at each step (detail: the panel's width) and "sized" once it is let go, so that
  // the map can hold still under it too, and settle once (map.js).
  (() => {
    const sizer = document.querySelector('.frame > .sizer');
    const side = sizer?.parentElement.querySelector(':scope > .side');
    const stage = sizer?.parentElement.querySelector(':scope > .stage');
    if (!sizer || !side || !stage) return;
    const { token } = window.UI;
    const keep = (width) => { try { if (width) localStorage.setItem('side', String(width)); else localStorage.removeItem('side'); } catch { /* a private window: this page alone */ } };
    const say = (type, width) => sizer.dispatchEvent(new CustomEvent(type, { detail: width }));
    // How wide the panel is, and the least and the most it may be as the window now has them (the stylesheet's, in
    // pixels): read when the browser has just laid the panel out anyway, and told to a screen reader.
    // (And a scrollbar that takes room at the panel's edge, as Windows and Linux draw one: the strip then stands beside it,
    // over the stage, and leaves all of it to be used.)
    let width = 0; let least = 0; let most = 0;
    const tell = () => {
      const style = getComputedStyle(side);
      [width, least, most] = [side.getBoundingClientRect().width, parseFloat(style.minInlineSize), parseFloat(style.maxInlineSize)].map(Math.round);
      Object.entries({ 'aria-valuenow': width, 'aria-valuemin': least, 'aria-valuemax': most, 'aria-valuetext': `${width} pixels wide` })
        .forEach(([name, value]) => sizer.setAttribute(name, value));
      sizer.classList.toggle('outside', side.offsetWidth - side.clientWidth - parseFloat(style.borderInlineStartWidth) - parseFloat(style.borderInlineEndWidth) > 0);
    };
    new ResizeObserver(() => { if (!moving && !window.UI.narrow.matches) tell(); }).observe(side);          // (on a phone the panel is the screen's width, and has no edge)
    // Under way: the width asked for is held between the two, set, and said.
    let moving = null;            // {by: the pointer, the keys or a reset; from: how wide it was, at: how wide it is now}, from "sizing" until "sized"
    const begin = (by) => { closeMenus(); tell(); moving = { by, from: width, at: width }; sizer.classList.add('holding'); say('sizing', width); };          // (a menu left open closes, as at a press elsewhere: a drag is no click)
    const step = (want) => {
      const at = Math.min(most, Math.max(least, Math.round(want)));
      if (at === moving.at) return;
      moving.at = at;
      side.style.inlineSize = `${at}px`;
      stage.style.marginInlineStart = `${moving.from - at}px`;
      say('size', at);
    };
    // Let go: the width it was left at is the page's (--side, as stack.js puts it there before the first paint), and
    // nothing the drag set on the panel itself stays, so that only a computer's frame gives it a width: a window made as
    // narrow as a phone's, a tablet turned upright and the page on paper have the panel as wide as they make it.
    const end = (kept = true) => {
      const { from, at } = moving;
      moving = null;
      sizer.classList.remove('holding');
      stage.style.marginInlineStart = '';
      if (kept && at !== from) { keep(at); document.documentElement.style.setProperty('--side', `${at}px`); }
      side.style.inlineSize = '';
      say('sized', at);
      tell();
    };
    // By the pointer: the edge stays under it, from where it was taken.
    let press = null;             // {id, x: where it was pressed}
    sizer.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || press || moving || window.UI.narrow.matches) return;
      e.preventDefault();         // (nothing is selected on the way)
      sizer.setPointerCapture(e.pointerId);
      press = { id: e.pointerId, x: e.clientX };
    });
    sizer.addEventListener('pointermove', (e) => {
      if (press?.id !== e.pointerId) return;
      if (!moving) { if (Math.abs(e.clientX - press.x) < 3) return; begin('pointer'); }
      step(moving.from + e.clientX - press.x);
    });
    const letGo = (e) => {
      if (press?.id !== e.pointerId) return;
      press = null;
      if (moving?.by === 'pointer') end();
    };
    ['pointerup', 'pointercancel', 'lostpointercapture'].forEach((type) => sizer.addEventListener(type, letGo));
    // Back as it starts: the width this window gives a panel nobody has sized. It is put there at once, as a key puts
    // the edge at an end: moved there a step at a time, the panel was laid out again at every step (the first of them,
    // late, took it most of the way), and what is beside it still followed in one step at the end.
    const reset = () => {
      if (moving) return;
      tell();
      const was = width;
      document.documentElement.style.removeProperty('--side');
      side.style.inlineSize = '';
      keep(null);
      const to = Math.round(side.getBoundingClientRect().width);
      if (to === was) return;
      side.style.inlineSize = `${was}px`;
      begin('reset');
      step(to);
      end(false);
    };
    sizer.addEventListener('dblclick', reset);
    // By the keyboard: a step at a time (Home and End: the least and the most), held still for the map until the key is let go.
    const STEP = () => parseFloat(token('--s-4')) * parseFloat(getComputedStyle(document.documentElement).fontSize);
    sizer.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); reset(); return; }
      const by = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1 }[e.key];
      if (!by && e.key !== 'Home' && e.key !== 'End') return;
      e.preventDefault();
      if (press) return;
      if (!moving) begin('keys');
      if (moving.by !== 'keys') return;
      step(e.key === 'Home' ? least : e.key === 'End' ? most : moving.at + by * STEP());
    });
    const keyed = () => { if (moving?.by === 'keys') end(); };
    sizer.addEventListener('keyup', keyed);
    sizer.addEventListener('blur', keyed);
  })();

  // ---------- what a file shows of itself (Downloads, _preview.html) ----------
  // A PDF is shown by the browser's own viewer, in a frame put where its card stands, where the browser has one and it is not
  // used by finger: a phone or a tablet shows a framed PDF's first page and no more, if anything, and there Open does. A picture, a video or
  // a recording that turns out to be none gives its place to what says so, and a small picture that is none, to its file's
  // mark, which is under it; one that had failed before this script was read is told by its having ended with nothing.
  // But a picture may only have to wait its turn: the server makes the copies one at a time, and where many are asked for
  // at once (a folder of new photos, opened by a whole office), it tells some to ask again, and when (503, Retry-After). So
  // it is asked why a picture did not come, and the picture is asked for again (so many times at the most: TRIES), each a
  // little later than it was told and not all at one moment, or they would only be turned away together again.
  const failed = (shown) => { if (shown.matches('.filemark > img')) shown.remove(); else shown.closest('.preview')?.classList.add('failed'); };
  const TRIES = 6;
  const didNotCome = (shown) => {
    const tries = Number(shown.dataset.tries || 0);
    if (shown.tagName !== 'IMG' || tries >= TRIES) { failed(shown); return; }
    shown.dataset.tries = tries + 1;
    fetch(shown.src, { method: 'HEAD' }).then((r) => {
      if (!r.ok && r.status !== 503) { failed(shown); return; }
      setTimeout(() => { if (shown.isConnected) shown.src = shown.src; }, r.ok ? 0 : 1000 * (Number(r.headers.get('Retry-After')) || 5) * (1 + Math.random() * (tries + 1)));
    }, () => failed(shown));
  };
  const previewed = () => {
    const pdf = document.querySelector('[data-pdf]');
    if (pdf && navigator.pdfViewerEnabled !== false && !window.matchMedia('(pointer: coarse)').matches) {
      const box = Object.assign(document.createElement('div'), { className: 'preview' });
      box.append(Object.assign(document.createElement('iframe'), { src: pdf.dataset.pdf, title: pdf.dataset.called }));
      pdf.replaceWith(box);
    }
    document.querySelectorAll('.preview :is(img, video, audio), .filemark > img').forEach((shown) => { if (shown.error || (shown.complete && shown.currentSrc && !shown.naturalWidth)) didNotCome(shown); });
  };
  previewed();
  document.addEventListener('swapped', previewed);
  document.addEventListener('error', (e) => {
    if (e.target.matches?.('.preview :is(img, video, audio), .filemark > img')) didNotCome(e.target);
  }, true);

  // ---------- a row that opens what is under it ----------
  // <a role="button" class="opens" aria-expanded="false" aria-controls="ID">: pressed, it shows or hides the element
  // with that id (the row under a row of a list: a building's floors, an account's permissions), and says which in
  // aria-expanded. A press anywhere on the row does the same, but on something of its own to press or type in. What
  // was open is open again when the page is drawn again (a Save, a sort): kept for this tab, by the page's address.
  // (Opened again as the page is read, by stack.js; here, once a list has been swapped for its newer self.)
  const opensKey = `opened:${location.pathname}`;
  const opened = () => { try { return new Set(JSON.parse(sessionStorage.getItem(opensKey) || '[]')); } catch { return new Set(); } };
  const setOpen = (id, open, kept = false) => {
    const under = $(id);
    if (!under) return;
    under.hidden = !open;
    under.toggleAttribute('data-kept', kept);           // (open again as it was: it does not arrive, as one opened by hand does)
    document.querySelectorAll(`a.opens[aria-controls="${CSS.escape(id)}"]`).forEach((control) => control.setAttribute('aria-expanded', open));
  };
  const reopen = () => opened().forEach((id) => setOpen(id, true, true));
  document.addEventListener('click', (e) => {
    const row = e.target.closest('tbody.group > tr:first-child');
    const control = e.target.closest('a.opens[aria-controls]')
      || (row && !e.target.closest('a, button, input, select, textarea, label, summary, details') && !getSelection().toString() ? row.querySelector('a.opens[aria-controls]') : null);
    if (!control) return;
    e.preventDefault();
    const id = control.getAttribute('aria-controls');
    const open = control.getAttribute('aria-expanded') !== 'true';
    setOpen(id, open);
    const all = opened();
    all[open ? 'add' : 'delete'](id);
    try { sessionStorage.setItem(opensKey, JSON.stringify([...all])); } catch { /* a private window: it is open until the page is drawn again */ }
  });
  document.addEventListener('swapped', reopen);

  // ---------- the page drawn again (the Edit switch, a Save): as it stood ----------
  // What was open stays open: the server draws open the folds the cookie "kept" names (assets.kept), and the rows of
  // lists are opened again as above. And what was in sight stays where it was in the window, though what is over it
  // may be drawn taller or shorter now (boxes to type in, for words): the row being read, or the nearest thing with an
  // id, as far down.
  const keyOf = (fold) => fold.id || fold.querySelector(':scope > summary[data-layer]')?.dataset.layer || '';
  window.redraw = () => {
    const open = [...document.querySelectorAll('details[open]:not(.menu)')].map(keyOf).filter(Boolean);
    setCookie('kept', encodeURIComponent(open.join('\n')), 20);
    const { home, row, at } = askbox?.open ? behind : spot();          // (a dialog left up, waiting, stays up until the page is drawn again)
    try { sessionStorage.setItem('redrawn', JSON.stringify({ path: location.pathname + location.search, id: home?.id || '', row, top: at ? at.getBoundingClientRect().top : 0, y: scrollY })); } catch { /* a private window */ }
    history.scrollRestoration = 'manual';
    location.reload();
  };
  setCookie('kept', '', 0);         // (it has been read)
  // (The page drawn again is put back where it was by stack.js, as it is read: see there.)
  // (Given back to the browser only once the page has loaded: set at once, the browser's own restoring, which comes
  // after the load, would put the page back at the old scrollY and undo the place found above.)
  addEventListener('load', () => setTimeout(() => { history.scrollRestoration = 'auto'; }), { once: true });

  // ---------- choices of which one is taken: the arrow keys move along them, as they do in any program ----------
  // <div role="radiogroup"><button role="radio" aria-checked="true">…</button>…</div>: the arrow keys go to the choice
  // beside (round the ends), Home and End to the first and the last, and the choice arrived at is taken.
  document.addEventListener('keydown', (e) => {
    const tab = e.target.closest?.('[role=radiogroup] [role=radio]');
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1, Home: 'first', End: 'last' }[e.key];
    if (!tab || !step) return;
    const all = [...tab.closest('[role=radiogroup]').querySelectorAll('[role=radio]')];
    const to = step === 'first' ? all[0] : step === 'last' ? all.at(-1) : all[(all.indexOf(tab) + step + all.length) % all.length];
    e.preventDefault();
    to.focus();
    to.click();
  });

  // ---------- an icon, picked from the icons there are ----------
  // <div class="icons" role="radiogroup"><input type="text" name="…-icon" value="wifi" hidden></div>: the icons a
  // type can have, to pick one from. Each is drawn once on the page, out of sight (#icons); a box of them is filled
  // when what holds it is first opened (a badge's box, the Add form), and pressing one sets the box it stands for,
  // as typing in it would: the page's Save, its Undo and the row's badge all follow.
  const tick = (group) => {
    const all = [...group.querySelectorAll('[role=radio]')];
    const picked = all.find((b) => b.dataset.icon === group.querySelector('input').value);
    all.forEach((b) => {
      b.setAttribute('aria-checked', b === picked);
      b.tabIndex = b === (picked || all[0]) ? 0 : -1;        // (with none of them picked, the keyboard still has a way in: the first)
    });
  };
  const fillIcons = (group) => {
    if (group.querySelector('[role=radio]') || !$('icons')) return;
    group.insertAdjacentHTML('beforeend', [...$('icons').children].map((drawn) => `<button type="button" role="radio" data-icon="${esc(drawn.dataset.icon)}"
      title="${esc(drawn.title)}" aria-label="${esc(drawn.title)}">${drawn.innerHTML}</button>`).join(''));
    tick(group);
  };
  document.addEventListener('toggle', (e) => { if (e.target.open || e.newState === 'open') e.target.querySelectorAll?.('.icons').forEach(fillIcons); }, true);          // (a menu opened, or a box that pops open)
  document.addEventListener('toggle', (e) => { if (e.newState === 'closed') e.target.removeAttribute?.('data-kept'); }, true);          // (a sheet kept open as it was drawn again rises as any does the next time)
  document.addEventListener('click', (e) => {
    const taken = e.target.closest('.icons > [role=radio]');
    if (!taken) return;
    const box = taken.parentElement.querySelector('input');
    box.value = taken.dataset.icon;
    tick(taken.parentElement);
    box.dispatchEvent(new Event('input', { bubbles: true }));
  });
  document.addEventListener('reset', (e) => setTimeout(() => e.target.querySelectorAll?.('.icons').forEach(tick)), true);       // (after the browser has put the boxes back)

  // ---------- rows of boxes that always end with an empty one ----------
  // <div data-more> a row for each thing there is, then one more, empty </div>: typed in (or picked into), the
  // empty one is followed by another, so that any number can be added before one Save. A row left empty is
  // nothing: the server passes over it. Undo takes the added rows away again.
  document.addEventListener('input', (e) => {
    const last = e.target.closest?.('[data-more]')?.lastElementChild;
    const boxes = (row) => (row.matches('input') ? [row] : [...row.querySelectorAll('input, textarea')]);
    if (!last?.contains(e.target) || !boxes(last).some((box) => box.value.trim())) return;
    const next = last.cloneNode(true);
    next.setAttribute('data-added', '');
    boxes(next).forEach((box) => { box.value = ''; box.defaultValue = ''; box.removeAttribute('data-changed'); });
    growAll(next);
    last.after(next);
  });
  document.addEventListener('reset', (e) => e.target.querySelectorAll?.('[data-more] > [data-added]').forEach((row) => row.remove()), true);

  // ---------- a box that grows with its words ({% grows %}, .grows) ----------
  // The words written again behind the box, which hold it to its height (core.css), are kept as what is in it: as it is
  // typed in, and as an Undo, or the browser on its way back to the page, puts other words there. One that holds a name
  // (data-one) is one line of text, however many it folds onto: a line break put into it is a space.
  const GROWS = '.grows > textarea';
  const grow = (box) => { box.parentElement.dataset.said = box.value; };
  const growAll = (within) => within.querySelectorAll?.(GROWS).forEach(grow);
  document.addEventListener('input', (e) => {
    const box = e.target;
    if (!box.matches?.(GROWS)) return;
    if (box.hasAttribute('data-one') && /[\r\n]/.test(box.value)) {
      const at = box.selectionStart;
      box.value = box.value.replace(/\r\n|[\r\n]/g, ' ');
      box.setSelectionRange(at, at);
    }
    grow(box);
  }, true);
  document.addEventListener('reset', (e) => setTimeout(() => growAll(e.target)), true);          // (after the browser has put the words back)
  addEventListener('pageshow', () => growAll(document));

  // (Lists too wide for their room become cards: stack.js, as each is read; one swapped for its newer self, the same.)
  window.UI.watchLists();
  document.addEventListener('swapped', () => window.UI.watchLists(true));

  // ---------- lists that are all on the page: a heading sorts by its column ----------
  // <th><a href="#" role="button" class="sort">Name</a></th> ({% sorter %}). A cell is sorted by data-value if it has one, else by
  // what is typed or chosen in it, else by what it says; numbers within words count as numbers. Rows that hold
  // what is under them (tbody.group) are sorted as wholes.
  // Which way it is sorted is said by aria-sort, for the eye and the ear alike.
  // Such a list that is its page's own has the Sort menu in its bar too ({% sortmenu %}, data-sorts: the list's id), as
  // the lists the server sorts have: a phone draws a list as cards, which have no headings. A choice of it (data-by) is
  // a press on the heading of that name, and the menu says the order in force after every sort, by either.
  const collate = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
  const headings = (table) => [...(table?.tHead?.querySelectorAll('th > .sort[role=button]') || [])];
  document.addEventListener('click', (e) => {
    const chosen = e.target.closest('details.menu[data-sorts] a[data-by]');
    const pressed = chosen ? headings($(chosen.closest('details').dataset.sorts)).find((heading) => heading.textContent.trim() === chosen.dataset.by) : e.target.closest('th > .sort[role=button]');
    if (chosen) e.preventDefault();
    if (!pressed) return;
    e.preventDefault();
    const th = pressed.parentElement;
    const table = th.closest('table');
    const at = [...th.parentElement.children].indexOf(th);
    const way = th.getAttribute('aria-sort') === 'ascending' ? 'descending' : 'ascending';
    const key = (row) => {
      const cell = row.cells[at];
      if (!cell) return '';
      const typed = cell.querySelector('input:not([type=hidden], [type=checkbox], [type=file]), select, textarea');
      return (cell.dataset.value ?? (typed ? (typed.tagName === 'SELECT' ? typed.selectedOptions[0]?.textContent : typed.value) : cell.textContent) ?? '').trim();
    };
    const turn = way === 'ascending' ? 1 : -1;
    const groups = [...table.tBodies].filter((body) => body.matches('.group'));
    if (groups.length) {
      groups.sort((a, b) => collate.compare(key(a.rows[0]), key(b.rows[0])) * turn);
      table.tHead.after(...groups);
    } else {
      const rows = [...table.tBodies[0].rows];
      rows.sort((a, b) => collate.compare(key(a), key(b)) * turn);
      table.tBodies[0].prepend(...rows);
    }
    [...th.parentElement.children].forEach((other) => other.removeAttribute('aria-sort'));
    th.setAttribute('aria-sort', way);
    const by = pressed.textContent.trim();
    const menu = table.id && document.querySelector(`details.menu[data-sorts="${CSS.escape(table.id)}"]`);
    if (menu) {
      menu.querySelector('[data-said]').textContent = `: ${by}`;
      menu.querySelectorAll('a[data-by]').forEach((choice) => {
        const on = choice.dataset.by === by;
        choice.querySelector('.dir')?.remove();
        if (on) choice.setAttribute('aria-current', 'true'); else choice.removeAttribute('aria-current');
        if (on) choice.append(Object.assign(document.createElement('span'), { className: 'dir', ariaHidden: 'true', textContent: way === 'descending' ? '↓' : '↑' }));
      });
    }
    announce(`Sorted by ${by}, ${way}.`);
  });

  // ---------- lists the server narrows and sorts: applied in place ----------
  // form[data-live] holds what is being looked at. A link marked data-set="name=value" sets one of its boxes (and
  // empties those it names in data-clears="other ...": two filters that cannot both be in force); typing in its
  // search box applies as it is typed, and so does typing in a box of it that stands elsewhere on the page (form=:
  // the find box of a list of thousands, which the server narrows). A link marked data-go leads to another place of
  // the page (another address: Downloads' folders): its boxes are set as its address says, and it is fetched in the
  // same way. The page is fetched again and every part marked data-swap is swapped for its newer self (matched by
  // id), and the address follows, so a reload or a shared link shows the same thing. Another place gone to is a step of
  // its own in the browser's history, which Back and Forward go back to and on again, in place, the stack moving as it
  // does; what is looked at in one place (a filter, the order, a search, more rows) changes the step it is on.
  // Without this script the links and the form still work: they are ordinary links and an ordinary form.
  const live = document.querySelector('form[data-live]');
  if (live) {
    let timer;
    let latest = 0;
    const parts = () => [...document.querySelectorAll('[data-swap]')];
    // The row a reader is at in the page's list: the first that shows under the bar, and where its head stands in the
    // window. (More of the same list asked for, Show more: that row is put back where it stood, whatever the list comes
    // back as. A column that came in with the new rows makes every row above it taller, or cards of them all: by the
    // page's own place the reader would be dozens of rows from where they were.)
    const listed = () => [...(document.querySelector('[data-swap] .tablewrap > table')?.tBodies || [])].flatMap((body) => [...body.rows]).filter((row) => !row.hidden && !row.matches('.under, .part'));
    const readingAt = () => {
      const rows = listed();
      const index = window.UI.rowAt(rows, document.querySelector('.topbar')?.getBoundingClientRect().bottom || 0);
      return index < 0 ? null : { index, top: rows[index].getBoundingClientRect().top };
    };
    const but = (query, name) => [...new URLSearchParams(query)].filter(([box, value]) => value && box !== name).map((pair) => pair.join('=')).sort().join('&');          // (what an address asks for, but for this: in whatever order it says it)
    // A list a while coming dims (core.css: .loading), and comes back as it arrives. It is dimmed only once that while
    // has passed (the wait is this one, not core.css's): one back sooner is not touched, and the browser does not set
    // it apart to fade it, painting all of it again, for nothing. Once set apart it stays so until the stack has
    // moved: let go of sooner, all of it would be painted again in the middle of the movement.
    let dimming = 0;
    let settling = 0;
    const dim = (on) => {
      if (on) clearTimeout(settling);           // (set apart again before the last one was let go of: it stays so)
      parts().forEach((part) => {
        if (on) Object.assign(part.style, { willChange: 'opacity', transitionDelay: '0s' });
        part.classList.toggle('loading', on);
      });
    };
    // said: whether a failure is worth saying (something was pressed), or not (typing goes on). path: another place's
    // (data-go). was: how the boxes stood (stood) before they were set for what is asked, put back if that cannot be
    // had. popped: a step of the history gone back or on to (Back, Forward), which the address says already. level: a
    // filter that is a level of its own, with a line back up (data-step: Downloads' tags), a step of the history as
    // another place is.
    const asking = () => new URLSearchParams([...new FormData(live)].filter(([, v]) => v)).toString();
    const stood = () => [...live.elements].filter((box) => box.name).map((box) => [box, box.value]);
    let step = history.state?.step ?? 0;            // (which step of this page's own in the history this is)
    if (history.state?.step == null) history.replaceState({ ...history.state, step }, '');
    const apply = async (said, path = location.pathname, was = null, popped = false, level = false) => {
      const asked = asking();
      const url = path + (asked ? `?${asked}` : '');
      const moving = !popped && (path !== location.pathname || level);          // (another place: a step of its own)
      const mine = ++latest;
      let out = false;                          // (sent to the login page instead)
      clearTimeout(dimming);
      dimming = setTimeout(() => dim(true), window.UI.ms('--t-2'));
      try {
        const res = await fetch(url);
        const page = new DOMParser().parseFromString(await res.text(), 'text/html');
        if (mine !== latest) return;
        if (!res.ok || !page.querySelector('[data-swap]')) { out = res.redirected; throw new Error(res.status); }
        // (What can be changed there differs from what can be here, a collection of Downloads one may only look at:
        // that page is gone to in full, so that the Edit switch, the page's form and all are its own.)
        const frame = (doc) => [Boolean(doc.querySelector('form[data-track]')), doc.querySelector('.editctl')?.matches('.idle') ?? '', doc.body.classList.contains('editing')].join();
        if (frame(page) !== frame(document)) {            // (its stack moved from this one's, as a choice of it leading there would; a step gone back to, drawn whole there)
          if (popped) location.reload(); else if (!document.querySelector('form.dirty')) { keepStack(url); location.href = url; }
          return;
        }
        clearTimeout(dimming);            // (back before it would have dimmed, it is not dimmed now by the wait for its pictures either)
        // (The new pictures are decoded before they are put in, for a moment at most: none comes in blank.)
        const MOMENT = 150;
        const pictures = [...new Set([...page.querySelectorAll('[data-swap] img[src]')].map((img) => img.src))].filter((src) => ![...document.images].some((img) => img.src === src)).slice(0, 40);
        if (pictures.length) await Promise.race([Promise.allSettled(pictures.map((src) => Object.assign(new Image(), { src }).decode())), new Promise((done) => setTimeout(done, MOMENT))]);
        if (mine !== latest) return;
        if (document.querySelector('form.dirty')) {          // something was typed while the list was on its way: it stays as it is,
          // but for the find box of a long level, typed in (the server finds among more than a hundred): what it finds
          // is put in under it, and nothing else on the page is touched, so that what was changed and not saved stays.
          const box = document.activeElement;
          const found = box?.matches?.('.pickfind[form]') && box.id && asking() === asked && page.getElementById(box.id);
          if (found) {
            [...box.parentElement.children].forEach((child) => { if (child !== box) child.remove(); });
            box.parentElement.append(...[...found.parentElement.children].filter((child) => child !== found).map((child) => document.adoptNode(child)));
            history.replaceState({ ...history.state, step }, '', url);
          }
          return;
        }
        if (asking() !== asked) return;                          // (typed on in a find box meanwhile: what it says now is on its way)
        // Where the keyboard was, to put it back on the same thing once that has been drawn again: found by what
        // it sets (data-set) or its id, else by its place among what can be pressed in its part.
        const on = document.activeElement;
        const within = on?.closest?.('[data-swap]');
        const place = within && { part: within.id, set: on.dataset.set, layer: on.dataset.layer, id: on.id, at: [...within.querySelectorAll(FOCUSABLE)].indexOf(on) };
        // (A phone's sheet that was open, a choice in it pressed, is open again, as it stood: one tap does not shut it. So
        // is a long level unfolded under the same heading, its find box typed in: it is drawn again with what that finds.)
        const sheet = document.querySelector('.sheet[popover]:popover-open')?.id;
        const unfolded = new Set([...document.querySelectorAll('[data-swap] details.folds[open] > summary[data-layer]')].map((head) => head.dataset.layer));
        // (The panel's stack moves as the map's does, a level down or back up: stack.js, restack. What came is moved in
        // from the page fetched, not written out and read in again; its names are fitted, and the keyboard put back,
        // once all of it is in: the page is laid out once, for all of it.)
        const swapping = parts().map((part) => [part, page.getElementById(part.id)]).filter(([, newer]) => newer);
        const more = !moving && !popped && but(location.search, 'rows') === but(asked, 'rows') && new URLSearchParams(location.search).get('rows') !== new URLSearchParams(asked).get('rows');
        const at = more && readingAt();
        const left = !moving && !popped && !new URLSearchParams(asked).get('file') && new URLSearchParams(location.search).get('file');
        window.UI.restack(swapping.map(([part]) => part), () => {
          swapping.forEach(([part, newer]) => part.replaceChildren(...document.adoptNode(newer).childNodes));
          swapping.forEach(([part]) => part.querySelectorAll('details.folds > summary[data-layer]').forEach((head) => {
            if (unfolded.has(head.dataset.layer)) Object.assign(head.parentElement, { open: true }).toggleAttribute('data-kept', true);
          }));
          swapping.forEach(([part]) => part.querySelectorAll(NAMES).forEach((name) => fitName(name)));
          if (sheet && $(sheet) && !$(sheet).matches(':popover-open')) { $(sheet).toggleAttribute('data-kept', true); $(sheet).showPopover(); }
          if (!place) return;
          const part = $(place.part);
          // (A choice pressed in the panel's stack is its heading now: the keyboard goes there, not to whatever took its place.)
          const again = (place.set && [...part.querySelectorAll('[data-set]')].find((a) => a.dataset.set === place.set))
            || (place.layer && [...part.querySelectorAll('.head[data-layer]')].find((head) => head.dataset.layer === place.layer))
            || (place.id && $(place.id)) || part.querySelectorAll(FOCUSABLE)[place.at] || part.querySelector(FOCUSABLE);
          if (again && !again.matches(FOCUSABLE)) again.tabIndex = -1;           // (a heading is not pressed, but can hold the keyboard)
          again?.focus({ preventScroll: true });
          if (again?.matches('input[type=search]')) again.setSelectionRange(again.value.length, again.value.length);       // (a find box typed in: on at the end of what it says)
        });
        document.title = page.title;
        if (moving || popped) document.querySelectorAll('.stage > .notice[role]').forEach((said) => said.remove());          // (what the last save said was of the place left: it goes with it, as it does with a page)
        if (moving) {
          history.scrollRestoration = 'manual';        // (Back puts the stack back by moving it, not by scrolling to where the page stood)
          history.pushState({ step: ++step }, '', url);
        } else history.replaceState({ ...history.state, step }, '', url);
        announce([live.elements.file?.value, document.querySelector('.listbar .count')?.textContent.replace(/\s+/g, ' ').trim()].filter(Boolean).join(', '));
        document.dispatchEvent(new Event('swapped'));            // a form around the list starts again from what is now shown
        if (at) {
          window.UI.fitLists();            // (its form now, before the row is looked for: cards, if its table has become too wide for its room)
          const row = listed()[at.index];
          if (row) window.scrollBy({ top: row.getBoundingClientRect().top - at.top, behavior: 'instant' });
        }
        if (left) {                      // (back up from a file open in Downloads: the list stands where that file is in it, as it was left)
          window.UI.fitLists();
          const it = [...document.querySelectorAll('#results [data-row] a[href*="file="]')].find((a) => new URL(a.href).searchParams.get('file') === left)?.closest('[data-row]');
          const { top, bottom } = it?.getBoundingClientRect() || { top: innerHeight, bottom: 0 };
          if (top > innerHeight || bottom > innerHeight && top > 0) it?.scrollIntoView({ block: 'center', behavior: 'instant' });
        }
      } catch {                                    // what is shown stays (a step gone back to, which could not be had in place: drawn whole)
        if (popped && mine === latest) { location.reload(); return; }
        if (was && mine === latest) was.forEach(([box, value]) => { box.value = value; });
        if (said && mine === latest) window.tell?.(out ? 'You have been logged out. Reload the page to log in again.' : 'The list could not be loaded. Check the connection, then try again.', 'Could not load');
      } finally {
        if (mine === latest) {
          clearTimeout(dimming);
          dim(false);
          clearTimeout(settling);
          settling = setTimeout(() => parts().forEach((part) => ['will-change', 'transition-delay'].forEach((name) => part.style.removeProperty(name))), window.UI.ms('--t-3') * 2);
          if (held && asking() === asked) holding = setTimeout(letGo, window.UI.ms('--t-typing'));         // (the answer to what the boxes say now: the list its own height again, once the typing has rested as long again)
        }
      }
    };
    // Typed into its search box: asked again a moment after the last letter (--t-typing), and a list that could not be
    // loaded is not said at each one. Meanwhile the list keeps the height it had as the typing began: answered a few
    // letters at a time, it would step shorter and taller under the reader's eyes, and whatever is under it with it.
    let held = null;
    let holding = 0;
    const letGo = () => { held?.style.removeProperty('min-block-size'); held = null; };
    const typed = () => {
      clearTimeout(timer);
      clearTimeout(holding);
      const list = document.getElementById('results');
      if (!held && list) { held = list; list.style.minBlockSize = `${list.getBoundingClientRect().height}px`; }
      timer = setTimeout(() => apply(false), window.UI.ms('--t-typing'));
    };
    live.addEventListener('input', typed);
    document.addEventListener('input', (e) => { if (e.target.form === live && !live.contains(e.target)) typed(); });
    live.addEventListener('submit', (e) => { e.preventDefault(); clearTimeout(timer); apply(true); });
    document.addEventListener('click', (e) => {
      const a = e.target.closest('a[data-set]');
      if (!a || document.querySelector('form.dirty') || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;       // with changes unsaved the link is followed as a link, and the bar asks first
      const [name, value] = [a.dataset.set.split('=')[0], a.dataset.set.slice(a.dataset.set.indexOf('=') + 1)];
      if (!live.elements[name]) return;
      e.preventDefault();
      const was = stood();
      live.elements[name].value = live.elements[name].value === value && !('keep' in a.dataset) ? '' : value;      // a second press lets go, unless it is a switch
      for (const other of (a.dataset.clears || '').split(' ')) if (live.elements[other]) live.elements[other].value = '';
      apply(true, location.pathname, was, false, 'step' in a.dataset);
    });
    document.addEventListener('click', (e) => {
      const a = e.target.closest('a[data-go]');
      if (!a || e.defaultPrevented || document.querySelector('form.dirty') || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
      const to = new URL(a.href, location.href);
      if (to.origin !== location.origin) return;
      e.preventDefault();
      const was = stood();
      was.forEach(([box]) => { box.value = to.searchParams.get(box.name) || ''; });
      apply(true, to.pathname, was);
    });
    // The file before or after the one open in Downloads (.steps), by the arrow keys too, where nothing that has a use of its
    // own for them has the keyboard: a box, a player, an open menu, a sheet that scrolls.
    document.addEventListener('keydown', (e) => {
      const way = { ArrowLeft: 'prev', ArrowRight: 'next' }[e.key];
      if (!way || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.target.closest?.('input, select, textarea, video, audio, dialog, [popover], details.menu[open], .preview [tabindex]')) return;
      document.querySelector(`.steps > a[rel=${way}][href]`)?.click();
    });
    // Back and Forward, to a step of this page's own: what it showed, in place. With changes not saved, the step is
    // taken back again first, and the question asked that leaving by a link asks: saved or let go of, it is gone to.
    let returning = null;
    window.addEventListener('popstate', (e) => {
      const to = e.state?.step;
      if (to == null) return;                       // (not a step of this page's making)
      if (returning !== null) {                     // (back where it stood: now asked)
        const going = returning;
        returning = null;
        step = to;
        window.askToLeave?.(() => history.go(going - step), true);
        return;
      }
      if (document.querySelector('form.dirty')) { returning = to; history.go(step - to); return; }
      step = to;
      const asked = new URLSearchParams(location.search);
      [...live.elements].filter((box) => box.name).forEach((box) => { box.value = asked.get(box.name) || ''; });
      apply(true, location.pathname, null, true);
    });
  }

  // ---------- the stack, from one page to the next ----------
  // A choice of the panel's stack that leads to another page (a Settings section, a line back up from a model's page),
  // or a link in a list that leads a level down from it (data-down: to a model, to a person), moves the stack as a
  // choice made in place does: what the stack was is kept for this tab as the page is left, and the page it leads to
  // moves its own stack from that before any of it is painted (stack.js). A page come to any other way is simply there.
  const stackOf = () => document.querySelector('.side .panel');          // (the whole panel: what stays put in it is known again on the next page)
  function keepStack(href) {
    const to = new URL(href, location.href);
    if (to.origin !== location.origin || to.pathname + to.search === location.pathname + location.search || !stackOf()) return;
    try { sessionStorage.setItem('stacked', JSON.stringify({ to: to.pathname + to.search, at: Date.now(), ...window.UI.restack.look(stackOf(), true) })); } catch { /* a private window keeps nothing */ }
  }
  window.addEventListener('click', (e) => {            // (on the window: after the page's own scripts, which may have answered it in place)
    const a = e.target.closest?.('a[href]');
    if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || a.target || a.hasAttribute('download') || !a.closest('.side .levels, [data-down]')) return;
    keepStack(a.href);
  });

  // ---------- copying ----------
  // A button marked data-copy puts what it carries on the clipboard (a file's SHA-256; with data-link, a file's address
  // whole, to paste in an email) and says so (data-said, or "Copied."). Where the browser keeps the clipboard from pages
  // (plain http, other than on this machine), the text is copied the way such a page still may, from a box made for the
  // moment, and failing that it is shown, to copy by hand. data-share: Share, in My files, which makes the file public
  // as its link is copied (the link first, while the press still lets a page copy: what the server says comes after).
  // What a copied link does is said where it was pressed, in a note that goes by itself (copiedNote), not under the bar.
  let noteGoes = 0;
  const copiedNote = (button, text) => {
    document.querySelector('.copiednote')?.remove();
    clearTimeout(noteGoes);
    const note = Object.assign(document.createElement('div'), { className: 'copiednote', textContent: text });
    note.setAttribute('aria-hidden', 'true');          // (said aloud once already: announce)
    document.body.append(note);
    const at = button.getBoundingClientRect(), gap = 6;
    const left = Math.max(gap, Math.min(at.right - note.offsetWidth, innerWidth - note.offsetWidth - gap));
    const below = at.bottom + gap + note.offsetHeight <= innerHeight;
    note.style.left = `${Math.max(gap, left)}px`;
    note.style.top = `${below ? at.bottom + gap : Math.max(gap, at.top - gap - note.offsetHeight)}px`;
    const gone = () => note.remove();
    noteGoes = setTimeout(() => { note.classList.add('going'); setTimeout(gone, window.UI.ms('--t-3')); }, window.UI.ms('--t-done') * 2);          // (two sentences to read: twice as long as the button's own tick)
    addEventListener('scroll', gone, { once: true, capture: true });          // (it stands by the button: gone once the page moves under it)
  };
  const byHand = (text) => {
    const box = Object.assign(document.createElement('textarea'), { value: text, readOnly: true, className: 'copybox' });
    document.body.append(box);
    box.select();
    let done = false;
    try { done = document.execCommand('copy'); } catch { /* not even so */ }
    box.remove();
    return done;
  };
  document.addEventListener('click', async (e) => {
    const button = e.target.closest('button[data-copy]');
    if (!button) return;
    if (button.closest('summary')) e.preventDefault();          // (a heading's own link: copied, not the level unfolded under it)
    const link = 'link' in button.dataset;
    const text = link ? new URL(button.dataset.copy, location.origin).href : button.dataset.copy;
    let copied = !navigator.clipboard && byHand(text);
    if (!copied && navigator.clipboard) {
      try { await navigator.clipboard.writeText(text); copied = true; } catch { copied = byHand(text); }
    }
    let said = button.dataset.said || 'Copied.';
    if (button.dataset.share) {
      const res = await fetch(button.dataset.share, { method: 'POST', body: new URLSearchParams({ csrfmiddlewaretoken: csrf() }), headers: { 'X-Requested-With': 'fetch' } })
        .then((r) => r.json()).catch(() => null);
      if (!res?.ok) { window.tell?.(res?.message || 'The server did not respond. Nothing was changed.', 'Not shared'); return; }
      said = res.said;
    }
    if (!copied) { window.tell?.(text, button.dataset.ask || (link ? 'Copy this link' : 'Copy this checksum')); return; }        // (the clipboard kept from the page: the text, said to be copied by hand)
    button.classList.add('done');
    announce(said);
    if (link) copiedNote(button, said);          // (what the link does, said by the button for a moment)
    setTimeout(() => { button.classList.remove('done'); if (button.dataset.share) window.redraw?.(); }, window.UI.ms('--t-done'));       // (shared: drawn again, public, its Share now Copy link)
  });

  // ---------- a permissions window (Settings → Users & permissions, a person's Login card) ----------
  // The same for every login and every preset (permissions.py, _perms.html). A login's says which role it has:
  // choosing Admin or a preset shows that set of permissions, and changing any permission makes the login Custom (its
  // own), starting from what was shown, but for an admin's My files, its own switch. A preset's has Reset to default
  // instead, which puts back what it starts as.
  // "Every type" stands over the device types: ticked, every one is; one unticked, it is not. Nothing is locked:
  // what is shown is what is saved, with the page's one Save.
  const fillPerms = (scope, values) => {
    scope.querySelectorAll('[data-perm]').forEach((c) => {
      const field = c.dataset.perm;
      if (field === 'types') c.checked = values.all_types || values.types.includes(Number(c.value));
      else if (c.type === 'radio') c.checked = String(values[field]) === c.value;
      else if (c.type === 'number') c.value = values[field] ?? '';          // (a size in GB: empty is no limit)
      else c.checked = Boolean(values[field]);
    });
  };
  // What a window shows of what applies. A login's sizes, shown but for Admin and Guest (permissions.window).
  const uploads = (scope) => {
    // (an admin's sizes are the Admin upload limits; a login given the Guest preset adds no files)
    const none = Boolean(scope.querySelector('[data-role][value=admin]:checked, [data-role][value=guest]:checked'));
    scope.querySelectorAll('[data-uploads]').forEach((row) => { row.hidden = none; });
    // (and a permission that does nothing without another, Exports without a list: shown once one of them is given)
    scope.querySelectorAll('[data-needs]').forEach((row) => { row.hidden = !row.dataset.needs.split(' ').some((part) => scope.querySelector(`[data-perm=${part}]:checked:not([value=""])`)); });
  };
  const touched = (scope) => scope.closest('form')?.dispatchEvent(new Event('change', { bubbles: true }));       // (the page knows it has something to save)
  document.addEventListener('change', (e) => {
    const c = e.target, scope = c.closest?.('[data-perms]');
    if (!scope || !c.matches('[data-role], [data-perm]')) return;
    if (c.matches('[data-role]')) {
      if (c.value !== 'custom') fillPerms(scope, JSON.parse(c.dataset.values));
    } else {
      const own = scope.querySelector('[data-role][value=custom]');
      const switched = c.dataset.perm === 'own_files' && scope.querySelector('[data-role][value=admin]')?.checked;      // (an admin's My files is its own switch: it stays an admin)
      if (own && !own.checked && !switched) own.checked = true;
      if (c.dataset.perm === 'all_types' && c.checked) scope.querySelectorAll('[data-perm=types]').forEach((t) => { t.checked = true; });
      if (c.dataset.perm === 'types' && !c.checked) { const every = scope.querySelector('[data-perm=all_types]'); if (every) every.checked = false; }
    }
    // (The fold the window is in says which role it now is: a permission changed has made it the login's own.)
    const said = scope.closest('details')?.querySelector(':scope > summary [data-role-said]');
    const role = scope.querySelector('[data-role]:checked')?.closest('label')?.textContent.trim();
    if (said && role) said.textContent = `Permissions · ${role}`;
    uploads(scope);
    touched(scope);
  });
  document.addEventListener('click', (e) => {
    const reset = e.target.closest('[data-perms] button[data-reset]');
    if (!reset) return;
    fillPerms(reset.closest('[data-perms]'), JSON.parse(reset.dataset.reset));
    uploads(reset.closest('[data-perms]'));
    touched(reset);
  });

  // A form that does something once (data-once: an import confirmed) is sent once: a second press while the first is on
  // its way sends nothing. Brought back by the browser's Back, it can be sent again.
  document.addEventListener('submit', (e) => {
    if (!e.target.matches?.('form[data-once]')) return;
    if (e.target.dataset.sent) e.preventDefault(); else e.target.dataset.sent = '1';
  });
  addEventListener('pageshow', () => document.querySelectorAll('form[data-once][data-sent]').forEach((form) => delete form.dataset.sent));

  // A form that does something at once and has something to say back (data-answer: a password reset for someone)
  // is sent from where it stands, and what comes back is said in the app's dialog: never written into the page.
  document.addEventListener('submit', async (e) => {
    const form = e.target;
    if (!form.matches?.('form[data-answer]')) return;
    e.preventDefault();
    const answer = await fetch(form.action, { method: 'POST', body: new FormData(form, e.submitter), headers: { 'X-Requested-With': 'fetch' } })
      .then((res) => res.json()).catch(() => null);
    await window.ask?.(answer?.message || 'The server did not respond. Check the connection and that the server is running.', { title: answer?.ok ? answer.title : 'Something went wrong', cancel: '' });
    if (answer?.ok && !document.querySelector('form.dirty')) window.redraw();          // (the card then says how the login stands now)
  });

  // ---------- editing: one set of controls, in the bar, for every page ----------
  // The pencil switches editing on and off, and is remembered. While it is on, Undo and Save stand beside it
  // (they slide out from it: the switch itself stays where it is) and act on whatever is being changed: the
  // page's form, or the thing open beside the map. They wake up only when there is something to undo or save.
  const edit = $('editmode');
  const save = $('savebtn');
  const undo = $('undobtn');
  const note = $('editnote');
  const changing = () => document.querySelector('form.dirty');
  const say = (text, bad, quiet) => {           // (quiet: shown, not said aloud: how far an upload has got, as it changes)
    if (!note) return;
    note.textContent = text;
    note.classList.toggle('bad', Boolean(bad));
    note.hidden = !text;
    if (text && !quiet) announce(text);
  };
  window.sayNotSaved = (why) => say(`Not saved. ${why}`, true);           // (a box the browser finds wrong, before anything is sent)
  if (edit) {
    const update = () => {
      const dirty = Boolean(changing());
      const step = window.mapUndo?.can() || '';         // on the map: the last thing changed there or in its panel, one at a time
      save.disabled = !dirty || Boolean(document.querySelector('form[data-saving]'));         // (not while a save is on its way)
      undo.disabled = (!dirty && !step) || Boolean(document.querySelector('form[data-saving]'));       // (nor while a save is on its way: what it would put back is being saved)
      save.title = dirty ? `Save changes (${/Mac|iPhone|iPad/.test(navigator.platform) ? '⌘S' : 'Ctrl+S'})` : save.classList.contains('done') ? 'Saved' : 'No changes to save';
      undo.title = step ? `Undo ${step}` : dirty ? 'Undo all changes since the last save' : 'Nothing to undo';
    };
    // They follow whatever is done on the page, and whatever is said of it ("tracked"): by a page's form, when it
    // has looked again at whether it was changed or has begun or ended a save, and by the map, when what there is
    // to save or to take back has changed there (something dragged, a step taken back, another thing opened).
    ['input', 'change', 'reset', 'submit', 'click', 'keyup'].forEach((kind) => document.addEventListener(kind, () => setTimeout(update), true));
    document.addEventListener('tracked', update);
    // Leaving with changes unsaved: ask, in our own words, whether to save them, drop them or stay.
    // (Closing the tab or reloading still gets the browser's own plain question.)
    const ask = $('leaveask');
    let leaving = null;                       // what to do once the question is answered, and whether everything is being left
    const leave = (go, all = true) => {
      window.afterSave = null;                // (whatever an earlier answer was waiting to go on to is no longer where anyone is going)
      if (!changing()) { go(); return; }
      leaving = { go, all };
      ask.showModal();
    };
    // The map asks the same question when going from one thing to another: then it is about what is typed into
    // its panel, and what was changed on the map itself stays, waiting for Save (unless the whole floor is left).
    window.askToLeave = (go, all = false) => leave(go, all);
    ask.addEventListener('click', (e) => {
      const what = e.target.closest('[data-do]')?.dataset.do;
      if (!what) return;
      ask.close();
      const { go, all } = leaving || {};
      leaving = null;
      if (what === 'stay' || !go) return;
      const form = changing();
      if (what === 'discard') {
        if (all) {                             // everything not saved is let go of (the map puts back what was changed on it)
          document.querySelectorAll('form.dirty').forEach((f) => f.classList.remove('dirty'));
          document.dispatchEvent(new Event('discarded'));
        } else {                               // the one form (the map's panel): what was typed there goes, and its boxes say again what is saved
          form?.classList.remove('dirty');
          if (form?.querySelector('.undo')) form.querySelector('.undo').click(); else form?.reset();
        }
        go();
        return;
      }
      // Save, then go on once the save has gone through; if it is refused, stay and let the reason show. Whatever
      // saves the form takes it from here (window.afterSave): a page's own save, further down, or the map's.
      if (!form) { go(); return; }
      if (!form.reportValidity()) return;      // (a box the browser will not send as it stands: it says which, and nothing is left waiting to go on)
      window.afterSave = go;
      form.requestSubmit();
    });
    ask.addEventListener('close', () => { if (leaving) leaving = null; });
    document.addEventListener('click', (e) => {
      const a = e.target.closest('a[href]');
      if (!a || !changing() || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || a.target) return;
      const url = new URL(a.href, location.href);
      if (url.origin !== location.origin || (url.pathname === location.pathname && url.search === location.search)) return;       // a jump within the page
      // A file to save, not somewhere to go. (The browser is told, or it would ask about leaving itself.)
      if (url.searchParams.has('export') || url.searchParams.get('as') === 'save') { a.setAttribute('download', ''); return; }
      e.preventDefault();
      leave(() => { location.href = a.href; });
    });
    edit.addEventListener('click', (e) => {             // switching editing on or off counts as leaving what is being changed (an Add form typed into, Edit off)
      if (!changing()) return;
      const on = edit.checked;                          // (checked is already the new state)
      e.preventDefault();
      leave(() => { edit.checked = on; edit.dispatchEvent(new Event('change')); });
    });
    let pointed = false;                      // (whether the switch was last pressed with a pointer or a finger, rather than a key)
    edit.closest('label').addEventListener('pointerdown', () => { pointed = true; });
    edit.addEventListener('keydown', () => { pointed = false; });
    edit.addEventListener('change', () => {
      setCookie('editing', edit.checked ? 1 : 0, 31536000);
      say('');
      if ($('map')) {                          // the map follows on the spot, Undo and Save sliding out or back in at once; other pages are drawn again
        document.querySelector('.topbar').classList.toggle('out', edit.checked);
        window.UI.slide?.(edit.checked);
        return;
      }
      try { sessionStorage.setItem('switched', pointed ? 'pointer' : 'key'); } catch { /* a private window */ }
      setCookie('switched', 1, 5);        // (the page that comes is told, and Undo and Save slide out on it, or back in, as they do on the map)
      window.redraw();
    });
    setCookie('switched', '', 0);         // (it has been told)
    // (Drawn again because the switch was pressed: the keyboard goes back to the switch, not to the top of the page.
    // Ringed only where a key pressed it: a press of the pointer drew no ring before the page was drawn again either.)
    try {
      const how = sessionStorage.getItem('switched');
      if (how) { sessionStorage.removeItem('switched'); edit.focus({ preventScroll: true, focusVisible: how === 'key' }); }
    } catch { /* a private window */ }
    save.addEventListener('click', () => changing()?.requestSubmit());
    // Something has been saved without the page being drawn again (the map's Save): the button shows a tick for a moment.
    let ticking;
    document.addEventListener('savednow', () => {
      save.classList.add('done');
      announce('Saved.');
      clearTimeout(ticking);
      ticking = setTimeout(() => { save.classList.remove('done'); update(); }, window.UI.ms('--t-done'));
      update();
    });
    undo.addEventListener('click', async () => {
      if (window.mapUndo?.can()) { window.mapUndo.run(); return; }       // the map: one change at a time, newest first
      const form = changing();
      if (!form) return;
      const count = changed(form);                      // one thing typed is simply let go of; a page of work is asked about
      if (count > 1 && !await window.ask(`${count} changes have not been saved. Undo discards all of them.`, { title: 'Undo all changes?', ok: 'Undo all', danger: true })) return;
      if (form.matches('[data-track]') || !form.querySelector('.undo')) form.reset(); else form.querySelector('.undo').click();
      say('');
    });
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && (edit.checked || changing())) { e.preventDefault(); if (!e.repeat) changing()?.requestSubmit(); }       // (Edit off: an Add form typed into)
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z' && edit.checked && !e.target.closest('input, textarea, select') && window.mapUndo?.can()) {
        e.preventDefault(); window.mapUndo.run();
      }
    });
    // Pages say what happened to a save here ("Not saved: ..."); typing again clears it.
    document.addEventListener('editnote', (e) => say(e.detail.text, e.detail.bad, e.detail.quiet));
    // What the last save said stands at the top of the page's stage (a notice with a role: _messages.html). Where that
    // is out of sight (the page put back where it stood, far down a list; on a phone, the stage under the panel, below
    // the foot of the window; the map, which has no place for it) it is said under the bar too, where a refused save
    // is said, until something is pressed or typed or a while has passed.
    const news = [...document.querySelectorAll('.stage > .notice[role]')];
    if (news.length) {
      addEventListener('load', () => requestAnimationFrame(() => {
        const edge = document.querySelector('.topbar').getBoundingClientRect().bottom;
        const unseen = news.filter((n) => { const at = n.getBoundingClientRect(); return n.hidden || at.top + at.height / 2 < edge || at.top + at.height / 2 > innerHeight; });
        if (!unseen.length || note.textContent) return;
        const text = unseen.map((n) => n.textContent.trim()).join(' ');
        const gone = () => {
          if (note.textContent === text) say('');
          ['pointerdown', 'keydown'].forEach((kind) => removeEventListener(kind, gone, true));
        };
        say(text, unseen.some((n) => n.matches('.bad')));
        ['pointerdown', 'keydown'].forEach((kind) => addEventListener(kind, gone, true));
        setTimeout(gone, window.UI.ms('--t-said'));
      }), { once: true });
    }
    document.addEventListener('click', (e) => {           // a read-only page's "Turn on Edit"
      if (e.target.closest('[data-edit-on]') && !edit.checked) { pointed = e.detail > 0; edit.click(); }        // (a click of the pointer says how many presses it was; a key, none)
    });
    update();
  }

  // ---------- pages that can be changed ----------
  // form[data-track] is watched, and marked "dirty" while it differs from how it started. The bar's Save and Undo
  // act on it; a failed save says why there and keeps what was typed.
  document.querySelectorAll('form[data-track]').forEach((form) => {
    const tell = (text, bad, quiet) => document.dispatchEvent(new CustomEvent('editnote', { detail: { text, bad, quiet } }));
    // What the form holds, as text, to compare with how it started. Chosen files count by name. It is the same
    // whatever order the rows of a list stand in (a list sorted on the page has not been changed); a box that
    // differs from how the page drew it counts too, which is what tells two rows that have traded what they held.
    const picture = () => [...new FormData(form).entries()].map(([k, v]) => JSON.stringify([k, v instanceof File ? v.name : v])).sort().join();
    let start = picture();
    // What has been changed is marked where it stands (data-changed): the box takes the highlight color, and so does
    // the edge of the row it is in, and of any row that row is under (a floor's building).
    const mark = () => {
      const rows = new Set();
      [...form.elements].forEach((c) => {
        if (!c.name || c.type === 'hidden') return;
        const changed = !asDrawn(c);
        c.toggleAttribute('data-changed', changed);
        if (changed) for (let row = c.closest('[data-row]'); row; row = row.parentElement?.closest('[data-row]')) rows.add(row);
      });
      form.querySelectorAll('[data-row][data-changed]').forEach((row) => { if (!rows.has(row)) row.removeAttribute('data-changed'); });
      rows.forEach((row) => row.setAttribute('data-changed', ''));
    };
    // (A box that differs is looked for first, and the looking stops at the first found: while something is being
    // typed that is all there is to do, and a list of thousands of boxes stays quick under the fingers.)
    const differs = () => [...form.elements].some((c) => c.name && c.type !== 'hidden' && !asDrawn(c)) || picture() !== start;
    const told = () => document.dispatchEvent(new Event('tracked'));          // the bar's Save and Undo follow this
    const show = () => { form.classList.toggle('dirty', differs()); mark(); told(); };
    document.addEventListener('swapped', () => { start = picture(); show(); });   // the list inside was sorted or narrowed: that is the new starting point
    // A type's badge shows what is picked for it before any Save: the color and the icon chosen in the box it
    // opens (each icon is drawn once, out of sight, in #icons).
    const badge = (scope) => {
      const mark = scope.querySelector('[data-badge]');
      const color = scope.querySelector('input[type=color]');
      const icon = scope.querySelector('[name$="-icon"]');
      const drawn = icon && document.querySelector(`#icons [data-icon="${CSS.escape(icon.value)}"]`);
      if (mark && color) mark.style.setProperty('--tint', color.value);
      if (mark && drawn) mark.innerHTML = drawn.innerHTML;
    };
    const badges = () => form.querySelectorAll('[data-row], .pop').forEach(badge);
    form.addEventListener('input', (e) => { tell(''); show(); const scope = e.target.closest('[data-row]') || e.target.closest('.pop'); if (scope) badge(scope); });
    form.addEventListener('change', () => { tell(''); show(); });
    // A box that belongs to the form but stands outside it (form="…": the update address, in its own card) is watched the same.
    for (const kind of ['input', 'change']) document.addEventListener(kind, (e) => { if (e.target.form === form && !form.contains(e.target)) { tell(''); show(); } });
    form.addEventListener('reset', () => setTimeout(() => { tell(''); show(); badges(); }));       // after the browser has put things back

    // A list is one form, but a Save sends only what was changed in it. Its rows are marked data-row: of a row
    // that was not touched nothing is sent, and of one that was, only the boxes that differ from how the page drew
    // them. The server changes only what it is sent, so a list of thousands saves as quickly as a list of ten, and
    // a page that has been open a while does not put back what someone else has changed since in a box next door.
    const toSend = (submitter) => {
      // name -> every box of that name stands in a row and is as it was drawn. (A box outside any row is always sent,
      // and every other box of its name with it.)
      const same = new Map();
      [...form.elements].filter((c) => c.name && c.matches('input, select, textarea'))
        .forEach((c) => same.set(c.name, (same.get(c.name) ?? true) && Boolean(c.closest('[data-row]')) && asDrawn(c)));
      const data = new FormData();
      for (const [name, value] of new FormData(form, submitter)) if (!same.get(name)) data.append(name, value);
      // A box that was ticked and no longer is says so (a browser sends nothing for one that is not ticked). One that
      // stands disabled is not sent, ticked or not.
      form.querySelectorAll('[data-row] input[type=checkbox][name]').forEach((c) => { if (!c.disabled && c.defaultChecked && !c.checked && !data.has(c.name)) data.append(c.name, ''); });
      if (csrf()) data.set('csrfmiddlewaretoken', csrf());
      return data;
    };

    // A save that sends files goes up with how far it has got said under the bar ("Uploading 40%"): a driver or an
    // installer is hundreds of megabytes. (fetch says nothing of how far a body has gone; XMLHttpRequest does.) While
    // it goes, the form holds still (inert): what was typed meanwhile would not be in what is saved. And whether the
    // login is still good is asked first: a server that turns a large body away does not wait to be told why.
    // (A form is saved to the page it is on, or to where its action says: one that adds a thing by a path of its own,
    // a person's Add equipment with Edit off.)
    const post = async (data) => {
      const to = form.getAttribute('action') || location.pathname;
      const sending = [...data.values()].some((v) => v instanceof File && v.size);
      if (!sending) {
        return fetch(to, { method: 'POST', body: data, headers: { 'X-Requested-With': 'fetch' } })
          .then(async (res) => ({ status: res.status, url: res.redirected ? res.url : '', out: await res.json().catch(() => null) }));
      }
      if (!await window.stillIn()) return { status: 401, url: new URL('/accounts/login/', location.href).href, out: null };
      form.inert = true;
      tell('Uploading…');
      let said = -1;
      try {
        return await new Promise((resolve, reject) => {
          const xhr = new XMLHttpRequest();
          xhr.open('POST', to);
          xhr.setRequestHeader('X-Requested-With', 'fetch');
          xhr.responseType = 'json';
          xhr.upload.addEventListener('progress', (e) => {        // (shown as it goes; said aloud only as it begins and ends)
            const part = e.lengthComputable ? Math.floor((e.loaded / e.total) * 100) : -1;
            if (part === said) return;
            said = part;
            tell(part < 0 ? 'Uploading…' : part < 100 ? `Uploading ${part}%…` : 'Saving…', false, part > 0 && part < 100);
          });
          xhr.addEventListener('load', () => resolve({ status: xhr.status, url: xhr.responseURL !== new URL(to, location.href).href ? xhr.responseURL : '', out: xhr.response }));
          xhr.addEventListener('error', reject);
          xhr.send(data);
        });
      } finally {
        form.inert = false;
      }
    };

    // The box a refused save is about, where the server could tell (pages.wrong_box): marked as wrong (aria-invalid,
    // drawn as a box the browser itself will not send) until it is changed again, brought into sight (an Add menu
    // that had shut, a row under a row) and given the keyboard.
    const wrong = (name, said) => {
      const called = name ? [...form.elements].filter((c) => c.name === name && c.type !== 'hidden') : [];
      const box = called.find((c) => c.value.trim() && said.startsWith(`"${c.value.trim().replace(/\s+/g, ' ')}"`)) || called[0];         // (of several boxes of one name, the one whose words the refusal begins by quoting)
      if (!box) return;
      box.setAttribute('aria-invalid', 'true');
      const under = box.closest('[hidden][id]');
      if (under) setOpen(under.id, true);
      for (let fold = box.closest('details:not([open])'); fold; fold = fold.parentElement?.closest('details:not([open])')) fold.open = true;
      box.focus();
    };
    for (const kind of ['input', 'change']) form.addEventListener(kind, (e) => e.target.removeAttribute?.('aria-invalid'));
    // What was pressed. An Add form's button says what it adds (name="adding": an empty one is refused, pages.py); but
    // Enter in a box presses, to a browser, the first button of the whole form, which may be another Add form's. Enter
    // in a box of an Add form is that form's Add, then, and in any other box (a row of the list) a Save, as the bar's.
    const FOLDS = 'textarea[data-one]';             // (a name in a box that folds it: one line of text, as an input's is)
    const TYPED = `input:not([type=checkbox], [type=radio], [type=file], [type=color], [type=range], [type=button], [type=submit], [type=reset], [type=image]), ${FOLDS}`;
    const pressed = (submitter) => {
      const typing = document.activeElement;
      if (submitter?.name !== 'adding' || !typing?.matches?.(TYPED) || !form.contains(typing) || submitter.closest('.pop')?.contains(typing)) return submitter;
      return typing.closest('.pop')?.querySelector('button[name=adding]') || null;
    };
    // A form with no button of its own to press, or whose first is disabled (a model's page, one's own profile,
    // Downloads' Buildings, the Server page: the bar's Save stands outside it), is one Enter does nothing in, to a
    // browser, where it has more than one box. There Enter in a box is the Save all the same, as in any other box but an
    // Add form's (pressed). In a name that folds (FOLDS) no browser presses anything: what it would have pressed in a
    // box of one line is pressed here. (Heard on the window, after the page's own keys: a box that takes Enter itself, a
    // finder's or a picker's, has said so by then.)
    const pressable = () => { const first = [...form.elements].find((c) => c.type === 'submit' || c.type === 'image'); return first && !first.disabled ? first : null; };
    addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' || e.defaultPrevented || e.isComposing || e.target.form !== form || !e.target.matches(TYPED)) return;
      const first = pressable();
      if (first && !e.target.matches(FOLDS)) return;           // (the browser's to press)
      e.preventDefault();
      form.requestSubmit(first);
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (form.dataset.saving || $('askbox')?.open) return;        // a second press while the first is on its way, or still asking
      const stop = (text) => {
        window.afterSave = null;
        window.ask?.done?.();
        // (Files sent as soon as they were chosen, and not taken: let go of, so that nothing waits unsaved where no Save is shown.)
        form.querySelectorAll('input[type=file][data-sends]').forEach((box) => { if (box.files.length) { box.value = ''; box.dispatchEvent(new Event('change', { bubbles: true })); } });
        if (text) tell(text, true);
      };
      const data = toSend(pressed(e.submitter));
      const uploading = [...data.values()].some((v) => v instanceof File && v.size);
      // (A question answered, the dialog stays up while the save is on its way, and the next question, if the
      // server asks one, is asked in it: the page is not un-dimmed between them. Not where files are going up:
      // how far they have got is said under it.)
      const stay = !uploading;
      // A box marked data-warns, changed, does more than it shows (a file anyone with its link can download, renamed or
      // moved, has a new link, and the old one stops working): what it says is asked first (the form's data-warns-title).
      // One with a title of its own (a merge: "Save and merge?") deletes something, and is asked as a deletion is.
      const warning = [...form.querySelectorAll('[data-warns]')].filter((c) => !asDrawn(c));
      const deletes = warning.find((c) => c.dataset.warnsTitle)?.dataset.warnsTitle;
      if (warning.length && !await window.ask([...new Set(warning.map((c) => c.dataset.warns))].join(' '),
        { title: deletes || form.dataset.warnsTitle || 'Save?', ok: deletes?.replace('?', '') || 'Save', danger: Boolean(deletes), stay })) { stop(''); return; }
      // Things marked for deletion go with the Save. They are easy to mark and not to notice: say so first.
      const ticked = [...form.querySelectorAll('label.remove:not([data-keeps]) input:checked')];         // (data-keeps: what it takes off is kept, a device unassigned or a place no longer backed up to: nothing to ask)
      const marked = ticked.length;
      const holds = ticked.map((box) => box.closest('label').dataset.says).filter(Boolean).join(' ');        // (data-says: what goes with it, a folder's files and folders)
      // (data-fileless: deleting it deletes no file and nothing recorded with it alone, a tag, an empty folder: of those
      // alone, nothing is said of either.)
      const plain = ticked.every((box) => 'fileless' in box.closest('label').dataset);
      if (marked && !await window.ask(`${marked === 1 ? 'One item is' : `${marked} items are`} marked for deletion (the trash icons). Saving deletes ${
        marked === 1 ? 'it' : 'them'}${plain ? '' : ', with anything recorded only there'}. ${holds ? `${holds} ` : ''}${form.dataset.removeNote && !plain ? `${form.dataset.removeNote} ` : ''}This cannot be undone.`,
      { title: 'Save and delete?', ok: 'Save and delete', danger: true, stay })) { stop(''); return; }
      form.dataset.saving = '1';
      told();
      tell('Saving…');
      try {
        let res = await post(data);
        // What is saved takes the admin's own password (who can log in and what they may do): the server says so,
        // and it is asked for here, in the dialog, and the save sent again with it, until it is given or let go of.
        // So with what the page could not know before it was sent (the links a move or an access opens): asked as
        // the rename warning is, and sent again with what was asked ("asked"), which lets that very change through.
        while (res.out?.password || res.out?.ask) {
          tell('');                                         // (nothing is on its way while it is asked for)
          if (res.out.ask) {
            if (!await window.ask(res.out.message, { title: res.out.title || form.dataset.warnsTitle || 'Save?', ok: 'Save', stay })) { stop('Not saved.'); return; }
            data.set('asked', res.out.ask);
          } else {
            const typed = await window.ask(res.out.message, { title: 'Your password', ok: 'Save', password: true, stay });
            if (!typed) { stop('Not saved.'); return; }
            data.set('confirm-password', typed);
          }
          tell('Saving…');
          res = await post(data);
        }
        if (res.url && new URL(res.url).pathname.startsWith('/accounts/login/')) {
          stop('Not saved. You have been logged out. Log in again in another tab, then save again here.');
          return;
        }
        const { out } = res;
        if (!out) { stop(`Not saved. The server answered with an error (${res.status}). Nothing was changed.`); return; }
        if (out.ok) {
          form.classList.remove('dirty');
          const next = window.afterSave;                   // saved on the way to somewhere else
          window.afterSave = null;
          // (A dialog left up goes with the page, drawn again; drawn where what it had open now stands, if the save moved
          // it: a folder renamed, a file at its own level moved, a tag deleted.)
          if (next) { window.ask?.done?.(); next(); } else if (out.go) location.href = out.go; else { if (out.at) history.replaceState(history.state, '', out.at); window.redraw(); }
          return;
        }
        stop(`Not saved. ${out.message}`);                 // nothing typed is lost; fix it and save again
        wrong(out.box, out.message);
      } catch {
        stop(uploading ? 'Not saved. The upload did not get through: the connection was lost, or the server refused it (disk full, or you were logged out). Nothing was changed.'
          : 'Not saved. The server did not respond. Check the connection and that the server is running.');
      } finally {
        delete form.dataset.saving;
        told();
      }
    });
    window.addEventListener('beforeunload', (e) => { if (form.classList.contains('dirty')) e.preventDefault(); });      // "leave without saving?"
    // A page that Back brings back as it was left (a browser keeps some whole) is from before whatever was saved
    // or let go of on leaving it: it would show that as still waiting, and save over what is kept now. It is drawn afresh.
    window.addEventListener('pageshow', (e) => { if (e.persisted) location.reload(); });
    show();
  });
})();
