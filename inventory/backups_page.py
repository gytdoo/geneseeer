"""Settings → Backups: how the backups stand, the list of them, how they are taken, and the deleted files they still
hold. Admins only.

The engine is backups.py (taken, thinned out, verified, restored); what a backup says of itself, and what changed from
one to another, is backup_contents.py. The settings here are config/hosting.py's backup_* (BACKUP_SETTINGS)."""
import json
import re
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user
from django.core.exceptions import ValidationError
from django.http import FileResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from config import hosting, web

from . import backup_contents as contents, backups, catalog, icons, links, put_back, security, stack
from .models import Device, Room
from .pages import admins_only, as_seen, asked_by_script, count, seen, text
from .server_page import size

# A backup holds every file in Downloads, those kept in the network among them: as one file it is downloaded only from
# inside the network (links.inside), with Download greyed out from outside, saying so. Its copies to the backup
# locations, and uploading and restoring one, are not held to that; nor is one building's map file from it, or its
# models list, which hold no accounts and no files (as a building's Export and the catalog's are not).
AWAY = 'A backup can be downloaded only from inside the network: it holds every file, the ones in the network only among them.'

# The schedule's choices as the page says them, and how a history taken that often thins out (backups.weigh: the one
# rule, without the steps a schedule never fills).
WEEKDAYS = [(str(n), day) for n, day in enumerate(('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'))]
MONTHDAYS = [(str(n), f'{n}{"th" if 10 < n < 14 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")}') for n in range(1, 29)] + [('last', 'last day')]
HOURS = [(str(h), f'{h % 12 or 12}:00 {"AM" if h < 12 else "PM"}') for h in range(24)]
HISTORY = {'3m': '3 months', '6m': '6 months', '1y': '1 year', '2y': '2 years', '5y': '5 years', 'forever': 'forever'}          # (kept for ...)
DELETED = {'7': '7 days', '30': '30 days', '90': '90 days', '365': '1 year', '0': 'the whole history'}
THINS = {'hour': 'Every backup for 2 days, then one a day for 2 weeks, one a week for 2 months, one a month after that.',
         'day': 'One a day for 2 weeks, then one a week for 2 months, one a month after that.',
         'week': 'One a week for 2 months, then one a month after that.',
         'month': 'One a month.'}
PART_SAID = {'pictures': 'tracing images, model pictures and photos', 'gear': 'configurations, manuals and firmware kept with devices and models',
             'downloads': 'the files in General, Buildings and Users', 'settings': 'name and look, Users & permissions settings, time zone, server and backup settings',
             'log': 'logins, changes and server events'}
ALWAYS = ('database', 'buildings', 'models')        # what every backup holds, and so every file it is downloaded as
SHOWN = 12              # the newest backups the list shows, until all are asked for


def part_sizes():
    """How large each part a backup can hold is now (backups.HOLDS), in bytes: the pictures, the files of models and
    devices, the other files in Downloads, the settings file and the activity log."""
    from .models import Download
    found = dict.fromkeys(backups.HOLDS, 0)
    media = Path(settings.MEDIA_ROOT)
    found['pictures'] = sum(f.stat().st_size for f in media.rglob('*') if f.is_file() and not f.is_symlink()) if media.is_dir() else 0
    for product, device, n in Download.objects.values_list('product_id', 'device_id', 'size'):
        found['gear' if product or device else 'downloads'] += n or 0
    found['settings'] = hosting.file().stat().st_size if hosting.file().is_file() else 0
    found['log'] = sum(f.stat().st_size for f in [*hosting.DATA.glob('geneseeer.log*'), *hosting.DATA.glob('downloads.log*')] if f.is_file())
    return found


def free_in(place):
    try:
        return shutil.disk_usage(place).free
    except OSError:
        return None


def schedule_said(saved):
    """When a scheduled backup is taken, as the end of a sentence: "every week on Sunday at 2:00 AM"."""
    every = saved['backup_every']
    on = {'week': f' on {dict(WEEKDAYS)[saved["backup_weekday"]]}', 'month': f' on the {dict(MONTHDAYS)[saved["backup_monthday"]]}'}.get(every, '')
    return f'every {every}{on}' + ('' if every == 'hour' else f' at {dict(HOURS)[saved["backup_at"]]}')


