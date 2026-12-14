/* Long lists of names, asked for when they are wanted rather than carried by the page: a district has thousands of
   rooms and people, and a page that carried them all would be slow to show, and slower to draw again in place.
     input[list=roomnames]    a room box (a person's rooms, on People and on their page; Add person's): the rooms of the
                              building chosen in the Building box beside it (named as it is, "building" for "room":
                              p12-building beside p12-room), by their names there, in the page's <datalist id="roomnames">.
                              Every building's are asked for once, the first time such a box is used, and each box is
                              offered its building's as it is reached (people_page.api_room_names)
     select[data-rooms]       a person's Building box: another building chosen empties the room boxes beside it (data-rooms:
                              their name), and the rooms shown there as chips go, as Save would let those rooms go; the one it
                              was drawn with, chosen again, puts them back; with none chosen there is no room to offer, and
                              the boxes wait. In a list's rows (data-fill), it holds the one building it was drawn with, and is
                              given the others as it is reached, from the page's <template id="buildingnames">
     input[list=peoplenames]  a box for a person's name (Inventory's Assigned to):
                              everyone, in the page's <datalist id="peoplenames">, the same way (people_page.api_people_names)
     select[data-names]       Merge with, on a person's page: everyone else, as the card comes near the window, or as
                              the box is reached (people_page.api_merge_names)
   What could not be had is asked for again the next time; meanwhile a name can still be typed, or None kept.
     input[data-finds]        a box that finds as it is typed (Downloads' Add a manager and Whose: downloads_page.finding):
                              what the server finds for what is typed (data-finds: where to ask), a few at a time, each with
                              its mark and a line about it, in the list under it (aria-controls); one chosen, pressed or
                              reached with the arrow keys and taken with Enter, is handed to the page (the event "picked",
                              with what was found and its mark). None is reached until the keys move to one, and Enter takes
                              that one alone: with none, nothing (nor is the page's form sent), so that a name two people
                              share is never taken for one of them unasked. Esc shuts the list, and nothing else. A box with
                              a hidden twin after it (as a model box has) is one choice: its name is written in the box, and
                              its key in the twin, while the box says that name (then what is typed is used as typed, and
                              the server asks which is meant); coming back to the box changes nothing. Any other is emptied
                              for the next, the page showing what was picked. What the page holds already (data-has: the names of the boxes whose
                              values say who) is not offered; one who can't be picked (cannot: a person who can't manage
                              yet) is listed muted, their line saying why, and passed over by the keys and the pointer. */
(() => {
  const ask = (url) => fetch(url).then((res) => (res.ok ? res.json() : Promise.reject(new Error(res.status))));
  const lists = { peoplenames: ['/api/peoplenames/', 'people'] };
  const filled = {};
  const asked = new WeakSet();
  const fill = (select) => {
    if (asked.has(select)) return;
    asked.add(select);
    ask(select.dataset.names).then(({ people }) => select.append(...people.map((p) => new Option(p.label, p.id)))).catch(() => asked.delete(select));
  };
  // The rooms of every building this login is shown, by their names there ({building id: [names]}), asked for once.
  let rooms = null;
  let asking = null;
  const buildingOf = (box) => box.form?.elements.namedItem(box.name.replace(/room$/, 'building'));
  const offer = (box) => {
    const list = document.getElementById('roomnames');
    const building = buildingOf(box)?.value || '';
    const show = () => {
      if (list.dataset.of === building) return;
      list.replaceChildren(...(rooms[building] || []).map((name) => Object.assign(document.createElement('option'), { value: name })));
      list.dataset.of = building;
    };
    if (rooms) { show(); return; }
    asking ||= ask('/api/roomnames/').then((answer) => { rooms = answer.rooms; }).catch(() => { asking = null; });
    asking.then(() => { if (rooms && document.activeElement === box) show(); });
  };
  document.addEventListener('focusin', (e) => {
    if (e.target.matches?.('select[data-names]')) fill(e.target);
    if (e.target.matches?.('select[data-fill]')) choices(e.target);
    const id = e.target.matches?.('input[list]') && e.target.getAttribute('list');
    if (id === 'roomnames' && document.getElementById(id)) { offer(e.target); return; }
    const list = lists[id] && document.getElementById(id);
    if (!list || filled[id]) return;
    const [url, key] = lists[id];
    filled[id] = ask(url).then((answer) => list.replaceChildren(...answer[key].map((name) => Object.assign(document.createElement('option'), { value: name }))))
      .catch(() => { filled[id] = null; });
  });
  const near = new IntersectionObserver((seen) => seen.forEach((s) => { if (s.isIntersecting) { near.unobserve(s.target); fill(s.target); } }), { rootMargin: '50%' });
  document.querySelectorAll('select[data-names]').forEach((select) => near.observe(select));

  // A row's Building box is given every building as it is reached: pressed (before it opens), or from the keyboard. The
  // one it was drawn with stays the one drawn (it is not a change), and the one chosen stays chosen.
  const choices = (select) => {
    const all = document.getElementById(select.dataset.fill);
    if (!all || select.options.length > 1) return;
    const drawn = [...select.options].find((o) => o.defaultSelected)?.value ?? select.value;
    const now = select.value;
    select.replaceChildren(...[...all.content.children].map((o) => new Option(o.textContent, o.value, o.value === drawn, o.value === now)));
  };
  document.addEventListener('pointerdown', (e) => { const select = e.target.closest?.('select[data-fill]'); if (select) choices(select); }, true);
  // What a building chosen does to the room boxes beside it is shown at once: those of the one drawn, back as they were
  // drawn; those of another, emptied, the rooms that are chips there gone with them; none, nothing to offer.
  const follow = (select) => {
    select.title = select.selectedOptions[0]?.textContent ?? '';          // (the name chosen, in full, where the box is narrower than it)
    const boxes = [...select.form.elements].filter((c) => c.name === select.dataset.rooms);
    const back = window.UI.asDrawn(select);
    boxes.forEach((box) => {
      box.value = back ? box.defaultValue : '';
      box.disabled = !select.value;
      box.placeholder = select.value ? box.dataset.says : box.dataset.waits;
    });
    boxes[0]?.parentElement.querySelectorAll(':scope > .ref').forEach((chip) => { chip.hidden = !back; });
    boxes[0]?.dispatchEvent(new Event('input', { bubbles: true }));          // (the page's Save and Undo follow)
  };
  document.addEventListener('change', (e) => { if (e.target.matches?.('select[data-rooms]')) follow(e.target); });
  // (Undo puts the page back as it was drawn: the boxes follow the building it puts back.)
  document.addEventListener('reset', (e) => setTimeout(() => e.target.querySelectorAll?.('select[data-rooms]').forEach(follow)));
})();

