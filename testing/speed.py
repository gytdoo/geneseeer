"""How fast the interface is: what each page costs the server, the wire and the browser.

    python3 testing/speed.py http://localhost:8000 NAME [--port 9333] [--runs 5] [--slow 4] [--json FILE] [--against FILE] [--only] [PATH ...]

NAME is an admin's login there (its password: GENESEEER_PASSWORD, or it is asked for); --port is the DevTools port of
the Chromium to look through (9333 unless given: see browser.py). It loads every page of the crawl's list the login
has, the first model's page and the first person's, the page of the first file in Downloads, and (with a PATH or
more after the name) those addresses too: /?floor=7 for the floor with the most on it (--only: those alone). It
changes nothing: it only asks for pages.

What it measures, a line to a page:

    the server          how long the page takes to be made and sent, over a connection kept open (the median of RUNS
                        askings, after one that is not counted), and how much is sent, packed (gzip) and unpacked.
                        What the page asks for once it is there (the map's floor, a list's rows) is measured the same
                        way, under it
    the browser         at a desk's width (1500) and a phone's (390), the median of RUNS loads with the browser's cache
                        as a visit leaves it (the scripts and styles kept, the page asked for anew):
        painted         when something is first drawn (first contentful paint), from the moment the page was asked for
        there           when everything is: the page's load, what it asked for since, the largest thing it painted
                        and the last long frame of its drawing
        work            how long the browser worked on it (its main thread: script, style and layout, drawing), and how
                        much of that was script, and style and layout
        kept            how long it could not have answered a press while it came in (the part of each long task
                        over 50 ms, summed)
        elements        how many elements the page is made of
    cold                the first visit: nothing kept (the cache emptied first), at the desk's width, once. How much
                        comes over the wire, in how many answers, and when the page is painted and there
    slow                the same as the browser's lines with the processor slowed SLOW times (--slow 4: about a cheap
                        Chromebook or an old phone beside this machine), where --slow is given

It ends with the sums. The numbers are this machine's, and a headless Chromium draws in software: compare runs on one
machine, not across machines. --json FILE keeps the numbers; --against FILE (an earlier run's) says, for each page,
how each number stands beside that run's, and names what became slower by more than a fifth and 20 ms (the exit code is
1 then). Chromium only.
"""
import gzip
import http.client
import json
import os
import ssl
import statistics
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import Browser, password_for         # noqa: E402  (found beside this file, however it was started)
from crawl import PAGES                            # noqa: E402  (the same pages the crawl visits)

DESK, PHONE = (1500, 900), (390, 844)
SLOWER, LEAST = 1.2, 20          # what --against calls slower: by more than a fifth, and by more than 20 ms

# Asked of a page once it is quiet: what the browser itself recorded of its coming in.
LOOK = r"""new Promise((done) => {
  const nav = performance.getEntriesByType('navigation')[0];
  const take = (type, fn) => { try { new PerformanceObserver((list) => list.getEntries().forEach(fn)).observe({ type, buffered: true }); } catch { /* not this browser's */ } };
  let largest = 0, shift = 0, kept = 0, lastFrame = 0, longest = 0;
  take('largest-contentful-paint', (e) => { largest = Math.max(largest, e.startTime); });
  take('layout-shift', (e) => { if (!e.hadRecentInput) shift += e.value; });
  take('longtask', (e) => { kept += Math.max(0, e.duration - 50); });
  take('long-animation-frame', (e) => { lastFrame = Math.max(lastFrame, e.startTime + e.duration); longest = Math.max(longest, e.duration); });
  setTimeout(() => {
    const asked = performance.getEntriesByType('resource');
    done(JSON.stringify({
      answered: nav.responseStart, loaded: nav.loadEventEnd, largest, shift, kept, longest,
      painted: performance.getEntriesByName('first-contentful-paint')[0]?.startTime || 0,
      there: Math.max(nav.loadEventEnd, lastFrame, largest, ...asked.map((r) => r.responseEnd)),
      answers: 1 + asked.length, wire: nav.transferSize + asked.reduce((sum, r) => sum + r.transferSize, 0),
      unpacked: nav.decodedBodySize + asked.reduce((sum, r) => sum + r.decodedBodySize, 0),
      elements: document.getElementsByTagName('*').length,
      after: asked.filter((r) => r.initiatorType === 'fetch' || r.initiatorType === 'xmlhttprequest').map((r) => new URL(r.name).pathname + new URL(r.name).search),
    }));
  }, 120);
})"""
# How long ago the page last did anything: asked until it has been quiet a while.
QUIET = r"""(() => {
  if (document.readyState !== 'complete') return 0;
  const ends = performance.getEntriesByType('resource').map((r) => r.responseEnd || performance.now());
  const frames = window.__frames || (window.__frames = { last: 0 });
  if (!frames.seen) { frames.seen = true; try { new PerformanceObserver((list) => list.getEntries().forEach((e) => { frames.last = Math.max(frames.last, e.startTime + e.duration); })).observe({ type: 'long-animation-frame', buffered: true }); } catch { /* not this browser's */ } }
  return performance.now() - Math.max(performance.getEntriesByType('navigation')[0].loadEventEnd, frames.last, ...ends);
})()"""