def when_said(when):
    return f'{timezone.localtime(when):%b %-d, %Y, %-I:%M %p}'


# ---------- the page ----------

def rows(measured):
    """Every backup, newest first, as the list says it (backups.listing), with what changed since the one before it,
    as their own accounts compare (so exact, whatever was thinned out between), whether a copy of it is damaged, and
    when its time comes (backups.weigh). measured: backups.measure of each place, for each backup's parts' sizes."""
    listed = backups.listing()
    weighed = {b['path'].name: b for b in backups.weigh(backups.folder())}
    damaged = backups.damaged_now()
    before = None
    for b in sorted((b for b in listed if b['kind'] != 'uploaded'), key=lambda b: (b['when'], b['name'])):
        b['first'] = before is None
        b['change'] = None if before is None else contents.changes(contents.described(before['path'], before['said']), contents.described(b['path'], b['said']))
        before = b
    for b in listed:
        change = b.get('change')
        b['changes_said'] = contents.said(change) if change else ''
        b['changes_title'] = ', '.join(change['buildings']) if change and len(change['buildings']) > 1 else ''
        b['unknown'] = b['kind'] != 'uploaded' and not b.get('first') and change is None          # (one of the two does not record what it holds: nothing to compare)
        b['state'] = 'damaged' if b['name'] in damaged else 'ok'
        weigh = weighed.get(b['name'], {})
        b.update(until=weigh.get('until'), why_kept=weigh.get('why', ''), due=weigh.get('due', False), newest=weigh.get('newest', False))
        each = next((m[1][b['name']] for place, m in measured.items() if b['name'] in m[1]), {})
        b['sizes'] = json.dumps({part: each.get(part, 0) for part in [*ALWAYS, *backups.HOLDS] if part in ALWAYS or part in b['holds']})
        b['url'] = reverse('settings_backup', args=[b['name']])
    return listed


def verified_said(listed, trouble):
    """The Verified tile: (what it says, what it says under that, whether it is good). Every backup is read back as it is
    written; every night all are read again (backups.verify_all). One not read back yet waits for its first
    night."""
    mine = [b for b in listed if backups.folder() in b['places']]
    found = backups.checked()
    here = found['places'].get(str(backups.folder()), {})
    seen = [here[b['name']]['at'] for b in mine if b['name'] in here]
    bad = sum(b['state'] == 'damaged' for b in mine)
    if not mine:
        return '', '', False
    if not seen:
        return 'Not yet', 'Tonight, then every night', False
    latest = max([*seen, found['night']] if found['night'] else seen)
    on = 'On this server · ' if 'away' in trouble else ''
    if bad:
        return f'{len(mine) - bad} of {count(len(mine), "backup")}', f'{bad} damaged · {when_said(latest)}', False
    if len(seen) < len(mine):
        return f'{len(seen)} of {count(len(mine), "backup")}', f'The rest tonight · {on}{when_said(latest)}', False
    return '1 backup' if len(mine) == 1 else f'All {len(mine):,} backups', f'{on}{when_said(latest)}', True


def since_said(was, now):
    """What has changed since a backup, in a few words ('' for nothing): the tile on the list and a backup's own page say
    it alike. By what each records of the data (contents.changes: a row made again as it was is no change); where the
    backup records too little to tell, by its fingerprint: Other changes."""
    change = contents.changes(was, now)
    if change is None:
        return 'Other changes' if now['fingerprint'] != was.get('fingerprint') else ''
    return contents.said(change, names=False)


