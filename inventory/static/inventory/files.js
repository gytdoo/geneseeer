/* Downloads, with Edit on: a file or a folder moved by carrying it onto a folder.

   What can be carried is marked data-carry: a file's icon, or its picture, in its row of the list, on its card or at its
   own level, and a folder's icon, in its row, on its card or at its heading. Each names the box that says where it is
   (its Folder box, a folder's In box). Where it can be put down is marked data-drop: the folders of the place open, the
   rows or the cards of the list and the lines above what is open in the panel, each saying itself as that box writes it ("HR / Forms"; nothing, for
   the place's top). Put down, the box is set to it, as though it had been typed: the move waits for Save, as every
   change here does, and Undo takes it back. Nothing is carried onto a folder of another place, nor a folder into
   itself or a folder in it (data-path: its own place), nor so deep that it, or a folder in it, would be more than
   ten deep (data-room: how deep a folder it may go into).

   A mouse carries what it pressed once it moves (an icon pressed and let go of without moving opens the folder or the
   file, as a link); a finger, once it has rested on it a moment (--t-hold), so that a finger that moves at once
   scrolls the page, and a tap opens, as ever. Esc, or leaving the window, puts it back. The Help says so. Held near
   the top or the foot of what scrolls (the panel, the page), what is carried scrolls it, to reach a folder out of
   sight.

   The color of a tag at its own level is chosen in the box its mark opens: the mark, and the tag on each file of the
   list, take the color picked at once, before any Save (and back, with Undo).

   A folder marked for deletion goes with what is in it as the Save leaves it, and the question before Save says so:
   what will be under it once every row of the list is where its Folder box says (one marked for deletion stays where
   it is).

   Who manages a building's files (its Managers line, for an admin): one picked in Add a manager (names.js) stands in the
   line at once, a chip in the highlight color as a box changed is, until Save, which sends its box; its × takes it away
   again, and so does Undo. */
