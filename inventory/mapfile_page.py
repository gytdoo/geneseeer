"""What can be carried between copies of Geneseeer as a file. A building, as a map file: save one (Export, in its row
of Settings → Buildings), look inside one and load the building it holds (Add building there, Import a map file). The
models and their pictures, as a catalog file: Inventory's Export and its Add model. Admins only."""
import re
import secrets
import tempfile
import time

from django.contrib import messages
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from django.urls import reverse
from django.utils.text import slugify

from config import hosting, web

from . import access, backups, catalog, mapfile, security
from .models import Building, Device, Room
from .pages import admins_only, count, read_json


def kept_file(name):
    """A file being looked at, by the name it was given when it was looked inside: where it is kept, and what it
    holds. ValueError where none is kept under that name: it has been loaded since, or a day has passed, or it is no
    such name at all (only what looks like one is looked for)."""
    try:
        if not re.fullmatch(r'[0-9a-f]{32}', name or ''):
            raise FileNotFoundError(name)
        held = hosting.uploads() / f'mapfile-{name}.json'
        return held, held.read_bytes()
    except OSError:
        raise ValueError('The preview has expired. Choose the file again.')


def read(raw):
    """What a map file's bytes say, or ValueError where they are no such file."""
    try:
        return read_json(raw.decode('utf-8-sig'), most=10 ** 15)          # (its devices' files are named with their sizes, in bytes)
    except ValueError:
        raise ValueError('This file could not be read as a map file.')


def looked_at(request):
    """What Settings → Buildings shows of a map file being looked inside (?looked=, the name it is kept under): what it
    holds, and what it was called, said to the one who chose it. The page drawn again shows it still: Edit switched on
    to replace a building, or the page loaded anew."""
    looked = request.GET.get('looked')
    if not looked:
        return {}
    try:
        inside = mapfile.describe(read(kept_file(looked)[1]))
    except ValueError as e:
        return {'look_error': str(e)}
    was, name = request.session.get('looked') or (None, None)
    return {'inside': inside, 'looked': looked, 'filename': name if was == looked else None}


@admins_only
@require_POST
def map_files(request):
    """Admins only: what an import is sent to. A map file chosen on Settings → Buildings is looked inside first, and
    shown there (looked_at), nothing changed; from there the building it holds is loaded. A catalog file chosen on
    Inventory is brought in at once: it only adds what is missing. Each answers on the page it was sent from."""
    catalog_file = bool(request.POST.get('catalog'))
    back = reverse('inventory') if catalog_file else reverse('settings_buildings')
    kept = hosting.uploads()                        # files being looked at: each kept under a name of its own until it is loaded
    try:
        if catalog_file:
            if not request.FILES.get('file'):
                raise ValueError('Choose a file first.')
            told = []
            added, gained = catalog.bring_in(request.FILES['file'], told)
            messages.success(request, ' '.join([f'Imported {count(added, "new model")}; updated {count(gained, "existing model")}.', *told]))
            security.changes.info('%s imported a catalog file: %s new models', request.user.username, added)
            return redirect(back)
        filename = None
        if request.POST.get('load_looked'):         # the very file whose preview the button was under, by the name it was given
            held, raw = kept_file(request.POST['load_looked'])
        else:
            upload = request.FILES.get('file')
            if not upload:
                raise ValueError('Choose a file first.')
            if upload.size > 20 * 1024 * 1024:
                raise ValueError('This file is too large to be a map file (20 MB maximum).')
            raw, filename = upload.read(), upload.name
        data = read(raw)
        if request.POST.get('look'):          # only look inside: nothing in the app changes
            mapfile.describe(data)             # (one that cannot be drawn is refused here, where it was sent, and not kept)
            for old in kept.glob('mapfile-*.json'):         # ones looked at and never loaded, a day on
                if time.time() - old.stat().st_mtime > 86400:
                    old.unlink(missing_ok=True)
            looked = secrets.token_hex(16)
            held = kept / f'mapfile-{looked}.json'
            held.write_bytes(raw)
            held.chmod(0o600)
            request.session['looked'] = [looked, filename]
            return redirect(f'{back}?looked={looked}')          # (drawn there: looked_at)
        replace = bool(request.POST.get('replace'))
        name = data.get('building', {}).get('name') if isinstance(data, dict) and isinstance(data.get('building'), dict) else None
        if replace and mapfile.named_building(name) is not None:
            backups.take('before-replace')          # the building as it stands goes; this is the way back
        building = mapfile.load_building(data, replace=replace)
        if request.POST.get('load_looked'):
            held.unlink(missing_ok=True)
            if (request.session.get('looked') or [None])[0] == request.POST['load_looked']:
                del request.session['looked']           # (what it was called: nothing is kept of a file that has been loaded)
        rooms = Room.objects.filter(floor__building=building).count()
        devices = Device.objects.filter(floor__building=building).count()
        messages.success(request, ' '.join([f'Imported {building.name}: {count(rooms, "room")}, {count(devices, "device")}.'] + building.left_out))
        security.changes.info('%s imported the building "%s" from a map file', request.user.username, building.name)
    except ValueError as e:
        messages.error(request, str(e), extra_tags='import')            # ("Not imported.", then why: _messages.html)
        try:            # (a file still being looked at stays in sight; one that is gone has said so already)
            kept_file(request.POST.get('load_looked'))
            return redirect(f'{back}?looked={request.POST["load_looked"]}')
        except ValueError:
            pass
    return redirect(back)


@admins_only
def catalog_export(request):
    """Every model here with its picture, as one catalog file."""
    out = tempfile.TemporaryFile(dir=hosting.uploads())
    try:
        catalog.save_to(out)
    except ValueError as e:                 # (more than a file holds: none is made that its import would refuse)
        out.close()
        messages.error(request, str(e), extra_tags='plain')
        return redirect('inventory')
    out.seek(0)
    security.log.info('%s downloaded the catalog file', request.user.username)
    web.patient()                           # (a browser that stops taking it for a while is waited for, as for a download)
    return FileResponse(out, as_attachment=True, filename='geneseeer-catalog.zip')


@admins_only
def map_export(request, pk):
    building = get_object_or_404(Building.objects.filter(hidden__in=access.visible_to(request.user)), pk=pk)
    security.log.info('%s downloaded the map file of %s', request.user.username, building.name)
    response = JsonResponse(mapfile.dump_building(building), json_dumps_params={'indent': 1})
    response['Content-Disposition'] = f'attachment; filename="{slugify(building.name) or "building"}-map.json"'
    web.patient()                           # (as for a download)
    return response