def whole(request):
    """The page: how the backups stand, the list of them, how they are taken, the deleted files they still hold."""
    saved = hosting.load()
    measured = {place: backups.measure(place) for place in backups.places() if backups.reachable(place)}
    listed = rows(measured)
    if listed:
        oldest = min(listed, key=lambda b: (b['when'], b['name']))
    trouble = backups.trouble()
    newest = next((b for b in listed if b['kind'] != 'uploaded' and b['state'] == 'ok' and backups.folder() in b['places']), None)
    since, since_unknown = '', False
    if newest is not None:
        was = contents.described(newest['path'], newest['said'])
        if was is None:
            since_unknown = True
        else:
            since = since_said(was, contents.as_it_stands())
    gone = backups.deleted()
    for g in gone:
        g.update(icon=icons.of_file(g['filename']), said_size=size(g['size']))
    gone_size = sum(g['size'] for g in gone)
    verified, verified_when, verified_good = verified_said(listed, trouble)
    here = backups.folder()
    places, damaged_now = [], backups.damaged_now()
    for place in backups.places():
        there = [b for b in listed if place in b['places']]
        places.append({'path': place, 'said': str(place), 'own': place == here, 'reachable': place in measured, 'n': len(there),
                       'behind': sum(here in b['places'] and place not in b['places'] for b in listed) if place != here else 0,
                       'damaged': sum(str(place) in damaged_now.get(b['name'], {}) for b in there),        # (damaged in this location)
                       'used': size(measured[place][0]) if place in measured else '', 'free': size(free_in(place) or 0) if place in measured else ''})
    failing = sum(1 for slot in backups.slots(99) if slot.timestamp() > backups.stood()) if 'overdue' in trouble else 0
    why = backups.failure.get('said', '')
    shown = {
        'section': 'backups', 'mode': hosting.MODE, 'seen': stands(), 'settings_problem': hosting.broken(), 'unfinished': backups.unfinished(),
        'backups': listed, 'rows': listed if 'all' in request.GET else listed[:SHOWN], 'oldest': oldest if listed else None, 'newest': newest,
        # (Changes, once two backups one after the other have recorded what they hold: until then it could say nothing.)
        'changes_known': any(b.get('change') is not None for b in listed),
        'trouble': trouble, 'failing': failing, 'failure': (why.rstrip('.') + '.') if why else '',
        'damaged_n': len(damaged_now), 'away_places': [p['said'] for p in places if not p['reachable']],
        'behind_places': [(p['said'], backups.behind[p['said']].rstrip('.')) for p in places if p['reachable'] and p['said'] in backups.behind],
        'since': since, 'since_unknown': since_unknown,
        'verified': verified, 'verified_when': verified_when, 'verified_good': verified_good,
        'used': size(measured[here][0]) if here in measured else '', 'free': size(free_in(here) or 0),
        'gone': gone, 'gone_size': size(gone_size) if gone else '',
        'places': places, 'away': None if links.inside(request) else AWAY,
        'earlier_n': len({b.name for place in measured for b in backups.earlier_in(place)}),
    }
    return {**shown, **settings_shown(saved)}


def parts_of(backup):
    """How large each part of one backup is ({part: bytes}, as backups.measure counts them)."""
    whose, each, top = backups.whose_in(backup), {}, len(str(backup)) + 1
    for f in backup.rglob('*'):
        if f.is_file() and not f.is_symlink():
            part = backups.part_of(str(f)[top:], whose)
            each[part] = each.get(part, 0) + f.stat().st_size
    return each


def counted(map_file):
    """How many rooms and devices a building's map file holds: (rooms, devices); (None, None) where it cannot be read."""
    data = contents.unpacked(map_file)
    floors = data.get('floors') if isinstance(data, dict) else None
    if not isinstance(floors, list):
        return None, None
    rooms = sum(len(f.get('rooms') or []) for f in floors if isinstance(f, dict))
    return rooms, sum(len(f.get('devices') or []) for f in floors if isinstance(f, dict))


