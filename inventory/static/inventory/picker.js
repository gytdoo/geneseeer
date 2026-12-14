/* Picking a model by looking: any box marked data-pick="model" opens one dialog of pictures, the ones we have
   first, with a search and the kinds along the top. What is picked goes into the box as its name, and its number
   into the hidden box just after it: the server goes by the number (models.picks), so a model renamed since this list
   came is still the one picked, and one gone since is said to be gone. Something that is not in the catalog (chargers,
   say) can still be typed, and used as typed: its number is then none, and the server takes the text exactly as it is
   written. (The number is also said on the box itself, data-picked, for a box that is read as it changes: the map's.)
   data-except: a model not to offer there (a model's own Merge into). data-known: only a model the catalog has will do
   there (what a model is merged into, what supplies it, what a file is for): nothing typed is offered as it is. Undo puts the number back with the name: a
   page's (form.reset), from what the page drew in the hidden box, which the browser does not put back by itself; the
   map's, as one step with the box (map.js).

   The catalog comes once a page (map_page.api_models), and the browser keeps it by the catalog's version: asked
   again, the server only says it is still good. Up to a few thousand models it comes whole, and is searched here as
   it is typed; a larger one comes as its kinds alone, and each search is asked of the server, which answers with the
   first 150 found. What this login has of each model (to list ours first) is asked apart, for the models in use. */