(() => {
  const form = document.querySelector('form[data-track]');
  if (!form) return;
  const { esc, ms } = window.UI;
  const LIFT = 4;                   // how far a mouse moves what it pressed before that is taken up
  const SLOP = 8;                   // how far a resting finger may wander and still be resting
  const EDGE = 48;                  // how near the top or the foot of what scrolls what is carried scrolls it
  const GAP = 16;                   // between the pointer and the copy carried beside it (or over it), and from the window's edge
  const text = (said) => said || 'the top';
  const depth = (said) => (said ? said.split(' / ').length : 0);          // ("HR / Forms": two deep; a name holds no slash)

  function takeUp(down, handle) {
    const box = form.elements[handle.dataset.carry];
    if (!box || down.button || !down.isPrimary) return;
    const finger = down.pointerType !== 'mouse';
    const start = { x: down.clientX, y: down.clientY };
    const own = handle.dataset.path;              // (a folder carried: its own place, which nothing of it is put in)
    const room = handle.dataset.room === undefined ? Infinity : Number(handle.dataset.room);
    let at = start;
    let lifted = null;
    let rest = 0;
    let frame = 0;
    const targets = () => [...document.querySelectorAll('[data-drop]')].filter((el) => el.checkVisibility?.() !== false && el !== handle.closest('[data-drop]')
      && depth(el.dataset.drop) <= room && (own === undefined || (el.dataset.drop !== own && !el.dataset.drop.startsWith(`${own} / `))))
      .map((el) => ({ el, box: el.getBoundingClientRect() }));
    const over = () => lifted.targets.find((t) => at.x >= t.box.left && at.x <= t.box.right && at.y >= t.box.top && at.y <= t.box.bottom);
    // The copy carried stands beside the pointer, at its height, where the window has the room; else over it (under it,
    // at the window's top), never off the window's edge: a phone's finger, in the middle of its screen.
    const placed = () => {
      const { width: w, height: h } = lifted.size;
      if (at.x + GAP + w <= innerWidth - GAP) return [at.x + GAP, at.y - h / 2];
      return [Math.max(GAP, Math.min(at.x - w / 2, innerWidth - w - GAP)), at.y - h - GAP >= GAP ? at.y - h - GAP : at.y + GAP];
    };
    const follow = () => {
      frame = 0;
      if (!lifted) return;
      const [x, y] = placed();
      lifted.copy.style.translate = `${x}px ${y}px`;
      const to = over();
      if (to?.el !== lifted.to?.el) {
        lifted.to?.el.removeAttribute('data-over');
        to?.el.setAttribute('data-over', '');
        lifted.to = to;
        lifted.layer.classList.toggle('nodrop', !to);
      }
    };
    // What scrolls where the pointer is: the panel, where it scrolls apart from the page; the page, whose top in sight is
    // the foot of the bar over it (and of the line Undo and Save hang under it on a phone), not the window's.
    const scroller = () => {
      const within = (el) => { const b = el?.getBoundingClientRect(); return b && at.x >= b.left && at.x <= b.right && at.y >= b.top && at.y <= b.bottom ? b : null; };
      const panel = document.querySelector('.side .panel');
      if (panel && panel.scrollHeight > panel.clientHeight + 1 && within(panel)) return { el: panel, top: within(panel).top, bottom: within(panel).bottom };
      const bar = document.querySelector('.topbar');
      const top = Math.max(0, ...[bar, bar?.querySelector('.editacts > div')].map((el) => el?.getBoundingClientRect().bottom || 0));
      return { el: document.scrollingElement, top, bottom: window.innerHeight };
    };
    const edge = () => {
      if (!lifted) return;
      const { el, top, bottom } = scroller();
      const by = at.y < top + EDGE ? at.y - (top + EDGE) : at.y > bottom - EDGE ? at.y - (bottom - EDGE) : 0;
      if (by) {
        const was = el.scrollTop;
        el.scrollBy(0, Math.sign(by) * Math.min(16, 2 + Math.abs(by) / 3));
        if (el.scrollTop !== was) { lifted.targets = targets(); follow(); }
      }
      lifted.edging = requestAnimationFrame(edge);
    };
    const lift = () => {
      clearTimeout(rest);
      if (lifted) return;
      const layer = document.body.appendChild(document.createElement('div'));
      layer.className = 'handling nodrop';
      layer.popover = 'manual';                    // (drawn over everything, the sheet too)
      layer.innerHTML = '<div class="handheld"></div>';
      layer.showPopover?.();
      const copy = layer.firstElementChild;
      copy.append(handle.cloneNode(true), Object.assign(document.createElement('span'), { textContent: handle.dataset.name || '' }));
      lifted = { layer, copy, to: null, targets: targets(), size: copy.getBoundingClientRect() };
      layer.addEventListener('wheel', (e) => { e.preventDefault(); scroller().el.scrollBy(0, e.deltaY); lifted.targets = targets(); follow(); }, { passive: false });
      getSelection()?.removeAllRanges();
      handle.closest('tr, .model, .head')?.setAttribute('data-lifted', '');
      follow();
      lifted.edging = requestAnimationFrame(edge);
    };
    const moved = (e) => {
      if (e.pointerId !== down.pointerId) return;
      at = { x: e.clientX, y: e.clientY };
      if (!lifted) {
        const far = Math.hypot(at.x - start.x, at.y - start.y);
        if (finger) { if (far > SLOP) stop(); return; }           // (the finger is scrolling)
        if (far < LIFT) return;
        lift();
      }
      if (!frame) frame = requestAnimationFrame(follow);
    };
    const letGo = (e) => {
      if (e.pointerId !== down.pointerId) return;
      if (e.type === 'pointerup' && lifted) { at = { x: e.clientX, y: e.clientY }; follow(); }
      stop(e.type === 'pointerup' && lifted ? lifted.to : null);
    };
    const key = (e) => { if (e.key === 'Escape' && lifted) { e.preventDefault(); e.stopPropagation(); stop(); } };
    const still = (e) => { if (lifted && e.cancelable) e.preventDefault(); };          // (a finger carrying something does not scroll the page)
    const noMenu = (e) => e.preventDefault();
    const away = () => stop();
    const listen = (on) => {
      const way = on ? 'addEventListener' : 'removeEventListener';
      window[way]('pointermove', moved, true);
      window[way]('pointerup', letGo, true);
      window[way]('pointercancel', letGo, true);
      window[way]('keydown', key, true);
      window[way]('blur', away);
      window[way]('touchmove', still, { capture: true, passive: false });
      window[way]('contextmenu', noMenu, true);
    };
    function stop(to = null) {
      clearTimeout(rest);
      cancelAnimationFrame(frame);
      listen(false);
      if (!lifted) return;
      const was = lifted;
      lifted = null;
      cancelAnimationFrame(was.edging);
      was.to?.el.removeAttribute('data-over');
      handle.closest('tr, .model, .head')?.removeAttribute('data-lifted');
      was.layer.remove();
      // (The click a mouse makes as it is let go is no click on what lies there: nothing is opened by a carry.)
      const click = (e) => { e.preventDefault(); e.stopPropagation(); };
      window.addEventListener('click', click, { capture: true, once: true });
      setTimeout(() => window.removeEventListener('click', click, true), ms('--t-2'));
      if (!to || box.value === to.el.dataset.drop) return;
      box.value = to.el.dataset.drop;
      box.dispatchEvent(new Event('input', { bubbles: true }));
      box.dispatchEvent(new Event('change', { bubbles: true }));
      window.announce?.(`Moves to ${text(to.el.dataset.drop)} when you save.`);
    }
    listen(true);
    if (finger) rest = setTimeout(lift, ms('--t-hold'));
  }
  document.addEventListener('pointerdown', (e) => {
    const handle = e.target.closest?.('[data-carry]');
    if (handle && document.body.classList.contains('editing')) takeUp(e, handle);
  });

  // A tag's color, picked: its mark and its tag on each file take it at once, and give it back with Undo.
  const tinted = () => form.querySelectorAll('input[data-tint]:checked').forEach((picked) => {
    const tag = picked.name.match(/^t(\d+)-color$/)?.[1];
    document.querySelectorAll(`[data-tagmark], .tagdot[data-tag="${tag}"]`).forEach((mark) => mark.style.setProperty('--tint', picked.dataset.tint));
  });
  form.addEventListener('change', (e) => { if (e.target.matches('input[data-tint]')) tinted(); });
  form.addEventListener('reset', () => setTimeout(tinted));

  // Where something is to be moved, in a box too short to say it all ("Athletics / Football / Film"): its end is shown, the
  // folder itself, once the box is left. (With Undo, it is read from its start again, as the page drew it.)
  const ended = (box) => { if (box !== document.activeElement) { box.scrollLeft = box.hasAttribute('data-changed') ? box.scrollWidth : 0; box.title = box.scrollWidth > box.clientWidth ? box.value : ''; } };
  ['change', 'focusout'].forEach((type) => form.addEventListener(type, (e) => { if (e.target.matches('.iconbox > input[name$="-in"]')) setTimeout(() => ended(e.target)); }));
  form.addEventListener('reset', () => setTimeout(() => form.querySelectorAll('.iconbox > input[name$="-in"][title]').forEach(ended)));

  // What goes with a folder marked for deletion, as the question before Save says it (its label's data-says): what will
  // be under it once the Save's moves are made, as the server makes them. Each row of the list, and the folder open at
  // its own level, ends where its Folder box says (a folder named there as the page drew it, wherever that folder goes
  // itself), except one marked for deletion, which stays where it is; what is in a folder and is no row of its own goes
  // with it (its Delete's value says how many files and folders were in it as drawn). Only the outermost folder marked
  // says what goes: one in it goes with it, unsaid.
  const words = (said) => said.split('/').map((p) => p.trim().normalize('NFKC').toLowerCase()).filter(Boolean).join(' / ');
  const over = (path) => path.slice(0, Math.max(0, path.lastIndexOf(' / ')));          // (the folder a folder is in: '' at the top)
  const many = (n, one) => (n ? `${n} ${one}${n === 1 ? '' : 's'}` : '');
  const recount = () => {
    const marked = [...form.querySelectorAll('label.remove[data-path] input:checked')];
    if (!marked.length) return;            // (the question asks of those marked alone: one marked again is counted again)
    const rows = [...form.querySelectorAll('input[name$="-in"]')].filter((box) => /^[fo]\d+-in$/.test(box.name)).map((box) => {
      const remove = form.elements[box.name.replace(/-in$/, '-remove')];
      const folder = box.name.startsWith('o');
      const [files, folders] = folder ? (remove?.value || '0:0').split(':').slice(0, 2).map(Number) : [1, 0];
      const at = words(box.defaultValue);
      return { folder, path: folder ? words(remove?.closest('label')?.dataset.path || '') : '', at, to: remove?.checked ? at : words(box.value), files, folders };
    }).filter((row) => !row.folder || row.path);
    const folders = new Map(rows.filter((row) => row.folder).map((row) => [row.path, row]));
    const ends = (path) => (folders.has(path) ? folders.get(path).to : over(path));         // (where a folder goes: as its row's box says, or with the one it is in)
    const chain = (from) => { const up = []; for (let at = from; at && !up.includes(at); at = ends(at)) up.push(at); return up; };
    rows.forEach((row) => { row.own = [row.files, row.folders]; });           // (a folder's own: what is in it that is no row of the list)
    rows.forEach((row) => {
      let holder = null;
      for (let at = row.at; at && !holder; at = over(at)) holder = folders.get(at) || null;
      if (holder) { holder.own[0] -= row.files; holder.own[1] -= row.folder ? row.folders + 1 : 0; }
    });
    const paths = new Set(marked.map((box) => words(box.closest('label').dataset.path)));
    marked.forEach((box) => {
      const label = box.closest('label');
      const it = folders.get(words(label.dataset.path));
      if (!it) return;
      const outer = !chain(it.to).some((at) => paths.has(at));
      let [files, count] = it.own;
      rows.forEach((row) => {
        if (row !== it && chain(row.folder ? row.path : row.to).includes(it.path)) {
          files += row.folder ? row.own[0] : 1;
          count += row.folder ? row.own[1] + 1 : 0;
        }
      });
      const said = [many(files, 'file'), many(count, 'folder')].filter(Boolean).join(' and ');
      label.dataset.says = outer && said ? `${label.dataset.name} goes with what is in it: ${said}.` : '';
      label.toggleAttribute('data-fileless', !outer || files <= 0);
    });
  };
  ['input', 'change'].forEach((type) => form.addEventListener(type, (e) => { if (e.target.matches('input[name$="-in"], label.remove input')) recount(); }));
  form.addEventListener('reset', () => setTimeout(recount));
  recount();                      // (a page drawn again with its boxes as they were left, by the browser)

  // A manager added: their chip, before the box, with what the server said of how they stand (its title; Disabled). Its
  // box is ticked as the page did not draw it, so that Save and Undo count it as the change it is.
  document.addEventListener('picked', (e) => {
    const line = e.target.closest('[data-adds]');
    if (!line || !form.contains(line)) return;
    const f = e.detail;
    const chip = document.createElement('span');
    chip.className = 'has new';
    chip.innerHTML = `<span class="ref"${f.says ? ` title="${esc(f.says)}"` : ''}>${f.mark}<span>${esc(f.name)}</span></span>${f.off ? '<span class="tag off">Disabled</span>' : ''}`
      + `<input type="checkbox" name="${esc(line.dataset.adds)}" value="${esc(f.key)}" hidden>`
      + `<label class="drop" title="Not added after all"><input type="checkbox" aria-label="Do not add ${esc(f.name)}">×</label>`;
    e.target.before(chip);
    const box = chip.querySelector('input[hidden]');
    box.checked = true;
    box.dispatchEvent(new Event('change', { bubbles: true }));
    window.announce?.(`${f.name} will be added when you save.`);
  });
  form.addEventListener('change', (e) => {
    const chip = e.target.closest('.has.new');
    if (!chip || e.target.hidden) return;
    const line = chip.closest('[data-adds]');
    chip.remove();
    form.dispatchEvent(new Event('input'));          // (the form looks again at whether it has changed: the chip's box went with it)
    line.querySelector('input[data-finds]')?.focus();
  });
  form.addEventListener('reset', () => form.querySelectorAll('.has.new').forEach((chip) => chip.remove()));
})();