def one(request, path):
    """A backup's own page: what it is, how long it is kept, whether every copy of it is as it was written, and what is
    different now: the buildings, each as a map file then, and the models list."""
    listed = rows({backups.folder(): (0, {path.name: parts_of(path)})})
    b = next(r for r in listed if r['name'] == path.name)
    b['label'] = b['why']
    in_time = sorted(listed, key=lambda r: (r['when'], r['name']))
    at = in_time.index(b)
    older, newer = (in_time[at - 1] if at else None), (in_time[at + 1] if at + 1 < len(in_time) else None)
    was = contents.described(path, b['said'])
    unreadable = was is None and bool(b['said'].get('contents'))       # (one that recorded what it holds, which cannot be read now)
    if unreadable and backups._read(path / 'contents.json.gz') != b['said']['contents']:
        backups.note_damaged(path, 'contents.json.gz')
    differ, same, models_differ, since = [], [], False, ''
    if was is not None:
        now = contents.as_it_stands()
        since = since_said(was, now)
        ids = backups.same_ids(path, b['said'])
        then_maps, now_maps, paired = was['maps'], now['maps'], set()
        for pk, (name, _, own) in then_maps.items():
            rooms, devices = counted(path / 'maps' / f'{pk}.json.gz')
            try:
                weight = size((path / 'maps' / f'{pk}.json.gz').stat().st_size)
            except OSError:
                weight = ''
            there = put_back.counterpart(pk, name, ids)
            here = now_maps.get(str(there.pk)) if there is not None else None
            if here is not None:
                paired.add(str(there.pk))
            row = {'pk': pk, 'name': name, 'now': here[0] if here else '', 'rooms': rooms, 'devices': devices,
                   'gone': here is None, 'added': False, 'size': weight}
            (same if here is not None and here[2] == own else differ).append(row)
        differ += [{'pk': pk, 'name': name, 'rooms': None, 'devices': None, 'gone': False, 'added': True, 'size': ''}
                   for pk, (name, _, _) in now_maps.items() if pk not in paired]
        then_models, now_models = was['digests'].get('models') or {}, now['digests'].get('models') or {}
        models_differ = any(now_models.get(u) != digest for u, digest in then_models.items())        # (one gone or different now: not one added since)
        differ.sort(key=lambda n: n['name'].casefold())
        same.sort(key=lambda n: n['name'].casefold())
    # Each location's copy: verified as written there, and every night since; damaged; not there yet; or out of reach.
    found = backups.checked()['places']
    copies = []
    for place in backups.places():
        entry = found.get(str(place), {}).get(path.name)
        state = ('away' if not backups.reachable(place) else 'behind' if not (place / path.name).is_dir() else
                 'damaged' if entry and entry['wrong'] else 'sound' if entry else 'unchecked')
        copies.append({'place': str(place), 'own': place == backups.folder(), 'state': state, 'at': entry['at'] if entry else None,
                       'wrong': entry['wrong'] if entry else []})
    sound = [c for c in copies if c['state'] == 'sound']
    damaged = [c for c in copies if c['state'] == 'damaged']
    removed = backups.marks(path).get('removed', [])
    choices = [stack.choice(f'backup:{r["name"]}', r['url'], when_said(r['when']), sub=r['why'] + (f' · {r["note"]}' if r['note'] else ''), icon='clock')
               for r in listed]
    up = [stack.choice('section:' + reverse('settings_backups'), reverse('settings_backups'), 'Backups', icon='clock')]
    return {'section': 'backups', 'mode': hosting.MODE, 'one': b, 'known': was is not None, 'unreadable': unreadable, 'differ': differ, 'same': same, 'models_differ': models_differ,
            'models_n': len(was['digests'].get('models') or {}) if was is not None else 0, 'changed_since': since,
            'copies': copies, 'sound': len(sound), 'total': len(copies), 'damaged_copies': damaged,
            'verified': max((c['at'] for c in sound), default=None), 'behind': [c['place'] for c in copies if c['state'] == 'behind'],
            'unreachable': [c['place'] for c in copies if c['state'] == 'away'],
            'lost': [backups.listed_as(path, name) or name for name in removed],
            'older': older, 'newer': newer, 'away': None if links.inside(request) else AWAY,
            'backup_stack': stack.stack(up, choices, f'backup:{path.name}', fold=True, find='Find a backup'),
            'parts': [{'key': key, 'name': label, 'said': PART_SAID[key]} for key, label in backups.HOLDS.items()]}


SETTINGS = ['backup_every', 'backup_weekday', 'backup_monthday', 'backup_at', 'backup_history', 'backup_deleted', 'backup_left_out']


def stands():
    """How the page's settings stand, as it shows them and its Save would write them (see pages.seen). Not the
    locations: a save adds one or takes one off, and puts none back."""
    saved = hosting.load()
    return seen(*[(key, saved[key]) for key in SETTINGS])


