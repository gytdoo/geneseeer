"""Where a Geneseeer database starts: every table as 1.0 has it, and what a new copy begins with (the usual room types;
the two presets, Email logins and Guest, as models.Role.DEFAULTS has them; and the catalog's first mark,
models.CatalogVersion). Its name is one no step before 1.0 had, so that nothing older is ever taken for it.

Never edit it. The copies that ran the betas are recorded as having taken it (backups.moved), as it makes exactly the
tables the last beta's steps made, which a test holds it to (backups.LAST_BETAS_TABLES). A change to the models is a
step of its own, after this one."""
import uuid

import django.core.validators
import django.db.models.deletion
import inventory.models
import inventory.pictures
from django.conf import settings
from django.db import migrations, models

ROOM_TYPES = [('classroom', 'Classroom', '#f6e3a1', ''), ('office', 'Office', '#b9d4f2', ''), ('common', 'Common area', '#bfe3b4', ''),
              ('hallway', 'Hallway', '#f6f7f9', 'hallway'), ('restroom', 'Restroom', '#d9c7ee', ''), ('utility', 'Storage / utility', '#e2cdb0', ''),
              ('closet', 'Network closet (MDF/IDF)', '#5fb3a8', ''), ('exit', 'Exit / entrance', '#b93a0e', 'exit'),
              ('outdoor', 'Outdoor area', '#e6f3df', 'outdoor'), ('other', 'Other', '#d6d9de', '')]
PRESETS = {
    'guest': {'name': 'Guest', 'map': 'view', 'inventory': '', 'people': '', 'downloads': '', 'device_files': '', 'hidden_buildings': False,
              'all_types': False, 'details': False, 'wiring': False, 'addresses': False, 'people_email': False, 'people_phone': False,
              'equipment': False, 'own_files': False, 'exports': False, 'settings': False, 'file_each': 5, 'files_all': 50},
    'email': {'name': 'Email logins', 'map': 'view', 'inventory': '', 'people': 'view', 'downloads': 'view', 'device_files': '', 'hidden_buildings': False,
              'all_types': False, 'details': False, 'wiring': False, 'addresses': False, 'people_email': True, 'people_phone': False,
              'equipment': False, 'own_files': False, 'exports': False, 'settings': False, 'file_each': 5, 'files_all': 50},
}


