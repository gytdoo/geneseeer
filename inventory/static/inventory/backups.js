// Settings → Backups, in the browser.
(() => {
  // Download asks first which of the larger parts go into the file (#downloadbox), as Print asks what goes on the page.
  // (The database, each building's map file and the models list are in every backup, and so in every file: no box asks.
  // What may be left out is the rest, and the file restores a server with or without it: the dialog says so in a line
  // that stays as it is, so that checking a box moves nothing but the size on the button.)
  const box = document.getElementById('downloadbox');
  if (box) {
    // (As the page says sizes, server_page.size: a part with something in it is never "0 KB".)
    const size = (n) => (n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(1)} GB` : n < 1024 ** 2 ? `${n > 0 ? Math.max(1, Math.round(n / 1024)) : 0} KB` : `${(n / 1024 ** 2).toFixed(1)} MB`);
    const CORE = ['database', 'buildings', 'models'];
    let sizes = {};
    const boxes = () => [...box.querySelectorAll('input[name=part]')];
    const follow = () => {
      const chosen = boxes().filter((b) => b.checked && !b.disabled);
      const total = [...CORE, ...chosen.map((b) => b.value)].reduce((sum, key) => sum + (sizes[key] || 0), 0);
      box.querySelector('[data-total]').textContent = `(${size(total)})`;
      box.querySelector('[data-if-log]').hidden = !chosen.some((b) => b.value === 'log');
    };
    box.addEventListener('change', follow);
    box.addEventListener('click', (e) => {
      const pick = e.target.closest('[data-pick]');
      if (!pick) return;
      boxes().forEach((b) => { b.checked = !b.disabled && pick.dataset.pick === 'all'; });
      follow();
    });
    document.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-download]');
      if (!b || b.disabled) return;
      sizes = JSON.parse(b.dataset.sizes);
      box.querySelector('input[name=action]').value = `backup_download:${b.dataset.download}`;
      box.querySelector('[data-when]').textContent = `The backup of ${b.dataset.when} as one .zip file. Uncheck a part to leave it out.`;
      boxes().forEach((part) => {
        const held = part.value in sizes;
        part.disabled = !held;
        part.checked = held;
        part.closest('label').classList.toggle('absent', !held);
        box.querySelector(`[data-size="${part.value}"]`).textContent = held ? size(sizes[part.value]) : 'Not in it';
      });
      box.querySelector('input[type=password]').value = '';
      follow();
      box.showModal();
      // (As the app's own questions: the keyboard starts in the password's box, and Enter sends. Not where a keyboard
      // would come up over the choices, a touch screen.)
      if (!window.matchMedia('(pointer: coarse)').matches) box.querySelector('input[type=password]').focus();
    });
    box.querySelector('[data-close]').addEventListener('click', () => box.close());
    box.querySelector('form').addEventListener('submit', (e) => {
      const typed = box.querySelector('input[type=password]');
      if (!typed.value) { e.preventDefault(); typed.focus(); return; }          // (nothing is sent without it: the keyboard goes to its box, as in the app's own questions)
      setTimeout(() => box.close(), 50);          // (the file comes; the page stays as it is)
    });
  }
  // With Edit on: what goes with how often (a weekday with every week, a day of the month with every month, a time of
  // day with each but every hour), and under History, how a history taken that often thins out. (Undo puts the boxes
  // back as they were: so, these.)
  const every = document.querySelector('select[name=backup_every]');
  if (every) {
    const thins = document.querySelector('[data-thins]');
    const show = () => {
      document.querySelectorAll('[data-if-every]').forEach((el) => { el.hidden = !el.dataset.ifEvery.split(' ').includes(every.value); });
      if (thins) thins.textContent = JSON.parse(thins.dataset.thins)[every.value];
    };
    every.addEventListener('change', show);
    every.form?.addEventListener('reset', () => setTimeout(show));
    show();
  }
})();
