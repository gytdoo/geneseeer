"""The catalog's models as one thing each: who may delete one, and what goes with it."""
import re
import shutil
import signal
import tempfile
from contextlib import contextmanager
from pathlib import Path

from django.test import TransactionTestCase

from config import hosting
from inventory import access
from inventory.models import Building, Device, DeviceType, Floor, Item, Person, Product, Role, Room
from .base import Base


@contextmanager
def within(seconds):
    """What runs inside must end within so many seconds: a loop that never ends fails the test rather than hang it."""
    def late(*_):
        raise TimeoutError(f'did not end within {seconds} s')
    was = signal.signal(signal.SIGALRM, late)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, was)


LONG = 'Firmware release notes ' + 'x' * 225          # (248 bytes, with ".pdf" 252: a number added to it does not fit)
CYRILLIC = 'я' * 125                                   # (250 bytes)


class SeenWholeTests(Base):
    """Deleting a model takes seeing everything recorded with it: a login shown only some of its devices, lines or
    files would change what it is not shown, as People and the map refuse."""

    def setUp(self):
        super().setUp()
        self.cam = Product.objects.create(maker='Axis', name='P3245-V', kind='Camera')
        self.vault = Floor.objects.create(building=Building.objects.create(name='Records vault', hidden=True))
        _, self.clerk = self.role('Inventory clerks', map='view', inventory='edit', hidden_buildings=False)
        self.client.force_login(self.clerk)

    def delete(self, product):
        return self.client.post(f'/inventory/models/{product.pk}/', {f'm{product.pk}-name': product.name, f'm{product.pk}-remove': 'on'},
                                headers={'X-Requested-With': 'fetch'}).json()

    def test_a_model_whose_devices_are_all_where_the_login_is_not_shown_is_not_deleted(self):
        hidden = Device.objects.create(floor=self.vault, type=self.ap, name='Vault camera', x=1, y=1, product=self.cam)
        said = self.delete(self.cam)
        self.assertFalse(said['ok'])
        self.assertIn('not shown to your account', said['message'])
        self.assertEqual(Device.objects.get(pk=hidden.pk).product, self.cam)
        self.client.force_login(self.it)            # (an admin is shown all of it)
        self.assertTrue(self.delete(self.cam)['ok'])
        self.assertIsNone(Device.objects.get(pk=hidden.pk).product)

    def test_nor_one_held_in_a_cart_it_is_not_shown_or_carried_by_someone_it_is_not_shown(self):
        cart = Device.objects.create(floor=self.vault, type=self.ap, name='Vault cart', x=1, y=1)
        line = Item.objects.create(device=cart, product=self.cam, name=self.cam.label, quantity=4)
        self.assertFalse(self.delete(self.cam)['ok'])
        line.delete()
        someone = Person.objects.create(last_name='Vale')               # (based in the vault alone)
        Room.objects.create(floor=self.vault, number='1', points=[[0, 0], [9, 0], [9, 9], [0, 9]]).people.add(someone)
        carried = Item.objects.create(person=someone, product=self.cam, name=self.cam.label)
        Role.objects.filter(key='guest').update(map='view', inventory='edit')
        self.client.force_login(access.set_guest(True))           # (the guest: shown nobody based in the vault, which is hidden)
        self.assertFalse(self.delete(self.cam)['ok'])
        self.assertEqual(Item.objects.get(pk=carried.pk).product, self.cam)
        self.client.force_login(self.clerk)
        self.assertTrue(self.delete(self.cam)['ok'])

    def test_nor_one_of_a_device_type_it_is_not_shown(self):
        Device.objects.create(floor=self.floor, type=self.sw, name='Closet camera', x=1, y=1, product=self.cam)
        self.keep_types(self.clerk, self.sw)
        self.assertFalse(self.delete(self.cam)['ok'])
        self.keep_types(self.clerk)
        self.assertTrue(self.delete(self.cam)['ok'])


class OneNameTests(Base):
    """A model's key, the letters and digits of its maker and name, is unique: Add model, a rename and a name typed
    all meet the one rule, and what is typed is taken exactly as it is written, never guessed from a part of it."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.cr1 = Product.objects.create(maker='Asus', name='Chromebook CR1', kind='Chromebook', notes='CR1100CK')

    def save(self, path='/inventory/', **fields):
        return self.client.post(path, fields, headers={'X-Requested-With': 'fetch'}).json()

    def test_a_name_written_another_way_is_refused_where_a_model_is_added_or_renamed(self):
        for maker, name in (('ASUS', 'Chromebook CR-1'), ('', 'Asus Chromebook CR1'), ('asus', 'chromebook  cr1')):
            said = self.save(**{'new-maker': maker, 'new-name': name})
            self.assertEqual((said['ok'], said['message']), (False, 'There is already a model named Asus Chromebook CR1. Open it, or merge the two.'), name)
        lenovo = Product.objects.create(maker='Lenovo', name='300e')
        said = self.save(f'/inventory/models/{lenovo.pk}/', **{f'm{lenovo.pk}-maker': 'ASUS', f'm{lenovo.pk}-name': 'Chromebook CR1'})
        self.assertFalse(said['ok'])
        self.assertEqual(Product.objects.get(pk=lenovo.pk).label, 'Lenovo 300e')
        self.assertIn('needs a letter or a number', self.save(**{'new-name': '— —'})['message'])

    def test_a_model_added_leads_to_its_page(self):
        """Found in the last pass over 1.2: a model added stands somewhere in a list of hundreds, and is often added to be
        opened next (its picture, its supplies): the note of the save leads to it."""
        said = ' '.join(str(m) for m in self.client.post('/inventory/', {'new-maker': 'Epson', 'new-name': 'PowerLite <1>'}, follow=True).context['messages'])
        added = Product.objects.get(maker='Epson')
        self.assertIn('Saved. Added Epson PowerLite &lt;1&gt;. <a class="goto" href="/inventory/models/%s/">Open its page ' % added.pk, said)

    def test_what_a_merge_and_a_deletion_do_is_asked_and_only_a_model_is_taken_where_only_one_will_do(self):
        """Found in the last pass over 1.2: choosing a model to merge this one into, and Save, deleted it without a
        question; and the boxes that take a model of the catalog alone offered to use what was typed, which Save refused."""
        Device.objects.create(floor=self.floor, type=self.ap, name='One', x=1, y=1, product=self.cr1)
        page = self.client.get(f'/inventory/models/{self.cr1.pk}/').content.decode()
        box = next(tag for tag in re.findall('<input[^>]*>', page) if f'name="m{self.cr1.pk}-merge"' in tag and 'data-pick' in tag)
        self.assertIn('data-warns="This model is deleted, and everything recorded with it moves to the one chosen under Merge into. This cannot be undone."', box)
        self.assertIn('data-warns-title="Save and merge?"', box)
        for name in ('merge', 'supply'):
            self.assertIn(' data-known ', next(tag for tag in re.findall('<input[^>]*>', page) if f'name="m{self.cr1.pk}-{name}"' in tag and 'data-pick' in tag), name)
        self.assertIn('data-says="1 item recorded as this model stays where it is, without a model."', page)
        bob = Person.objects.create(last_name='Bob')
        self.assertIn('data-warns-title="Save and merge?"', next(tag for tag in re.findall('<select[^>]*>', self.client.get(f'/people/{bob.pk}/').content.decode()) if f'name="p{bob.pk}-merge"' in tag))

    def test_the_database_itself_keeps_two_models_from_one_key(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.create(maker='', name='ASUS chromebook-cr1')
        self.assertEqual(Product.objects.get(pk=self.cr1.pk).key, 'asuschromebookcr1')

    def test_a_name_typed_is_a_model_only_as_it_is_written(self):
        rugged = Product.objects.create(maker='Dell', name='Latitude 5420 Rugged (2021)')
        Product.objects.create(maker='Lenovo', name='USB-C Chargers 65W')
        for maker in ('Acer', 'Lenovo'):
            Product.objects.create(maker=maker, name='500e Chromebook')
        self.assertEqual(Product.match('asus chromebook cr-1'), self.cr1)            # (its letters and digits, in any case)
        self.assertEqual(Product.match('Chromebook CR1'), self.cr1)                  # (without its maker: the only model of that name)
        self.assertIsNone(Product.match('500e Chromebook'))                         # (two of that name: neither)
        self.assertIsNone(Product.match('Asus CR1100CK'))                           # (its notes are not its name)
        typed = Product.named('Dell 5420', 'Laptop')
        self.assertNotEqual(typed, rugged)
        self.assertEqual((typed.maker, typed.name, typed.kind), ('Dell', '5420', 'Laptop'))
        cart = Device.objects.create(floor=self.floor, type=self.ap, name='Cart', x=1, y=1)
        Item.fill(cart, [{'name': 'Chargers', 'quantity': 30}, {'name': 'asus chromebook cr1', 'quantity': 2}])
        self.assertEqual([(i.name, i.product) for i in cart.items.all()], [('Chargers', None), ('asus chromebook cr1', self.cr1)])


class LongNameTests(Base):
    """A model's name typed for a device is kept whole or refused: one too long is refused, plainly, each time."""

    def test_a_name_too_long_is_refused_plainly_and_one_that_fits_is_one_model(self):
        self.client.force_login(self.it)
        device = Device.objects.create(floor=self.floor, type=self.ap, name='AP-1', x=1, y=1)
        for _ in range(2):
            refused = self.send('patch', f'/api/devices/{device.pk}/', {'model': 'Aruba ' + 'x' * 120, 'model_id': None})
            self.assertEqual((refused.status_code, 'too long for a model\'s name' in refused.json()['error']), (400, True))
        for _ in range(2):
            self.assertEqual(self.send('patch', f'/api/devices/{device.pk}/', {'model': 'Aruba ' + 'y' * 100, 'model_id': None}).status_code, 200)
        self.assertEqual(list(Product.objects.values_list('maker', 'name')), [('Aruba', 'y' * 100)])