def settings_save(request, _):
    """Save the page's settings. With Edit off only Add location is sent: it adds that location and changes nothing
    else. Adding one asks for the password: every backup is copied to it, and each holds every account."""
    as_seen(request, 'seen', stands())
    changes = {key: request.POST.get(key, '') for key in SETTINGS if key in request.POST}
    if 'holds-shown' in request.POST:           # (Edit on: a box for each part, checked where backups hold it; one not checked sends nothing)
        held = request.POST.getlist('holds')
        if not set(held) <= set(hosting.PARTS):
            raise ValueError('Backups can hold pictures, device and model files, downloads, settings and the activity log.')
        changes['backup_left_out'] = [key for key in hosting.PARTS if key not in held]
    was = hosting.load()['backup_places']
    changes['backup_places'] = [p for p in was if p not in request.POST.getlist('place-remove')] + [p for p in [text(request, 'place-new')] if p]
    wanted = hosting.clean({**hosting.load(), **changes})          # refuses anything that is not a setting, saying why
    added = next((Path(p) for p in wanted['backup_places'] if p not in was), None)
    if added:
        security.confirm_it_is_you(request, 'Enter your password to add a backup location: each backup holds every account.')
        backups.set_up(added)                   # refused, saying why, if nothing can be written there (last of what can refuse the save)
    try:
        changed, _ = hosting.save(changes)
    except OSError as e:                # (no room on the disk, as a rule)
        raise ValueError(f'The settings could not be saved ({e.strerror or e}). Nothing was changed.')
    if changed:
        security.changes.info('%s changed hosting settings: %s', request.user.username, ', '.join(changed))
    if added:
        return f'Saved. Backup location {added} added, and {count(backups.bring_up_to_date(added), "existing backup")} copied to it.'
    return 'Saved and applied.' if changed else 'No changes to save.'


def settings_shown(saved):
    """The settings card: the schedule, History, Deleted files and Contents, as the page says them and its boxes offer them."""
    sizes = part_sizes()
    every = saved['backup_every']
    return {'parts': [{'key': key, 'name': label, 'said': PART_SAID[key], 'on': key not in saved['backup_left_out'], 'size': size(sizes[key])} for key, label in backups.HOLDS.items()],
            'every': every, 'everys': hosting.EVERY, 'weekdays': WEEKDAYS, 'monthdays': MONTHDAYS, 'hours': HOURS, 'history': HISTORY, 'deleted': DELETED,
            'weekday': saved['backup_weekday'], 'monthday': saved['backup_monthday'], 'at': saved['backup_at'],
            'history_said': HISTORY[saved['backup_history']], 'deleted_said': DELETED[saved['backup_deleted']], 'history_now': saved['backup_history'],
            'deleted_now': saved['backup_deleted'], 'weekday_said': dict(WEEKDAYS)[saved['backup_weekday']], 'monthday_said': dict(MONTHDAYS)[saved['backup_monthday']],
            'at_said': dict(HOURS)[saved['backup_at']], 'thins': THINS[every], 'thins_each': json.dumps(THINS), 'schedule_said': schedule_said(saved),
            'holds_files': not {'downloads', 'gear'} <= set(saved['backup_left_out'])}         # (deleted files are kept only by backups that hold them)


# ---------- what its buttons do ----------

def kept(safety):
    """Where the data as it was before a restore is kept, said (safety: the backup that holds it)."""
    if backups.kind(safety) == 'before-restore':
        return 'The previous data is kept as a "Before restore" backup, so this can be undone.'
    return f'The previous data is kept as the backup of {backups.said_when(safety)} (nothing had changed since it), so this can be undone.'


