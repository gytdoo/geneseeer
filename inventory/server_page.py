"""The Server page (under Settings): everything about running Geneseeer on this machine. Admins only. (Backups have a
page of their own, backups_page.py, which saves their settings.)

What is saved here goes into the data folder's hosting.json (see config/hosting.py). The page always says
which settings apply the moment they are saved and which wait for a restart, and shows both values when
a saved one is still waiting.
"""
import platform
import shutil
from datetime import date
from functools import cache
from zoneinfo import available_timezones

import django
from django.conf import settings
from django.contrib import messages
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.http.request import split_domain_port
from django.shortcuts import redirect, render
from django.utils import timezone

from config import BUILD, VERSION, hosting, notices, update as updates, web

from . import backups, security
from .pages import admins_only, as_seen, asked_by_script, count, seen
from .models import Device, Room

NETWORK = ['port', 'listen', 'hosts', 'link_address', 'certificate', 'certificate_key', 'proxy', 'timezone', 'update_source']


def stands():
    """How the server's settings stand, as the page shows them and its Save would write them (see pages.seen)."""
    saved = hosting.load()
    return seen(*[(key, saved[key]) for key in NETWORK + ['hsts']])


def save(request):
    as_seen(request, 'seen', stands())
    changes = {key: request.POST.get(key, '') for key in NETWORK if key in request.POST}           # only what the page shows
    if 'hsts-shown' in request.POST:            # (a box that is not checked sends nothing: the page says it was there)
        changes['hsts'] = bool(request.POST.get('hsts'))
    wanted = hosting.clean({**hosting.load(), **changes})          # refuses anything that is not a setting, saying why
    # Where updates come from decides what this server runs: changing it takes the admin's password, as installing
    # one does, so that a browser left logged in is not enough to point the next update somewhere else.
    saved = hosting.load()
    was = saved['update_source']
    if wanted['update_source'] != was:
        security.confirm_it_is_you(request, 'Enter your password to change the update address.')
    # So does the proxy, which is believed about each visitor's address (and so about who is paused after wrong
    # passwords): changed from a browser left logged in, it would open a way in.
    if wanted['proxy'] != saved['proxy']:
        security.confirm_it_is_you(request, 'Enter your password to change the proxy address.')
    # And the address for links, which Copy link puts before every file's and folder's address that is given out:
    # changed from a browser left logged in, the links copied next would lead somewhere else.
    if wanted['link_address'] != saved['link_address']:
        security.confirm_it_is_you(request, 'Enter your password to change the address for links.')
    # Its name must be one this server answers to (hosting.AllowedHosts), or every link copied would be refused.
    if wanted['link_address'] and (wanted['link_address'] != saved['link_address'] or wanted['hosts'] != saved['hosts']):
        host, _ = split_domain_port(wanted['link_address'].split('://', 1)[1])
        if host not in {*wanted['hosts'], *hosting.own_names()}:
            raise ValueError(f'Address for links: this server does not answer to {host}, so its links would not open. Add {host} to Extra names too.')
    if (wanted['certificate'] or wanted['certificate_key']) and {'certificate', 'certificate_key'} & set(changes):
        problem = web.certificate_problem(wanted['certificate'], wanted['certificate_key'])
        if problem:
            raise ValueError(f'The certificate cannot be used: {problem}. Nothing was changed. Help, under HTTPS setup, shows how to install the pair for it.')
    if wanted['port'] not in (hosting.RUNNING['port'], hosting.load()['port']):
        problem = hosting.port_problem(wanted['port'], wanted['listen'])
        if problem:
            raise ValueError(f'Port {wanted["port"]} {problem}, so Geneseeer could not start on it. Choose another port.')
    try:
        changed, later = hosting.save(changes)
    except OSError as e:                # (no room on the disk, as a rule)
        raise ValueError(f'The settings could not be saved ({e.strerror or e}). Nothing was changed.')
    noted = [label for label in changed if label != hosting.FIELDS['update_source'][2]]         # (the address gets a line of its own, with what it was and is)
    if wanted['update_source'] != was:
        security.changes.info('%s changed the update address from %s to %s', request.user.username, was or 'none', wanted['update_source'] or 'none')
    if later:
        security.changes.info('%s changed hosting settings (for the next restart): %s', request.user.username, ', '.join(later))
    if later and hosting.MODE == 'server':
        return f'Saved. Restart the server to apply: {", ".join(later)}.'
    if later:
        return f'Saved. Applies the next time the server starts: {", ".join(later)}.'
    if noted:
        security.changes.info('%s changed hosting settings: %s', request.user.username, ', '.join(noted))
    return 'Saved and applied.' if changed else 'No changes to save.'


def sessions_clear(request, _):
    others = Session.objects.exclude(session_key=request.session.session_key)
    n = others.count()
    others.delete()
    return f'Logged out {count(n, "other session")}. You are still logged in.'


def db_check(request, _):
    result = backups.healthy()
    if result != 'ok':
        raise ValueError(f'The database reported a problem: {result}. Restore the most recent good backup.')
    return 'Database integrity check passed.'