class MergeTests(Base):
    """Merge: a model entered twice is merged into the other entry on its page, and nothing recorded with it is lost."""

    def setUp(self):
        super().setUp()
        from inventory.models import Download
        self.client.force_login(self.it)
        self.kept = Product.objects.create(maker='Cisco', name='Catalyst 9200-48P', kind='', notes='', links=[{'label': 'Guide', 'url': 'https://example.org/guide'}])
        self.gone = Product.objects.create(maker='Cisco', name='C9200-48P', kind='Switch', notes='C9200-48P-E',
                                           links=[{'label': 'Guide', 'url': 'https://example.org/guide'}, {'label': 'Specs', 'url': 'https://example.org/specs'}])
        self.named = Device.objects.create(floor=self.floor, type=self.sw, name=self.gone.label, x=1, y=1, product=self.gone)          # (goes by its model's name)
        self.own = Device.objects.create(floor=self.floor, type=self.sw, name='Core', x=2, y=2, product=self.gone)
        self.cart = Device.objects.create(floor=self.floor, type=self.ap, name='Spares', x=3, y=3)
        self.line = Item.objects.create(device=self.cart, product=self.gone, name='C9200-48P', quantity=2)
        Download.objects.create(product=self.kept, file='kept/fw-aaaaaaa.bin', filename='Firmware.bin')
        self.file = Download.objects.create(product=self.gone, file='kept/fw-bbbbbbb.bin', filename='firmware.bin')
        self.toner = Product.objects.create(maker='APC', name='Battery RBC7')
        self.gone.supplies.add(self.toner)
        self.rack = Product.objects.create(maker='APC', name='Rack 42U')
        self.rack.supplies.add(self.gone)

    def merge(self, gone, into, user=None):
        self.client.force_login(user or self.it)
        return self.client.post(f'/inventory/models/{gone.pk}/', {f'm{gone.pk}-name': gone.name, f'm{gone.pk}-merge': [into.label, str(into.pk)]},
                                headers={'X-Requested-With': 'fetch'}).json()

    def test_everything_recorded_with_it_goes_to_the_one_kept(self):
        from inventory.models import Download
        stamp = self.named.updated
        with self.assertLogs('geneseeer.change', 'INFO') as logged:
            said = self.merge(self.gone, self.kept)
        self.assertEqual(said, {'ok': True, 'go': f'/inventory/models/{self.kept.pk}/'})            # (on to the one kept)
        self.assertFalse(Product.objects.filter(pk=self.gone.pk).exists())
        kept = Product.objects.get(pk=self.kept.pk)
        self.assertEqual(sorted(kept.devices.values_list('name', flat=True)), ['Cisco Catalyst 9200-48P', 'Core'])       # (the one named after it follows)
        self.assertEqual(Device.objects.get(pk=self.named.pk).updated > stamp, True)          # (its form, open on a map, is no longer how it stands)
        self.assertEqual(Item.objects.get(pk=self.line.pk).product, kept)
        self.assertEqual(sorted(Download.objects.filter(product=kept).values_list('filename', flat=True)), ['Firmware.bin', 'firmware (2).bin'])
        self.assertEqual((list(kept.supplies.all()), list(kept.fits.all())), ([self.toner], [self.rack]))
        self.assertEqual([link['url'] for link in kept.links], ['https://example.org/guide', 'https://example.org/specs'])
        self.assertEqual((kept.kind, kept.notes), ('Switch', 'C9200-48P-E'))        # (what the kept one lacked)
        self.assertIn('INFO:geneseeer.change:it merged the model "Cisco C9200-48P" into "Cisco Catalyst 9200-48P": 2 devices, 1 line, 1 file, 1 supply, '
                      '1 model it is a supply of, 1 link, files renamed: firmware (2).bin, its kind and notes', logged.output)

    def test_files_moved_are_known_by_their_new_names_and_found_at_their_addresses(self):
        """(A file a merge numbers is known in its place by its new name, as every file is: one numbered after it
        reads it, and its address finds it.)"""
        from inventory import paths
        from inventory.models import Download, same
        for n, name in enumerate(('GUIDE.PDF', 'firmware.txt', 'Notes.txt')):
            Download.objects.create(product=self.kept, file=f'kept/k-{n}.bin', filename=name)
        for n, name in enumerate(('Guide.pdf', '\ufb01rmware.txt', 'Notes.TXT')):         # (the second with an "fi" ligature: one with firmware.txt)
            Download.objects.create(product=self.gone, file=f'kept/g-{n}.bin', filename=name)
        self.assertEqual(self.merge(self.gone, self.kept)['ok'], True)
        files = list(Download.objects.filter(product=self.kept))
        self.assertEqual(sorted(f.filename for f in files), sorted(['Firmware.bin', 'firmware (2).bin', 'GUIDE.PDF', 'Guide (2).pdf', 'firmware.txt', '\ufb01rmware (2).txt', 'Notes.txt', 'Notes (2).TXT']))
        self.assertEqual([f.filename for f in files if f.key != same(f.filename)], [])
        self.assertEqual(len({f.key for f in files}), len(files))
        from urllib.parse import unquote
        known = paths.Known()
        for f in files:                 # (each address finds its own file: the rows here have no file on disk to send)
            self.assertEqual(paths.resolve(unquote(paths.file_path(f, known).removeprefix('/downloads/')), known).file, f, f.filename)

    def test_files_of_names_too_long_for_a_number_are_numbered_all_the_same(self):
        from inventory.models import Download
        for name in (f'{LONG}.pdf', f'{CYRILLIC}.pdf'):
            Download.objects.create(product=self.kept, file=f'kept/{len(name)}-aaaaaaa.pdf', filename=name)
            Download.objects.create(product=self.gone, file=f'kept/{len(name)}-bbbbbbb.pdf', filename=name.upper())
        with within(10):
            self.assertEqual(self.merge(self.gone, self.kept)['ok'], True)
        names = sorted(Download.objects.filter(product=self.kept).values_list('filename', flat=True))
        numbered = [name for name in names if name.casefold().endswith(' (2).pdf')]
        self.assertEqual(len(numbered), 2)               # (the long one and the Cyrillic one, each a letter or two shorter for its number)
        self.assertTrue(all(len(name.encode()) <= 255 for name in names))
        self.assertEqual(len({name.casefold() for name in names}), len(names))

    def test_a_save_refused_leaves_no_line_of_a_merge_it_would_have_made(self):
        aaa, bbb, zzz = (Product.objects.create(maker='Cisco', name=name) for name in ('Aaa 1', 'Bbb 1', 'Zzz 1'))         # (in the catalog's order: Aaa's merge first)
        with self.assertNoLogs('geneseeer.change', 'INFO'):
            said = self.client.post(f'/inventory/models/{aaa.pk}/', {f'm{aaa.pk}-name': aaa.name, f'm{aaa.pk}-merge': [bbb.label, str(bbb.pk)],
                                                                    f'm{zzz.pk}-name': 'Bbb 1'}, headers={'X-Requested-With': 'fetch'}).json()        # (Zzz renamed onto Bbb: refused)
        self.assertFalse(said['ok'], said)
        self.assertEqual(Product.objects.filter(pk__in=[aaa.pk, bbb.pk, zzz.pk]).count(), 3)
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            self.assertTrue(self.merge(aaa, bbb)['ok'])
        self.assertEqual([line.split(':', 2)[2].split(':')[0] for line in log.output], ['it merged the model "Cisco Aaa 1" into "Cisco Bbb 1"', 'it changed models'])

    def test_two_merges_in_one_save_lose_nothing_of_the_first(self):
        """A into B and B into C, in one Save (a request put together by hand): C ends with all of A's. (Asked the other way
        round, B into C first, A's merge into B, gone by then, is refused: nothing is lost either way.)"""
        from .base import picture
        alpha = Product(maker='Cisco', name='Alpha 1', notes='A notes', links=[{'label': 'A', 'url': 'https://example.org/a'}])         # (first in the catalog's order: merged first)
        alpha.picture = picture('alpha.png')
        alpha.save()
        beta, gamma = Product.objects.create(maker='Cisco', name='Beta 1'), Product.objects.create(maker='Cisco', name='Gamma 1')
        device = Device.objects.create(floor=self.floor, type=self.sw, name='Core 2', x=5, y=5, product=alpha)
        name = Product.objects.get(pk=alpha.pk).picture.name
        said = self.client.post(f'/inventory/models/{alpha.pk}/', {f'm{alpha.pk}-name': alpha.name, f'm{alpha.pk}-merge': [beta.label, str(beta.pk)],
                                                                    f'm{beta.pk}-name': beta.name, f'm{beta.pk}-merge': [gamma.label, str(gamma.pk)]},
                                headers={'X-Requested-With': 'fetch'}).json()
        self.assertTrue(said['ok'], said)
        gamma.refresh_from_db()
        self.assertEqual((gamma.notes, [link['url'] for link in gamma.links], gamma.picture.name, Device.objects.get(pk=device.pk).product),
                         ('A notes', ['https://example.org/a'], name, gamma))
        self.assertFalse(Product.objects.filter(pk__in=[alpha.pk, beta.pk]).exists())

    def test_its_picture_fills_in_where_the_one_kept_has_none(self):
        from .base import picture
        self.gone.picture = picture('c9200.png')
        self.gone.save()
        name = Product.objects.get(pk=self.gone.pk).picture.name
        self.merge(self.gone, self.kept)
        self.assertEqual(Product.objects.get(pk=self.kept.pk).picture.name, name)

    def test_a_login_not_shown_everything_recorded_with_it_cannot_merge_it_away(self):
        hidden = Floor.objects.create(building=Building.objects.create(name='Vault', hidden=True))
        Device.objects.filter(pk=self.own.pk).update(floor=hidden)
        _, clerk = self.role('Inventory clerks', map='view', inventory='edit', hidden_buildings=False, device_files='edit')
        said = self.merge(self.gone, self.kept, clerk)
        self.assertEqual(said['ok'], False)
        self.assertIn('not shown to your account', said['message'])
        self.assertEqual(Device.objects.get(pk=self.own.pk).product, self.gone)

    def test_a_model_is_not_merged_into_itself_nor_into_one_that_is_gone(self):
        self.assertIn('cannot be merged into itself', self.merge(self.gone, self.gone)['message'])
        gone_since = Product.objects.create(maker='Cisco', name='Old entry')
        pk = gone_since.pk
        gone_since.delete()
        gone_since.pk = pk
        self.assertIn('no longer in the catalog', self.merge(self.gone, gone_since)['message'])
        self.assertTrue(Product.objects.filter(pk=self.gone.pk).exists())


