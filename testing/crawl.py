"""Every page a login reaches from the bar and the panel, at five widths, with Edit on and off: what a test of the
code cannot see.

    python3 testing/crawl.py http://localhost:8000 NAME [--shots FOLDER]

NAME is a login there (its password: GENESEEER_PASSWORD, or it is asked for), or the word guest for someone let
in without one (where guests are let in). Run it as an admin, as an email login (or another that is not an admin)
and as a guest: each is shown the pages that login can open. It changes nothing. For each page it reports

    - anything the page logged as an error, or a script that threw;
    - text drawn straight onto the page, outside anything (a template's comment left open across a line, say);
    - a page wider than its window (it scrolls sideways);
    - a table whose headings do not stand over their columns;
    - a list cut off at the edge of its box (wider than the box, with no way to scroll to the rest);
    - something reaching out of the panel sideways (the panel then scrolls sideways under it);
    - text a Firefox would take apart (a <wbr> straight in a flexible box: what stands between two is a piece of its own there);
    - on a phone, a box that can be typed in whose writing is under 16px (a phone zooms the page in on one when it is touched);
    - one id given to two things (a label, or what a screen reader is told a box is, then points at the wrong one);
    - a box to type in, a list to pick from or a button that has no name for a screen reader to say;
    - the bar's pieces running into one another or past its end, the name out of its place, or Undo and Save cut off;
    - what the search finds reaching out of the window (it types into the search once at each width);
    - a page that came back as an error.

and ends by saying how many pages it looked at; the exit code says whether anything was found. If the login page
comes back where a page was asked for (or a page that says another login, or a guest, is logged in), it stops
there and says so (exit code 2): it was signed out on the way, as a second script logging in through the same
browser does, and nothing after that would be a look at the app as this login. Give each script that runs at once
a browser of its own (browser.py). With --shots, a picture of each page at each width is saved in that folder, to
be looked through: nothing else notices a page that is merely ugly. A browser must be listening first: see
browser.py.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import Browser, password_for         # noqa: E402  (found beside this file, however it was started)

WIDTHS = (1500, 1280, 1100, 760, 390)          # (1280: where the bar first gives way, for an admin with a long name)
PAGES = ['/', '/inventory/', '/inventory/?view=list', '/people/', '/downloads/', '/downloads/?view=cards', '/downloads/?q=a', '/downloads/buildings/', '/downloads/models/', '/downloads/people/', '/mapfiles/', '/settings/', '/settings/roomtypes/',
         '/settings/types/', '/settings/users/', '/settings/appearance/', '/settings/backups/', '/settings/server/', '/settings/activity/', '/design/', '/accounts/password/']
LOOK = """JSON.stringify({
    title: document.title, wide: document.documentElement.scrollWidth - innerWidth, door: Boolean(document.getElementById('loginform')),
    who: document.querySelector('form[action*="logout"] p b')?.textContent.trim() || '',         // (the account menu's own line: the login's name, or "guest")
    stray: [...document.body.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim()).map((n) => n.textContent.trim().slice(0, 60)),
    off: [...document.querySelectorAll('table')].filter((t) => t.offsetParent && t.tHead && t.tBodies[0]?.rows[0] && getComputedStyle(t.tHead).display === 'table-header-group').map((t) => {        // (as a table: stacked into cards, its headings are a line of their own)
        const heads = [...t.tHead.rows[0].cells], cells = [...t.tBodies[0].rows[0].cells];
        return heads.length === cells.length ? Math.max(...heads.map((c, i) => Math.abs(c.getBoundingClientRect().left - cells[i].getBoundingClientRect().left))) : 0;
    }).filter((d) => d > 2).length,
    cut: [...document.querySelectorAll('.tablewrap')].filter((w) => w.offsetParent && w.firstElementChild && w.firstElementChild.offsetWidth > w.clientWidth + 1
        && !['auto', 'scroll'].includes(getComputedStyle(w).overflowX)).length,
    out: (() => { const side = document.querySelector('.side'); return side && getComputedStyle(side).overflowY !== 'visible' ? side.scrollWidth - side.clientWidth : 0; })(),
    apart: [...new Set([...document.querySelectorAll('wbr')].filter((el) => /flex|grid/.test(getComputedStyle(el.parentElement).display)).map((el) => el.parentElement.className || el.parentElement.tagName))],
    small: !matchMedia('(pointer: coarse)').matches ? [] : [...new Set([...document.querySelectorAll('input:not([type=hidden], [type=checkbox], [type=radio], [type=color], [type=file], [type=range]), select, textarea')]
        .filter((el) => el.getClientRects().length && !el.matches(':disabled') && parseFloat(getComputedStyle(el).fontSize) < 16).map((el) => (el.name || el.id || el.className).toString().replace(/\\d+/g, 'N').slice(0, 40)))].slice(0, 6),
    twice: [...new Set([...document.querySelectorAll('[id]')].map((el) => el.id).filter((id, n, all) => id && all.indexOf(id) !== n))],
    unnamed: [...document.querySelectorAll('input:not([type=hidden]), select, textarea, button, a[href], summary')].filter((el) => {
        if (!el.getClientRects().length && !el.closest('label')?.getClientRects().length) return false;        // (not shown, and not the box of a label that is)
        const said = el.getAttribute('aria-label') || [...(el.getAttribute('aria-labelledby') || '').split(' ')].map((id) => document.getElementById(id)?.textContent || '').join('').trim()
            || el.closest('label')?.textContent.trim() || (el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`)?.textContent.trim())
            || el.title || el.textContent.trim() || el.querySelector('img[alt]:not([alt=""])')?.alt || (el.matches('input') && (el.placeholder || (['submit', 'button', 'reset'].includes(el.type) && el.value)));
        return !said;
    }).map((el) => (el.name || el.id || el.className || el.tagName).toString().slice(0, 40)).filter((what, n, all) => all.indexOf(what) === n).slice(0, 6),
    bar: (() => {           // the bar's pieces: none runs into the next or past the end, and Undo and Save are not cut off
        const bar = document.querySelector('.topbar');
        if (!bar || bar.classList.contains('compact')) return [];          // (a phone's bar: its search is a button, and Undo and Save have a line of their own)
        const pieces = [...bar.children].filter((el) => el.getClientRects().length && getComputedStyle(el).position !== 'absolute');
        const end = bar.getBoundingClientRect().right - parseFloat(getComputedStyle(bar).paddingRight);
        const said = pieces.flatMap((el, n) => {
            const right = el.getBoundingClientRect().right, next = pieces[n + 1];
            return right > (next ? next.getBoundingClientRect().left : end) + 1 ? [`${(el.className || el.tagName).toString().split(' ')[0]} runs into ${next ? (next.className || next.tagName).toString().split(' ')[0] : 'the end'}`] : [];
        });
        const brand = bar.querySelector('.brand'), name = bar.querySelector('.wordmark');
        if (name?.getClientRects().length && name.getBoundingClientRect().right > brand.getBoundingClientRect().right + 1) said.push('the name runs out of its place');
        const acts = bar.querySelector('.editacts > div');
        if (document.querySelector('.editing') && acts && acts.scrollWidth > acts.clientWidth + 1) said.push('Undo and Save are cut off');
        return said;
    })(),
    first: [...document.querySelectorAll('a[href^="/inventory/models/"], a[href^="/people/"]')].map((a) => a.getAttribute('href')).filter((h) => /\\/\\d+\\/$/.test(h)),
    // (what the panel's stack opens a level down: a type, a model, a building, a device, a person; Downloads' tag)
    levels: [...document.querySelectorAll('#stack a.pick[data-set]')].filter((a) => /^(kind|model|building|device|person|tag)=./.test(a.dataset.set)).map((a) => [a.dataset.set.split('=')[0], location.pathname + a.getAttribute('href')]),
    // (Downloads: the first folder its list holds, and the first file, opened onto what it shows)
    folder: document.querySelector('table.list tbody tr a[data-go]')?.getAttribute('href') || '',
    file: document.querySelector('table.list tbody tr a[href*="?file="]')?.getAttribute('href') || '',
})"""

# The search, typed into: where its list stands. (It opens with two letters, found or not: "No results" is a line too.)
SEARCH = """new Promise((done) => {
    const box = document.getElementById('find'), list = document.getElementById('findresults');
    if (!box || !list) { done('no search'); return; }
    box.focus(); box.value = 'ro'; box.dispatchEvent(new Event('input', {bubbles: true}));
    let waited = 0;
    const look = () => {
        if (!list.hidden && list.children.length) {
            const r = list.getBoundingClientRect();
            done(r.left >= -1 && r.right <= innerWidth + 1 ? 'in' : `reaches out of the window (${Math.round(r.left)} to ${Math.round(r.right)} of ${innerWidth})`);
        } else if ((waited += 100) > 4000) done('never opened');
        else setTimeout(look, 100);
    };
    setTimeout(look, 100);
})"""


def main():
    base, name = sys.argv[1:3]
    shots = sys.argv[sys.argv.index('--shots') + 1] if '--shots' in sys.argv else ''
    if shots:
        os.makedirs(shots, exist_ok=True)
    found, looked = [], 0

    mine = []               # (who the first page says is logged in: this login, by the name the app has for it)

    def still_in(seen, where):
        """Stops the crawl where a page comes back as no longer this login's: the login page, or a page that says
        someone else is logged in (a guest, or another login: such a page opens, and would be looked at as if it
        were this login's)."""
        mine[:] = mine or ([seen['who']] if seen['who'] else [])
        if not (seen['door'] or (seen['who'] and seen['who'] != mine[0])):
            return
        for line in found:
            print(line)
        print(f'Signed out: {where} came back as {"the login page" if seen["door"] else "the page of " + seen["who"]}, after {looked} pages. '
              'Something else logged in or out through this browser (each script needs a browser of its own), or the login was changed. Nothing after it was looked at.')
        sys.exit(2)

    with Browser(base) as page:
        if name == 'guest':             # ("Continue as guest")
            page.login('', '')
        else:
            page.login(name, password_for(name))
        # The pages this login may open, and one model's page and one person's, if there are any.
        answers = lambda path: page.js(f"fetch({json.dumps(path)}, {{redirect: 'manual'}}).then((r) => r.status)")
        pages = []
        for path in PAGES:
            if answers(path) == 200:
                pages.append(path)
                page.go(path)
                seen = json.loads(page.js(LOOK))
                still_in(seen, f'{path}, while the pages were being found,')
                first = seen['first']
                pages += [extra for extra in (next((h for h in first if kind in h), None) for kind in ('/models/', '/people/')) if extra and extra not in pages]
                pages += [extra for extra in dict(reversed(seen['levels'])).values() if extra not in pages]       # (the first a level down of each kind)
                pages += [extra for extra in (seen['folder'], seen['file']) if extra and extra not in pages]
                if path == '/':         # (and the map on a building with several floors: their row in the panel's heading)
                    several = page.js("(() => { const all = JSON.parse(document.getElementById('config')?.textContent || '{}').floors || [];"
                                      " const one = all.find((f) => all.filter((g) => g.building_id === f.building_id).length > 1); return one ? `/?floor=${one.id}` : ''; })()")
                    pages += [several] if several and several not in pages else []
        if not pages:
            print(f'{name} may open none of the pages: nothing was looked at.')
            sys.exit(2)
        page.problems.clear()           # (being refused a page is not a fault in it)
        # (Edit is offered where this login may change something: an admin, or a role that edits a part of the app.)
        can_edit = any(page.go(path) or page.js("Boolean(document.getElementById('editmode'))") for path in pages)
        for editing in ((True, False) if can_edit else (False,)):
            page.editing(editing)
            for width in WIDTHS:
                page.size(width)
                for path in pages:
                    before = len(page.problems)
                    page.go(path, settle=1.2 if path.split('?')[0] == '/' else 0.2)
                    seen = json.loads(page.js(LOOK))
                    still_in(seen, f'{path} at {width}, {"editing" if editing else "viewing"},')
                    looked += 1
                    wrong = ([f'has text drawn outside anything: {seen["stray"]}'] if seen['stray'] else []) + (['is wider than its window'] if seen['wide'] > 1 else []) + (['has a table whose headings are off their columns'] if seen['off'] else []) + (['has a list cut off at its edge'] if seen['cut'] else []) \
                        + (['has something reaching out of its panel'] if seen['out'] > 1 else []) + ([f"has text a Firefox takes apart: {', '.join(seen['apart'])}"] if seen['apart'] else []) + ([f"has a box a phone would zoom in on (writing under 16px): {', '.join(seen['small'])}"] if seen['small'] else []) \
                        + ([f"gives one id to two things: {', '.join(seen['twice'][:6])}"] if seen['twice'] else []) + ([f"has something with no name to say: {', '.join(seen['unnamed'])}"] if seen['unnamed'] else []) \
                        + ([f"has a crowded bar: {', '.join(seen['bar'])}"] if seen['bar'] else []) \
                        + (['came back as an error'] if answers(path) != 200 or not seen['title'] else []) + page.problems[before:]
                    if shots:
                        page.shot(os.path.join(shots, f'{"edit" if editing else "view"}-{width}-{path.strip("/").replace("/", "-").replace("?", "-") or "map"}.png'))
                    for what in wrong:
                        found.append(f'{path} at {width}, {"editing" if editing else "viewing"}: {what}')
                # What the search finds stands inside the window, however narrow its box has become.
                page.go(pages[0], settle=1.2 if pages[0] == '/' else 0.2)
                where = page.js(SEARCH)
                if where not in ('in', 'no search'):
                    found.append(f'{pages[0]} at {width}, {"editing" if editing else "viewing"}: what the search finds {where}')
                page.js("(() => { const box = document.getElementById('find'); if (box) { box.value = ''; box.dispatchEvent(new Event('input', {bubbles: true})); box.blur(); } })()")
    for line in found:
        print(line)
    print(f'{looked} pages looked at as {name} ({len(pages)} pages, {len(WIDTHS)} widths{", editing and viewing" if can_edit else ""}): '
          + (f'{len(found)} things found.' if found else 'nothing found.'))
    sys.exit(1 if found else 0)


if __name__ == '__main__':
    main()