class Notice(str):
    """What an action says that is neither done nor refused, shown as the page's own notes are (neutral)."""


def update_check(request, _):
    """Ask the update address what its newest version is. (Only ever when someone asks: the server makes no
    calls of its own.)"""
    try:
        release = updates.look(hosting.load()['update_source'])
    except updates.Unpublished as e:            # (nothing published there yet: nothing to update to, and nothing went wrong)
        return Notice(e)
    if release['newer']:
        return f'Version {release["version"]} is available.'
    if release['version'] == VERSION:
        return f'Geneseeer is up to date (version {VERSION}).'
    return f'The installed version ({VERSION}) is newer than the latest release there ({release["version"]}).'


def update_install(request, version):
    """Put the newest version in this one's place, and restart into it. It is asked for with the admin's password:
    this replaces the program that holds everything. version: the one the page offered and the admin agreed to."""
    if not hosting.MODE:
        raise ValueError('This server was not started with the geneseeer command, so it cannot restart into an update from here.')
    address = hosting.load()['update_source']
    release = updates.look(address)                 # (asked afresh: what is installed is what is there now)
    if not release['newer']:
        raise ValueError(f'No newer version is available (installed: {VERSION}; latest release: {release["version"]}).')
    if release['version'] != version:           # another has been released since the page was drawn: it is shown, not installed unseen
        raise ValueError(f'The latest release is now version {release["version"]}. Review it, then select Update again.')
    note = updates.install(release, address)
    security.log.info('%s installed version %s in place of %s, from %s', request.user.username, release['version'], VERSION, address)
    if note:
        security.log.warning(note)
    return release['version']


ACTIONS = {
    'settings_save': lambda r, _: save(r), 'sessions_clear': sessions_clear, 'db_check': db_check, 'update_check': update_check,
}
WITH_A_PASSWORD = {'update_install'}       # see security.confirm_it_is_you
zones = cache(lambda: sorted(available_timezones()))


def size(n):
    if n >= 1024 ** 3:
        return f'{n / 1024 ** 3:.1f} GB'
    return f'{max(1, round(n / 1024)) if n > 0 else 0} KB' if n < 1024 * 1024 else f'{n / 1024 / 1024:.1f} MB'          # (something is never "0 KB")


def disk():
    usage = shutil.disk_usage(hosting.DATA)
    return {'free': size(usage.free), 'total': size(usage.total), 'low': usage.free < 1024 ** 3}


def restart_or_stop(request, what, updated=''):
    """Restart or Shut down, from the page: the server is asked, and the page that says so is sent first.
    updated: the version just installed, which the restart is into."""
    if not hosting.MODE:
        messages.error(request, 'This server was not started with the geneseeer command, so it cannot restart or shut down from here.')
        return redirect('server')
    security.log.info('%s requested a %s from the Server page', request.user.username, 'restart' if what == 'restart' else 'shutdown')
    hosting.ask(what)
    # Where to come back to. Asked at the server's own address, the port may be about to change, and whether it
    # speaks https: a certificate saved (and usable) or taken away is what it answers with after the restart. Asked
    # any other way (through a proxy, or in developer mode) the address stays what it is. (An address on its scheme's
    # own port, 443 or 80, is typed and sent without it: https://maps.example.org/ is on 443.)
    host, asked_port = split_domain_port(request.get_host())
    back = request.build_absolute_uri(request.path)
    if hosting.MODE != 'dev' and host and (asked_port or ('443' if request.is_secure() else '80')) == str(hosting.RUNNING['port']):
        saved = hosting.load()
        https = (saved['certificate'] or saved['certificate_key']) and not web.certificate_problem(saved['certificate'], saved['certificate_key'])
        port = hosting.PORT_FLAG or saved['port']
        back = f'{"https" if https else "http"}://{host}{"" if port == (443 if https else 80) else f":{port}"}{request.path}'
    return render(request, 'inventory/server_wait.html', {'restarting': what == 'restart', 'back': back, 'as_a_service': hosting.under_systemd() or hosting.the_service(), 'updated': updated,
                                                         'status': hosting.command('status'),           # (what says why, where it does not come back)
                                                         'started': str(hosting.STARTED)})         # (the page that waits tells the next server from this one by it)


def act(request):
    """What a button on these pages asks for (its "action", with what it is about after a colon): done, and said."""
    name, _, about = request.POST.get('action', '').partition(':')
    if name in ('restart', 'stop'):
        return restart_or_stop(request, name)
    asked = asked_by_script(request)            # the page's own Save: it keeps what was typed on an error
    try:
        if name in WITH_A_PASSWORD:
            security.confirm_it_is_you(request)
        if name == 'update_install':            # the new program is in place: the restart is into it
            version = update_install(request, about)
            messages.success(request, f'Updated to version {version}.')         # (said on the Server page, once the new version is there to show it)
            return restart_or_stop(request, 'restart', updated=version)
        if name not in ACTIONS:
            raise ValueError('Unknown action. Reload the page and try again.')
        said = ACTIONS[name](request, about)
        (messages.info if isinstance(said, Notice) else messages.success)(request, said)
        if name != 'settings_save':             # (saving settings writes its own, shorter line)
            security.log.info('%s: %s', request.user.username, said)
    except (ValueError, ValidationError) as e:
        said = ' '.join(e.messages) if isinstance(e, ValidationError) else str(e)
        if asked:           # (a password that is wanted is asked for by the page, which sends the save again with it)
            return JsonResponse({'ok': False, 'message': said, **({'password': True} if isinstance(e, security.PasswordNeeded) else {})})
        messages.error(request, said)
    if asked:
        return JsonResponse({'ok': True})
    back = request.POST.get('next', '')
    if back.startswith('/settings/'):            # asked from another Settings tab: go back there
        return redirect(back)
    return redirect('server')


