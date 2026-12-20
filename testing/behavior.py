"""What only a browser can try: the pieces of the interface, used.

    python3 testing/behavior.py http://localhost:8000 NAME

NAME is an admin's login there (its password: GENESEEER_PASSWORD, or it is asked for). It sorts and narrows
lists, opens menus and the dialog, types and saves and undoes, leaves with something unsaved (each of the three
answers), saves with Ctrl+S and with Enter, closes things with Esc, marks rows for deletion, and leaves the main pages alone
for a second each to see that they are still, saying of each thing whether it went as it should; the exit code says whether
all of it did. The map has a check of its own: maptools.py.

It types into the first person's role and saves it, then puts back what was there, and changes nothing else (where
it presses Add or Save on a form, what would be sent is caught on its way and looked at instead): run it against a
copy for trying things, not one that is in use. The copy needs a building with two floors, a few hundred devices,
a few people (one with a device assigned), a room type that no room has, a backup, a file in Downloads, and the
design reference (/design/). A browser must be listening first: see browser.py.

The automated tests read what the server sends; the crawl (crawl.py) looks at the pages; this presses things.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import Browser, password_for         # noqa: E402  (found beside this file, however it was started)

TYPE = "(() => {{ const box = {box}; box.value = {text}; box.dispatchEvent(new Event('input', {{bubbles: true}})); }})()"
# What a Save would send is caught on its way (nothing reaches the server) and kept in window.caught: every value sent under NAME.
CATCH = """(() => {{ window.caught = null; const real = window.fetch;
  window.fetch = (url, how) => (how && how.method === 'POST'
    ? (window.caught = how.body.getAll({name}), Promise.resolve(new Response(JSON.stringify({{ok: false, message: 'Caught by the check.'}}), {{headers: {{'Content-Type': 'application/json'}}}})))
    : real(url, how)); }})()"""
# The same, for a save the server answers by asking for the admin's password first (as it does for logins and what
# they may do): the first is answered so, and what the save sends then, as "confirm-password", is caught.
ASKED = """(() => { window.caught = null; let posts = 0; const real = window.fetch;
  window.fetch = (url, how) => {
    if (!(how && how.method === 'POST')) return real(url, how);
    posts += 1;
    window.caught = how.body.getAll('confirm-password');
    const out = posts === 1 ? {ok: false, password: true, message: 'Type your password to save this.'} : {ok: false, message: 'Caught by the check.'};
    return Promise.resolve(new Response(JSON.stringify(out), {headers: {'Content-Type': 'application/json'}}));
  }; })()"""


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
        page.size(1440, 900)
        q = page.js

        # ---- a list the server narrows and sorts: in place
        page.editing(False)
        page.go('/inventory/?view=list')
        q("document.querySelector('th a.sort').click()")
        page.wait(1.2)
        check('a heading sorts the list in place, and the address follows', 'sort=' in q('location.search'))
        check('...and says which way', q("document.querySelector('th[aria-sort]')?.getAttribute('aria-sort')") in ('ascending', 'descending'))
        # (The panel is a stack, as the map's is: a type is a level down, its heading coming in under the front's line.)
        kind = q("document.querySelectorAll('#stack a.pick[data-set^=\"kind=\"]')[2]?.querySelector('b')?.textContent || ''")
        q("document.querySelectorAll('#stack a.pick[data-set^=\"kind=\"]')[2].click()")
        page.wait(1.2)
        check('a type in the panel opens it a level down, in place, and the address follows', ('kind=' in q('location.search'), q("document.querySelector('#stack .head h2')?.textContent")), (True, kind))
        check('...what it left said aloud for whoever cannot see it', 'item' in q("document.getElementById('livestatus').textContent"))
        check('...with the front over it as a line that leads back up', q("document.querySelector('#stack .levels > a.layer:not(.pick)')?.dataset.layer"), 'building:all')
        check('...and the other types folded away behind it, its heading unfolding them', (q("document.querySelector('#stack details.folds')?.open"), q("document.querySelector('#stack details.folds > summary.head h2')?.textContent")), (False, kind))
        q("document.querySelector('#stack a.pick[data-set=\"where=map\"]').click()")
        page.wait(1.2)
        check('a filter under it narrows the list, is marked as chosen, and the bar over the list says so',
              ('where=map' in q('location.search'), q("document.querySelector('#stack a.pick[data-set=\"where=map\"]')?.getAttribute('aria-current')"), q("document.querySelector('.listbar .count .tag') !== null")), (True, 'true', True))
        q("document.querySelector('#stack .levels > a.layer:not(.pick)').click()")
        page.wait(1.2)
        check('the line leads back up to the front, which switches buildings again', ('kind=' in q('location.search'), q("document.querySelector('#stack :is(summary, div).head h2')?.textContent")), (False, 'All buildings'))        # (the buildings about it, or folded behind it past six)
        q("document.querySelector('.listbar .clear').click()")
        page.wait(1.5)

        # ---- the bar's search leads on to the whole list of who was found
        page.go('/people/')
        someone = (q("document.querySelector('table.list tbody tr .what div a')?.textContent.trim() || ''")).split(' ')[-1]
        q(f"(() => {{ const b = document.getElementById('find'); b.focus(); b.value = {json.dumps(someone)}; b.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
        page.wait(1.5)
        more = "document.querySelector('#findresults .allin a[href^=\"/people/?q=\"]:not([hidden])')"
        check('someone found by the search is one step from the list of everyone found', (bool(someone), q(f"{more} !== null")), (True, True))
        parts = lambda: json.loads(q("JSON.stringify([...document.querySelectorAll('#findresults .part')].map((part) => [part.querySelector('h3').firstChild.textContent.trim(), parseInt(part.querySelector('h3 em').textContent, 10), part.querySelectorAll('a').length, part.querySelector('.rest')?.textContent || '']))"))
        check('what is found stands in parts, each under its name and how many it holds, with what was typed marked in it',
              ([name for name, *_ in parts()][:1], all(n == rows or (rows == 5 and rest == f'Show {n - 5} more') for _, n, rows, rest in parts()), q("document.querySelector('#findresults .what mark')?.textContent.toLowerCase()")), (['People'], True, someone.lower()))
        # (A search that finds many of several kinds: the rest of one is listed where its button stood, and the arrow keys go on from there.)
        q("(() => { const b = document.getElementById('find'); b.focus(); b.value = 'er'; b.dispatchEvent(new Event('input', {bubbles: true})); })()")
        page.wait(1.5)
        long = next((n for n, (_, _, _, rest) in enumerate(parts()) if rest), None)
        if long is not None:
            before = sum(rows + bool(rest) for _, _, rows, rest in parts()[:long])
            for _ in range(before + 6):
                page.key('ArrowDown')
            on = "document.querySelector('#findresults [aria-selected=true]')"
            check('...the rest of a kind is a press away', q(f"{on}.className"), 'rest')
            page.key('Enter')
            page.wait(0.3)
            check('...listed where the button stood, the keyboard on the first of them and still in the box',
                  (parts()[long][1] == parts()[long][2], parts()[long][3], q(f"[...{on}.closest('.part').querySelectorAll('a')].indexOf({on})"), q("document.activeElement.id"), q("document.getElementById('findresults').hidden")), (True, '', 5, 'find', False))
        q(f"(() => {{ const b = document.getElementById('find'); b.focus(); b.value = {json.dumps(someone)}; b.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
        page.wait(1.5)
        q(f"{more}?.click()")
        page.wait(1.5)
        check('...which is People, narrowed to what was typed and saying so', (q('location.pathname'), q("(document.querySelector('.listbar .count .tag')?.textContent || '').includes(" + json.dumps(someone) + ")")), ('/people/', True))

        # ---- a list that is all on the page: sorted there
        page.go('/design/')
        names = lambda: json.loads(q("JSON.stringify([...document.querySelectorAll('#list tbody tr td:first-child a')].map((a) => a.textContent))"))
        q("document.querySelectorAll('#list th .sort')[2].click()")
        up = names()
        q("document.querySelectorAll('#list th .sort')[2].click()")
        check('a list on the page sorts by a heading, numbers as numbers', up, ['Wall Clock', 'Printer', 'Switch', 'Camera', 'Access Point'])
        check('...and the other way when pressed again', names(), up[::-1])
        # (A box that folds and grows, as notes are typed in, sorts by what is typed in it now, as any box does.)
        q("""[...document.querySelectorAll('#list tbody tr')].forEach((row, at) => { const box = document.createElement('textarea'); box.defaultValue = String(at); row.cells[2].replaceChildren(box); box.value = String(9 - at); })""")
        q("document.querySelectorAll('#list th .sort')[2].click()")
        check('...and by what is typed in its boxes now, notes too', names(), up)

        # ---- menus and the dialog
        q("document.querySelector('#menus details.menu > summary').click()")
        check('a menu opens', q("document.querySelector('#menus details.menu').open"))
        q('document.body.click()')
        check('...and closes at a press elsewhere', q("document.querySelector('#menus details.menu').open"), False)
        q("document.querySelector('button[data-ask]').click()")
        page.wait(0.4)
        check('a button that asks first opens the dialog', q("document.getElementById('askbox').open"))
        check('...with the safe button under the keyboard', q('document.activeElement.dataset.do'), 'cancel')
        q("document.querySelector('#askbox [data-do=cancel]').click()")
        check('...and Cancel closes it', q("document.getElementById('askbox').open"), False)

        # ---- typing, undoing and saving
        page.editing(True)
        page.go('/people/')
        check('editing: the page says so', q("document.body.classList.contains('editing') && document.getElementById('editmode').checked"))
        check('Save sleeps until something is changed', q("document.getElementById('savebtn').disabled"))
        check('...and, asleep, still says why to a pointer that rests on it (its title)',
              q("(() => { const b = document.getElementById('savebtn'); const r = b.getBoundingClientRect(); const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return Boolean(b.title) && Boolean(hit) && (hit === b || b.contains(hit)); })()"))
        role = "document.querySelector('table.list tbody tr [name$=\"-role\"]')"
        was = q(role + '.value')
        typed = lambda text: (q(TYPE.format(box=role, text=json.dumps(text))), page.wait(0.6))
        typed('Changed by the check')
        check('typing wakes Save and Undo', q("!document.getElementById('savebtn').disabled && !document.getElementById('undobtn').disabled"))
        q("document.getElementById('undobtn').click()")
        page.wait(0.6)
        check('Undo puts it back', q(role + '.value'), was)
        typed('Changed by the check')
        q("document.getElementById('savebtn').click()")
        page.wait(2.5)
        check('Save saves, and the page comes back with it', q(role + '.value'), 'Changed by the check')
        check('...and says so', q("document.querySelector('.stage .notice.good') !== null"))
        typed(was)
        q("document.getElementById('savebtn').click()")
        page.wait(2.5)
        check('(what was there is put back)', q(role + '.value'), was)
        typed('Not saved')
        q("document.querySelector('.topbar nav a[href=\"/inventory/\"]').click()")
        page.wait(0.6)
        check('leaving with something unsaved asks first', q("document.getElementById('leaveask').open"))
        q("document.querySelector('#leaveask [data-do=discard]').click()")
        page.wait(1.5)
        check('...and Discard goes on', q('location.pathname'), '/inventory/')
        page.go('/settings/types/')
        q("document.querySelector('details.menu.add > summary').click()")
        check('Add opens its form over the list', q("getComputedStyle(document.querySelector('details.menu.add .pop.form')).display"), 'block')

        # ---- changed where it is shown: a type's badge, a color's swatch, a person's photo
        check('...and the form offers the icons a type can have, to pick one from', q("document.querySelectorAll('details.menu.add .icons [role=radio]').length") > 5)
        q("document.querySelector('details.menu.add > summary').click()")
        badge = "document.querySelector('table.list button.badge')"
        check('while editing, a type has no column for its icon or its color: its badge is the button for both',
              q(f"{badge} !== null && !document.querySelector('table.list td > select[name$=\"-icon\"]') && !document.querySelector('table.list td > input[type=color]')"))
        q(f"{badge}.click()")
        page.wait(0.5)
        check('pressing a badge opens its color and its icons, right under it',
              q(f"(() => {{ const box = document.querySelector('.pop:popover-open'); if (!box) return false; const r = box.getBoundingClientRect(), b = {badge}.getBoundingClientRect();"
                " return !CSS.supports('top', 'anchor(bottom)') || (Math.abs(r.left - b.left) < 3 && r.top > b.bottom - 2 && r.top < b.bottom + 20); })()"))
        was = q(f"{badge}.innerHTML")
        q("[...document.querySelectorAll('.pop:popover-open .icons [role=radio]')].find((b) => b.getAttribute('aria-checked') !== 'true').click()")
        page.wait(0.3)
        check('...picking an icon changes the badge at once, marks its row and wakes Save',
              q(f"{badge}.innerHTML !== {json.dumps(was)} && {badge}.closest('tr').hasAttribute('data-changed') && !document.getElementById('savebtn').disabled"))
        q(CATCH.format(name=json.dumps(q("document.querySelector('.pop:popover-open input[name$=\"-icon\"]').name"))))
        q("document.getElementById('savebtn').click()")
        page.wait(0.8)
        check('...and the icon picked is what a Save sends', len(q('window.caught') or []), 1)
        q("document.querySelector('.pop:popover-open')?.hidePopover(); document.getElementById('undobtn').click()")
        page.wait(0.5)
        check('...Undo puts the badge back', q(f"{badge}.innerHTML"), was)
        page.go('/settings/types/rooms/')
        swatch = "document.querySelector('table.list.editing td .what > input[type=color]')"
        check('a room type has no column for its color: its swatch, before its name, is the box that changes it', q(f"{swatch} !== null && document.querySelectorAll('table.list.editing > thead th').length"), 4)
        q(f"(() => {{ const box = {swatch}; box.value = '#123456'; box.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
        check('...and a color changed there marks its row and wakes Save', q(f"{swatch}.closest('tr').hasAttribute('data-changed') && !document.getElementById('savebtn').disabled"))
        q("document.getElementById('undobtn').click()")
        page.wait(0.4)
        page.go('/people/')
        page.go(q("document.querySelector('.stage a[href^=\"/people/\"]').getAttribute('href')"))
        photo = "document.querySelector('.head label.pic')"
        check('a person\'s photo (or their initials) is pressed to choose one', q(f"{photo} !== null && {photo}.querySelector('input[type=file]') !== null"))
        q(f"(() => {{ const made = new DataTransfer(); const dot = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='), (c) => c.charCodeAt(0));"
          f" made.items.add(new File([dot], 'face.png', {{type: 'image/png'}})); const box = {photo}.querySelector('input[type=file]'); box.files = made.files; box.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")
        page.wait(0.4)
        check('...the one chosen is shown in its place at once, before any Save', q(f"Boolean({photo}.querySelector('.avatar img')?.src.startsWith('blob:')) && {photo}.hasAttribute('data-chosen')"))
        q("document.getElementById('undobtn').click()")
        page.wait(0.5)
        check('...and Undo puts back what was there', q(f"!{photo}.hasAttribute('data-chosen') && !{photo}.querySelector('.avatar img[src^=\"blob:\"]')"))

        # ---- rows that end with an empty one: a model's links
        page.go('/inventory/')
        page.go(q("document.querySelector('.stage a[href^=\"/inventory/models/\"]').getAttribute('href')"))
        rows = "document.querySelector('[data-more]:has([name$=\"-linkurl\"])')"
        there = q(f"{rows}.children.length")
        check('a model\'s links are a line each, a name and an address, and one empty line for the next', q(f"{rows}.lastElementChild.querySelectorAll('input, textarea').length === 2 && [...{rows}.lastElementChild.querySelectorAll('input, textarea')].every((box) => !box.value)"))
        q(f"(() => {{ const box = {rows}.lastElementChild.querySelector('[name$=\"-linkurl\"]'); box.value = 'https://example.org/guide'; box.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
        check('...typed in, the empty line is followed by another', q(f"{rows}.children.length"), there + 1)
        check('...which is empty, and changes nothing by being there', q(f"[...{rows}.lastElementChild.querySelectorAll('input, textarea')].every((box) => !box.value && !box.hasAttribute('data-changed') && !box.parentElement.dataset.said)"))
        q(f"(() => {{ const box = {rows}.children[{there - 1}].querySelector('[name$=\"-linklabel\"]'); box.value = 'Guide'; box.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
        check('...and typing more in a line that is no longer the last adds nothing', q(f"{rows}.children.length"), there + 1)
        check('...Save is awake', q("!document.getElementById('savebtn').disabled"))
        q("document.getElementById('undobtn').click()")
        page.wait(0.4)
        q("document.querySelector('#askbox[open] [data-do=ok]')?.click()")
        page.wait(0.4)
        check('...and Undo takes the added line away again', q(f"{rows}.children.length === {there} && document.getElementById('savebtn').disabled"))

        # ---- a list sorted on the page is not a page that was changed
        page.go('/settings/buildings/')
        floors = "[...document.querySelectorAll('#results tr.under table')].find((t) => t.tBodies[0].rows.length > 1)"
        if q(floors + ' !== undefined'):
            under = floors + ".closest('tr.under')"
            q(f"{under}.previousElementSibling.querySelector('a.opens').click()")
            check('a row opens what is under it (a building, its floors)', q(f"!{under}.hidden && {under}.previousElementSibling.querySelector('a.opens').getAttribute('aria-expanded')"), 'true')
            page.go('/settings/buildings/')
            check('...and it is still open when the page is drawn again', q(f"!{under}.hidden"))
            order = lambda: q(f"[...{floors}.tBodies[0].rows].map((r) => r.querySelector('input')?.value).join('|')")
            before = order()
            q(floors + ".querySelector('th .sort').click()")
            if order() == before:
                q(floors + ".querySelector('th .sort').click()")
            check('a list of boxes sorts on the page', order() != before)
            check('...and that alone leaves nothing to save', q("document.getElementById('savebtn').disabled && !document.querySelector('form.dirty')"))
            q(f"{under}.previousElementSibling.querySelector('a.opens').click()")
            check('...and the row shuts again', q(f"{under}.hidden"))
        else:
            check('a building with two floors to sort (the copy has none)', False)
        page.editing(False)
        page.go('/settings/buildings/')
        q("document.querySelector('#results tr.under th .sort').click()")
        check('with Edit off, a list still sorts', q("document.querySelector('#results tr.under th[aria-sort]') !== null"))
        # (A floor's Add form comes after the building's in the page: Enter would press Add building, to a browser.)
        opens = "(() => { const row = document.querySelector('#results tr.under'); if (row.hidden === %s) row.previousElementSibling.querySelector('a.opens').click(); })()"
        q(opens % 'true')            # (the first building's floors, open)
        q("document.querySelector('#results tr.under:not([hidden]) details.menu.add > summary').click()")
        floor = "document.querySelector('#results tr.under:not([hidden]) details.menu.add[open] input[name$=\"-newfloor\"]')"
        adds = q(f"{floor}.closest('.pop').querySelector('button[name=adding]').value")          # (read first: the browser's press of the page's first button shuts this menu)
        q(TYPE.format(box=floor, text=json.dumps('Typed, then Enter')))
        q(CATCH.format(name=json.dumps('adding')))
        q(f"{floor}.focus()")
        page.key('Enter')
        page.wait(0.8)
        check("Enter in an Add form's box presses that form's Add, not the page's first", q('JSON.stringify(window.caught)'), json.dumps([adds]))
        q("document.querySelectorAll('form.dirty').forEach((f) => { f.reset(); f.classList.remove('dirty'); })")
        q(opens % 'false')           # (and shut again)

        # ---- a save that takes the admin's own password: asked for in the dialog, and sent along with the save
        page.editing(True)
        page.go('/settings/')
        q(ASKED)
        q("document.querySelector('details.menu.add > summary').click()")
        for box, text in (('newlogin-username', 'only-a-check'), ('newlogin-password1', 'Only-a-check-26'), ('newlogin-password2', 'Only-a-check-26')):
            q(TYPE.format(box=f"document.querySelector('.pop.form [name={box}]')", text=json.dumps(text)))
        q("document.querySelector('.pop.form button[type=submit]').click()")
        page.wait(1)
        check('a save that takes your password asks for it', q("document.getElementById('askbox').open && !document.getElementById('askpass').hidden"))
        q(TYPE.format(box="document.querySelector('#askpass input')", text=json.dumps('typed in the dialog')))
        q("document.querySelector('#askbox [data-do=ok]').click()")
        page.wait(1)
        check('...and the password typed there is sent with the save', 'typed in the dialog' in (json.loads(q('JSON.stringify(window.caught)')) or []))
        q("document.getElementById('undobtn').click()")
        page.wait(0.4)
        check('Undo of more than one change asks first', q("document.getElementById('askbox').open"))
        q("document.querySelector('#askbox [data-do=ok]').click()")
        page.wait(0.4)
        check('...and then lets go of all of them', q("document.getElementById('savebtn').disabled && !document.querySelector('form.dirty')"))

        # ---- a dialog opened from a menu: the menu waits behind it
        page.go('/people/')
        person = q("document.querySelector('.stage a[href^=\"/people/\"]')?.getAttribute('href') || ''")
        if person:
            page.go(person)
            q("document.querySelector('details.menu.add > summary').click()")
            q("document.querySelector('.pop.form input[data-pick]').click()")
            page.wait(1.2)
            check('a box that opens the model picker opens it', q("document.querySelector('dialog.picker')?.open"))
            q("document.querySelector('dialog.picker button.model')?.click()")
            page.wait(0.6)
            check('...and picking one leaves the form it was opened from open, with the model in its box',
                  q("document.querySelector('details.menu.add').open && document.querySelector('.pop.form input[data-pick]').value !== ''"))
            q("document.getElementById('undobtn').click()")
            page.wait(0.4)
            check("...and Undo takes it out again, its model's number with its name: nothing is left to add",
                  json.loads(q("JSON.stringify((() => { const box = document.querySelector('.pop.form input[data-pick]'); return [box.value, box.nextElementSibling.value, document.getElementById('savebtn').disabled]; })())")),
                  ['', '', True])
        else:
            check('a person to open (none was found)', False)

        # ---- a model picked into a page's box and taken back with Undo: the number goes back with the name, and nothing
        # is left to save (Merge into, on a model's page: a merge, at the next Save)
        page.editing(True)
        listed = json.loads(q("fetch('/api/models/').then((r) => r.text())")).get('models') or []
        if len(listed) >= 2:
            page.go(f'/inventory/models/{listed[0][0]}/')
            merge = "document.querySelector('input[data-pick][name$=\"-merge\"]')"
            now = lambda: json.loads(q(f"JSON.stringify([{merge}.value, {merge}.nextElementSibling.value, !document.getElementById('savebtn').disabled])"))
            q(merge + '.click()')
            page.wait(1.2)
            q("document.querySelector('dialog.picker[open] button.model')?.click()")
            page.wait(0.6)
            picked = now()
            check("(a model picked into a model page's Merge into, by its number)", all(picked) and picked[1].isdigit())
            q("document.getElementById('undobtn').click()")
            page.wait(0.5)
            check('...and Undo takes its number back with its name: nothing is left to save', now(), ['', '', False])
            # (A page whose form has no button of its own, as a model's: to a browser Enter there does nothing, and the
            # page makes it the Save, as in a row of a list.)
            maker = "document.querySelector('input[name$=\"-maker\"]')"
            q(CATCH.format(name=json.dumps(q(maker + '.name'))))
            q(TYPE.format(box=maker, text=json.dumps('Typed, then Enter')))
            q(f"{maker}.focus()")
            page.key('Enter')
            page.wait(0.8)
            check("Enter in a box of a page with no button of its own (a model's) saves it, as Save does", q('JSON.stringify(window.caught)'), json.dumps(['Typed, then Enter']))
            q("document.getElementById('undobtn').click()")
            page.wait(0.5)

            # ---- the boxes that grow with their words ({% grows %}): notes, and a name where its place is narrow
            notes, title = "document.querySelector('textarea[name$=\"-notes\"]')", "document.querySelector('.head textarea[name$=\"-name\"]')"
            stands = lambda box: json.loads(q(f"JSON.stringify((() => {{ const b = {box}, r = b.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height), b.scrollHeight <= b.clientHeight + 1]; }})())"))
            at_end = lambda box: q(f'{box}.focus(); {box}.setSelectionRange({box}.value.length, {box}.value.length)')
            was = {box: (q(f'{box}.value'), stands(box)) for box in (notes, title)}
            at_end(notes)
            page.key('Enter')
            page.type('a line of its own')
            grown = stands(notes)
            check('Enter in Notes begins a line, and the box is taller by it, no wider, with nothing in it out of sight',
                  (q(f'{notes}.value'), grown[0], grown[1] > was[notes][1][1], grown[2]), (was[notes][0] + '\na line of its own', was[notes][1][0], True, True))
            q("document.getElementById('undobtn').click()")
            page.wait(0.5)
            check('...and Undo gives it back what it held, and its height', (q(f'{notes}.value'), stands(notes)), was[notes])
            at_end(title)
            page.paste(' with words enough\nfor two lines of a panel')
            grown, held = stands(title), was[title][0] + ' with words enough for two lines of a panel'
            check('a name too long for its place folds in its box, and a line break put into it is a space',
                  (q(f'{title}.value'), grown[0], grown[1] > was[title][1][1], grown[2]), (held, was[title][1][0], True, True))
            q(CATCH.format(name=json.dumps(q(title + '.name'))))
            page.key('Enter')
            page.wait(0.8)
            check('...in which Enter saves', (q('JSON.stringify(window.caught)'), q(f'{title}.value')), (json.dumps([held]), held))
            q("document.getElementById('undobtn').click()")
            page.wait(0.5)
        else:
            check('two models to merge (fewer were found)', False)

        # ---- leaving with something typed: each of the three answers
        page.editing(True)
        page.go('/people/')
        role = "document.querySelector('table.list tbody tr [name$=\"-role\"]')"
        was = q(role + '.value')
        typed = lambda text: (q(TYPE.format(box=role, text=json.dumps(text))), page.wait(0.5))
        leave = lambda: (q("document.querySelector('.topbar nav a[href=\"/inventory/\"]').click()"), page.wait(0.6))
        answer = lambda what: (q(f"document.querySelector('#leaveask [data-do={what}]').click()"), page.wait(0.6))
        typed('Typed before leaving')
        leave()
        answer('stay')
        check('Keep editing stays, with what was typed still waiting', (q('location.pathname'), q(role + '.value'), q("document.getElementById('savebtn').disabled")), ('/people/', 'Typed before leaving', False))
        leave()
        answer('save')
        page.wait(2.5)
        check('Save and leave saves, then goes where it was going', q('location.pathname'), '/inventory/')
        page.go('/people/')
        check('...and it was saved', q(role + '.value'), 'Typed before leaving')
        typed(was)
        page.key('s', ctrl=True)
        page.wait(2.5)
        check('Ctrl+S saves the page (and what was there is put back)', (q(role + '.value'), q("document.getElementById('savebtn').disabled"), q("document.querySelector('.stage .notice.good') !== null")), (was, True, True))
        # (On a phone the stage, and what a save said at its head, stands under the panel, below the window's foot: it is
        # said under the bar as well. A person's own page, their title typed and put back.)
        page.size(390, 560)          # (as low as that, so that it is below the foot in a browser with no finger too, whose panel is shorter)
        page.go(q("document.querySelector('table.list tbody tr a[href^=\"/people/\"]').getAttribute('href')"))
        title = "document.querySelector('[name$=\"-role\"]')"
        own = q(title + '.value')
        for text in ('Changed by the check', own):
            q(TYPE.format(box=title, text=json.dumps(text)))
            page.wait(0.4)
            q("document.getElementById('savebtn').click()")
            page.wait(2.5)
        below = q("document.querySelector('.stage > .notice[role]').getBoundingClientRect().top > innerHeight")
        check("on a phone, a save's message that stands below the window's foot is said under the bar too",
              (below, q("document.getElementById('editnote').textContent").startswith('Saved'), q(title + '.value')), (True, True, own))
        page.size(1440, 900)
        page.go('/people/')
        last = "document.querySelector('table.list tbody tr input[name$=\"-last\"]')"
        name = q(last + '.value')
        q(TYPE.format(box=last, text=json.dumps('')))
        leave()
        answer('save')
        page.wait(1.0)
        check('Save and leave with a box the browser will not send stays, and leaves nothing waiting to go on',
              (q('location.pathname'), q("document.getElementById('leaveask').open"), q('window.afterSave == null')), ('/people/', False, True))
        check('...and the box at fault is marked as wrong', q(f"{last}.matches(':user-invalid, :invalid')"))
        q(TYPE.format(box=last, text=json.dumps(name)))
        page.wait(0.4)
        check('(put back: nothing to save)', q("document.getElementById('savebtn').disabled"))
        # (Enter in a box presses, to a browser, the first button of the whole form: here Add person's, which says what it adds.)
        q(CATCH.format(name=json.dumps('adding')))
        typed('Typed, then Enter')
        q(f"{role}.focus()")
        page.key('Enter')
        page.wait(0.8)
        check("Enter in a row's box saves the page as Save does, pressing no Add", q('JSON.stringify(window.caught)'), '[]')
        q("document.getElementById('undobtn').click()")
        page.wait(0.5)
        typed('Typed, then Edit switched off')
        switch = json.loads(q("(() => { const r = document.querySelector('.editswitch').getBoundingClientRect(); return JSON.stringify({ x: r.left + r.width / 2, y: r.top + r.height / 2 }); })()"))
        page.click(switch['x'], switch['y'])
        page.wait(0.6)
        check('switching Edit off with something typed asks first, and Edit stays on meanwhile', (q("document.getElementById('leaveask').open"), q("document.getElementById('editmode').checked")), (True, True))
        answer('discard')
        page.wait(2.0)
        check('...Discard lets go of it and switches Edit off', (q("document.getElementById('editmode').checked"), q(role + ' === null')), (False, True))

        # ---- Esc, as the keyboard sends it: one thing closes
        q("document.querySelector('details.menu.who > summary').focus(); document.querySelector('details.menu.who > summary').click()")
        check('the account menu opens', q("document.querySelector('details.menu.who').open"))
        page.key('Escape')
        check('...and Esc closes it, the keyboard back on what opened it', (q("document.querySelector('details.menu.who').open"), q("document.activeElement?.matches?.('details.menu.who > summary')")), (False, True))
        # (The menu is the form that logs out: Enter on a choice of Theme in it sent it.)
        at = q('location.pathname')
        q("document.querySelector('details.menu.who > summary').click()")
        q("document.querySelector('input[name=theme][value=dark]').focus(); document.querySelector('input[name=theme][value=dark]').click()")
        page.key('Enter')
        page.wait(1.0)
        check('Enter on a choice of Theme leaves the page as it is, logged in, with the theme chosen', (q('location.pathname'), q("document.querySelector('details.menu.who') !== null"), q("getComputedStyle(document.documentElement).colorScheme")), (at, True, 'dark'))
        q("document.querySelector('input[name=theme][value=\"\"]').click()")
        page.key('Escape')
        page.go('/design/')
        q("document.querySelector('button[data-ask]').focus(); document.querySelector('button[data-ask]').click()")
        page.wait(0.4)
        page.key('Escape')
        page.wait(0.4)
        check('Esc closes the dialog too, and the keyboard is back on its button', (q("document.getElementById('askbox').open"), q("document.activeElement?.matches?.('button[data-ask]')")), (False, True))

        # ---- a list narrowed as it is typed in, and drawn further, in place
        page.go('/inventory/?view=list')
        rows = lambda: int(q("document.querySelectorAll('#results table.list > tbody > tr').length"))
        check('a long list draws its first hundred rows', rows(), 100)
        q("document.querySelector('#results p.more a[data-set^=\"rows=\"]').click()")
        page.wait(1.5)
        check('Show more draws more of it, in place', (rows() > 100, 'rows=' in q('location.search')), (True, True))
        page.go('/settings/activity/')
        entries = lambda: q("document.getElementById('count').textContent.trim().split(' ')[0]")
        whole = entries()
        q("(() => { const box = document.querySelector('form.find[data-live] input[type=search]'); box.focus(); })()")
        page.type('logged in')
        page.wait(1.5)
        check('a list is narrowed as its search is typed in, the keyboard staying in the box', (entries() != whole, q("document.activeElement?.type"), 'q=' in q('location.search')), (True, 'search', True))
        q("document.querySelector('.listbar .clear').click()")
        page.wait(1.2)
        check('...and Clear filters shows all of it again', entries(), whole)

        # ---- marked for deletion: Save asks first, unless what is taken off is kept
        page.editing(True)
        page.go('/settings/types/rooms/')
        mark = "document.querySelector('table.list label.remove input')"
        if q(mark + ' !== null'):
            q(CATCH.format(name=json.dumps(q(mark + '.name'))))
            q(mark + '.click()')
            page.wait(0.3)
            check('a row marked for deletion shows it, and wakes Save', q(f"{mark}.checked && !document.getElementById('savebtn').disabled"))
            q("document.getElementById('savebtn').click()")
            page.wait(0.5)
            check('Save asks before deleting', (q("document.getElementById('askbox').open"), q("document.querySelector('#askbox h2').textContent")), (True, 'Save and delete?'))
            q("document.querySelector('#askbox [data-do=cancel]').click()")
            page.wait(0.4)
            check('...and Cancel sends nothing', q('window.caught'), None)
            q(mark + '.click()')
        else:
            check('a room type that can be deleted, to mark (the copy has none)', False)
        page.go('/people/')
        owner = q("document.querySelector('table.list .has a.ref-device, table.list .has .ref')?.closest('tr')?.querySelector('a[href^=\"/people/\"]')?.getAttribute('href') || ''")
        if owner:
            page.go(owner)
            keeps = "document.querySelector('label.remove[data-keeps] input')"
            check('a device on a person\'s page has a mark that takes it off them', q(keeps + ' !== null'))
            q(CATCH.format(name=json.dumps(q(keeps + '.name'))))
            q(keeps + '.click()')
            q("document.getElementById('savebtn').click()")
            page.wait(0.8)
            check('...and since the device is kept, Save does not ask: it is sent', (q("document.getElementById('askbox').open"), len(q('window.caught') or [])), (False, 1))
            q(keeps + '.click()')
        else:
            check('a person with a device assigned, to open (none was found)', False)

        # ---- something guarded by the admin's own password asks for it
        page.go('/settings/backups/')
        if q("document.querySelector('#taken button[data-ask-password]') !== null"):           # (a backup's own Download: the form that uploads one is guarded too, and has nothing chosen to send)
            q("document.querySelector('#taken button[data-ask-password]').click()")
            page.wait(0.5)
            check('a guarded button asks for the password, the keyboard in its box', (q("document.getElementById('askbox').open"), q("document.activeElement?.type")), (True, 'password'))
            page.key('Escape')
            page.wait(0.4)
            check('...and Esc lets go of it', q("document.getElementById('askbox').open"), False)
        else:
            check('a backup to download (the copy has none)', False)

        # ---- a list too wide for its stage while it is edited becomes cards, and a list again when there is room
        page.editing(True)
        shape = lambda: (q("getComputedStyle(document.querySelector('.tablewrap table')).display"), q("document.documentElement.scrollWidth > innerWidth + 1"),
                         q("(() => { const w = document.querySelector('.tablewrap'); return w.scrollWidth > w.clientWidth + 1; })()"))
        page.size(1000, 900)
        page.go('/inventory/?view=list', settle=0.8)          # (its columns, as boxes: too wide for a stage this size, a scrollbar beside it or none)
        check('a list with more boxes than its stage has room for is edited as cards, and nothing scrolls sideways', shape(), ('block', False, False))
        page.size(1600, 900)
        page.wait(0.8)
        check('...and is a list again in a window that has the room', shape(), ('table', False, False))
        page.size(1000, 900)
        page.wait(0.8)
        check('...and cards again in the smaller one, without being measured again (the room it needs is its own: core.css)', shape(), ('block', False, False))
        page.size(1180, 900)          # (a tablet lying down, its boxes wide enough for what is in them)
        page.go('/people/', settle=0.8)
        check('People is still edited as a list beside the panel in a window of middling width', shape(), ('table', False, False))
        page.editing(False)

        # ---- Edit moves nothing but what it adds: a list's rows and columns stand where they stood, and the row being read keeps its place
        page.size(1600, 900)

        def switched():
            q("document.getElementById('editmode').click()")
            page.wait(0.6)
            page.settled()
            page.wait(0.4)

        stands = ("""(() => { const table = document.querySelector('#results table.list'); const at = (els, side) => els.map((el) => [el.textContent.trim().slice(0, 20), Math.round(el.getBoundingClientRect()[side])]);
          return JSON.stringify({ columns: at([...table.tHead.rows[0].cells], 'left'), rows: at(window.UI.rowsIn(table), 'top').map(([, top]) => top) }); })()""")
        for path, what in (('/settings/', 'Users & permissions'), ('/settings/types/', 'Device types'), ('/settings/types/rooms/', 'Room types')):
            page.go(path, settle=0.6)
            was = json.loads(q(stands))
            switched()
            now = json.loads(q(stands))
            moved = [(a[0], a[1], b[1]) for a, b in zip(was['columns'], now['columns']) if abs(a[1] - b[1]) > 1]
            moved += [(f'row {n + 1}', a, b) for n, (a, b) in enumerate(zip(was['rows'], now['rows'])) if abs(a - b) > 1][:3]
            check(f'{what}: Edit turned on moves no column and no row', (moved, len(now['columns']) - len(was['columns'])), ([], 0))
            switched()
        page.go('/people/?view=list', settle=0.6)
        if q("window.UI.rowsIn(document.getElementById('results')).length") > 40:
            q('scrollTo(0, document.documentElement.scrollHeight * 0.6)')
            page.wait(0.3)
            read = q("window.UI.rowAt(window.UI.rowsIn(document.getElementById('results')), innerHeight / 3)")
            stood = lambda: q(f"Math.round(window.UI.rowsIn(document.getElementById('results'))[{read}].getBoundingClientRect().top)")
            first = stood()
            switched()
            check('Edit turned on far down a long list: the row being read keeps its place in the window', abs(stood() - first) <= 1)
            switched()
            check('...and keeps it as Edit is turned off', abs(stood() - first) <= 2)
        else:
            check('a list of more than forty people to read down (the copy has none)', False)
        page.size(1440, 900)
        page.editing(False)

        # ---- Downloads: another place gone to is a step of the history, drawn in place, and a box in a fold's heading is a box
        page.editing(False)
        page.go('/downloads/', settle=0.8)
        to = q("document.querySelector('#stack a[data-go]')?.getAttribute('href') || ''")         # (another collection, or a folder)
        if to:
            q('window.stillHere = 1')
            steps = q('history.state?.step ?? 0')          # (the page's own count of its steps: the browser's length stops at fifty, and a step taken from one gone back to replaces those after it)
            q("document.querySelector('#stack a[data-go]').click()")
            page.wait(1.2)
            check('a place of Downloads gone to is a step of its own in the history, drawn in place', (q('location.pathname') == to.split('?')[0], q('history.state?.step ?? 0') - steps, q('window.stillHere')), (True, 1, 1))
            q('history.back()')
            page.wait(1.2)
            check('...and Back goes back to the place before, in place', (q('location.pathname'), q('window.stillHere')), ('/downloads/', 1))
        else:
            check('another place of Downloads to go to (none was found)', False)
        tag = q("document.querySelector('#stack a[data-step][data-set^=\"tag=\"]')?.dataset.set || ''")
        if tag:                         # (a tag chosen is a level of the panel, with a line back up: a step of its own too)
            steps = q('history.state?.step ?? 0')
            q("document.querySelector('#stack a[data-step][data-set^=\"tag=\"]').click()")
            page.wait(1.2)
            check('a tag chosen in Downloads is a step of its own in the history, drawn in place', (q('location.search') == f'?{tag}', q('history.state?.step ?? 0') - steps, q('window.stillHere')), (True, 1, 1))
            q('history.back()')
            page.wait(1.2)
            check('...and Back goes back to where it was chosen, in place', (q('location.pathname + location.search'), q('window.stillHere')), ('/downloads/', 1))
        else:
            check('a tag in Downloads to choose (none was found)', False)
        page.editing(True)
        page.go('/downloads/', settle=0.8)
        tag = q("document.querySelector('#stack a[data-set^=\"tag=\"]')?.dataset.set || ''")
        if tag:
            page.go(f'/downloads/?{tag}', settle=0.8)
            named = "document.querySelector('.head :is(input.title, .title > textarea)')"
            folded = q(named + "?.closest('details')?.open ?? null")
            box = json.loads(q(f"JSON.stringify({named}.getBoundingClientRect())"))
            page.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
            page.key('a', ctrl=True)
            page.type('A B')
            page.wait(0.3)
            as_it_was = lambda: (q(named + '.value'), q(f"document.activeElement === {named}"), q(named + ".closest('details')?.open ?? null"))
            check("a name with a space typed into a box in a fold's heading (a tag's, with Edit on) is in the box, and the fold stays as it was", as_it_was(), ('A B', True, folded))
            # (An older browser takes a space typed there for a press of the heading the box stands in, with no pointer: that press, made here.)
            q(named + ".closest('summary')?.click()")
            check('...as it does when the browser takes that space for a press of the heading', as_it_was(), ('A B', True, folded))
            q("document.querySelector('form[data-track]').reset()")          # (nothing is saved: what was typed is let go of)
            page.wait(0.3)
        else:
            check('a tag in Downloads to rename (none was found)', False)
        page.editing(False)

        # ---- Downloads: a link copied says what it does by the button that copied it, and the note goes by itself
        page.go('/downloads/', settle=0.8)
        copies = "document.querySelector('.stage button.copies[data-link]')"
        if q(copies + ' !== null'):
            # (The clipboard is the browser's own, and kept from a page nobody pressed: what would be put on it is kept instead.)
            q("Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: (text) => { window.copiedText = text; return Promise.resolve(); }}})")
            q(copies + '.click()')
            page.wait(0.4)
            said = json.loads(q(f"""(() => {{ const note = document.querySelector('.copiednote'), at = {copies}.getBoundingClientRect(), box = note?.getBoundingClientRect();
                return JSON.stringify(note ? [note.textContent.startsWith('Link copied.'), Math.min(Math.abs(box.top - at.bottom), Math.abs(at.top - box.bottom)) < 12, box.left >= 0 && box.right <= innerWidth,
                    (window.copiedText || '').startsWith(location.origin + '/downloads/'), (document.getElementById('editnote')?.textContent || '').includes('Link copied')] : null); }})()"""))
            check('a link copied is the whole address, and what it does is said by its button, inside the window, not under the bar', said, [True, True, True, True, False])
            page.wait(4)
            check('...in a note that goes by itself', q("document.querySelector('.copiednote') === null"))
        else:
            check('a file or a folder in Downloads to copy the link of (none was found)', False)

        # ---- left alone, a page is still
        # A page nobody is touching asks nothing of the browser. One that keeps drawing itself (a movement that never
        # ends, something measured that changes what is measured) makes everything on it stutter and runs a laptop's
        # battery down, and nothing on the page shows it: so the browser is asked how much it did in a second of
        # being left alone. (A still page does a millisecond or two; one that draws every frame, twenty or more.
        # A Chromium says; a Firefox cannot be asked.)
        worked = page.work
        for editing in (False, True) if worked() is not None else ():
            page.editing(editing)
            for path in ('/', '/inventory/', '/inventory/?view=list', '/people/', '/settings/buildings/', '/settings/types/', '/settings/server/'):
                page.go(path, settle=2.5 if path == '/' else 1.2)
                did = []                    # (the quietest of three seconds: pictures may still be arriving in the first)
                for _ in range(3):
                    before = worked()
                    time.sleep(1)
                    did.append(worked() - before)
                check(f'left alone, {path} is still{" (editing)" if editing else ""}', min(did) < 10 or f'{min(did):.0f} ms of work in an idle second')
        page.editing(False)
        for problem in page.problems:
            print('WRONG the page said:', problem)
        wrong += page.problems
    print('Everything went as it should.' if not wrong else f'{len(wrong)} things went wrong.')
    sys.exit(1 if wrong else 0)


if __name__ == '__main__':
    main()