// ---------- a box that finds as it is typed (input[data-finds]: see the top) ----------
(() => {
  const { esc } = window.UI;
  const kept = new WeakMap();               // each box's: what was asked last (numbered: an answer to one asked before another is let go of), what it found, where the arrow keys are
  const of = (box) => kept.get(box) || kept.set(box, { asked: 0, timer: 0, found: [], more: 0, at: -1, shown: null, problem: '' }).get(box);
  const listOf = (box) => document.getElementById(box.getAttribute('aria-controls'));
  const mark = (f) => `<span class="avatar">${f.photo ? `<img src="${esc(f.photo)}" alt="">` : f.icon || esc(f.initials)}</span>`;
  const held = (box) => (box.dataset.has || '').split(' ').filter(Boolean).flatMap((name) => [...document.getElementsByName(name)].map((one) => one.value));
  const shut = (box) => {
    const list = listOf(box);
    if (list?.matches(':popover-open')) list.hidePopover();
    box.setAttribute('aria-expanded', 'false');
    box.removeAttribute('aria-activedescendant');
    of(box).at = -1;
  };
  // The keys mark what Enter takes, for the eye and for a screen reader, by the one attribute.
  const marked = (box) => {
    const { at } = of(box);
    listOf(box).querySelectorAll('[role=option]').forEach((option, n) => option.setAttribute('aria-selected', String(n === at)));
    if (at >= 0) box.setAttribute('aria-activedescendant', `${listOf(box).id}-${at}`); else box.removeAttribute('aria-activedescendant');
  };
  const draw = (box) => {
    const { found, more, problem } = of(box);
    const list = listOf(box);
    list.innerHTML = found.map((f, n) => `<div class="what" role="option" id="${list.id}-${n}" data-n="${n}"${f.cannot ? ' aria-disabled="true"' : ''}>${mark(f)}<div><b>${esc(f.name)}</b>${f.line ? `<small>${esc(f.line)}</small>` : ''}</div></div>`).join('')
      + (problem ? `<p>${esc(problem)}</p>` : !found.length ? '<p>No one found.</p>' : more ? `<p>${more.toLocaleString('en-US')} more: type more of the name.</p>` : '');
    marked(box);
    if (!list.matches(':popover-open')) list.showPopover();
    box.setAttribute('aria-expanded', 'true');
  };
  const look = async (box) => {
    const it = of(box);
    const q = box.value.trim();
    const mine = ++it.asked;
    clearTimeout(it.timer);
    if (!q) { it.shown = null; shut(box); return; }
    let answer = null;
    let problem = '';
    try {
      const res = await fetch(`${box.dataset.finds}?${new URLSearchParams({ q, has: held(box).join(',') })}`);
      if (res.status === 401) problem = 'You have been logged out. Reload the page to log in again.';
      else if (!res.ok) problem = 'Nobody could be looked for just now. Try again.';
      else answer = await res.json();
    } catch { problem = 'The server did not respond.'; }
    if (mine !== it.asked || document.activeElement !== box) return;         // (asked again since, or left: what is now in the box is on its way, or not wanted)
    Object.assign(it, { found: answer?.found || [], more: answer?.more || 0, problem, at: -1, shown: q });
    draw(box);
    const muted = it.found.filter((f) => f.cannot).length;
    window.announce?.(problem || (it.found.length ? `${it.found.length} found${it.more ? `, and ${it.more} more` : ''}${muted ? `; ${muted} of them can't be added yet` : ''}. Use the arrow keys to choose one, and Enter to take it.` : 'No one found.'));
  };
  const twinOf = (box) => (box.nextElementSibling?.matches('input[type=hidden]') ? box.nextElementSibling : null);         // (where a choice's key goes)
  const pick = (box, n) => {
    const found = of(box).found[n];
    if (!found || found.cannot) return;
    const twin = twinOf(box);
    box.value = twin ? found.name : '';
    if (twin) twin.value = found.key;
    Object.assign(of(box), { found: [], shown: twin ? found.name : null, picked: twin ? found.name : null });
    shut(box);
    if (twin) box.dispatchEvent(new Event('change', { bubbles: true }));          // (the page's form sees it changed; nothing is looked for again)
    box.dispatchEvent(new CustomEvent('picked', { bubbles: true, detail: { ...found, mark: mark(found) } }));
    box.focus();
  };
  document.addEventListener('input', (e) => {
    const box = e.target.closest?.('input[data-finds]');
    if (!box) return;
    if (twinOf(box) && box.value.trim() !== of(box).picked) twinOf(box).value = '';         // (no longer the name picked: its key goes)
    clearTimeout(of(box).timer);
    of(box).timer = setTimeout(() => look(box), window.UI.ms('--t-suggest'));
  });
  document.addEventListener('keydown', async (e) => {
    const box = e.target.closest?.('input[data-finds]');
    if (!box) return;
    const it = of(box);
    const open = listOf(box)?.matches(':popover-open');
    if (e.key === 'Enter') {
      e.preventDefault();                   // (never the page's Save, nor Add files: the box stands in its form)
      if (box.value.trim() !== it.shown) await look(box);          // (what was typed last, waited for, and listed: none is taken unasked)
      else if (open && it.at >= 0) pick(box, it.at);
    } else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && open && it.found.some((f) => !f.cannot)) {
      e.preventDefault();
      const step = e.key === 'ArrowDown' ? 1 : -1;
      const n = it.found.length;
      do { it.at = it.at < 0 ? (step > 0 ? 0 : n - 1) : (it.at + step + n) % n; } while (it.found[it.at].cannot);         // (round the ends; past those muted)
      marked(box);
      document.getElementById(`${listOf(box).id}-${it.at}`)?.scrollIntoView({ block: 'nearest' });
    }
  });
  // Esc shuts the list alone, not the menu the box stands in (Users' Add files), whose Esc is the document's and comes
  // first (ui.js): it is answered on the way down, before anything else hears it.
  window.addEventListener('keydown', (e) => {
    const box = e.key === 'Escape' ? e.target.closest?.('input[data-finds]') : null;
    if (!box || !listOf(box)?.matches(':popover-open')) return;
    e.preventDefault();
    e.stopPropagation();
    shut(box);
  }, true);
  // Come back to, a box lists again what it holds, unless that is the one picked: coming back changes nothing.
  document.addEventListener('focusin', (e) => { if (e.target.matches?.('input[data-finds]') && e.target.value.trim() && !twinOf(e.target)?.value) look(e.target); });
  document.addEventListener('focusout', (e) => { if (e.target.matches?.('input[data-finds]')) shut(e.target); });
  // A press on one of the list takes it, and the box keeps the keyboard (a finger's too: the tap is the press).
  const optionAt = (e) => e.target.closest?.('[role=option]');
  const boxOf = (option) => (option?.parentElement?.id ? document.querySelector(`input[data-finds][aria-controls="${CSS.escape(option.parentElement.id)}"]`) : null);
  document.addEventListener('pointerdown', (e) => { if (boxOf(optionAt(e))) e.preventDefault(); });
  document.addEventListener('click', (e) => {
    const option = optionAt(e);
    const box = boxOf(option);
    if (box) pick(box, Number(option.dataset.n));
  });
  // Undo: the lists shut, and a choice's key goes with the name, which the page drew empty (a browser does not put a
  // hidden box back by itself).
  document.addEventListener('reset', () => document.querySelectorAll('input[data-finds]').forEach((box) => { shut(box); if (twinOf(box)) twinOf(box).value = ''; }), true);
})();
