"""The Files page (under Settings): what can be carried between copies of Geneseeer as a file. A building, as a map
file: save one, look inside one, load the building it holds. The models and their pictures, as a catalog file.
Admins only."""
import re
import secrets
import tempfile
import time

from django.contrib import messages
from django.db.models import Count
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify

from config import hosting, web

from . import access, backups, catalog, mapfile, security
from .models import Building, Device, Product, Room, natural
from .pages import admins_only, count, how_many, read_json


@admins_only
def map_files(request):
    """Admins only: save a building to a file, look inside a file, and load the building it holds."""
    message = error = ''
    inside = filename = looked = None
    kept = hosting.uploads()                        # files being looked at: each kept under a name of its own until it is loaded
    if request.method == 'POST' and request.POST.get('catalog'):
        try:
            if not request.FILES.get('file'):
                raise ValueError('Choose a file first.')
            told = []
            added, gained = catalog.bring_in(request.FILES['file'], told)
            message = ' '.join([f'Imported {count(added, "new model")}; updated {count(gained, "existing model")}.', *told])
            security.changes.info('%s imported a catalog file: %s new models', request.user.username, added)
        except ValueError as e:
            error = str(e)
    elif request.method == 'POST':
        try:
            if request.POST.get('load_looked'):         # the very file whose preview the button was under, by the name it was given
                held = kept / f'mapfile-{request.POST["load_looked"]}.json'
                if not re.fullmatch(r'[0-9a-f]{32}', request.POST['load_looked']) or not held.exists():
                    raise ValueError('The preview has expired. Choose the file again.')
                raw = held.read_bytes()
            else:
                upload = request.FILES.get('file')
                if not upload:
                    raise ValueError('Choose a file first.')
                if upload.size > 20 * 1024 * 1024:
                    raise ValueError('This file is too large to be a map file (20 MB maximum).')
                raw, filename = upload.read(), upload.name
            try:
                data = read_json(raw.decode('utf-8-sig'), most=10 ** 15)          # (its devices' files are named with their sizes, in bytes)
            except ValueError:
                raise ValueError('This file could not be read as a map file.')
            if request.POST.get('look'):          # only look inside: nothing in the app changes
                inside = mapfile.describe(data)
                for old in kept.glob('mapfile-*.json'):         # ones looked at and never loaded, a day on
                    if time.time() - old.stat().st_mtime > 86400:
                        old.unlink(missing_ok=True)
                looked = secrets.token_hex(16)
                held = kept / f'mapfile-{looked}.json'
                held.write_bytes(raw)
                held.chmod(0o600)
            else:
                replace = bool(request.POST.get('replace'))
                name = data.get('building', {}).get('name') if isinstance(data, dict) and isinstance(data.get('building'), dict) else None
                if replace and mapfile.named_building(name) is not None:
                    backups.take('before-replace')          # the building as it stands goes; this is the way back
                building = mapfile.load_building(data, replace=replace)
                if request.POST.get('load_looked'):
                    held.unlink(missing_ok=True)
                rooms = Room.objects.filter(floor__building=building).count()
                devices = Device.objects.filter(floor__building=building).count()
                message = ' '.join([f'Imported {building.name}: {count(rooms, "room")}, {count(devices, "device")}.'] + building.left_out)
                security.changes.info('%s imported the building "%s" from a map file', request.user.username, building.name)
        except ValueError as e:
            error = str(e)
    rooms, devices = how_many(Room.objects, 'floor__building'), how_many(Device.objects, 'floor__building')
    buildings = sorted(Building.objects.filter(hidden__in=access.visible_to(request.user)).annotate(n_floors=Count('floors')),          # (a hidden one, for a login shown them)
                       key=lambda b: natural(b.name))          # (by name, as every list is: counted, a query keeps no order of its own)
    for b in buildings:
        b.n_rooms, b.n_devices = rooms.get(b.pk, 0), devices.get(b.pk, 0)
    return render(request, 'inventory/map_files.html', {
        'buildings': buildings, 'message': message, 'error': error, 'inside': inside, 'filename': filename, 'looked': looked,
        'models': Product.objects.count(), 'pictured': Product.objects.exclude(picture='').count()})


@admins_only
def catalog_export(request):
    """Every model here with its picture, as one catalog file."""
    out = tempfile.TemporaryFile(dir=hosting.uploads())
    try:
        catalog.save_to(out)
    except ValueError as e:                 # (more than a file holds: none is made that its import would refuse)
        out.close()
        messages.error(request, str(e))
        return redirect('map_files')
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