def median(values):
    return statistics.median(values) if values else 0


class Server:
    """The pages asked of the server itself, as the login the browser is logged in as."""

    def __init__(self, base, cookies):
        at = urlsplit(base)
        self.open = (lambda: http.client.HTTPSConnection(at.hostname, at.port or 443, timeout=120, context=ssl.create_default_context())) if at.scheme == 'https' \
            else (lambda: http.client.HTTPConnection(at.hostname, at.port or 80, timeout=120))
        self.line, self.cookies = self.open(), cookies

    def ask(self, path):
        began = time.perf_counter()
        try:
            self.line.request('GET', path, headers={'Cookie': self.cookies, 'Accept-Encoding': 'gzip', 'Accept': 'text/html,application/json'})
            answer = self.line.getresponse()
            body = answer.read()
        except (http.client.HTTPException, OSError):          # (the server closed a connection it had kept: once more, on a new one)
            self.line = self.open()
            return self.ask(path)
        took = (time.perf_counter() - began) * 1000
        packed = answer.getheader('Content-Encoding') == 'gzip'
        return answer.status, took, len(body), len(gzip.decompress(body)) if packed else len(body)

    def measure(self, path, runs):
        self.ask(path)
        asked = [self.ask(path) for _ in range(runs)]
        return {'status': asked[0][0], 'ms': median([a[1] for a in asked]), 'sent': asked[0][2], 'unpacked': asked[0][3]}