class PickedTests(Base):
    """A model is picked by its number wherever one is picked: what a page or the map sends of it is that model, though
    it was renamed since the list it was picked from was drawn, and one gone since is said to be gone."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.ap_model = Product.objects.create(maker='Aruba', name='AP-535', kind='Access Point')
        self.device = Device.objects.create(floor=self.floor, room=self.room, type=self.ap, name='AP-1', x=4, y=4)
        self.cart = Device.objects.create(floor=self.floor, type=self.ap, name='Spares', x=6, y=6)
        self.ap_model.name = 'AP-515 Campus'        # (renamed, since the picker's list was drawn with the old name)
        self.ap_model.save()

    def send(self, method, url, data):
        return super().send(method, url, data)

    def test_the_map_places_and_changes_a_device_by_the_model_picked(self):
        made = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'x': 2, 'y': 2, 'name': '', 'model': 'Aruba AP-535', 'model_id': self.ap_model.pk}).json()
        self.assertEqual((made['model_id'], made['name']), (self.ap_model.pk, 'Aruba AP-515 Campus'))         # (the model picked, under the name it has now)
        changed = self.send('patch', f'/api/devices/{self.device.pk}/', {'model': 'Aruba AP-535', 'model_id': self.ap_model.pk}).json()
        self.assertEqual(changed['model_id'], self.ap_model.pk)
        self.assertEqual(Product.objects.count(), 1)                    # (no bare copy under the old name)
        lines = self.send('patch', f'/api/devices/{self.cart.pk}/', {'contents': [{'name': 'Aruba AP-535', 'model_id': self.ap_model.pk, 'quantity': 3}]}).json()['contents']
        self.assertEqual([(line['model_id'], line['quantity']) for line in lines], [(self.ap_model.pk, 3)])
        gone = Product.objects.create(maker='Aruba', name='AP-305')
        pk = gone.pk
        gone.delete()
        refused = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.ap.pk, 'x': 2, 'y': 2, 'name': '', 'model': 'Aruba AP-305', 'model_id': pk})
        self.assertEqual((refused.status_code, 'no longer in the catalog' in refused.json()['error']), (400, True))
        self.assertEqual(self.client.get(f'/api/models/{self.ap_model.pk}/').json()['label'], 'Aruba AP-515 Campus')       # (what the place tool asks of the model in hand)
        self.assertEqual(self.client.get(f'/api/models/{pk}/').status_code, 404)
        self.assertEqual({row[0] for row in self.client.get('/api/models/').json()['models']}, {self.ap_model.pk})

    def test_the_pages_save_the_model_picked_by_its_number(self):
        fetch = {'HTTP_X_REQUESTED_WITH': 'fetch'}
        line = Item.objects.create(device=self.cart, name='Charger', quantity=2)
        said = self.client.post('/inventory/', {f'd{self.device.pk}-model': ['Aruba AP-535', str(self.ap_model.pk)], f'i{line.pk}-what': ['Aruba AP-535', str(self.ap_model.pk)]}, **fetch).json()
        self.assertEqual(said, {'ok': True})
        self.assertEqual((Device.objects.get(pk=self.device.pk).product, Item.objects.get(pk=line.pk).product), (self.ap_model, self.ap_model))
        toner = Product.objects.create(maker='HP', name='26A Toner')
        printer = Product.objects.create(maker='HP', name='M402n')
        self.assertEqual(self.client.post(f'/inventory/models/{printer.pk}/', {f'm{printer.pk}-name': 'M402n', f'm{printer.pk}-supply': ['HP 26 Toner', str(toner.pk), '', '']}, **fetch).json(), {'ok': True})
        self.assertEqual(list(printer.supplies.all()), [toner])
        someone = Person.objects.create(last_name='Lee')
        self.assertEqual(self.client.post(f'/people/{someone.pk}/', {f'p{someone.pk}-last': 'Lee', f'p{someone.pk}-id': ['', ''], f'p{someone.pk}-qty': ['1', ''],
                                                                        f'p{someone.pk}-what': ['Aruba AP-535', str(self.ap_model.pk), '', '']}, **fetch).json(), {'ok': True})
        self.assertEqual([(i.product, i.name) for i in someone.items.all()], [(self.ap_model, 'Aruba AP-535')])
        old_page = self.client.post('/inventory/', {f'd{self.device.pk}-model': 'Aruba AP-535'}, **fetch).json()         # (a page from before boxes said their model's number)
        self.assertEqual((old_page['ok'], 'out of date' in old_page['message']), (False, True))

    def test_a_model_box_sent_empty_is_no_model_whatever_number_came_with_it(self):
        fetch = {'HTTP_X_REQUESTED_WITH': 'fetch'}          # (a page put back by Undo, as its boxes showed: picker.js puts the number back too)
        kept = Product.objects.create(maker='HP', name='M402n')
        self.assertEqual(self.client.post(f'/inventory/models/{kept.pk}/', {f'm{kept.pk}-name': 'M402n', f'm{kept.pk}-merge': ['', str(self.ap_model.pk)],
                                                                            f'm{kept.pk}-supply': ['', str(self.ap_model.pk)]}, **fetch).json(), {'ok': True})
        self.assertEqual((Product.objects.filter(pk__in=[kept.pk, self.ap_model.pk]).count(), kept.supplies.count()), (2, 0))
        someone = Person.objects.create(last_name='Lee')
        self.client.post(f'/people/{someone.pk}/', {f'p{someone.pk}-last': 'Lee', f'p{someone.pk}-id': [''], f'p{someone.pk}-qty': ['1'],
                                                    f'p{someone.pk}-what': ['', str(self.ap_model.pk)]}, **fetch)
        refused = self.client.post(f'/people/{someone.pk}/equipment/', {f'p{someone.pk}-id': '', f'p{someone.pk}-qty': '1', f'p{someone.pk}-what': ['', str(self.ap_model.pk)]}, **fetch).json()
        self.assertEqual((refused['ok'], refused['message'], someone.items.count()), (False, 'Select a model to add.', 0))

    def test_a_line_whose_model_is_not_a_number_is_refused_plainly(self):
        Item.objects.create(device=self.cart, name='Charger', quantity=2)
        for said in ('abc', '1.5', True, [3]):
            refused = self.send('patch', f'/api/devices/{self.cart.pk}/', {'contents': [{'name': 'Charger', 'model_id': said, 'quantity': 2}]})
            self.assertEqual((refused.status_code, refused.json()['error']), (400, 'Select the model again: what was sent for it is not a model from the catalog.'), said)

    def test_a_model_added_by_typing_is_said_in_the_log_with_its_device(self):
        with self.assertLogs('geneseeer.change', 'INFO') as logged, self.captureOnCommitCallbacks(execute=True):
            self.send('patch', f'/api/devices/{self.device.pk}/', {'model': 'Frobnitz 9000', 'model_id': None})
        self.assertIn('it added the model "Frobnitz 9000", typed for the device "AP-1"', [record.getMessage() for record in logged.records])

    def test_a_save_refused_says_nothing_of_a_model_typed_for_it(self):
        with self.assertNoLogs('geneseeer.change', 'INFO'), self.captureOnCommitCallbacks(execute=True):
            refused = self.send('post', '/api/devices/', {'floor': self.floor.pk, 'type': self.device.type_id, 'name': 'SW-9', 'x': 1, 'y': 1,
                                                          'model': 'Frobnitz Switch 9000', 'port_count': 500})
        self.assertEqual(refused.status_code, 400)
        self.assertFalse(Product.objects.filter(name__icontains='Frobnitz').exists())

    def test_a_map_file_finds_its_models_by_their_uid_after_a_rename(self):
        from inventory import mapfile
        Device.objects.filter(pk=self.device.pk).update(product=self.ap_model)
        Item.objects.create(device=self.cart, product=self.ap_model, name=self.ap_model.label, quantity=4)
        saved = mapfile.dump_building(self.floor.building)
        self.ap_model.name = 'AP-515 (renamed again)'
        self.ap_model.save()
        mapfile.load_building(saved, replace=True)
        self.assertEqual(Product.objects.count(), 1)                    # (the devices and the line went to the model they had: none was made under the old name)
        self.assertEqual(Device.objects.get(name='AP-1').product, self.ap_model)
        self.assertEqual(Item.objects.get(device__name='Spares').product, self.ap_model)
        for entry in saved['floors'][0]['devices']:                     # (a file from elsewhere, from a copy whose catalog came in a catalog file: the uid alone)
            if entry.get('model_uid'):
                entry['model'] = 'Some other name'
                entry.pop('model_key')
        mapfile.load_building(saved, replace=True)
        self.assertEqual((Device.objects.get(name='AP-1').product, Product.objects.count()), (self.ap_model, 1))


def catalog_file(*entries, pictures=()):
    """A catalog file, as bytes, of these entries and pictures [(name, bytes)]."""
    import io
    import json
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('catalog.json', json.dumps(list(entries)))
        for name, data in pictures:
            z.writestr(f'pictures/{name}', data)
    out.seek(0)
    return out


class CatalogFileTests(Base):
    """Catalog files: whatever one copy exports, another imports; a model is known by its uid wherever it goes; a file
    that is too much is refused, saying why, and changes nothing."""

    def test_the_command_says_what_it_imported_as_the_page_does(self):
        """Found using it: the command said "Added 1 models; updated 1 existing models." (and 1 model a new copy starts with,
        likewise). It says it as the page does: 1 new model, 2 existing models."""
        import argparse
        import contextlib
        import io
        from unittest import mock

        from config import cli
        entry = {'maker': 'Dell', 'name': 'Latitude 5420', 'kind': 'Laptop', 'uid': 'a1'}
        folder = Path(tempfile.mkdtemp(prefix='geneseeer-tests-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        said = []
        for entries in ([entry], [{**entry, 'notes': 'Field units'}, {'maker': 'Dell', 'name': 'Latitude 3140', 'kind': 'Laptop', 'uid': 'a2'},
                                  {'maker': 'Epson', 'name': 'BrightLink 760Wi', 'kind': 'Projector', 'uid': 'a3'}]):
            (folder / 'catalog.zip').write_bytes(catalog_file(*entries).getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(cli, 'ready'):
                cli.catalog_file(argparse.Namespace(action='import', file=str(folder / 'catalog.zip')))
            said.append(out.getvalue().strip())
        self.assertEqual(said, ['Imported 1 new model; updated 0 existing models.', 'Imported 2 new models; updated 1 existing model.'])

    def test_a_model_an_import_adds_is_kept_as_a_save_keeps_one(self):
        """(The import writes its models itself, not through save(): each column must be what a save would have made it.)"""
        from django.db.models.signals import post_save, pre_save
        from inventory import catalog
        from inventory.models import _catalog_changed
        handlers = [handler for handler in post_save._live_receivers(Product)[0]]
        self.assertEqual((handlers, pre_save.has_listeners(Product)), ([_catalog_changed], False),
                         'the catalog import writes models without save(), so it skips handlers on Product: it renews the mark itself (catalog._write), and anything else would be missed')
        entry = {'maker': 'Dell', 'name': 'Latitude 5420 Rugged', 'kind': 'Laptop', 'notes': 'Field units', 'links': [{'label': 'Manual', 'url': 'https://example.org/5420'}]}
        catalog.bring_in(catalog_file(entry))
        brought = Product.objects.get()
        kept = {f.attname: getattr(brought, f.attname) for f in Product._meta.concrete_fields}
        brought.delete()
        saved = Product(maker=entry['maker'], name=entry['name'], kind=entry['kind'], notes=entry['notes'], links=entry['links'])
        saved.save()
        saved.refresh_from_db()
        for f in Product._meta.concrete_fields:
            if f.attname not in ('id', 'uid', 'added', 'updated'):
                self.assertEqual(kept[f.attname], getattr(saved, f.attname), f.attname)

    def test_notes_come_on_the_lines_they_were_typed_on(self):
        """Found in review of 1.2: a model's notes are typed on lines of their own, and a catalog file carries them so,
        but the import ran them together into one."""
        import io
        from inventory import catalog
        Product.objects.create(maker='Dell', name='Latitude 5420', notes='Field units\nSpare chargers: IT office')
        out = io.BytesIO()
        catalog.save_to(out)
        Product.objects.all().delete()
        out.seek(0)
        self.assertEqual((catalog.bring_in(out), Product.objects.get().notes), ((1, 0), 'Field units\nSpare chargers: IT office'))
        # (As a page's own box is taken: without the spaces that end a line, and no longer than notes may be.)
        catalog.bring_in(catalog_file({'maker': 'Dell', 'name': 'Latitude 3140', 'notes': ' \r\nOne \r\n\r\nTwo\n'}, {'maker': 'Dell', 'name': 'Long', 'notes': 'x' * 199 + '\ny' * 9}))
        self.assertEqual([p.notes for p in Product.objects.filter(name__in=('Latitude 3140', 'Long')).order_by('name')], ['One\n\nTwo', 'x' * 199])

    def test_half_a_character_pair_in_a_file_is_read_as_one_that_could_not_be_read(self):
        import io
        import zipfile
        from inventory import catalog
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as z:
            z.writestr('catalog.json', '[{"maker": "Acme", "name": "Thing \\ud800", "notes": "x\\udfff", "links": [{"label": "M\\ud800", "url": "https://example.org/t"}]}]')
        out.seek(0)
        self.assertEqual(catalog.bring_in(out), (1, 0))
        thing = Product.objects.get()
        self.assertEqual((thing.name, thing.notes, thing.links[0]['label']), ('Thing \ufffd', 'x\ufffd', 'M\ufffd'))

    def test_whatever_is_exported_is_imported(self):
        import io
        from inventory import catalog
        Product.objects.bulk_create([Product(maker='Maker', name=f'Model {n:05d}', key=f'makermodel{n:05d}', name_key=f'model{n:05d}', kind='Laptop') for n in range(20_001)])
        out = io.BytesIO()
        catalog.save_to(out)
        Product.objects.all().delete()
        out.seek(0)
        self.assertEqual(catalog.bring_in(out), (20_001, 0))

    def test_a_model_is_found_by_its_uid_however_it_is_called_here(self):
        import io
        from inventory import catalog
        from .base import picture
        ap = Product(maker='Aruba', name='AP-535', kind='Access Point')
        ap.picture = picture('ap.png')
        ap.save()
        out = io.BytesIO()
        catalog.save_to(out)
        uid = ap.uid
        ap.name = 'AP-515 Campus'               # (renamed here since)
        ap.save()
        out.seek(0)
        self.assertEqual((catalog.bring_in(out), Product.objects.count()), ((0, 0), 1))
        Product.objects.all().delete()          # (another copy: it comes with its uid)
        out.seek(0)
        self.assertEqual(catalog.bring_in(out), (1, 0))
        brought = Product.objects.get()
        self.assertEqual((brought.uid, brought.label, brought.key), (uid, 'Aruba AP-535', 'arubaap535'))
        self.assertRegex(brought.picture.name, r'^models/ap-[a-z2-9]{7}\.webp$')

    def test_a_picture_over_16_megapixels_or_a_list_too_large_is_refused_and_nothing_changes(self):
        import io
        from unittest import mock
        from PIL import Image
        from inventory import catalog
        huge = io.BytesIO()
        Image.new('1', (4100, 4100)).save(huge, 'PNG')
        with self.assertRaisesMessage(ValueError, 'The picture for Epson BrightLink has more than 16 megapixels'):
            catalog.bring_in(catalog_file({'maker': 'Lenovo', 'name': '300e'}, {'maker': 'Epson', 'name': 'BrightLink', 'picture': 'huge.png'}, pictures=[('huge.png', huge.getvalue())]))
        self.assertEqual(Product.objects.count(), 0)
        with self.assertRaisesMessage(ValueError, 'The picture for Epson BrightLink: This file is not a supported image'):
            catalog.bring_in(catalog_file({'maker': 'Epson', 'name': 'BrightLink', 'picture': 'x.png'}, pictures=[('x.png', b'not a picture')]))
        with mock.patch('inventory.catalog.MOST_LIST', 2 ** 20):
            with self.assertRaisesMessage(ValueError, 'The list of models in this catalog file is larger than 1 MB once unpacked'):
                catalog.bring_in(catalog_file(*({'maker': 'Maker', 'name': f'Model {n} ' + 'x' * 80} for n in range(12_000))))
        self.assertEqual(Product.objects.count(), 0)
        from config import hosting
        self.assertEqual(list(hosting.uploads().glob('catalog-*')), [])          # (what was made for it is let go of)


class HostileCatalogTests(Base):
    """A catalog file is refused fast and cheaply where it is too much: each picture is made once however many models
    are given it, what its pictures would come to in all is weighed before any is made, its list is read a piece at a
    time, and a file that gives one ID to two models is refused."""

    def png(self, size, color=0):
        import io
        from PIL import Image
        out = io.BytesIO()
        Image.new('L', size, color).save(out, 'PNG')
        return out.getvalue()

    def test_a_picture_given_to_many_models_is_made_once(self):
        from unittest import mock
        from inventory import catalog, pictures
        made = pictures.standard
        with mock.patch('inventory.pictures.standard', side_effect=made) as standard:
            said = catalog.bring_in(catalog_file(*({'maker': 'Maker', 'name': f'Model {n}', 'picture': 'one.png'} for n in range(10)), pictures=[('one.png', self.png((800, 600)))]))
        self.assertEqual((said, standard.call_count), ((10, 0), 1))
        names = [p.picture.name for p in Product.objects.all()]
        self.assertEqual(len(set(names)), 10)                           # (each its own: deleting one leaves the others theirs)
        self.assertTrue(all(Product.objects.get(pk=p.pk).picture.storage.exists(p.picture.name) for p in Product.objects.all()))

    def test_pictures_that_come_to_too_much_are_refused_before_any_is_made(self):
        from unittest import mock
        from inventory import catalog, pictures
        with mock.patch('inventory.catalog.WORK', (0, 1_000_000)), mock.patch('inventory.pictures.standard', side_effect=pictures.standard) as standard:
            with self.assertRaisesMessage(ValueError, 'Its 2 pictures come to 3 megapixels, more than a catalog\'s'):
                catalog.bring_in(catalog_file({'name': 'One', 'picture': 'a.png'}, {'name': 'Two', 'picture': 'b.png'},
                                              pictures=[('a.png', self.png((1500, 1000))), ('b.png', self.png((1500, 1000), 9))]))
        self.assertEqual((standard.call_count, Product.objects.count()), (0, 0))
        huge = catalog_file({'name': 'Fine', 'picture': 'fine.png'}, {'name': 'Huge', 'picture': 'huge.png'},
                            pictures=[('fine.png', self.png((800, 600))), ('huge.png', self.png((4100, 4100)))])
        with mock.patch('inventory.pictures.standard', side_effect=pictures.standard) as standard:
            with self.assertRaisesMessage(ValueError, 'The picture for Huge has more than 16 megapixels'):
                catalog.bring_in(huge)
        self.assertEqual(standard.call_count, 0)                        # (not even the first, which was fine, was made: refused at once)

    def test_its_list_is_read_a_piece_at_a_time_and_not_past_its_limits(self):
        import io
        import json
        import tracemalloc
        from unittest import mock
        from inventory import catalog
        listed = json.dumps([{'maker': 'Maker', 'name': f'Model {n}', 'notes': 'x' * 40} for n in range(40_000)]).encode()      # (some 3 MB)
        tracemalloc.start()
        try:
            seen = sum(1 for _ in catalog.entries(io.BytesIO(listed)))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(seen, 40_000)
        self.assertLess(peak, 4 * 1024 * 1024)                          # (read whole, the same list takes some 60 MB)
        with mock.patch('inventory.catalog.MOST_MODELS', 5):
            with self.assertRaisesMessage(ValueError, 'This catalog file lists more than 5 models'):
                catalog.bring_in(catalog_file(*({'name': f'Model {n}'} for n in range(6))))
        with mock.patch('inventory.catalog.MOST_LIST', 1000):          # (more than it says it is, as a file put together by hand may be: read no further)
            with self.assertRaisesMessage(ValueError, 'is larger than 0 MB once unpacked'):
                list(catalog.entries(io.BytesIO(listed)))
        accented = json.dumps([{'maker': 'Société', 'name': f'Modèle {n}', 'links': [{'label': 'é' * 80, 'url': f'https://exemple.fr/{n}/{m}'} for m in range(100)]} for n in range(200)],
                              ensure_ascii=False).encode()          # (some 4 MB, of letters a byte more each as the file has them than as plain ones)
        tracemalloc.start()
        try:
            held = catalog._read(catalog.entries(io.BytesIO(accented)))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(len(held), 200)
        self.assertLess(peak, 1.5 * len(accented))                     # (held as the database is given them: none larger than the file had it)
        taken = catalog._read([{'name': 'Printer', 'supplies': [f'Toner {n}' for n in range(5000)], 'links': [{'url': f'https://example.com/{n}'} for n in range(5000)],
                                'key': 'k' * 100_000, 'picture': 'p' * 100_000}])[0]
        self.assertEqual((len(taken.supplies), len(json.loads(taken.links)), len(taken.key) <= 300, len(taken.picture) < 600), (100, 100, True, True))       # (what a model of it is held as is small)
        for damaged in (b'{"name": "x"}', b'[{"name": "x"}, ]', b'[{"name": "x"}] x', b'[{"name": 1}]', b'[1e999]', '[{"name": "\u00e9"}]'.encode('utf-16')):
            with self.assertRaisesMessage(ValueError, 'This is not a catalog file'):
                catalog.bring_in(catalog_file_raw(damaged))
        self.assertEqual(Product.objects.count(), 0)

    def test_a_file_that_gives_one_id_to_two_models_is_refused(self):
        from inventory import catalog
        one = '7b1d3c8e-1f0a-4c4e-9d2b-3a5e6f708192'
        with self.assertRaisesMessage(ValueError, 'It gives two models one ID: "Aruba AP-515" and "Aruba AP-535"'):
            catalog.bring_in(catalog_file({'uid': one, 'maker': 'Aruba', 'name': 'AP-515'}, {'uid': one, 'maker': 'Aruba', 'name': 'AP-535', 'notes': 'Its own'}))
        self.assertEqual(Product.objects.count(), 0)
        self.assertEqual(catalog.bring_in(catalog_file({'uid': one, 'maker': 'Aruba', 'name': 'AP-515'}, {'uid': one, 'maker': 'ARUBA', 'name': 'ap 515'})), (1, 0))       # (the same model twice)

    def test_what_an_import_cut_short_left_is_let_go_of_a_day_on(self):
        import os
        import time
        from config import hosting
        from inventory import catalog
        old, new = hosting.uploads() / 'catalog-0a1b2c3d4e5f6a7b', hosting.uploads() / 'catalog-1a1b2c3d4e5f6a7b'
        for folder in (old, new):
            folder.mkdir()
            (folder / '0.webp').write_bytes(b'x')
        os.utime(old, (time.time() - 2 * 86400,) * 2)
        self.assertEqual((catalog.left_behind(), old.exists(), new.exists()), (1, False, True))


def catalog_file_raw(listed):
    """A catalog file whose list is these bytes, as they are."""
    import io
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('catalog.json', listed)
    out.seek(0)
    return out


class CatalogSizeTests(Base):
    """What this version saves as a catalog file it imports, and it saves none its import would refuse; what a file has
    past what is taken of a model is left, and the import says so; and the catalog changed while a file was worked out
    is worked out again, once nobody else can change it."""

    def exported(self):
        import io
        out = io.BytesIO()
        from inventory import catalog
        catalog.save_to(out)
        out.seek(0)
        return out

    def test_what_this_version_saves_it_imports_and_it_saves_none_it_would_refuse(self):
        import zipfile
        from unittest import mock
        from inventory import catalog
        toner = Product.objects.create(maker='HP', name='26A Toner')
        printer = Product.objects.create(maker='HP', name='M402n', notes='LaserJet Pro', links=[{'label': f'Page {n}', 'url': f'https://example.org/{n}'} for n in range(30)])
        printer.supplies.add(toner)
        Product.objects.create(maker='Aruba', name='AP-515')
        held = self.exported()
        size = zipfile.ZipFile(held).getinfo('catalog.json').file_size
        Product.objects.all().delete()
        with mock.patch('inventory.catalog.MOST_LIST', size), mock.patch('inventory.catalog.MOST_MODELS', 3):          # (at the very most: taken)
            self.assertEqual(catalog.bring_in(held), (3, 0))
            self.assertEqual((len(Product.objects.get(name='M402n').links), [p.label for p in Product.objects.get(name='M402n').supplies.all()]), (30, ['HP 26A Toner']))
            self.exported()
        with mock.patch('inventory.catalog.MOST_MODELS', 2):
            with self.assertRaisesMessage(ValueError, 'This catalog has 3 models, more than a catalog file holds (2): it cannot be saved as one.'):
                self.exported()
        with mock.patch('inventory.catalog.MOST_LIST', size - 1):
            with self.assertRaisesMessage(ValueError, 'more than a catalog file holds: it cannot be saved as one.'):
                self.exported()
        with mock.patch('inventory.catalog.MOST_ENTRY', 1000):
            with self.assertRaisesMessage(ValueError, 'HP M402n takes more than 0 MB in a catalog file (it has 30 links and 1 supply), more than a model of one may'):
                self.exported()

    def test_an_export_refused_is_said_on_inventory_and_none_is_sent(self):
        from unittest import mock
        Product.objects.create(maker='Aruba', name='AP-515')
        Product.objects.create(maker='Aruba', name='AP-535')
        self.client.force_login(self.it)
        with mock.patch('inventory.catalog.MOST_MODELS', 1):
            answer = self.client.get('/mapfiles/catalog/', follow=True)
        self.assertEqual(answer.redirect_chain[-1][0], '/inventory/')
        self.assertIn('This catalog has 2 models, more than a catalog file holds (1)', ' '.join(str(m) for m in answer.context['messages']))

    def test_links_and_supplies_past_the_most_taken_are_left_and_said(self):
        from inventory import catalog
        told = []
        many = {'maker': 'HP', 'name': 'M402n', 'links': [{'label': f'Page {n}', 'url': f'https://example.org/{n}'} for n in range(150)], 'supplies': [f'Toner {n}' for n in range(120)]}
        self.assertEqual(catalog.bring_in(catalog_file(many, {'maker': 'HP', 'name': 'M404n'}), told), (2, 0))
        self.assertEqual(told, ['1 model in the file has more than 100 links: only the first 100 of each are read from a file (HP M402n).',
                                '1 model in the file has more than 100 supplies: only the first 100 of each are read from a file (HP M402n).'])
        self.assertEqual(len(Product.objects.get(name='M402n').links), 100)
        self.client.force_login(self.it)
        page = self.client.post('/mapfiles/', {'catalog': '1', 'file': catalog_file(many)}, follow=True).content.decode()         # (and Inventory, where it was sent from, says it)
        self.assertIn('only the first 100 of each are read from a file (HP M402n).', page)

    def test_a_catalog_changed_while_the_file_is_worked_out_is_worked_out_again(self):
        from unittest import mock
        from inventory import catalog
        real = catalog._plan

        def meanwhile(*args):
            plan = real(*args)
            if not Product.objects.filter(name='AP-515').exists():          # (someone adds one of its models, as the file is worked out)
                Product.objects.create(maker='Aruba', name='AP-515', notes='Typed here')
            return plan
        with mock.patch('inventory.catalog._plan', side_effect=meanwhile) as plans:
            said = catalog.bring_in(catalog_file({'maker': 'Aruba', 'name': 'AP-515', 'links': [{'url': 'https://example.org/515'}]}, {'maker': 'Aruba', 'name': 'AP-535'}))
        self.assertEqual((said, plans.call_count), ((1, 1), 2))
        self.assertEqual([(p.label, p.notes, len(p.links)) for p in Product.objects.order_by('name')], [('Aruba AP-515', 'Typed here', 1), ('Aruba AP-535', '', 0)])

    def test_lines_typed_under_a_models_name_are_tied_to_it_when_a_file_brings_it(self):
        from inventory import catalog
        cart = Device.objects.create(floor=self.floor, type=self.ap, name='Spares', x=1, y=1)
        whole, alone, other = (Item.objects.create(device=cart, name=name, quantity=1) for name in ('Aruba AP-515', 'AP-535', 'Charger'))
        catalog.bring_in(catalog_file({'maker': 'Aruba', 'name': 'AP-515'}, {'maker': 'Aruba', 'name': 'AP-535'}))
        self.assertEqual([Item.objects.get(pk=line.pk).product and Item.objects.get(pk=line.pk).product.label for line in (whole, alone, other)], ['Aruba AP-515', 'Aruba AP-535', None])

    def test_a_name_is_made_plain_as_it_always_was(self):
        import sys
        import unicodedata
        from inventory.models import plain
        was = lambda text: ''.join(c for c in unicodedata.normalize('NFKC', str(text)).casefold() if c.isalnum() or c == '+')
        for start in range(0, sys.maxunicode + 1, 4096):
            text = ''.join(map(chr, range(start, min(start + 4096, sys.maxunicode + 1))))
            self.assertEqual(plain(text), was(text), hex(start))
        self.assertEqual([plain(x) for x in ('Asus CR1100CK', 'RS+', 'a_b', 5)], ['asuscr1100ck', 'rs+', 'ab', '5'])


class ShownPictureTests(Base):
    """A model's picture is kept as it came and shown cut to the product in it: a copy without the empty border, made
    when it is first asked for, kept in cache/ (pictures.trimmed)."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def drawn(self, border, thing=(200, 40, 40), size=(640, 480), at=(220, 190, 420, 290), mode='RGB'):
        """A picture: a block of one color (thing) where at says, on a border of another."""
        from PIL import Image
        made = Image.new(mode, size, border)
        made.paste(thing, at)
        return made

    def model(self, made, name='AP-515'):
        """A model whose picture is this one, as an upload keeps it."""
        import io
        from django.core.files.uploadedfile import SimpleUploadedFile
        out = io.BytesIO()
        made.save(out, 'PNG')
        return Product.objects.create(maker='Aruba', name=name, kind='Access Point', picture=SimpleUploadedFile('ap.png', out.getvalue(), content_type='image/png'))

    def sent(self, model):
        """What its address sends, as a picture."""
        import io
        from PIL import Image
        answer = self.client.get(model.picture_url)
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer['Cache-Control'], 'private, max-age=31536000, immutable')
        return Image.open(io.BytesIO(b''.join(answer.streaming_content)))

    def test_the_empty_border_round_a_product_is_not_shown(self):
        for n, (border, thing, mode) in enumerate((((255, 255, 255), (200, 40, 40), 'RGB'), ((247, 246, 244), (30, 30, 30), 'RGB'),       # white, off-white,
                                                   ((255, 255, 255, 0), (10, 10, 10, 255), 'RGBA'), ((255, 255, 255, 255), (90, 90, 200, 255), 'RGBA'))):       # see-through, and white in a picture that could be
            model = self.model(self.drawn(border, thing, mode=mode), f'AP-{n}')
            with model.picture.open() as kept:
                from PIL import Image
                self.assertEqual(Image.open(kept).size, (640, 480))                     # (kept whole)
            wide, tall = self.sent(model).size
            self.assertTrue(200 <= wide <= 208 and 100 <= tall <= 108, (border, wide, tall))          # (the block, and a hair of air)
            self.assertEqual(model.picture_size, (wide, tall))
            self.assertRegex(self.client.get(f'/inventory/models/{model.pk}/').content.decode(), f'<span class="shot big"><img src="{model.picture_url}" alt="" width="{wide}" height="{tall}">')

    def test_what_has_no_border_is_shown_as_it_is(self):
        from PIL import Image
        photo = Image.linear_gradient('L').resize((640, 480)).convert('RGB')                    # a photo: its corners are not of one color
        screen = self.drawn((8, 8, 8), (40, 90, 200), at=(20, 20, 620, 460))                    # a dark edge is the product's own
        tight = self.drawn((255, 255, 255), at=(0, 0, 640, 480))
        plain = self.drawn((255, 255, 255), (255, 255, 255))                                    # (nothing to be seen on it)
        nothing = self.drawn((0, 0, 0, 0), (0, 0, 0, 0), mode='RGBA')
        for n, made in enumerate((photo, screen, tight, plain, nothing)):
            model = self.model(made, f'AP-{n}')
            answer = self.client.get(model.picture_url)
            with model.picture.open() as kept:
                self.assertEqual(b''.join(answer.streaming_content), kept.read(), n)            # (to the byte: not made a second time)

    def test_every_page_shows_the_copy(self):
        from inventory.models import Device
        model = self.model(self.drawn((255, 255, 255)))
        ap = Device.objects.create(name='AP-1', type=DeviceType.objects.get(name='Access Point'), floor=self.floor, room=self.room, x=5, y=5, product=model)
        address = model.picture_url
        self.assertRegex(address, r'^/media/trimmed/ap-[a-z2-9]{7}\.webp$')
        for page in (f'/inventory/models/{model.pk}/', '/inventory/', '/inventory/?view=list', '/api/models/', '/api/models/?q=aruba', f'/api/devices/{ap.pk}/', '/api/search/?q=AP-515'):
            said = self.client.get(page).content.decode()
            self.assertIn(address, said, page)
            self.assertNotIn('/media/models/', said, page)

    def test_it_goes_to_whom_the_picture_itself_would(self):
        model = self.model(self.drawn((255, 255, 255)))
        self.assertEqual(self.client.get(model.picture_url).status_code, 200)
        for path in ('/media/trimmed/other-abcdefg.webp', '/media/trimmed/../db.sqlite3', '/media/trimmed/../trimmed/../hosting.json', '/media/trimmed/', '/media/trimmed'):
            self.assertIn(self.client.get(path).status_code, (400, 404), path)
        self.staff_may(map='', inventory='', device_files='', people='')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(model.picture_url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(model.picture_url).status_code, 302)

    def test_a_copy_that_is_gone_is_made_again_and_one_that_cannot_be_made_is_not_missed(self):
        import shutil
        from unittest import mock
        model = self.model(self.drawn((255, 255, 255)))
        size = self.sent(model).size
        shutil.rmtree(hosting.DATA / 'cache')
        self.assertEqual(self.sent(model).size, size)
        shutil.rmtree(hosting.DATA / 'cache')
        with mock.patch('inventory.pictures.os.replace', side_effect=OSError('No space left on device')):
            answer = self.client.get(model.picture_url)
            self.assertEqual((answer.status_code, answer['Cache-Control']), (200, 'private, no-cache'))          # the picture as it was brought in, asked for again next time
            with model.picture.open() as kept:
                self.assertEqual(b''.join(answer.streaming_content), kept.read())
            self.assertEqual(model.picture_size, (640, 480))
            self.assertEqual(list((hosting.DATA / 'cache' / 'models').iterdir()), [])           # (and nothing half made is left)
        self.assertEqual(self.sent(model).size, size)
        model.picture.storage.delete(model.picture.name)                                        # the picture itself gone, by hand
        shutil.rmtree(hosting.DATA / 'cache')
        self.assertEqual(self.client.get(model.picture_url).status_code, 404)
        self.assertEqual(self.client.get(f'/inventory/models/{model.pk}/').status_code, 200)

    def test_the_copy_of_a_picture_that_is_gone_goes_with_the_day(self):
        from inventory import backups, pictures
        stays, goes = self.model(self.drawn((255, 255, 255)), 'AP-1'), self.model(self.drawn((255, 255, 255)), 'AP-2')
        for model in (stays, goes):
            self.sent(model)
        kept = hosting.DATA / 'cache' / 'models'
        (kept / 'half.part').write_bytes(b'RIFF')
        goes.picture.storage.delete(goes.picture.name)
        self.assertEqual(backups.sweep()[0], 0)                             # (the copies are not its business)
        pictures.sweep()
        self.assertEqual([f'models/{f.name}' for f in kept.iterdir()], [stays.picture.name])