(() => {
  const { esc } = window.UI;
  const SHOWN = 150;                  // the most drawn at once: the rest are found by searching (as the server's answer has it)
  let catalog = null;                 // the catalog as it came: { whole, models (whole only), kinds }
  let found = { models: [], count: 0, elsewhere: false, exact: false };       // what the dialog shows now
  let asked = 0;                      // (a search asked of the server, numbered: an answer to one asked before another is let go of)
  let noshot = '';                    // what stands where a model has no picture (the server's icon, as on Inventory)
  let target = null;
  let kind = '';
  const dlg = document.createElement('dialog');
  dlg.className = 'picker';
  dlg.setAttribute('aria-labelledby', 'modelpicktitle');
  // (The design core's pieces: a dialog, a box to find things in, and the same cards of models the Inventory page shows.)
  dlg.innerHTML = `<header><h2 id="modelpicktitle">Select a model</h2>
      <div class="find"><input type="search" placeholder="Search, or type a new name" aria-label="Search models" autocomplete="off"></div>
      <button type="button" class="icon quiet x" data-close aria-label="Close" title="Close">×</button></header>
    <div class="kinds" role="group" aria-label="Categories"></div>
    <div class="models" tabindex="-1"></div>
    <footer><span class="hint"></span><button type="button" data-clear>Clear selection</button></footer>`;
  document.body.append(dlg);
  const q = dlg.querySelector('input');
  const grid = dlg.querySelector('.models');
  const kinds = dlg.querySelector('.kinds');
  const hint = dlg.querySelector('.hint');

  // A model as the server sends it: [number, maker, name, kind, notes, picture (, how many we have)]. Its name is shown as
  // its family and the detail in parentheses ("MacBook Air 13-inch", "M2, 2022"), as models.Product has them.
  const model = ([id, maker, name, kind, notes, picture, count = 0]) => {
    const at = name.indexOf(' (');
    return { id, maker, kind, notes, picture, count, label: `${maker} ${name}`.trim(), name: at < 0 ? name : name.slice(0, at), detail: at < 0 ? '' : name.slice(at + 2).replace(/\)+$/, '') };
  };
  const twinOf = (box) => (box?.nextElementSibling?.matches('input[type=hidden]') ? box.nextElementSibling : null);         // (where its number goes)
  // A model picked (m), or text used as typed, or neither (cleared).
  const choose = (m, typed = '') => {
    dlg.close();
    if (!target) return;
    target.value = m ? m.label : typed;
    const twin = twinOf(target);
    if (twin) {
      if (!('drawn' in twin.dataset)) twin.dataset.drawn = twin.value;           // (as the page drew it: below)
      twin.value = m ? String(m.id) : '';
    }
    target.dataset.picked = m ? String(m.id) : '';
    target.dataset.picture = m?.picture || '';          // (for a box that shows the picture of what is picked,
    target.dataset.kind = m?.kind || '';                // and one that follows what kind of thing it is)
    target.dispatchEvent(new Event('input', { bubbles: true }));
    target.dispatchEvent(new Event('change', { bubbles: true }));
    target.focus();
  };
  // A page's Undo puts back every box as the page drew it, but a hidden box as it was last set: a model's number is put
  // back here, with its name. (Before the browser puts back the rest, and so its name and number go back together. Of
  // the form's boxes, wherever they stand: a person's Add equipment stands outside its form.)
  document.addEventListener('reset', (e) => [...(e.target.elements || [])].filter((twin) => twin.type === 'hidden' && 'drawn' in twin.dataset).forEach((twin) => {
    twin.value = twin.dataset.drawn;
    delete twin.dataset.drawn;
    if (twin.previousElementSibling?.dataset.pick === 'model') twin.previousElementSibling.dataset.picked = twin.value;
  }), true);
  // Which of the list is in the box now: the one of its number, or (a box with no number beside it) of its name.
  const current = (m) => (twinOf(target)?.value ? String(m.id) === twinOf(target).value : m.label === target?.value);
  const offered = (list) => list.filter((m) => String(m.id) !== target?.dataset.except);

  // The search, where the whole catalog is here: what has every word typed, of the kinds switched on (or, where none of
  // those has them, of any kind: rather than offer a new model the catalog has under another kind).
  const searchHere = () => {
    const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    const has = (m) => words.every((w) => `${m.label} ${m.kind} ${m.notes}`.toLowerCase().includes(w));
    const all = offered(catalog.models);
    let shown = all.filter((m) => (!kind || kind.split(',').includes(m.kind)) && has(m));
    const elsewhere = Boolean(words.length && kind && !shown.length);
    if (elsewhere) shown = all.filter(has);
    const typed = q.value.trim().toLowerCase();
    found = { models: shown, count: shown.length, elsewhere, exact: shown.some((m) => m.label.toLowerCase() === typed) };
    draw();
  };
  // ...and where it is not: the same asked of the server, a moment after the typing stops (busy meanwhile). The
  // promise is kept when what was asked is drawn (or has failed, or been asked again since).
  let pause = 0;
  const searchThere = (now = false) => new Promise((drawn) => {
    clearTimeout(pause);
    dlg.dataset.busy = '';
    const mine = ++asked;
    pause = setTimeout(async () => {
      try {
        const res = await fetch(`/api/models/?${new URLSearchParams({ q: q.value.trim(), kind })}`);
        if (!res.ok) throw new Error(res.status);
        const got = await res.json();
        if (mine !== asked) return;
        found = { models: offered(got.models.map(model)), count: got.found, elsewhere: got.elsewhere, exact: got.exact };
        draw();
      } catch {
        if (mine === asked) hint.textContent = 'The search could not be done. Check the connection, then try again.';
      } finally {
        if (mine === asked) delete dlg.dataset.busy;
        drawn();
      }
    }, now ? 0 : window.UI.ms('--t-suggest'));
  });
  const search = (now) => (catalog.whole ? searchHere() : searchThere(now));

  const draw = () => {
    const { models: shown, count, elsewhere, exact } = found;
    const typed = q.value.trim();
    const known = target && 'known' in target.dataset;
    grid.innerHTML = (typed && !exact && !known ? `<button type="button" class="astyped" data-typed="${esc(typed)}"><b>Use "${esc(typed)}" as typed</b>
        <small>${target?.dataset.new ? 'Adds it to the catalog as a new model' : 'For an item that is not in the catalog'}</small></button>` : '')
      + shown.slice(0, SHOWN).map((m) => `<button type="button" class="model" ${current(m) ? 'aria-current="true"' : ''} data-use="${m.id}" title="${esc(m.notes)}">
        <span class="shot">${m.picture ? `<img src="${esc(m.picture)}" alt="" loading="lazy">` : `<span class="noshot"><span class="ico">${noshot}</span></span>`}${m.count ? `<span class="tag" title="Number recorded">${Number(m.count).toLocaleString('en-US')}</span>` : ''}</span>
        <span class="about"><small>${esc([m.maker, m.kind].filter(Boolean).join(' · '))}</small><span class="name"><b>${esc(m.name)}</b> <span>${esc(m.detail)}</span></span></span></button>`).join('')
      + (shown.length ? '' : (typed ? '' : `<div class="empty"><span class="ico">${noshot}</span><b>No models in this category</b></div>`));
    hint.textContent = count > SHOWN ? `Showing ${SHOWN} of ${count.toLocaleString('en-US')}. Search to narrow the list.`
      : elsewhere && count ? `None in this category: ${count} from other categories.`
        : !count ? (known ? 'No models found. Add it to the catalog first, on Inventory.' : 'No models found.') : `${count.toLocaleString('en-US')} model${count === 1 ? '.' : 's. Models already in use are listed first.'}`;
    kinds.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.kind ? kind.split(',').includes(b.dataset.kind) : !kind)));
  };
  const load = async () => {
    const res = await fetch('/api/models/');          // (kept by the browser: see the top)
    if (!res.ok) throw new Error(res.status);
    const got = await res.json();
    noshot = got.noshot;
    if (got.whole) {                    // (ours first, by how many we have, then in the catalog's order, as it came)
      const counts = await fetch('/api/models/in-use/').then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status))));
      got.models = got.models.map(model).map((m, n) => ({ ...m, count: counts.counts[m.id] || 0, n })).sort((a, b) => Boolean(b.count) - Boolean(a.count) || a.n - b.n);
      got.kinds = [...new Set(got.models.map((m) => m.kind).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'en', { sensitivity: 'base', numeric: true }));          // (as the alphabet has them, capitals or not)
    }
    catalog = got;
    kinds.innerHTML = `<button type="button" class="small" data-kind="">All</button>${catalog.kinds.map((k) => `<button type="button" class="small" data-kind="${esc(k)}">${esc(k)}</button>`).join('')}`;
  };
  const open = async (input) => {
    target = input;
    if (!catalog) {
      try {
        await load();
      } catch {                                  // (nothing is kept: the next press tries again)
        catalog = null;
        window.tell('The list of models could not be loaded. Check the connection, then try again.', 'Could not load');
        return;
      }
    }
    q.value = '';
    q.placeholder = 'known' in input.dataset ? 'Search' : 'Search, or type a new name';
    // Open on the kinds that make sense for this box (a printer's model: printers), if we know them and any exist;
    // "All" is one click away.
    kind = (input.dataset.kinds || '').split(',').filter((k) => catalog.kinds.includes(k)).join(',');
    dlg.querySelector('[data-clear]').disabled = !input.value;         // (nothing chosen: nothing to clear)
    found = { models: [], count: 0, elsewhere: false, exact: false };
    await search(true);                 // (a large catalog's first answer is there before the dialog is)
    dlg.showModal();
    q.focus();
    grid.scrollTop = 0;
    grid.querySelector('[aria-current]')?.scrollIntoView({ block: 'center' });
    kinds.querySelector('[aria-pressed=true]')?.scrollIntoView({ block: 'nearest', inline: 'center' });          // (where the kinds are one line that scrolls: the ones switched on are in sight)
  };
  q.addEventListener('input', () => search());
  // Enter takes the first model found; what was typed is used as typed only when nothing was found (or by pressing its own button).
  q.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); (grid.querySelector('.model') || grid.querySelector('[data-typed]'))?.click(); } });
  dlg.addEventListener('click', (e) => {
    const use = e.target.closest('[data-use]');
    if (use) { choose(found.models.find((m) => String(m.id) === use.dataset.use)); return; }
    const typed = e.target.closest('[data-typed]');
    if (typed) { choose(null, typed.dataset.typed); return; }
    const k = e.target.closest('[data-kind]');
    if (k) { kind = k.dataset.kind; search(true); grid.scrollTop = 0; return; }
    if (e.target.closest('[data-clear]')) { choose(null); return; }
    if (e.target.closest('[data-close]') || e.target === dlg) dlg.close();          // the X, or the dimmed page behind
  });
  // (A box that opens this says so to a screen reader: it is not typed in, but it is not "read only" either.)
  const says = () => document.querySelectorAll('input[data-pick="model"]:not([aria-haspopup])').forEach((i) => i.setAttribute('aria-haspopup', 'dialog'));
  says();
  document.addEventListener('focusin', says);
  // The boxes: a click, Enter, or starting to type opens the pictures.
  const box = (e) => { const i = e.target.closest?.('input[data-pick="model"]'); return i && !i.disabled ? i : null; };
  document.addEventListener('click', (e) => { const i = box(e); if (i) { e.preventDefault(); open(i); } });
  document.addEventListener('keydown', (e) => {
    const i = box(e);
    if (!i || e.ctrlKey || e.metaKey || e.altKey || !(e.key.length === 1 || ['Enter', 'ArrowDown', 'Backspace', 'Delete'].includes(e.key))) return;      // (F5, Tab and the rest are the browser's)
    e.preventDefault();
    open(i).then(() => { if (e.key.length === 1) { q.value = e.key; search(); } });
  });
})();
