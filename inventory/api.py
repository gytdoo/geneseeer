"""The plumbing every JSON endpoint shares: who may call it, all-or-nothing changes, refusals as readable
messages, and a line in the activity log for each change made on the map.
"""
import json
from functools import partial, wraps

from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.http import Http404, JsonResponse

from . import access, pictures, security
from .models import Device, Drop, Room, SwitchPort
from .pages import BUSY, Stale, read_json


def api(part='map', whole=True, reads=None):
    """Wrap a JSON endpoint of a part of the app: a login whose role may look at the part reads it (GET), and one
    that may change it (Edit, or Manage for files) changes it. reads: what else decides who may read, instead of
    looking at the part (part=None: any login reads, and nobody changes anything). A change is made whole or not
    at all. (whole=False: the view keeps nothing, or sees to that itself.)"""
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return JsonResponse({'error': 'Not logged in.'}, status=401)
            if request.method == 'GET' and not (reads(user) if reads else access.can(user, part) if part else True):
                return JsonResponse({'error': 'Your account does not have access to this.'}, status=403)
            if request.method != 'GET' and not (part and access.can(user, part, 'edit')):
                return JsonResponse({'error': 'Your account cannot change this.'}, status=403)
            try:
                before = named(request, kwargs)
                if request.method == 'GET' or not whole:
                    response = view(request, *args, **kwargs)
                else:
                    with pictures.only_if_saved(), transaction.atomic():          # a refused change leaves nothing half-done behind
                        response = view(request, *args, **kwargs)
                if request.method != 'GET' and response.status_code < 300:
                    note_change(request, before, response)
                return response
            except Stale as e:
                return JsonResponse({'error': str(e), **({'theirs': e.theirs} if e.theirs else {})}, status=409)
            except ValidationError as e:
                return JsonResponse({'error': '; '.join(e.messages)}, status=400)
            except Http404:                 # asked for by a script, so answered as one expects: in JSON, with words to show
                return JsonResponse({'error': 'That is no longer there. Someone else may have deleted it.'}, status=404)
            except OperationalError as e:   # (the database still busy with other saves after waiting its turn: nothing was written)
                if 'locked' not in str(e):
                    raise
                return JsonResponse({'error': BUSY}, status=503)
            except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, IntegrityError) as e:
                # A change that sent something which cannot be used (a word or a list where names and values were
                # meant, among them). The map's own script does not send such things, so it is either a mistake in
                # the app or someone trying the door: refused, with where it went wrong kept for whoever looks into
                # it (errors.log). When only reading, such a failure is the app's own, and is left to be reported as one.
                # One line for a login and a kind of request in ten minutes, the next saying how many more there were
                # (security.Together): a login that may change the map could otherwise fill the log, and errors.log
                # with it, by sending the same nonsense over and over.
                if request.method == 'GET':
                    raise
                security.refusals((request.user.pk, request.method, getattr(request.resolver_match, 'route', '')),          # (the kind of request: its address with no id in it)
                                  partial(security.log.warning, exc_info=True), 'Refused %s %s from %s', request.method, request.path, request.user.username)
                return JsonResponse({'error': f'Bad request: {e}'}, status=400)
        return wrapper
    return decorator


MOVES = {'x', 'y', 'route', 'points', 'aim', 'reach', 'seen'}     # dragging things about is not worth a line in the log each time; "seen" is no change at all


def named(request, kwargs):
    """What a change is about to touch, by name, so the log can say so even after it is gone."""
    what = request.path.split('/')[2] if request.path.count('/') > 2 else ''
    model = {'devices': Device, 'rooms': Room, 'jacks': Drop, 'ports': SwitchPort}.get(what)
    if not model or request.method == 'GET' or 'pk' not in kwargs:
        return what, ''
    thing = model.objects.filter(pk=kwargs['pk']).first()
    if what == 'ports':
        return what, f'{thing.name} on {thing.switch.name}' if thing else ''
    return what, (getattr(thing, 'name', '') or getattr(thing, 'label', '')) if thing else ''


# What the activity log calls each kind of thing changed on the map. (A floor is not among them: a save from the
# map notes what was typed itself, and where things stand and run is a move like any other, which is not noted.)
NOUNS = {'devices': 'device', 'rooms': 'room', 'jacks': 'wall jack', 'ports': 'switch port'}


def note_change(request, before, response):
    """One readable line in the activity log for each change made on the map."""
    what, was = before
    noun = NOUNS.get(what)
    if not noun:
        return
    try:
        sent = json.loads(request.body or '{}') if request.method != 'DELETE' else {}
        got = json.loads(response.content or '{}')
    except ValueError:
        return
    if not isinstance(sent, dict) or not isinstance(got, dict):
        return
    told = {'devices': access.DEVICE, 'rooms': access.ROOM, 'jacks': access.JACK}.get(what)
    if told:
        sent = access.writable(sent, request.user, told)          # (what it may write: the rest of what it sent was let go of)
    name = got.get('name') or got.get('label') or was
    who = request.user.username
    if request.method == 'DELETE':           # (and what went with it, where the view says: map_page.goes_with)
        security.changes.info('%s deleted the %s "%s"%s', who, noun, was, f', and with it {got["went"]}' if got.get('went') else '')
    elif request.method == 'POST':
        security.changes.info('%s added the %s "%s"', who, noun, name)
    elif set(sent) - MOVES:
        note_typed(request.user, what, name, sent)


# What the log calls a detail whose name here is not what its box is called.
CALLED = {'ip': 'IP address', 'mac': 'MAC address', 'dhcp': 'DHCP', 'subnet': 'subnet mask', 'person': 'assigned to', 'wiring': 'connection', 'model_id': 'model',
          'cables': 'other cables', 'kind': 'type', 'spread': 'view width', 'open': 'open to its neighbors', 'route_notes': 'cable notes', 'panel_port': 'a panel port'}


def note_typed(user, what, name, sent):
    """The line for something changed by typing: who, what, and which of its details."""
    fields = ', '.join(sorted({CALLED.get(k, k.replace('_', ' ')) for k in set(sent) - MOVES}))         # (each once: a model is sent by its number and its name)
    if fields:
        security.changes.info('%s changed the %s "%s" (%s)', user.username, NOUNS[what], name, fields)


def body(request):
    data = read_json(request.body or '{}')
    if not isinstance(data, dict):
        raise ValueError('expected a JSON object')
    return data