class CatalogFileHoldTests(TransactionTestCase):
    """An import makes its pictures before it takes the database, and takes it only to write what it brings."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from django.test import override_settings
        from config import hosting
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, hosting, 'DATA', hosting.DATA)
        hosting.DATA = Path(folder.name)
        media = override_settings(MEDIA_ROOT=Path(folder.name) / 'media')
        media.enable()
        self.addCleanup(media.disable)

    def test_the_rows_are_worked_out_while_nobody_waits_on_the_database(self):
        from unittest import mock
        from django.db import connection
        from inventory import catalog
        held, real = [], catalog._plan

        def plan(*args):
            held.append(connection.in_atomic_block)
            return real(*args)
        with mock.patch('inventory.catalog._plan', side_effect=plan):
            said = catalog.bring_in(catalog_file({'maker': 'Aruba', 'name': 'AP-515'}, {'maker': 'Aruba', 'name': 'AP-535'}))
        self.assertEqual((said, held), ((2, 0), [False]))

    def test_the_pictures_are_made_while_nobody_waits_on_the_database(self):
        from unittest import mock
        from django.db import connection
        from inventory import catalog, pictures
        from .base import picture
        held, made = [], pictures.standard

        def standard(file, most):
            held.append(connection.in_atomic_block)
            return made(file, most)
        with mock.patch('inventory.pictures.standard', side_effect=standard):
            said = catalog.bring_in(catalog_file(*({'maker': 'Maker', 'name': f'Model {n}', 'picture': f'{n}.png'} for n in range(3)),
                                                 pictures=[(f'{n}.png', picture(f'{n}.png').read()) for n in range(3)]))
        self.assertEqual((said, held), ((3, 0), [False, False, False]))
        self.assertEqual(sorted(bool(p.picture) and p.picture.storage.exists(p.picture.name) for p in Product.objects.all()), [True, True, True])


class FollowTests(Base):
    """What goes by a model's name follows it: a device named after its model when the model is renamed, and a model's
    kind when the device type of that name is renamed."""

    def test_devices_named_after_a_model_follow_its_rename(self):
        from inventory.models import Drop
        self.client.force_login(self.it)
        ap = Product.objects.create(maker='Aruba', name='AP-515', kind='Access Point')
        named = Device.objects.create(floor=self.floor, type=self.ap, name='Aruba AP-515', x=1, y=1, product=ap,
                                      drop=Drop.objects.create(floor=self.floor, label='Aruba AP-515'))          # (and its cable record, filed under its name)
        own = Device.objects.create(floor=self.floor, type=self.ap, name='Lobby AP', x=2, y=2, product=ap)
        stamp = named.updated
        said = self.client.post(f'/inventory/models/{ap.pk}/', {f'm{ap.pk}-maker': 'HPE Aruba', f'm{ap.pk}-name': 'AP-515 (Indoor, Wi-Fi 6)'},
                                follow=True)
        self.assertIn('Renamed 1 device named after HPE Aruba AP-515 (Indoor, Wi-Fi 6).', ' '.join(str(m) for m in said.context['messages']))
        named.refresh_from_db()
        self.assertEqual((named.name, named.drop.label, named.updated > stamp, Device.objects.get(pk=own.pk).name),
                         ('HPE Aruba AP-515 (Indoor, Wi-Fi 6)', 'HPE Aruba AP-515 (Indoor, Wi-Fi 6)', True, 'Lobby AP'))
        self.client.post('/inventory/', {f'd{named.pk}-model': ['', '']})          # (and once it has another model, or none, it keeps the name it has)
        self.client.post(f'/inventory/models/{ap.pk}/', {f'm{ap.pk}-maker': 'Aruba', f'm{ap.pk}-name': 'AP-515'})
        self.assertEqual((Product.objects.get(pk=ap.pk).label, Device.objects.get(pk=named.pk).name), ('Aruba AP-515', 'HPE Aruba AP-515 (Indoor, Wi-Fi 6)'))

    def test_a_rename_counts_to_a_login_only_the_devices_it_is_shown(self):
        ap = Product.objects.create(maker='Aruba', name='AP-515', kind='Access Point')
        library = Floor.objects.create(building=Building.objects.create(name='Library'))
        for n, floor in enumerate((library, library, self.floor, self.floor, self.floor)):
            Device.objects.create(floor=floor, type=self.ap, name='Aruba AP-515', x=n, y=n, product=ap)
        Building.objects.filter(pk=self.floor.building_id).update(hidden=True)
        _, clerk = self.role('Clerks', map='view', inventory='edit')            # (not shown the hidden one)
        self.client.force_login(clerk)
        said = lambda name: ' '.join(str(m) for m in self.client.post(f'/inventory/models/{ap.pk}/', {f'm{ap.pk}-name': name}, follow=True).context['messages'])
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            self.assertIn('Renamed 2 devices named after Aruba AP-515 Campus.', said('AP-515 Campus'))
        self.assertIn(f'{clerk.username} renamed the model "Aruba AP-515" to "Aruba AP-515 Campus", and with it 5 devices named after it, 3 of them not shown to that login',
                      ' '.join(log.output))                          # (the log, which admins read, says how many in all)
        self.assertEqual(set(Device.objects.filter(product=ap).values_list('name', flat=True)), {'Aruba AP-515 Campus'})       # (every one of them, all the same)
        Device.objects.filter(floor=library).delete()
        with self.assertLogs('geneseeer.change', 'INFO') as log:
            self.assertNotIn('device', said('AP-515 Campus 2'))             # (none it is shown: nothing said of devices at all)
        self.assertIn('and with it 3 devices named after it, 3 of them not shown to that login', ' '.join(log.output))
        self.assertEqual(set(Device.objects.filter(product=ap).values_list('name', flat=True)), {'Aruba AP-515 Campus 2'})

    def test_a_device_type_renamed_takes_its_models_kind_with_it(self):
        self.client.force_login(self.it)
        laptops = [Product.objects.create(maker='Aruba', name=f'AP-{n}', kind=kind) for n, kind in ((1, 'Access Point'), (2, 'access point'), (3, 'Switch'))]
        said = self.client.post('/settings/types/', {f'type{self.ap.pk}-name': 'Wireless AP'}, follow=True)
        self.assertIn('Filed 2 models under "Wireless AP", as they were under "Access Point".', ' '.join(str(m) for m in said.context['messages']))
        self.assertEqual([Product.objects.get(pk=p.pk).kind for p in laptops], ['Wireless AP', 'Wireless AP', 'Switch'])


class PickerListTests(Base):
    """The model picker's catalog: the same for every login that picks models, kept by the browser by the catalog's
    version; past a few thousand models, searched on the server, ours first."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.air = Product.objects.create(maker='Apple', name='MacBook Air (M1, 2020)', kind='Laptop', notes='A2337')
        self.cr1 = Product.objects.create(maker='Asus', name='Chromebook CR1', kind='Chromebook', notes='CR1100CK')
        self.acer = Product.objects.create(maker='Acer', name='Chromebook 311', kind='Chromebook')
        Device.objects.create(floor=self.floor, type=self.ap, name='Cart', x=1, y=1).items.create(product=self.cr1, name=self.cr1.label, quantity=30)

    def test_it_is_kept_by_its_version_and_asked_again_only_whether_it_is_still_good(self):
        first = self.client.get('/api/models/')
        tag = first['ETag']
        again = self.client.get('/api/models/', HTTP_IF_NONE_MATCH=f'W/{tag}')           # (as a browser asks, of what it was sent compressed)
        self.assertEqual((again.status_code, again.content), (304, b''))
        self.cr1.notes = 'CR1100CK, 11 inch'
        self.cr1.save()                                 # (a model changed: the catalog is another version)
        self.assertEqual(self.client.get('/api/models/', HTTP_IF_NONE_MATCH=tag).status_code, 200)
        Product.objects.filter(pk=self.acer.pk).delete()
        self.assertNotEqual(self.client.get('/api/models/')['ETag'], tag)

    def test_a_change_made_with_the_clock_set_back_is_another_version_all_the_same(self):
        from datetime import timedelta
        from unittest import mock
        from django.utils import timezone
        tag = self.client.get('/api/models/')['ETag']
        with mock.patch('django.utils.timezone.now', return_value=timezone.now() - timedelta(days=30)):
            self.air.notes = 'Changed with the clock set back a month'
            self.air.save()
        self.assertEqual(self.client.get('/api/models/', HTTP_IF_NONE_MATCH=tag).status_code, 200)
        self.air.kind = 'Access Point'
        self.air.save()
        tag = self.client.get('/api/models/')['ETag']
        self.client.post('/settings/types/', {f'type{self.ap.pk}-name': 'Wireless AP'})          # (models filed under a type renamed: many at once)
        self.assertEqual((Product.objects.get(pk=self.air.pk).kind, self.client.get('/api/models/', HTTP_IF_NONE_MATCH=tag).status_code), ('Wireless AP', 200))

    def test_past_a_few_thousand_models_a_search_is_asked_of_the_server(self):
        from unittest import mock
        with mock.patch('inventory.map_page.LOCAL', 2):
            listed = self.client.get('/api/models/').json()
            self.assertEqual((listed['whole'], listed['kinds'], 'models' in listed), (False, ['Chromebook', 'Laptop'], False))
            found = self.client.get('/api/models/', {'q': 'chromebook', 'kind': 'Chromebook'}).json()
            self.assertEqual(([row[0] for row in found['models']], found['models'][0][6], found['found'], found['elsewhere'], found['exact']),
                             ([self.cr1.pk, self.acer.pk], 30, 2, False, False))          # (ours first)
            found = self.client.get('/api/models/', {'q': 'macbook', 'kind': 'Chromebook'}).json()            # (none of this kind: of any)
            self.assertEqual(([row[0] for row in found['models']], found['elsewhere']), ([self.air.pk], True))
            self.assertTrue(self.client.get('/api/models/', {'q': 'asus chromebook cr-1'}).json()['exact'])