def begin(apps, schema_editor):
    """What a new copy starts with. (The presets are shown their device types once there are any: DeviceType.add_usual.)"""
    RoomType, Role, CatalogVersion = (apps.get_model('inventory', name) for name in ('RoomType', 'Role', 'CatalogVersion'))
    RoomType.objects.bulk_create(RoomType(key=key, name=name, color=color, role=role) for key, name, color, role in ROOM_TYPES)
    for key, values in PRESETS.items():
        Role.objects.create(key=key, **values)
    CatalogVersion.objects.create(pk=1, mark=uuid.uuid4().hex[:16])          # (renewed at every change of the catalog: Product.changed)


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CatalogVersion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('mark', models.CharField(max_length=32)),
            ],
        ),
        migrations.CreateModel(
            name='DeviceType',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=50, unique=True)),
                ('color', models.CharField(default='#1f6feb', max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9a-fA-F]{6}$', 'A color looks like #1f6feb.')])),
                ('icon', models.CharField(choices=[('wifi', 'Wi-Fi waves'), ('switch', 'Network port'), ('printer', 'Page'), ('camera', 'Camera'), ('computer', 'Laptop'), ('phone', 'Phone'), ('panel', 'Patch panel'), ('server', 'Server'), ('recorder', 'Recorder'), ('router', 'Router'), ('ups', 'Battery'), ('projector', 'Projector'), ('display', 'Screen'), ('speaker', 'Speaker'), ('appletv', 'Streaming box'), ('cart', 'Cart'), ('vape', 'Vape detector'), ('keycard', 'Card reader'), ('storage', 'Storage shelf'), ('register', 'Cash register'), ('tablet', 'Tablet'), ('sensor', 'Sensor'), ('bell', 'Bell'), ('clock', 'Clock'), ('rack', 'Rack'), ('other', 'Plain dot')], default='other', help_text='Picture shown on the map marker.', max_length=20)),
                ('default_connection', models.CharField(choices=[('wired', 'Wired'), ('wifi', 'Wi-Fi'), ('none', 'Not networked')], default='wired', help_text='What a newly placed device of this type starts as; each device can be changed.', max_length=10, verbose_name='default connection')),
                ('role', models.CharField(blank=True, choices=[('', 'Device'), ('switch', 'Switch or router'), ('panel', 'Patch panel'), ('rack', 'Rack'), ('cart', 'Cart'), ('storage', 'Storage shelf'), ('camera', 'Camera'), ('computer', 'Computer or server')], default='', max_length=10, verbose_name='role')),
                ('web', models.CharField(blank=True, choices=[('', 'None'), ('http', 'HTTP'), ('https', 'HTTPS')], default='', max_length=5, verbose_name='web interface')),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='RoomType',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.SlugField(max_length=20, unique=True)),
                ('name', models.CharField(max_length=40, unique=True)),
                ('color', models.CharField(default='#d6d9de', max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9a-fA-F]{6}$', 'A color looks like #1f6feb.')])),
                ('role', models.CharField(blank=True, choices=[('', 'Room'), ('hallway', 'Hallway'), ('exit', 'Entrance or exit'), ('outdoor', 'Outdoor area')], default='', max_length=10, verbose_name='role')),
            ],
            options={
                'ordering': ['id'],
            },
        ),
        migrations.CreateModel(
            name='Building',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100, unique=True)),
                ('notes', models.TextField(blank=True)),
                ('hidden', models.BooleanField(default=False, help_text='Shown only to admins and to the logins given Hidden buildings.')),
                ('manager_accounts', models.ManyToManyField(blank=True, help_text='Local accounts that manage its files.', related_name='manages', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='Device',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(blank=True, help_text='Optional when a model is picked: it is then known by its model.', max_length=100)),
                ('x', models.FloatField()),
                ('y', models.FloatField()),
                ('connection', models.CharField(choices=[('wired', 'Wired'), ('wifi', 'Wi-Fi'), ('none', 'Not networked')], default='wired', max_length=10, verbose_name='connection')),
                ('dhcp', models.BooleanField(default=False, help_text='The address is handed out automatically; any IP recorded is only the last one seen.', verbose_name='DHCP')),
                ('ip', models.GenericIPAddressField(blank=True, null=True, unique=True, verbose_name='IP address')),
                ('subnet', models.CharField(blank=True, help_text='e.g. 255.255.255.0 (or type /24).', max_length=15, verbose_name='subnet mask')),
                ('gateway', models.GenericIPAddressField(blank=True, null=True)),
                ('mac', models.CharField(blank=True, max_length=17, verbose_name='MAC address')),
                ('serial', models.CharField(blank=True, max_length=100)),
                ('memory', models.CharField(blank=True, help_text='e.g. 8 GB', max_length=20)),
                ('storage', models.CharField(blank=True, help_text='e.g. 256 GB', max_length=20)),
                ('notes', models.TextField(blank=True)),
                ('port_count', models.PositiveSmallIntegerField(default=0, help_text='For switches and patch panels: how many ports it has.', verbose_name='number of ports')),
                ('route', models.JSONField(blank=True, default=list, help_text='Where the cable runs from this device, as [[x, y], ...] in feet. Drawn on the map.')),
                ('route_notes', models.TextField(blank=True, help_text='How the cable gets there, e.g. "above the hall ceiling, down the pipe in the lab wall".')),
                ('aim', models.FloatField(blank=True, help_text='Which way it looks: degrees counterclockwise from the +x direction of the floor.', null=True)),
                ('spread', models.PositiveSmallIntegerField(default=60, help_text='How wide its view is, in degrees.')),
                ('reach', models.FloatField(default=130, help_text='How far its view goes, in feet.')),
                ('links', models.JSONField(blank=True, default=None, null=True)),
                ('slot', models.PositiveSmallIntegerField(blank=True, help_text='In a rack: the lowest unit (U) it takes, counted from the bottom. None: not placed in the rack yet.', null=True, verbose_name='position')),
                ('units', models.PositiveSmallIntegerField(blank=True, help_text="A rack's: how many units it holds (42 when not said). A device's in a rack: how many it takes (1 when not said).", null=True, verbose_name='height')),
                ('place', models.PositiveSmallIntegerField(blank=True, help_text='In a stack: where it is in the order under the top, from 1 (just under it).', null=True, verbose_name='place in its stack')),
                ('photo', inventory.pictures.PictureField(blank=True, most=1600, upload_to=inventory.models.KeptIn('photos'), validators=[django.core.validators.FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), inventory.pictures.is_one])),
                ('updated', models.DateTimeField(auto_now=True)),
                ('holder', models.ForeignKey(blank=True, help_text='The rack, cart or shelf it is in, or the top of the stack it is in.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='held', to='inventory.device', verbose_name='in')),
                ('type', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='devices', to='inventory.devicetype')),
            ],
            options={
                'ordering': ['floor', 'type__name', 'name'],
            },
        ),
        migrations.CreateModel(
            name='Drop',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('updated', models.DateTimeField(auto_now=True)),
                ('kind', models.CharField(choices=[('network', 'Network'), ('phone', 'Phone line'), ('hdmi', 'HDMI'), ('displayport', 'DisplayPort'), ('vga', 'VGA'), ('usb', 'USB'), ('audio', 'Audio'), ('coax', 'Coax'), ('other', 'Other')], default='network', max_length=12)),
                ('label', models.CharField(help_text='What is printed on the jack, e.g. A or 22-A1. Unique within its room.', max_length=100)),
                ('x', models.FloatField(blank=True, help_text='Where the jack is on the map. Empty = not on the map.', null=True)),
                ('y', models.FloatField(blank=True, null=True)),
                ('panel_port', models.CharField(blank=True, max_length=30)),
                ('live', models.BooleanField(blank=True, help_text='Yes = patched to a switch at the panel. No = wired to the panel but left unpatched (off). Unknown until checked.', null=True, verbose_name='patched')),
                ('route', models.JSONField(blank=True, default=list, help_text='Where the cable runs from the jack, as [[x, y], ...].')),
                ('route_notes', models.TextField(blank=True, help_text='How the cable gets to the panel.')),
                ('notes', models.TextField(blank=True)),
                ('photo', inventory.pictures.PictureField(blank=True, most=1600, upload_to=inventory.models.KeptIn('photos'), validators=[django.core.validators.FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), inventory.pictures.is_one])),
                ('panel', models.ForeignKey(blank=True, help_text='What this run ends on: a patch panel or, for a jack that is not building wiring, the device it runs to.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='panel_drops', to='inventory.device')),
            ],
            options={
                'verbose_name': 'wall jack',
                'ordering': ['floor', 'label'],
            },
        ),
        migrations.AddField(
            model_name='device',
            name='drop',
            field=models.ForeignKey(blank=True, help_text='The wall jack this device plugs into.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='devices', to='inventory.drop', verbose_name='wall jack'),
        ),
        migrations.CreateModel(
            name='Cable',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('phone', 'Phone line'), ('hdmi', 'HDMI'), ('displayport', 'DisplayPort'), ('vga', 'VGA'), ('usb', 'USB'), ('audio', 'Audio'), ('coax', 'Coax'), ('other', 'Other')], max_length=12)),
                ('route', models.JSONField(blank=True, default=list, help_text='Where it runs from the device, as [[x, y], ...]. Empty = not drawn on the map.')),
                ('notes', models.CharField(blank=True, max_length=200)),
                ('device', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='cables', to='inventory.device')),
                ('to_device', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='cables_in', to='inventory.device')),
                ('to_jack', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='cables', to='inventory.drop')),
            ],
            options={
                'ordering': ['device', 'id'],
            },
        ),
        migrations.CreateModel(
            name='Floor',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(default='Ground floor', max_length=50)),
                ('level', models.IntegerField(default=1, help_text='1 = ground floor; used for ordering.')),
                ('underlay', inventory.pictures.PictureField(blank=True, help_text='Optional image (photo, scan, schematic) shown faintly under the map for tracing.', most=4000, upload_to=inventory.models.KeptIn('underlays'), validators=[django.core.validators.FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), inventory.pictures.is_one])),
                ('underlay_width', models.FloatField(default=300, help_text='How wide the underlay image is, in feet.')),
                ('underlay_x', models.FloatField(default=0, help_text='Left edge of the underlay, in feet.')),
                ('underlay_y', models.FloatField(default=0, help_text='Bottom edge of the underlay, in feet.')),
                ('building', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='floors', to='inventory.building')),
            ],
            options={
                'ordering': ['building__name', 'level'],
                'unique_together': {('building', 'name')},
            },
        ),
        migrations.AddField(
            model_name='drop',
            name='floor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='drops', to='inventory.floor'),
        ),
        migrations.AddField(
            model_name='device',
            name='floor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='devices', to='inventory.floor'),
        ),
        migrations.CreateModel(
            name='Person',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('first_name', models.CharField(blank=True, max_length=60)),
                ('last_name', models.CharField(max_length=60)),
                ('role', models.CharField(blank=True, help_text='What they do, e.g. "5th grade" or "IC".', max_length=100)),
                ('email', models.EmailField(blank=True, help_text='Leave empty to use the usual pattern (first initial, last name).', max_length=254)),
                ('phone', models.CharField(blank=True, help_text='A number or an extension, as it is dialed here.', max_length=40)),
                ('photo', inventory.pictures.PictureField(blank=True, most=480, upload_to=inventory.models.KeptIn('people'), validators=[django.core.validators.FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), inventory.pictures.is_one])),
                ('notes', models.TextField(blank=True)),
                ('building', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='people', to='inventory.building')),
            ],
            options={
                'ordering': ['last_name', 'first_name'],
            },
        ),
        migrations.AddField(
            model_name='device',
            name='person',
            field=models.ForeignKey(blank=True, help_text='Whose it is, for gear a person carries or has on their desk.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='devices', to='inventory.person'),
        ),
        migrations.AddField(
            model_name='building',
            name='managers',
            field=models.ManyToManyField(blank=True, help_text='People who manage its files, through their email logins.', related_name='manages', to='inventory.person'),
        ),
        migrations.CreateModel(
            name='Product',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('maker', models.CharField(blank=True, max_length=40)),
                ('name', models.CharField(max_length=100)),
                ('key', models.CharField(blank=True, editable=False, max_length=300, unique=True)),
                ('name_key', models.CharField(blank=True, db_index=True, editable=False, max_length=300)),
                ('uid', models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ('kind', models.CharField(blank=True, help_text='What sort of thing it is, e.g. Laptop, Chromebook, Printer.', max_length=40)),
                ('notes', models.CharField(blank=True, help_text='Model numbers and other ways to recognize it.', max_length=200)),
                ('picture', inventory.pictures.PictureField(blank=True, db_index=True, most=640, upload_to=inventory.models.KeptIn('models'), validators=[django.core.validators.FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), inventory.pictures.is_one])),
                ('links', models.JSONField(blank=True, default=list, help_text='Useful pages about it: [{"label": ..., "url": ...}].')),
                ('added', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('supplies', models.ManyToManyField(blank=True, help_text='Its supplies: toner, ink, lamps, chargers. Each is a catalog entry of its own.', related_name='fits', to='inventory.product')),
            ],
            options={
                'ordering': ['kind', 'maker', 'name'],
            },
        ),
        migrations.CreateModel(
            name='Item',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('memory', models.CharField(blank=True, help_text='e.g. 8 GB', max_length=20)),
                ('storage', models.CharField(blank=True, help_text='e.g. 256 GB', max_length=20)),
                ('name', models.CharField(max_length=140)),
                ('quantity', models.PositiveIntegerField(default=1)),
                ('notes', models.CharField(blank=True, max_length=200)),
                ('device', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='items', to='inventory.device')),
                ('person', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='items', to='inventory.person')),
                ('product', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='items', to='inventory.product')),
            ],
            options={
                'ordering': ['id'],
            },
        ),
        migrations.AddField(
            model_name='device',
            name='product',
            field=models.ForeignKey(blank=True, help_text='Which model it is, from the catalog.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='devices', to='inventory.product', verbose_name='model'),
        ),
        migrations.CreateModel(
            name='Role',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(blank=True, editable=False, max_length=10, null=True, unique=True)),
                ('name', models.CharField(blank=True, max_length=40)),
                ('map', models.CharField(blank=True, choices=[('', 'None'), ('view', 'View'), ('edit', 'Edit')], default='view', max_length=4)),
                ('inventory', models.CharField(blank=True, choices=[('', 'None'), ('view', 'View'), ('edit', 'Edit')], default='', max_length=4)),
                ('people', models.CharField(blank=True, choices=[('', 'None'), ('view', 'View'), ('edit', 'Edit')], default='', max_length=4)),
                ('downloads', models.CharField(blank=True, choices=[('', 'None'), ('view', 'Download'), ('edit', 'Manage')], default='view', max_length=4, verbose_name='general files')),
                ('device_files', models.CharField(blank=True, choices=[('', 'None'), ('view', 'Download'), ('edit', 'Manage')], default='', max_length=4, verbose_name='device & model files')),
                ('hidden_buildings', models.BooleanField(default=False, help_text='Shown the buildings set to hidden on Settings → Buildings.', verbose_name='hidden buildings')),
                ('all_types', models.BooleanField(default=True, help_text='Shown every device type, those added later too.', verbose_name='every device type')),
                ('details', models.BooleanField(default=False, help_text="Notes of devices, rooms and people; photos of devices and rooms (people's go with People); camera views.")),
                ('wiring', models.BooleanField(default=False, help_text='Wall jacks, cables, patch panels and switch ports.')),
                ('addresses', models.BooleanField(default=False, help_text='Network addresses (IP, subnet, gateway, MAC) and the pages devices serve at them.')),
                ('people_email', models.BooleanField(default=False, verbose_name="people's email addresses")),
                ('people_phone', models.BooleanField(default=False, verbose_name="people's phone numbers")),
                ('equipment', models.BooleanField(default=False, help_text='The devices assigned to people, and what they carry.', verbose_name='who has what')),
                ('own_files', models.BooleanField(default=False, help_text="Files of its own, which it manages: an email login's are its person's, a local account's its own.", verbose_name='my files')),
                ('exports', models.BooleanField(default=False, help_text='Exports lists as Excel, CSV or PDF.')),
                ('file_each', models.PositiveIntegerField(default=5, help_text='In GB: how large one file it adds may be.', verbose_name='largest file')),
                ('files_all', models.PositiveIntegerField(blank=True, default=50, help_text='In GB: how much the files it has added may take in all. Empty: no limit.', null=True, verbose_name='files in all')),
                ('settings', models.BooleanField(default=False, help_text="Settings: everything an admin can do there, and every person's files.")),
                ('types', models.ManyToManyField(blank=True, help_text='The device types it is shown, unless it is shown every one.', related_name='roles', to='inventory.devicetype')),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='Account',
            fields=[
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, related_name='account', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('own_files', models.BooleanField(default=False, help_text="An admin's: whether it has files of its own (My files).", verbose_name='my files')),
                ('waiting', models.DateTimeField(blank=True, help_text='When it was set up, while it waits for an admin to approve it; none once approved, or never asked to wait.', null=True)),
                ('waiting_from', models.CharField(blank=True, help_text='The address it was set up from, while it waits.', max_length=45)),
                ('held', models.JSONField(blank=True, default=dict, help_text='What its person changed as they set it up, while it waits: first, last, phone, email.')),
                ('held_photo', inventory.pictures.PictureField(blank=True, help_text='The photo its person chose as they set it up, while it waits.', most=480, upload_to=inventory.models.KeptIn('people'), validators=[django.core.validators.FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), inventory.pictures.is_one])),
                ('was', models.CharField(blank=True, help_text='The address it was named by before the one it has now, where it was renamed (logins.sync).', max_length=150)),
                ('person', models.OneToOneField(blank=True, help_text='The person whose email login this is (inventory/logins.py).', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='login', to='inventory.person')),
                ('role', models.ForeignKey(blank=True, help_text="None for an admin's.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='accounts', to='inventory.role')),
            ],
        ),
        migrations.CreateModel(
            name='Room',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('updated', models.DateTimeField(auto_now=True)),
                ('number', models.CharField(blank=True, max_length=20)),
                ('name', models.CharField(blank=True, max_length=100)),
                ('kind', models.CharField(blank=True, default='', max_length=20)),
                ('points', models.JSONField(default=list, help_text='Outline corners as [[x, y], ...] in feet.')),
                ('measured', models.BooleanField(default=False, help_text='Checked once the size on the map is a real measurement, not a guess.')),
                ('open', models.BooleanField(default=False, help_text='No walls where it meets a hallway, an entrance or another open area.')),
                ('notes', models.TextField(blank=True)),
                ('photo', inventory.pictures.PictureField(blank=True, most=1600, upload_to=inventory.models.KeptIn('photos'), validators=[django.core.validators.FileExtensionValidator(['png', 'jpg', 'jpeg', 'webp', 'gif']), inventory.pictures.is_one])),
                ('floor', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='rooms', to='inventory.floor')),
            ],
            options={
                'ordering': ['floor', 'number', 'name'],
            },
        ),
        migrations.AddField(
            model_name='person',
            name='rooms',
            field=models.ManyToManyField(blank=True, related_name='people', to='inventory.room'),
        ),
        migrations.AddField(
            model_name='drop',
            name='room',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='drops', to='inventory.room'),
        ),
        migrations.AddField(
            model_name='device',
            name='room',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='devices', to='inventory.room'),
        ),
        migrations.CreateModel(
            name='SwitchPort',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(help_text='Port number or name, e.g. 12 or Gi1/0/12.', max_length=30)),
                ('enabled', models.BooleanField(blank=True, help_text='Unknown until checked.', null=True)),
                ('vlan', models.CharField(blank=True, max_length=50, verbose_name='VLAN')),
                ('switch', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='ports', to='inventory.device')),
            ],
            options={
                'ordering': ['switch__name', 'name'],
                'unique_together': {('switch', 'name')},
            },
        ),
        migrations.AddField(
            model_name='drop',
            name='switch_port',
            field=models.ForeignKey(blank=True, help_text='The switch port the panel port is patched to. Empty = not patched or not traced.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='drops', to='inventory.switchport'),
        ),
        migrations.AddField(
            model_name='device',
            name='switch_port',
            field=models.ForeignKey(blank=True, help_text='Only for devices plugged straight into a switch, or when the jack is not traced yet.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='direct_devices', to='inventory.switchport'),
        ),
        migrations.CreateModel(
            name='Tag',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=40)),
                ('key', models.CharField(db_index=True, default='', editable=False, max_length=160)),
                ('color', models.CharField(choices=[('red', 'Red'), ('orange', 'Orange'), ('yellow', 'Yellow'), ('green', 'Green'), ('blue', 'Blue'), ('purple', 'Purple'), ('gray', 'Gray')], default='gray', max_length=6)),
                ('account', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='tags', to=settings.AUTH_USER_MODEL)),
                ('building', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='tags', to='inventory.building')),
                ('person', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='tags', to='inventory.person')),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='Folder',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=255)),
                ('key', models.CharField(default='', editable=False, max_length=1020)),
                ('added', models.DateTimeField(auto_now_add=True)),
                ('added_by', models.CharField(blank=True, max_length=150)),
                ('access', models.CharField(blank=True, choices=[('', 'Default'), ('public', 'Public'), ('password', 'Password'), ('signed', 'Signed in'), ('admins', 'Admins only')], default='', help_text='Who its link lets in, and the links of what is in it with none of its own; none: as the folder it is in, or its collection.', max_length=8)),
                ('inside', models.BooleanField(blank=True, default=None, help_text='Whether it, and what is in it with no say of its own, is for the network alone; none: as its access.', null=True)),
                ('password', models.CharField(blank=True, default='', help_text='The hash of its own password, with Password as its access.', max_length=128)),
                ('account', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='folders', to=settings.AUTH_USER_MODEL)),
                ('building', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='folders', to='inventory.building')),
                ('parent', models.ForeignKey(blank=True, help_text='The folder it is in; none at the top of its place.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='folders', to='inventory.folder')),
                ('person', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='folders', to='inventory.person')),
                ('tags', models.ManyToManyField(blank=True, related_name='folders', to='inventory.tag')),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='Download',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('file', models.FileField(max_length=200, storage=inventory.models.kept_files, upload_to=inventory.models.kept_as)),
                ('filename', models.CharField(help_text='Its name: what it is listed and downloaded as. Renamed, it keeps its ending.', max_length=255, verbose_name='name')),
                ('key', models.CharField(default='', editable=False, max_length=1020)),
                ('size', models.BigIntegerField(default=0)),
                ('sha256', models.CharField(blank=True, max_length=64, verbose_name='SHA-256')),
                ('notes', models.TextField(blank=True)),
                ('added', models.DateTimeField(auto_now_add=True)),
                ('added_by', models.CharField(blank=True, max_length=150)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('access', models.CharField(blank=True, choices=[('', 'Default'), ('public', 'Public'), ('password', 'Password'), ('signed', 'Signed in'), ('admins', 'Admins only')], default='', help_text="Who its link lets in; none: its collection's default.", max_length=8)),
                ('inside', models.BooleanField(blank=True, default=None, help_text="Whether it is for the network alone, for everyone; none: its folder's, or its collection's default.", null=True)),
                ('password', models.CharField(blank=True, default='', help_text='The hash of its own password, with Password as its access.', max_length=128)),
                ('account', models.ForeignKey(blank=True, help_text="The local account it is kept for, if it is that account's own.", null=True, on_delete=django.db.models.deletion.CASCADE, related_name='downloads', to=settings.AUTH_USER_MODEL)),
                ('building', models.ForeignKey(blank=True, help_text='The building it is kept for, if it is in its directory: its forms, its schedules.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='downloads', to='inventory.building')),
                ('device', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='downloads', to='inventory.device')),
                ('uploader', models.ForeignKey(blank=True, help_text='The login that added it: what it adds counts against how much its files may take in all (downloads.room).', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='uploads', to=settings.AUTH_USER_MODEL)),
                ('folder', models.ForeignKey(blank=True, help_text='The folder it is in; none at the top of its place.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='files', to='inventory.folder')),
                ('person', models.ForeignKey(blank=True, help_text='The person it is kept for, if it is theirs: their documents, their videos.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='downloads', to='inventory.person')),
                ('product', models.ForeignKey(blank=True, help_text='The model it is for, if it is for every device of one: it is then shown with that model and each of its devices.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='downloads', to='inventory.product', verbose_name='model')),
                ('tags', models.ManyToManyField(blank=True, related_name='files', to='inventory.tag')),
            ],
            options={
                'ordering': ['filename'],
            },
        ),
        migrations.AddIndex(
            model_name='folder',
            index=models.Index(fields=['parent', 'key'], name='folder_in_parent'),
        ),
        migrations.AddIndex(
            model_name='download',
            index=models.Index(fields=['folder', 'key'], name='file_in_folder'),
        ),
        migrations.RunPython(begin, migrations.RunPython.noop),
    ]