def restore(request, restoring):
    """Restore a backup for an admin asking from the page (restoring: what restores it, backups.restore, returning what
    it does): whether its server settings came, and what it says of the rest. A restore logs everyone out. The one who
    asked is let straight back in where their login holds in what was restored, as the next page would find it: the
    same account with the same password (as in a backup of this same copy, as a rule). Where it does not, they are
    logged out too, at once, and told so: the login page shows it."""
    try:
        safety, said, came = restoring()
    except BaseException:
        try:
            request.session.cycle_key()
        except Exception:               # (what refused the restore is what is said, not a session that could not be written beside it)
            pass
        raise
    request.session.cycle_key()
    held = get_user(request).is_authenticated
    if not held:
        request.session.flush()
    # (A backup from before the copy was set up has nobody to log in as: the login page then has its setup link made, security.needs_setup.)
    out = ('Everyone else has been logged out.' if held else 'Everyone has been logged out, you too: log in with an account from the backup.' if security.has_admin()
           else 'Everyone has been logged out, you too. The backup has no admin account: create one with the setup link, which the login page says where to find.')
    # (That it can be undone is said only where the backup that undoes it was taken: backups.restore says what became of the data otherwise.)
    return came, ' '.join(filter(None, [said, kept(safety) if safety else '', out]))


def found(name):
    path = backups.find(name)
    if not path:
        raise ValueError('That backup no longer exists.')
    return path


def backup_take(request, _):
    taken, new, marked = backups.taking('manual')
    if new:
        return 'Backup created and verified.'
    if marked:
        return f'Nothing has changed since the backup of {backups.said_when(taken)}, so that one is now marked Manual and kept for at least a month.'
    return f'Nothing has changed since the backup of {backups.said_when(taken)}: no new one was needed.'


def backup_restore(request, name):
    path = found(name)
    # (Never the server settings of a backup that is not this server's own: uploaded, or elsewhere without its seal
    # over the very settings that would be applied. Its proxy and its update address are not this server's.)
    came, said = restore(request, lambda: backups.restore(path, server=bool(request.POST.get('with_settings'))))
    return f'Restored the {"uploaded " if backups.kind(path) == "uploaded" else ""}backup of {backups.said_when(path)}{", including server settings" if came else ""}. {said}'


def backup_upload(request, _):
    """A backup from a file downloaded earlier, from this copy or another: listed, verified and kept like the others
    (an uploaded one a month from its upload), to look over and restore from its own page."""
    upload = request.FILES.get('file')
    if not upload:
        raise ValueError('Choose a backup file first.')
    if upload.size > backups.MOST_SENT:
        raise ValueError(backups.TOO_LARGE)
    path = backups.take_in(upload.chunks())
    backups.mark(path, note=Path(upload.name).name[:80])
    backups.spread(path)
    return f'Backup added from {Path(upload.name).name}: its own page says what differs from now, and restores it.'


def backup_keep(request, name):
    path = found(name)
    keep = not backups.marks(path).get('keep', False)
    backups.mark(path, keep=keep)
    if keep:
        return 'Kept until you delete it.'
    weigh = next((w for w in backups.weigh(backups.folder()) if w['path'].name == name), None)
    if weigh and weigh['due']:
        return 'No longer kept until you delete it. Its time has passed, so it is deleted at the next scheduled backup.'
    later = f' It is kept until {timezone.localtime(weigh["until"]):%b %-d, %Y}{" or later" if weigh["newest"] else ""}.' if weigh and weigh['until'] else ''
    return 'No longer kept until you delete it: it thins out with the others.' + later


def backup_note(request, name):
    path = found(name)
    note = ' '.join(request.POST.get('note', '').split())[:80]
    backups.mark(path, note=note)
    return 'Saved.'


def backup_delete(request, name):
    away = backups.remove(name)
    if away:
        return (f'Backup deleted, but not from {", ".join(str(place) for place in away)}: {"it" if len(away) == 1 else "they"} could not be reached. '
                'Where it is still there, it is thinned out as its time comes.')
    return 'Backup deleted from all locations.'


def earlier_delete(request, _):
    done, left, away = backups.remove_earlier()
    said = f'{done} backup{"" if done == 1 else "s"} from earlier versions deleted.'
    if left:
        said += f' {left} could not be: Activity says why.'
    if away:
        said += f' {", ".join(str(place) for place in away)} could not be reached: any there are deleted when this is asked again.'
    return said