@admins_only
def server_page(request):
    if 'licenses' in request.GET:               # the software this is built on, and its terms
        return HttpResponse(notices.text(), content_type='text/plain; charset=utf-8')
    if 'started' in request.GET:                # when this server started: what the page that waits out a restart asks (ui.js)
        return HttpResponse(str(hosting.STARTED), content_type='text/plain; charset=utf-8')
    if request.method == 'POST':
        return act(request)
    saved = hosting.load()
    fields = {key: {'saved': saved[key], 'running': hosting.RUNNING[key], 'default': default,
                    'waits': when == 'restart' and saved[key] != hosting.RUNNING[key]}
              for key, (default, when, _) in hosting.FIELDS.items()}
    fields['port']['waits'] = fields['port']['waits'] and not hosting.PORT_FLAG
    fields['hosts']['saved'] = ' '.join(saved['hosts'])
    listing = backups.listing()
    last = backups.newest(backups.folder())         # (not one uploaded, nor one dated ahead: not how things stood here)
    newest = next((b for b in listing if last is not None and b['name'] == last.name), None)
    shown = {'section': 'server', 'mode': hosting.MODE, 'fields': fields, 'seen': stands(), 'settings_problem': hosting.broken(),
             'unfinished': backups.unfinished()}
    db = settings.DATABASES['default']['NAME']
    port = (hosting.running() or {}).get('port') or hosting.RUNNING['port']
    will = hosting.PORT_FLAG or saved['port']               # (the port it will have, once restarted)
    shown.update({
        'version': VERSION, 'build': BUILD, 'frozen': hosting.FROZEN, 'up': hosting.uptime(hosting.STARTED), 'waiting': hosting.waiting(),
        'port': port, 'port_flag': hosting.PORT_FLAG, 'addresses': hosting.reach(port, hosting.RUNNING['listen'], hosting.HTTPS),
        'serves_https': hosting.HTTPS, 'certificate': web.certificate_facts(saved['certificate']) if saved['certificate'] else {},
        'held_local': hosting.held_local(hosting.RUNNING, hosting.HTTPS), 'account': hosting.account(),
        'fallback': will,                   # (where it answers on this machine alone, with a certificate that cannot be used)
        'behind': 8000 if will in (80, 443) else will,          # (where it is behind a proxy, which takes 80 and 443)
        'certificate_problem': web.certificate_problem(saved['certificate'], saved['certificate_key']) if saved['certificate'] or saved['certificate_key'] else '',
        'own_names': ', '.join(hosting.own_names()), 'extra_names': hosting.extra_names(), 'facing': hosting.facing(),
        'over_https': request.is_secure(), 'here': request.build_absolute_uri('/'), 'proxy': hosting.RUNNING['proxy'],
        'starts_itself': hosting.under_systemd(),
        'people_active': security.people(security.active()), 'zones': zones(),
        'data': hosting.DATA, 'db_size': size(db.stat().st_size) if hasattr(db, 'stat') and db.exists() else '',
        'counts': [f'{Room.objects.count():,} rooms', f'{Device.objects.count():,} devices'],
        'software': f'Python {platform.python_version()}, Django {django.get_version()}', 'software_os': f'{platform.system()} {platform.release()}',
        'disk': disk(), 'newest_backup': f"{timezone.localtime(newest['when']):%b %-d, %Y, %-I:%M %p}" if newest else '',
        'newest_until': f"{timezone.localtime(newest['until']):%b %-d, %Y, %-I:%M %p}" if newest and newest['until'] else '', 'backups_overdue': bool(listing) and backups.overdue(),
        'backups_damaged': len(backups.damaged_now()),          # (a copy not as it was written: the Backups page says which, and repairs it)
        'places_away': [place for place in backups.places()[1:] if not backups.reachable(place)],          # (nothing is copied to these: the Backups page says which)
        'update': updates.seen(saved['update_source']), 'update_unable': updates.unable(),
    })
    if shown['update'] and not shown['update'].get('none'):          # its date as a date, to be shown as the page shows dates
        try:
            shown['update'] = {**shown['update'], 'released': date.fromisoformat(shown['update']['released'])}
        except ValueError:
            shown['update'] = {**shown['update'], 'released': None}
    return render(request, 'inventory/server.html', shown)
