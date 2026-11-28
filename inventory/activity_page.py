"""The Activity page (under Settings): the server's log in plain words. Who logged in, what was changed and by whom,
which files were downloaded, what the server did, and what went wrong. Admins only. The lines are written by security.py, each filed under its kind.
"""
import heapq
import io
import re
import zipfile
from datetime import date, datetime

from django.http import FileResponse
from django.shortcuts import render

from config import hosting, web

from . import security
from .pages import admins_only, sorting

KINDS = {'login': 'Logins', 'change': 'Changes', 'server': 'Server', 'problem': 'Problems', 'download': 'Downloads'}          # as the Event type menu offers them
ONE = {'login': 'Login', 'change': 'Change', 'server': 'Server', 'problem': 'Problem', 'download': 'Download'}             # and as one line is tagged
# The logs read, newest first: the activity log and the files before it, and beside them the files downloaded
# (security.downloads), kept apart so that however many there are, they push nothing else out.
LOGS = ('geneseeer.log', 'geneseeer.log.1', 'geneseeer.log.2', 'downloads.log', 'downloads.log.1')
ACTIVITY, DOWNLOADS = ('geneseeer.log.2', 'geneseeer.log.1', 'geneseeer.log'), ('downloads.log.1', 'downloads.log')         # each log's files, oldest first


def every_log():
    """The log files, all of them, as one zip: the activity log with the two files before it, the files downloaded, and
    beside them what went wrong in a programmer's detail (errors.log). A few megabytes at the most."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in (*LOGS, 'errors.log', 'errors.log.1'):
            try:
                z.writestr(name, (hosting.DATA / name).read_bytes())
            except OSError:
                pass                            # (not every one of them exists yet)
    out.seek(0)
    return out


def log_lines():
    """Every line the server has logged, newest first, as (when, kind, text): the activity log's and the downloads log's
    together. Each log's lines stay in the order they were written, whatever the clock on the wall did meanwhile (an hour
    repeated as daylight saving ends, the time zone changed on the Server page): a line's time is the wall's, and
    sorted by it, what was written last would not be listed first. The two logs are put together by their times, each
    line taken for no later than the lines written after it in its own log, so that where the clock went back the
    newest lines of both are in their places (and the ones from before it are listed together, where it went back).
    Older, rolled-over files are included."""
    def written(names):
        found, earliest = [], None
        for path in [hosting.DATA / name for name in names]:
            try:
                lines = path.read_bytes().decode(errors='replace').split('\n')         # only a real line break ends a line
            except OSError:
                continue
            read_into(found, lines)
        for line in reversed(found):            # newest first, with the time each is put among the other log's by
            earliest = line['when'] if earliest is None else min(earliest, line['when'])
            yield earliest, line
    # (Of one second, the activity log's line is listed first.)
    return [line for _, line in heapq.merge(written(ACTIVITY), written(DOWNLOADS), key=lambda timed: timed[0], reverse=True)]


def read_into(found, lines):
    """A log file's lines, each as the page lists it, added to found in the order they stand."""
    for line in lines:
        read = security.READ.fullmatch(line)
        try:
            when = datetime.fromisoformat(read.group(1))        # (as security.WHEN writes it; strptime took most of the page's time over full logs)
        except (AttributeError, ValueError):             # (not a line of the log's own: what went wrong in detail is in errors.log)
            continue
        stamp, kind, text = read.groups()
        kind, said = (kind, text.strip()) if kind in KINDS else ('server', line[len(stamp):].strip())
        if said:
            if 'is running.' in said:            # (a start line lists every address the server answers at; here the first is enough)
                said = re.sub(r'(is running\. \S+)(\s+http\S+)+', r'\1', said)
            found.append({'when': when, 'kind': kind, 'text': said})


@admins_only
def activity_page(request):
    """Admins: who logged in, what was changed, and what the server did, in plain words."""
    log = hosting.DATA / 'geneseeer.log'
    if 'download' in request.GET and log.exists():
        security.log.info('%s downloaded the logs', request.user.username)
        web.patient()                       # (a browser that stops taking it for a while is waited for, as for a download)
        return FileResponse(every_log(), as_attachment=True, filename=f'geneseeer-logs-{date.today().isoformat()}.zip')
    g = request.GET
    lines = log_lines()
    if g.get('kind') in KINDS:
        lines = [l for l in lines if l['kind'] == g['kind']]
    # (A date is found as it is written in the log and as the page says it: "2026-11-12", or "Nov 12". A line's own words
    # are looked in first; its time is said only for a line they do not have, and each day's words and each minute's
    # are made once, not for every line of them: full logs are a hundred thousand lines.)
    said_days, said_minutes = {}, {}

    def said_when(when):
        day = said_days.get(when.date()) or said_days.setdefault(when.date(), (f'{when:%Y-%m-%d}', f'{when:%a, %b %-d, %Y}'.lower()))
        minute = said_minutes.get((when.hour, when.minute)) or said_minutes.setdefault((when.hour, when.minute), (f'{when:%H:%M}', f'{when:%-I:%M %p}'.lower()))
        return f'{day[0]} {minute[0]} {day[1]}, {minute[1]}'
    for word in g.get('q', '').lower().split():
        lines = [l for l in lines if word in l['text'].lower() or word in said_when(l['when'])]
    today = datetime.now().date()
    for l in lines[:400]:
        l['label'] = ONE[l['kind']]
        if l['when']:
            days = (today - l['when'].date()).days
            l['day'] = 'Today' if days == 0 else 'Yesterday' if days == 1 else l['when'].strftime('%a, %b %-d')
    # The newest of what was found, newest first; or (the Time heading, the Sort menu) the same ones, oldest first.
    sort = sorting(g, ('when',), '-when')
    shown = lines[:400] if sort == '-when' else lines[:400][::-1]
    return render(request, 'inventory/activity.html', {
        'lines': shown, 'total': len(lines), 'g': g, 'kinds': KINDS.items(), 'has_log': log.exists(),
        'sort': sort, 'sorts': [('-when', 'Newest first'), ('when', 'Oldest first')]})