class CardsTests(Base):
    """Inventory's Cards draws its first hundred cards, as the list draws its first hundred rows, with Show more."""

    def test_a_catalog_of_thousands_draws_its_first_cards_and_shows_more_on_request(self):
        self.client.force_login(self.it)
        Product.objects.bulk_create([Product(maker='Maker', name=f'Model {n:03d}', key=f'makermodel{n:03d}', name_key=f'model{n:03d}', kind='Laptop' if n % 2 else 'Tablet')
                                     for n in range(250)])
        page = self.client.get('/inventory/?show=all')
        self.assertEqual((len(page.context['cards']), page.context['found'], page.context['more']), (100, 250, 200))
        self.assertContains(page, 'Showing the first 100 of 250 cards.')
        self.assertEqual(page.content.decode().count('<article class="model'), 100)
        self.assertEqual([section['kind'] for section in page.context['sections']], ['Laptop'])       # (the first hundred, in their order: the sections they are in)
        page = self.client.get('/inventory/?show=all&rows=250')
        self.assertEqual((len(page.context['cards']), page.context['more'], [section['kind'] for section in page.context['sections']]), (250, 0, ['Laptop', 'Tablet']))


class SweepTests(Base):
    """Once a day, the pictures and files that no row and no setting names are let go of, once they have been nobody's for
    a day; holding what a backup and a restore hold, and asking the database again just before each goes (a restore
    never takes any away: backups.sweep)."""

    def setUp(self):
        super().setUp()
        from inventory import backups
        backups._unused.clear()
        self.addCleanup(backups._unused.clear)

    def made(self, *names, days=0):
        import os
        import time
        from pathlib import Path
        from django.conf import settings
        from config import hosting
        out = {}
        for name in names:
            path = (hosting.DATA / 'files' if '/' not in name else Path(settings.MEDIA_ROOT)) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'x' * 100)
            os.utime(path, (time.time() - days * 86400,) * 2)
            out[name] = path
        return out

    def test_only_what_has_been_nobodys_for_a_day_goes(self):
        import time
        from config import hosting
        from inventory import backups
        from inventory.models import Download
        made = self.made('models/kept-aaaaaaa.webp', 'models/orphan-bbbbbbb.webp', 'models/later-ccccccc.webp', 'brand/logo-abcdef12.png', 'notes.txt',
                         'driver-ddddddd.exe', 'old-eeeeeee.bin', days=30)          # (old files, as a restore puts them back: a day unused is what counts)
        Product.objects.create(maker='Aruba', name='AP-515', picture='models/kept-aaaaaaa.webp')
        Download.objects.create(file='driver-ddddddd.exe', filename='Driver.exe')
        hosting.save({'logo': 'brand/logo-abcdef12.png'})
        now = time.time()
        self.assertEqual(backups.sweep(now=now), (0, 0))                        # (found nobody's: noted, nothing deleted)
        Product.objects.create(maker='Aruba', name='AP-535', picture='models/later-ccccccc.webp')         # (named again meanwhile)
        made.update(self.made('models/fresh-fffffff.webp'))                    # (nobody's, first found a day on)
        self.assertEqual(backups.sweep(now=now + 86400 + 1), (2, 200))
        self.assertEqual(sorted(name for name, path in made.items() if path.exists()),
                         ['brand/logo-abcdef12.png', 'driver-ddddddd.exe', 'models/fresh-fffffff.webp', 'models/kept-aaaaaaa.webp', 'models/later-ccccccc.webp', 'notes.txt'])

    def test_a_file_that_reads_as_half_put_back_goes_only_if_nothing_names_it(self):
        """A restore cut short leaves what it was putting back under a name of its own (backups.HALF: a dot before it,
        eight hex digits at its end), which goes a day after it was written, counted with the rest. A file uploaded with
        a dot before its name and eight digits as its ending (".env.20261126") is kept under a name that reads alike:
        listed in Downloads, it stays, however old."""
        import os
        import time
        from django.core.files.uploadedfile import SimpleUploadedFile
        from config import hosting
        from inventory import backups, downloads
        from inventory.models import Download
        listed = downloads.take(SimpleUploadedFile('.env.20261126', b'the only copy'), self.it)
        kept = hosting.DATA / 'files' / listed.file.name
        self.assertTrue(backups.HALF.match(kept.name), kept.name)               # (it reads as one)
        os.utime(kept, (time.time() - 2 * 86400,) * 2)
        half = self.made('.driver-ddddddd.exe.0a1b2c3d', days=2)['.driver-ddddddd.exe.0a1b2c3d']
        now = time.time()
        self.assertEqual(backups.sweep(now=now), (1, 100))                      # the half one, at once: it was written two days ago
        self.assertEqual((half.exists(), kept.is_file()), (False, True))
        self.assertEqual(backups.sweep(now=now + 2 * 86400), (0, 0))
        self.assertEqual((kept.is_file(), Download.objects.get(pk=listed.pk).filename), (True, '.env.20261126'))

    def test_what_a_restore_puts_back_meanwhile_is_not_taken_for_nobodys(self):
        import time
        from unittest import mock
        from inventory import backups
        made = self.made('models/back-aaaaaaa.webp', days=30)
        now = time.time()
        backups.sweep(now=now)
        Product.objects.create(maker='Aruba', name='AP-515', picture='models/back-aaaaaaa.webp')          # (a restore, landing after the names were read)
        with mock.patch('inventory.backups._all_named', return_value={''}):
            self.assertEqual(backups.sweep(now=now + 86400 + 1), (0, 0))
        self.assertTrue(made['models/back-aaaaaaa.webp'].exists())

    def test_it_waits_for_a_backup_or_a_restore_under_way(self):
        import threading
        import time
        from inventory import backups
        holding, done = threading.Event(), threading.Event()

        def restore():
            with backups.alone():
                holding.set()
                done.wait(5)
        other = threading.Thread(target=restore)
        other.start()
        holding.wait(5)
        threading.Timer(0.5, done.set).start()
        began = time.time()
        backups.sweep()
        waited = time.time() - began
        other.join(5)
        self.assertGreater(waited, 0.4)