def main():
    args = sys.argv[1:]

    def option(name, default=None):
        if name not in args:
            return default
        at = args.index(name)
        value = args[at + 1]
        del args[at:at + 2]
        return value
    port, runs, slow = option('--port'), int(option('--runs', 5)), float(option('--slow', 0))
    keep, against = option('--json'), option('--against')
    only = '--only' in args
    args = [a for a in args if a != '--only']
    base, name, more = args[0], args[1], args[2:]
    found = {'base': base, 'runs': runs, 'slow': slow, 'pages': {}}

    with Browser(base, int(port) if port else None) as page:
        if not getattr(page, 'touch', False):
            raise SystemExit('speed.py measures in a Chromium: a Firefox gives no account of its work.')
        page.login(name, password_for(name))
        q = page.js
        found['version'] = q("fetch('/settings/server/').then((r) => r.text()).then((t) => { const m = t.match(/<span>Version<\\/span>\\s*<b>([^<]+)<\\/b>(?:<small>[^<]*?build ([0-9a-f+a-z]+))?/); return m ? `Geneseeer ${m[1]}${m[2] ? ` (build ${m[2]})` : ''}` : ''; })") or ''
        page.cmd('Network.enable')
        page.cmd('Performance.enable')
        cookies = '; '.join(f"{c['name']}={c['value']}" for c in page.cmd('Network.getCookies', urls=[page.base])['cookies'])
        server = Server(base, cookies)

        answers = lambda path: q(f"fetch({json.dumps(path)}, {{redirect: 'manual'}}).then((r) => r.status)")
        users = 'data-layer="files:people"' in q("fetch('/downloads/').then((r) => r.text())")
        pages = [] if only else [path for path in PAGES if (users or path != '/downloads/people/') and answers(path) == 200]
        for path, link in (('/inventory/', '/inventory/models/'), ('/people/', '/people/'), ('/downloads/', '/downloads/')):
            if path in pages:          # (the first model's page, the first person's and the first file's)
                page.go(path)
                first = q(f"[...document.querySelectorAll('#stage a[href^=\"{link}\"]')].map((a) => a.getAttribute('href')).find((h) => " + ("/\\/\\d+\\/$/.test(h)" if link != '/downloads/' else "/[?&]file=\\d+/.test(h)") + ") || ''")
                if first:
                    pages.append(first)
        pages += [path for path in more if path not in pages]

        def load(path):
            """One load of a page, waited for until it has been quiet for half a second: what the browser recorded."""
            page.cmd('Page.navigate', url=page.base + path)
            until = time.time() + 60
            time.sleep(0.15)
            while time.time() < until:
                try:
                    if q(QUIET) >= 500:
                        break
                except RuntimeError:        # between two pages
                    pass
                time.sleep(0.1)
            seen = json.loads(q(LOOK))
            # (Chromium's own account of its work on this document: it starts again with each page asked for.)
            work = {m['name']: m['value'] * 1000 for m in page.cmd('Performance.getMetrics')['metrics']}
            seen.update(work=work['TaskDuration'], script=work['ScriptDuration'], layout=work['LayoutDuration'] + work['RecalcStyleDuration'])
            return seen

        def loads(path, count):
            seen = [load(path) for _ in range(count)]
            one = {key: median([s[key] for s in seen]) for key in ('answered', 'painted', 'largest', 'loaded', 'there', 'work', 'script', 'layout', 'kept', 'longest', 'shift', 'elements')}
            one['after'] = seen[-1]['after']
            return one

        for path in pages:
            line = found['pages'][path] = {}
            # ---- cold: nothing kept
            page.size(*DESK)
            page.cmd('Emulation.setCPUThrottlingRate', rate=1)
            page.cmd('Network.setCacheDisabled', cacheDisabled=False)       # (the driver's tabs keep nothing: this one keeps what a visit would)
            page.cmd('Network.clearBrowserCache')
            cold = load(path)
            line['cold'] = {key: cold[key] for key in ('painted', 'there', 'answers', 'wire', 'unpacked')}
            # ---- as a visit leaves it
            line['desk'] = loads(path, runs)
            line['desk']['wire'] = load(path)['wire']
            page.size(*PHONE)
            line['phone'] = loads(path, runs)
            if slow:
                page.cmd('Emulation.setCPUThrottlingRate', rate=slow)
                line['slow phone'] = loads(path, max(1, runs // 2))
                page.size(*DESK)
                line['slow desk'] = loads(path, max(1, runs // 2))
                page.cmd('Emulation.setCPUThrottlingRate', rate=1)
            # ---- the server, for the page and what the page asked for once it was there
            line['server'] = server.measure(path, runs)
            line['asked'] = {after: server.measure(after, runs) for after in dict.fromkeys(line['desk'].pop('after') + line['phone'].pop('after'))
                             if after.startswith('/') and not after.startswith('/static/')}
            for key in ('slow phone', 'slow desk'):
                line.get(key, {}).pop('after', None)
            say(path, line)
        page.size(*DESK)
        if page.problems:
            print('\nThe pages said:')
            for problem in dict.fromkeys(page.problems):
                print('  ' + problem[:300])

    total(found)
    if keep:
        with open(keep, 'w') as file:
            json.dump(found, file, indent=1)
    if against:
        with open(against) as file:
            raise SystemExit(compare(found, json.load(file)))


def kb(size):
    return f'{size / 1024:.0f} KB' if size >= 10240 else f'{size / 1024:.1f} KB'


def say(path, line):
    server = line['server']
    print(f"\n{path}")
    print(f"  server      {server['ms']:7.1f} ms   {kb(server['sent'])} sent, {kb(server['unpacked'])} unpacked" + ('' if server['status'] == 200 else f"   (answered {server['status']})"))
    for after, asked in line['asked'].items():
        print(f"    then      {asked['ms']:7.1f} ms   {kb(asked['sent'])} sent, {kb(asked['unpacked'])} unpacked   {after[:70]}")
    cold = line['cold']
    print(f"  cold        painted {cold['painted']:5.0f}   there {cold['there']:5.0f}   {kb(cold['wire'])} in {cold['answers']} answers ({kb(cold['unpacked'])} unpacked); a later visit, {kb(line['desk']['wire'])}")
    for key in ('desk', 'phone', 'slow desk', 'slow phone'):
        if key in line:
            b = line[key]
            print(f"  {key:11} painted {b['painted']:5.0f}   there {b['there']:5.0f}   work {b['work']:5.0f} (script {b['script']:4.0f}, layout {b['layout']:4.0f})   kept {b['kept']:4.0f}"
                  f"   longest frame {b['longest']:4.0f}   {b['elements']:.0f} elements" + (f"   shift {b['shift']:.3f}" if b['shift'] > 0.01 else ''))


def total(found):
    pages = found['pages'].values()
    print(f"\n{len(found['pages'])} pages of {found.get('version') or found['base']}, each loaded {found['runs']} times a width.")
    print(f"  the server, a page (median of the pages): {median([p['server']['ms'] for p in pages]):.0f} ms; the slowest: "
          + ', '.join(f"{path} {p['server']['ms']:.0f}" for path, p in sorted(found['pages'].items(), key=lambda one: -one[1]['server']['ms'])[:3]))
    for key in ('desk', 'phone', 'slow desk', 'slow phone'):
        has = [(path, p[key]) for path, p in found['pages'].items() if key in p]
        if has:
            print(f"  {key}: painted {median([b['painted'] for _, b in has]):.0f} ms, there {median([b['there'] for _, b in has]):.0f} ms, work {median([b['work'] for _, b in has]):.0f} ms (medians); the slowest there: "
                  + ', '.join(f"{path} {b['there']:.0f}" for path, b in sorted(has, key=lambda one: -one[1]['there'])[:3]))
    print(f"  a first visit brings {kb(median([p['cold']['wire'] for p in pages]))} over the wire (median); the most: "
          + ', '.join(f"{path} {kb(p['cold']['wire'])}" for path, p in sorted(found['pages'].items(), key=lambda one: -one[1]['cold']['wire'])[:2]))


def compare(found, before):
    """Each page beside an earlier run's: what became slower, and what faster. 1 if anything is slower by more than a fifth."""
    worse = []
    print(f"\nBeside {before.get('version') or before['base']}:")
    for path, line in found['pages'].items():
        was = before['pages'].get(path)
        if not was:
            print(f'  {path}: not in that run')
            continue
        said = []
        for where, key in (('server', 'ms'), ('desk', 'painted'), ('desk', 'there'), ('desk', 'work'), ('phone', 'there'), ('phone', 'work'), ('slow phone', 'there'), ('slow phone', 'work')):
            if where in line and where in was:
                now, then = line[where][key], was[where][key]
                if abs(now - then) > LEAST and (now > then * SLOWER or now < then / SLOWER):
                    said.append(f"{where} {key} {then:.0f} -> {now:.0f}")
                    if now > then:
                        worse.append(f'{path}: {where} {key} {then:.0f} -> {now:.0f} ms')
        if line['cold']['wire'] > was['cold']['wire'] * 1.05 + 2048:
            said.append(f"a first visit {kb(was['cold']['wire'])} -> {kb(line['cold']['wire'])}")
        print(f"  {path}: " + ('; '.join(said) or 'as it was'))
    if worse:
        print(f'\nSLOWER in {len(worse)} places:')
        for one in worse:
            print('  ' + one)
    return 1 if worse else 0


if __name__ == '__main__':
    main()