def backup_repair(request, name):
    left, made = [], {}
    for each in ([name] if name else list(backups.damaged_now())):
        left += backups.repair(each, made)
    failed = [why for _, _, why in left if why != 'no sound copy']
    if failed:
        raise ValueError(f'{count(len(left), "damaged part")} could not be repaired: {failed[0].rstrip(".")}. Try Repair again once that is put right.')
    if left:
        raise ValueError(f'{count(len(left), "damaged part")} could not be repaired: no location has a sound copy of {"it" if len(left) == 1 else "them"}. '
                         'Delete the damaged backup, or keep it as it is: the rest of it is intact.')
    return 'Repaired from a sound copy, and verified again: the backups are intact.'


def backup_building(request, about):
    """Put one building back as a backup holds it (about: the backup's name / the building's id then)."""
    name, _, pk = about.partition('/')
    path = found(name)
    building, _ = put_back.building(path, pk)
    rooms, devices = Room.objects.filter(floor__building=building).count(), Device.objects.filter(floor__building=building).count()
    security.changes.info('%s put back the building "%s" from the backup %s', request.user.username, building.name, path.name)
    return ' '.join([f'Put back {building.name} as it was on {backups.said_when(path)}: {count(rooms, "room")}, {count(devices, "device")}. '
                     'How things stood before is kept as a backup.', *building.left_out])


def backup_models(request, name):
    """Put the models list back as a backup holds it: those gone added again, those different set back; none deleted."""
    path = found(name)
    added, set_back, left, safety = put_back.models(path)
    if safety is None:
        return ' '.join(['Nothing to put back: the models list is as it was then.', *(f'{said}.' for said in left)])
    security.changes.info('%s put back the models list from the backup %s: %s added again, %s set back', request.user.username, path.name, added, set_back)
    did = [f'{count(added, "model")} added again' if added else '', f'{count(set_back, "model")} set back as {"it was" if set_back == 1 else "they were"}' if set_back else '']
    return ' '.join([f'Put back the models list as it was on {backups.said_when(path)}: {" and ".join(filter(None, did)) or "nothing could be"}. '
                     'No model was deleted. How things stood before is kept as a backup.', *(f'{said.rstrip(".")}.' for said in left)])


def file_back(request, name):
    """Put a deleted file back where it was, from the Deleted files list (nothing is replaced: no password)."""
    f, wanted, made = put_back.file(name)
    security.changes.info('%s put back the deleted file "%s" %s', request.user.username, f.filename, f.where)
    said = f'Put back {f.filename} {f.where}.' if f.filename == wanted else f'Put back {wanted} {f.where}, as {f.filename}: another there has its name now.'
    if made:
        said += f' {"Its folder" if made == 1 else f"{made} of its folders"}, deleted since, {"was" if made == 1 else "were"} made again.'
    return said


def file_remove(request, name):
    took = backups.take_out_now(name)
    if took is None:
        raise ValueError('That file is no longer kept in the backups.')
    return f'Removed from every backup: {size(took)} freed in each location.'


ACTIONS = {
    'settings_save': settings_save, 'backup_take': backup_take, 'backup_restore': backup_restore, 'backup_upload': backup_upload,
    'backup_delete': backup_delete, 'backup_repair': backup_repair, 'file_remove': file_remove,
    'backup_keep': backup_keep, 'backup_note': backup_note, 'backup_building': backup_building, 'backup_models': backup_models,
    'file_back': file_back, 'earlier_delete': earlier_delete,
}
WITH_A_PASSWORD = {'backup_restore', 'backup_delete', 'earlier_delete', 'file_remove', 'backup_building', 'backup_models'}       # and a whole backup's download (see security.confirm_it_is_you)
LOGS_ITS_OWN = {'settings_save', 'backup_building', 'backup_models', 'file_back'}             # (saving settings writes a shorter line; a put back writes what it changed)
BACK = re.compile(r'/settings/backups/(?:[\w-]+/)?(?:\?all)?')          # where a button may send the page back to: the list, or a backup's own page


