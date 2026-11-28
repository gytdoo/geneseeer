/* The setup page's restore (security.restored_here): a backup restored in place of making the first admin account, an
   installation moved here from another server. The backup, chosen or dropped on its box (a dropzone: ui.js), goes up at
   once. Its box fills as it goes ("Uploading 42%…"), then says that it is being restored, and nothing else on the page
   can be pressed meanwhile. The server answers with where to go next (the login page; this page again, where the
   backup has no admin account), or why it was not restored, which is said over the box, ready for another. One too
   large to send is said at once, and not sent (data-most). Once all of it has gone up, the server may be restoring
   it: a connection lost then, or an answer that is not the server's own (a proxy's error page), says that whether it
   was restored is not known, and to reload the page, never that nothing was changed. */
(() => {
  const form = document.querySelector('form[data-restore]');
  if (!form) return;
  const box = form.elements.backup;
  const zone = box.closest('label');
  const words = zone.querySelector('span:not(.ico)');            // (its words: its icon is a span too)
  const asked = words.textContent;
  const aloud = form.querySelector('[role=status]');            // (what a screen reader is told: as it begins, and as it is restored)
  const others = [...document.querySelectorAll('main form')].filter((f) => f !== form);
  const RESTORING = 'Restoring… This can take a minute.';
  // How it stands: its box filled to how far it has gone up (part, a share), and saying so; nothing else pressed meanwhile.
  const stand = (busy, said = asked, part = '') => {
    if (busy) zone.setAttribute('aria-busy', 'true'); else zone.removeAttribute('aria-busy');
    zone.inert = busy;
    others.forEach((f) => { f.inert = busy; });
    words.textContent = said;
    if (part) zone.style.setProperty('--part', part); else zone.style.removeProperty('--part');
  };
  // What went wrong, over the box (head: what happened, which is that it was not restored unless it says otherwise): one
  // such at a time, the page's own (a form sent without this script) among them.
  const refused = (text, head = 'Not restored.') => {
    const was = form.previousElementSibling;
    if (was?.matches('.notice.bad')) was.remove();
    if (!text) return;
    const notice = document.createElement('p');
    notice.className = 'notice bad';
    notice.setAttribute('role', 'alert');
    notice.innerHTML = `<strong>${window.UI.esc(head)}</strong> ${window.UI.esc(text)}`;
    form.before(notice);
  };
  // The box ready for another, with the keyboard back on it, and why over it.
  const fail = (text, head) => {
    stand(false);
    aloud.textContent = '';
    box.value = '';
    box.dispatchEvent(new Event('change', { bubbles: true }));          // (its label says no file is chosen: ui.js)
    refused(text, head);
    box.focus();
  };
  let sent = false;                     // (all of it has gone up: the server may be restoring it)
  // Gone wrong with no answer of the server's own (head: what happened). Before all of it had gone up, it was not taken
  // in, and can be sent again; after, whether it was restored is not known.
  const unknown = (head) => fail(sent ? 'It happened while the backup was being restored, so it may or may not have been restored. Reload the page to see.'
    : 'The upload did not finish. Try again.', head);
  const send = () => {
    const data = new FormData(form);
    refused('');
    sent = false;
    stand(true, 'Uploading…', '0%');
    aloud.textContent = 'Uploading the backup.';
    const xhr = new XMLHttpRequest();
    xhr.open('POST', location.pathname);
    xhr.setRequestHeader('X-Requested-With', 'fetch');
    xhr.responseType = 'json';
    xhr.upload.addEventListener('progress', (e) => {
      if (!e.lengthComputable) return;
      const part = Math.floor((e.loaded / e.total) * 100);
      stand(true, part < 100 ? `Uploading ${part}%…` : RESTORING, `${part}%`);
    });
    xhr.upload.addEventListener('load', () => { sent = true; stand(true, RESTORING, '100%'); aloud.textContent = 'Restoring the backup.'; });
    xhr.addEventListener('load', () => {
      const out = xhr.response;
      if (out?.ok && out.go) location.assign(out.go);           // (it goes on saying it is being restored until the next page is there)
      else if (typeof out?.message === 'string') fail(out.message);           // (the server's own answer: not restored)
      else if (xhr.status === 413) fail('The file is larger than the server accepts. Nothing was changed.');
      else unknown(`The server answered with an error (${xhr.status}).`);
    });
    xhr.addEventListener('error', () => unknown('The connection was lost.'));
    xhr.send(data);
  };
  box.addEventListener('change', () => {
    if (!box.files.length) return;
    const tooLarge = window.tooLarge([...box.files], box.dataset);
    if (tooLarge) fail(tooLarge); else send();
  });
  // Brought back by Back as it was left (sent, and on its way, or gone on to the login page), it is drawn afresh.
  addEventListener('pageshow', (e) => { if (e.persisted) location.reload(); });
})();