def one_part(request, path):
    """From a backup's own page: one building as it was then, as a map file (building: its id), or the models list as
    a catalog file (only=models)."""
    stamp = f'{timezone.localtime(backups.taken_at(path)):%Y%m%d}'
    if request.POST.get('building'):
        maps = backups.told(path).get('maps') or {}
        pk = request.POST['building']
        if not (pk.isascii() and pk.isdigit() and pk in maps):          # (by its id alone: what a backup says of itself may be anything)
            raise ValueError('That building is not in this backup.')
        data = put_back.part(path, f'maps/{pk}.json.gz', maps[pk][1], f'The map file of {maps[pk][0]}')
        if not isinstance(data, dict):
            raise ValueError('That building is not in this backup.')
        if not backups.same_ids(path):          # (its ids may name other things here: a load finds its people and types by their names)
            data['copy'] = None
        security.log.info('%s downloaded the map file of %s from the backup %s', request.user.username, maps[pk][0], path.name)
        response = JsonResponse(data, json_dumps_params={'indent': 1})
        response['Content-Disposition'] = f'attachment; filename="{slugify(maps[pk][0]) or "building"}-map-{stamp}.json"'
        web.patient()
        return response
    if request.POST.get('only') == 'models':
        if not backups.told(path).get('models'):
            raise ValueError('This backup holds no models list: it restores only as a whole.')
        listed = put_back.part(path, 'models.json.gz', backups.told(path)['models'], 'The models list')
        out = tempfile.TemporaryFile(dir=hosting.uploads())
        catalog.save_list_to(listed, path / 'media', out)
        out.seek(0)
        security.log.info('%s downloaded the models list of the backup %s', request.user.username, path.name)
        web.patient()
        return FileResponse(out, as_attachment=True, filename=f'geneseeer-catalog-{stamp}.zip')
    raise ValueError('Unknown action. Reload the page and try again.')


def download(request, path):
    """A backup as one .zip: all of it, or without the parts the Download dialog left unchecked (parts-shown: it was the
    dialog that asked). The database, the buildings and the models list are in every file."""
    chosen = request.POST.getlist('part') if 'parts-shown' in request.POST else list(backups.HOLDS)
    left = [key for key in backups.HOLDS if key in backups.told(path)['holds'] and key not in chosen]
    security.log.info('%s downloaded the backup %s%s', request.user.username, path.name, f' without {", ".join(left)}' if left else '')
    web.patient()                       # (a browser that stops taking it for a while is waited for, as for a download)
    return FileResponse(backups.as_one_file(path, leave=left), as_attachment=True, filename=path.name + (f'-without-{"-".join(left)}' if left else '') + '.zip')


def act(request):
    """What a button on the page asks for (its "action", with what it is about after a colon): done, and said."""
    name, _, about = request.POST.get('action', '').partition(':')
    asked = asked_by_script(request)            # the page's own Save: it keeps what was typed on an error
    try:
        if name == 'backup_download' and (request.POST.get('building') or request.POST.get('only')):
            return one_part(request, found(about))
        if name == 'backup_download' and not links.inside(request):
            raise ValueError(AWAY)
        if name in WITH_A_PASSWORD or name == 'backup_download':
            security.confirm_it_is_you(request)
        if name == 'backup_download':           # a backup as one file: it holds the accounts, so it is asked for with a password and noted
            return download(request, found(about))
        if name not in ACTIONS:
            raise ValueError('Unknown action. Reload the page and try again.')
        said = ACTIONS[name](request, about)
        messages.success(request, said)
        if name not in LOGS_ITS_OWN:
            security.log.info('%s: %s', request.user.username, said)
    except (ValueError, ValidationError) as e:
        said = ' '.join(e.messages) if isinstance(e, ValidationError) else str(e)
        if asked:           # (a password that is wanted is asked for by the page, which sends the save again with it)
            return JsonResponse({'ok': False, 'message': said, **({'password': True} if isinstance(e, security.PasswordNeeded) else {})})
        messages.error(request, said)
    if asked:
        return JsonResponse({'ok': True})
    back = request.POST.get('next', '')
    if BACK.fullmatch(back) and name != 'backup_delete':
        return redirect(back)
    return redirect('settings_backups')


@admins_only
def page(request, name=''):
    if request.method == 'POST':
        return act(request)
    if name:
        path = backups.find(name)
        if not path:
            messages.error(request, 'That backup no longer exists.')
            return redirect('settings_backups')
        return render(request, 'inventory/backups.html', one(request, path))
    return render(request, 'inventory/backups.html', whole(request))
