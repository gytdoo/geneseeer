"""A device's links: where each is said to lead, what address that comes to and how it opens, and who is given them."""
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from inventory import mapfile
from inventory.models import Device, DeviceType, link_to, tidy_links
from .base import Base, cookie


class WhereALinkLeadsTests(Base):
    """What is typed for a link, the address it comes to, and how it is opened."""

    def test_what_is_typed_comes_to_an_address(self):
        ip = '10.1.2.3'
        for typed, opens in (('http', 'http://10.1.2.3'), ('https', 'https://10.1.2.3'),                     # the device's own address
                             (':8080', 'http://10.1.2.3:8080'), (':8443/ui', 'https://10.1.2.3:8443/ui'),      # a port there (https for one ending in 443)
                             (':443', 'https://10.1.2.3:443'), ('/admin', 'http://10.1.2.3/admin'),            # a path there
                             (':8443?x=1', 'https://10.1.2.3:8443?x=1'), (':8443#log', 'https://10.1.2.3:8443#log'), (':4430', 'http://10.1.2.3:4430'),
                             ('printer.example.org:443', 'https://printer.example.org:443'), ('10.0.0.9:8443/ui', 'https://10.0.0.9:8443/ui'),
                             ('printer.example.org', 'http://printer.example.org'),                           # somewhere of its own
                             ('10.0.0.9:9090/ui', 'http://10.0.0.9:9090/ui'),
                             ('https://console.example.org/site?id=4', 'https://console.example.org/site?id=4'),
                             ('HTTP://Old.Example.org', 'HTTP://Old.Example.org')):
            self.assertEqual(link_to(typed, ip), (opens, 'web'), typed)
        self.assertEqual(link_to('http', 'fe80::1')[0], 'http://[fe80::1]')                                  # (an IPv6 address is bracketed)
        self.assertEqual(link_to(':8080', '2001:db8::7')[0], 'http://[2001:db8::7]:8080')

    def test_links_of_other_kinds_open_in_a_program_of_the_computers(self):
        ip = '10.1.2.3'
        for typed, opens in (('ssh', 'ssh://10.1.2.3'), ('telnet', 'telnet://10.1.2.3'), ('smb', 'smb://10.1.2.3'),        # the device's own address
                             ('ssh:2222', 'ssh://10.1.2.3:2222'), ('rdp', 'rdp://10.1.2.3'),                                  # a port there
                             ('ssh://admin@nas.example.org', 'ssh://admin@nas.example.org'), ('smb://files/Shared Docs', 'smb://files/Shared Docs'),
                             ('rtsp://10.0.0.7:554/live', 'rtsp://10.0.0.7:554/live'), ('mailto:it@example.org', 'mailto:it@example.org'),
                             ('tel:+15551234567', 'tel:+15551234567')):
            self.assertEqual(link_to(typed, ip), (opens, 'app'), typed)
        self.assertEqual(link_to('https:8443', ip), ('https://10.1.2.3:8443', 'web'))                         # (a web page at a port, said this way too)
        self.assertEqual(link_to('http:8080', ip), ('http://10.1.2.3:8080', 'web'))

    def test_anything_else_is_kept_as_text_to_copy(self):
        for typed in ('\\\\files\\share', 'ssh admin@10.0.0.5 -p 2222', 'C:\\Tools\\putty.exe', 'steam://run/1', 'file:///srv/share'):
            self.assertEqual(tidy_links([{'at': typed}]), [{'label': '', 'at': typed}], typed)
            self.assertEqual(link_to(typed, '10.1.2.3'), (typed, 'text'), typed)

    def test_a_page_at_the_devices_address_waits_for_an_address(self):
        for typed in ('http', 'https', ':8080', '/admin', 'ssh', 'ssh:2222'):
            self.assertEqual((link_to(typed, None)[0], link_to(typed, '')[0]), ('', ''), typed)
        self.assertEqual(link_to('printer.example.org', None)[0], 'http://printer.example.org')              # (one of its own does not)

    def test_lines_are_tidied_and_empty_ones_dropped(self):
        self.assertEqual(tidy_links([{'label': '  Web   console ', 'at': ' HTTPS '}, {'label': 'nothing typed', 'at': '  '}, 'not a line',
                                     {'at': 'nas.example.org:5001'}, {'at': 'SSH'}]),
                         [{'label': 'Web console', 'at': 'https'}, {'label': '', 'at': 'nas.example.org:5001'}, {'label': '', 'at': 'ssh'}])
        self.assertEqual(len(tidy_links([{'label': 'x' * 90, 'at': 'http'}])[0]['label']), 40)

    def test_a_broken_address_a_script_or_a_password_is_refused(self):
        for typed in ('javascript:alert(1)', 'JavaScript:alert(1)', 'vbscript:x', 'data:text/html,x', 'admin:secret@10.1.2.3', 'https://admin:secret@10.1.2.3/',
                      'ssh://admin:secret@10.1.2.3', ':port', ':99999', ':0', 'ssh:99999', 'http://', '<script>', '"quoted"', 'x' * 201, 'http://[fe80::1',
                      'host\x00x', 'h\x7f', 'host\u00a0x', 'tab\there', 'http:/10.0.0.5', 'https:', 'http:host', 'host:', 'host:abc', 'a..b', '-', '10.0.9',
                      '300.1.1.1', 'https://a b', 'smb://files/<x>'):   # (slips, too)
            with self.assertRaises(ValidationError, msg=typed) as refused:
                tidy_links([{'label': '', 'at': typed}])
            said = str(refused.exception)
            self.assertIn('Leave the password out' if 'secret@' in typed else 'not an address a link can open', said)
            self.assertNotIn('secret', said)                                                                  # (a password is not shown back)
        with self.assertRaisesMessage(ValidationError, f'"{"x" * 60}…" is not an address a link can open. A link is at most 200 characters.'):
            tidy_links([{'at': 'x' * 201}])
        for typed, hint in (('8080', 'begin with a colon'), ('fe80::1', 'goes in brackets')):                  # the two slips there is something to say about
            with self.assertRaisesMessage(ValidationError, hint):
                tidy_links([{'at': typed}])
        self.assertEqual([link_to(line['at'], '')[0] for line in tidy_links([{'at': '[fe80::1]:8443'}, {'at': 'bücher.example'}, {'at': 'nas_01'}])],
                         ['https://[fe80::1]:8443', 'http://bücher.example', 'http://nas_01'])
        with self.assertRaisesMessage(ValidationError, 'at most 6'):
            tidy_links([{'at': f'host{n}.example.org'} for n in range(7)])
        with self.assertRaisesMessage(ValidationError, 'list of lines'):
            tidy_links('http')
        for line in tidy_links([{'at': typed} for typed in ('http', ':8443/ui', '/admin', 'a.example.org', 'https://b.example.org/x')]):
            self.assertEqual(link_to(line['at'], '10.1.2.3')[1], 'web', line)                                    # each of those opens as a web page
        for typed, hint in (('ssh://admin:pw@nas', 'Leave the password out'), ('javascript:alert(1)', 'would run it')):
            with self.assertRaisesMessage(ValidationError, hint):
                tidy_links([{'at': typed}])


class LinkEdgeTests(SimpleTestCase):
    """What a second look at the rules found."""

    def refused(self, typed):
        with self.assertRaises(ValidationError, msg=typed) as refused:
            tidy_links([{'at': typed}])
        return refused.exception.messages[0]

    def test_a_password_is_refused_whatever_else_is_wrong_and_never_said_back(self):
        for typed in ('https://admin:p^ss@10.0.0.5', 'ssh://admin:secret@host:abc', 'ftp://u:secret@h:x', 'sip:admin:secret@pbx.example.org',
                      'sips:a:secret@h', '\\\\admin:secret@server\\share', 'admin:secret@10.1.2.3 x', 'https://admin:secret@host:abc'):
            self.assertEqual(self.refused(typed), 'A link cannot carry a password. Leave the password out.', typed)
        said = self.refused('https://admin:p ss@10.0.0.5')                  # (refused for its space: what stands before the @ is not said back)
        self.assertEqual(said, '"https://…@10.0.0.5" is not an address a link can open.')
        for kept in ('mailto:it@example.org', 'sip:alice@pbx', 'Ask Bob: bob@example.org', 'ssh admin@10.0.0.5 -p 2222'):
            self.assertEqual(tidy_links([{'at': kept}])[0]['at'], kept)

    def test_an_address_with_its_slashes_left_out_is_refused_saying_how_to_type_it(self):
        self.assertEqual(self.refused('ssh:admin@10.0.0.5'), '"ssh:admin@10.0.0.5" is not an address a link can open. Type it as ssh://admin@10.0.0.5.')
        self.assertIn('Type it as smb://admin@files.', self.refused('smb:admin@files'))

    def test_words_of_an_unknown_kind_are_text(self):
        for typed in ('urn:isbn:0-00', 'ms-settings:network:x'):
            self.assertEqual(link_to(tidy_links([{'at': typed}])[0]['at'], '10.1.2.3'), (typed, 'text'))

    def test_a_port_is_in_figures_a_browser_reads_and_an_address_has_a_host(self):
        for typed in ('ssh:٢٢', 'https:٨٤٤٣', 'host:٨٤٤٣', 'ssh://h:٢٢', 'ssh://my nas', 'ssh://', 'mailto:'):
            self.assertIn('is not an address a link can open.', self.refused(typed), typed)
            self.assertNotIn('Type it as', self.refused(typed), typed)
        self.assertEqual(link_to(tidy_links([{'at': 'smb://files/My Share'}])[0]['at'], ''), ('smb://files/My Share', 'app'))      # (a space in its path is the browser's to send)


class DeviceLinkTests(Base):
    """A device goes by its type until it says otherwise."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)
        self.printers = DeviceType.objects.create(name='Printer', web='http')
        self.printer = Device.objects.create(floor=self.floor, type=self.printers, name='PRN-1', x=5, y=5, ip='10.1.2.3')
        self.url = f'/api/devices/{self.printer.id}/'

    def told(self, device=None, edit=''):
        got = self.client.get(f'/api/devices/{(device or self.printer).id}/{edit}').json()
        return got['links'], got['pages']

    def test_a_device_has_what_its_type_says(self):
        self.assertEqual(self.told(), ([{'label': '', 'at': 'http'}], [{'label': '', 'url': 'http://10.1.2.3', 'how': 'web'}]))
        self.assertEqual(self.told(edit='?edit=1'), self.told())                                               # (the form is given the same)
        DeviceType.objects.filter(pk=self.printers.pk).update(web='https')                                     # the type changes: so do its devices
        self.assertEqual(self.told()[1], [{'label': '', 'url': 'https://10.1.2.3', 'how': 'web'}])
        ap = Device.objects.create(floor=self.floor, type=self.ap, name='AP-1', x=6, y=6, ip='10.1.2.4')       # a type that says nothing
        self.assertEqual(self.told(ap), ([], []))
        unknown = Device.objects.create(floor=self.floor, type=self.printers, name='PRN-2', x=7, y=7)          # no address yet: nothing to open
        self.assertEqual(self.told(unknown), ([{'label': '', 'at': 'https'}], []))

    def test_a_device_says_otherwise(self):
        r = self.send('patch', self.url, {'links': [{'label': '', 'at': ':8443/ui'}, {'label': 'Fleet console', 'at': 'https://fleet.example.org/p/1'},
                                                    {'label': 'Shell', 'at': 'ssh'}, {'label': 'Drivers', 'at': '\\\\files\\drivers'}]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['pages'], [{'label': '', 'url': 'https://10.1.2.3:8443/ui', 'how': 'web'}, {'label': 'Fleet console', 'url': 'https://fleet.example.org/p/1', 'how': 'web'},
                                             {'label': 'Shell', 'url': 'ssh://10.1.2.3', 'how': 'app'}, {'label': 'Drivers', 'url': '\\\\files\\drivers', 'how': 'text'}])
        self.send('patch', self.url, {'ip': '10.1.2.99'})                                                       # its address changes: the link at it follows
        self.assertEqual(self.told()[1][0]['url'], 'https://10.1.2.99:8443/ui')
        DeviceType.objects.filter(pk=self.printers.pk).update(web='https')                                     # what the type says no longer matters to it
        self.assertEqual(self.told()[1][0]['url'], 'https://10.1.2.99:8443/ui')

    def test_one_that_serves_no_page_says_so_and_can_take_it_back(self):
        self.send('patch', self.url, {'links': []})
        self.printer.refresh_from_db()
        self.assertEqual((self.printer.links, self.told()), ([], ([], [])))
        self.send('patch', self.url, {'name': 'PRN-1a'})                                                        # (something else saved leaves it so)
        self.assertEqual(self.told(), ([], []))
        self.send('patch', self.url, {'links': [{'label': '', 'at': 'http'}]})                                  # typed as its type has it: it goes by its type again
        self.printer.refresh_from_db()
        self.assertIsNone(self.printer.links)
        DeviceType.objects.filter(pk=self.printers.pk).update(web='https')
        self.assertEqual(self.told()[1], [{'label': '', 'url': 'https://10.1.2.3', 'how': 'web'}])

    def test_what_a_device_was_given_stands_through_every_other_change(self):
        """Only saying its links again can send a device back to going by its type: not a move, not a rename, not
        a change of what its type says."""
        self.send('patch', self.url, {'links': [{'label': '', 'at': 'https'}]})                                 # (its type says http)
        DeviceType.objects.filter(pk=self.printers.pk).update(web='https')                                     # the type comes to say the same...
        self.send('patch', self.url, {'name': 'PRN-1a', 'x': 6, 'y': 6})
        self.send('post', f'/api/floors/{self.floor.id}/changes/', {'devices': {self.printer.id: {'x': 7, 'y': 7}}})
        self.printer.refresh_from_db()
        self.assertEqual(self.printer.links, [{'label': '', 'at': 'https'}])
        DeviceType.objects.filter(pk=self.printers.pk).update(web='http')                                      # ...and then something else again
        self.assertEqual(self.told()[1], [{'label': '', 'url': 'https://10.1.2.3', 'how': 'web'}])
        quiet = Device.objects.create(floor=self.floor, type=self.printers, name='PRN-2', x=8, y=8, ip='10.1.2.4', links=[])       # one that serves none
        for kind in (self.ap, self.printers):                                                                  # (a type that says nothing, and back)
            self.send('patch', f'/api/devices/{quiet.id}/', {'type': kind.pk})
        self.assertEqual(self.told(quiet), ([], []))

    def test_a_new_device_and_a_change_to_nothing_said(self):
        made = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': self.printers.pk, 'name': 'PRN-9', 'x': 9, 'y': 9, 'ip': '10.1.2.9',
                                                   'links': [{'label': 'Queue', 'at': ':631/printers'}]})
        self.assertEqual((made.status_code, made.json()['pages']), (201, [{'label': 'Queue', 'url': 'http://10.1.2.9:631/printers', 'how': 'web'}]))
        usual = self.send('post', '/api/devices/', {'floor': self.floor.id, 'type': self.printers.pk, 'name': 'PRN-10', 'x': 10, 'y': 10, 'links': [{'at': 'http'}]})
        self.assertIsNone(Device.objects.get(pk=usual.json()['id']).links)                                     # made as its type has it: it goes by its type
        self.send('patch', f'/api/devices/{made.json()["id"]}/', {'links': None})                              # "nothing said": by its type again
        self.assertEqual(self.told(Device.objects.get(name='PRN-9'))[0], [{'label': '', 'at': 'http'}])

    def test_a_change_of_type_is_a_change_of_what_it_goes_by(self):
        self.send('patch', self.url, {'type': self.ap.pk})
        self.assertEqual(self.told(), ([], []))
        self.send('patch', self.url, {'type': self.printers.pk, 'links': [{'label': '', 'at': 'http'}]})      # (both at once: judged by the type it now is)
        self.printer.refresh_from_db()
        self.assertIsNone(self.printer.links)

    def test_a_bad_address_saves_nothing_and_says_why(self):
        r = self.send('patch', self.url, {'name': 'Renamed', 'links': [{'label': 'Console', 'at': 'admin:secret@10.1.2.3'}]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['error'], 'A link cannot carry a password. Leave the password out.')
        self.printer.refresh_from_db()
        self.assertEqual((self.printer.name, self.printer.links), ('PRN-1', None))

    def test_the_change_is_noted_as_one_to_its_links(self):
        with self.assertLogs('geneseeer.change', 'INFO') as noted:
            self.send('patch', self.url, {'links': [{'label': '', 'at': ':8080'}]})
        self.assertIn('it changed the device "PRN-1" (links)', noted.output[0])

    def test_only_admins_are_given_them(self):
        """A link is an address, and addresses are for admins: the view-only login and a guest are sent neither
        what is said of a device's pages nor where they are."""
        from inventory import access
        self.send('patch', self.url, {'links': [{'label': 'Console', 'at': 'https://fleet.example.org/p/1'}]})
        self.client.force_login(self.viewer)
        got = self.client.get(self.url).json()
        self.assertEqual((got['name'], got['links'], got['pages'], got['ip']), ('PRN-1', [], [], ''))
        self.assertNotIn('fleet.example.org', self.client.get(f'/api/floors/{self.floor.id}/').content.decode())
        self.show_guests(self.printers)
        type(self.floor.building).objects.update(hidden=False)
        self.client.logout()
        access.set_guest(True)
        self.client.post('/accounts/login/', {'username': '', 'password': ''})
        got = self.client.get(self.url)
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual((got.json()['links'], got.json()['pages']), ([], []))

    def test_the_inventory_list_leads_to_the_page(self):
        self.client.cookies[cookie('editing')] = ''                                                                    # (looking, not editing)
        link = '<a href="{}" target="_blank" rel="noopener noreferrer" title="Open its web page">10.1.2.3</a>'
        listed = lambda: self.client.get('/inventory/?view=list').content.decode()
        self.assertIn(link.format('http://10.1.2.3'), listed())
        # An address leads to its own device and nowhere else: past a page kept somewhere else, to the first that is at it.
        self.send('patch', self.url, {'links': [{'label': 'Fleet', 'at': 'https://fleet.example.org/p/1'}, {'label': 'Panel', 'at': ':8443'}]})
        page = listed()
        self.assertIn(link.format('https://10.1.2.3:8443'), page)
        self.assertNotIn('fleet.example.org', page)
        self.send('patch', self.url, {'links': [{'label': 'Fleet', 'at': 'https://fleet.example.org/p/1'}]})   # none at its address: the address is only text
        self.assertNotIn('Open its web page', listed())
        self.assertIn('10.1.2.3', listed())
        self.client.force_login(self.viewer)
        self.assertNotIn('10.1.2.3', listed())

    def test_they_go_with_a_building_in_its_map_file(self):
        self.send('patch', self.url, {'links': [{'label': 'Console', 'at': ':8443'}]})
        quiet = Device.objects.create(floor=self.floor, type=self.printers, name='PRN-3', x=8, y=8, links=[])
        data = mapfile.dump_building(self.floor.building)
        self.assertEqual({t['name']: t['web'] for t in data['device_types']}['Printer'], 'http')
        Device.objects.all().delete()
        DeviceType.objects.filter(pk=self.printers.pk).delete()
        mapfile.load_building(data, replace=True)
        again = {d.name: d for d in Device.objects.select_related('type')}
        self.assertEqual(again['PRN-1'].type.web, 'http')                                                      # the type came with its answer
        self.assertEqual((again['PRN-1'].links, again['PRN-1'].pages()), ([{'label': 'Console', 'at': ':8443'}], [{'label': 'Console', 'url': 'https://10.1.2.3:8443', 'how': 'web'}]))
        self.assertEqual(again['PRN-3'].links, [])                                                             # none is still none
        self.assertNotEqual(again['PRN-3'].pk, quiet.pk)                                                       # (it is the file's, made afresh)

    def test_a_file_from_before_there_were_links_still_comes_in(self):
        data = mapfile.dump_building(self.floor.building)
        for kind in data['device_types']:
            del kind['web']
        for floor in data['floors']:
            for device in floor['devices']:
                del device['links']
        Device.objects.all().delete()
        DeviceType.objects.filter(pk=self.printers.pk).delete()
        mapfile.load_building(data, replace=True)
        again = Device.objects.select_related('type').get(name='PRN-1')
        self.assertEqual((again.type.web, again.links, again.pages()), ('', None, []))                         # a type the file brought says nothing; nor does its device

    def test_a_file_cannot_bring_in_what_a_form_could_not(self):
        data = mapfile.dump_building(self.floor.building)
        data['floors'][0]['devices'][0]['links'] = [{'label': 'Console', 'at': 'javascript:alert(1)'}]
        with self.assertRaisesMessage(ValueError, 'not an address a link can open'):
            mapfile.load_building(data, replace=True)
        self.assertTrue(Device.objects.filter(pk=self.printer.pk).exists())                                    # refused whole: the building is as it was
        data['floors'][0]['devices'][0]['links'] = None
        next(kind for kind in data['device_types'] if kind['name'] == 'Printer')['web'] = 'gopher'
        Device.objects.all().delete()
        DeviceType.objects.filter(pk=self.printers.pk).delete()
        mapfile.load_building(data, replace=True)
        self.assertEqual(DeviceType.objects.get(name='Printer').web, '')                                       # (an answer that is none of the three is no answer)


class TypeSettingTests(Base):
    """Settings → Device types: where a type's devices serve their page."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.it)

    def test_a_type_is_given_its_link_in_settings(self):
        page = self.client.get('/settings/types/').content.decode()
        self.assertIn(f'<select name="type{self.ap.pk}-web" aria-label="Link of {self.ap.name}">', page)
        r = self.client.post('/settings/types/', {f'type{self.ap.pk}-web': 'https', 'new-name': 'Recorder', 'new-web': 'http'}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.ap.refresh_from_db()
        self.assertEqual((self.ap.web, DeviceType.objects.get(name='Recorder').web), ('https', 'http'))
        r = self.client.post('/settings/types/', {f'type{self.ap.pk}-web': 'gopher'}, follow=True)             # only what is offered
        self.ap.refresh_from_db()
        self.assertEqual(self.ap.web, 'https')
        self.client.cookies[cookie('editing')] = ''
        order = lambda sort: [name for _, name in sorted((page.index(f'<b>{name}</b>'), name) for page in [self.client.get(f'/settings/types/{sort}').content.decode()]
                                                         for name in ('Access Point', 'Recorder', 'Switch'))]
        self.assertEqual(order(''), ['Access Point', 'Recorder', 'Switch'])                                    # by name
        self.assertEqual(order('?sort=web'), ['Recorder', 'Access Point', 'Switch'])                           # those that serve a page first: http, then https, then none
        self.assertEqual(order('?sort=-web'), ['Switch', 'Access Point', 'Recorder'])

    def test_a_new_copy_knows_which_of_its_usual_types_serve_a_page(self):
        DeviceType.objects.all().delete()
        DeviceType.add_usual()
        web = dict(DeviceType.objects.values_list('name', 'web'))
        self.assertEqual({name for name, at in web.items() if at}, {'Access Point', 'Printer', 'Switch', 'Router / Firewall', 'UPS', 'Camera', 'Recorder (NVR)'})
        self.assertEqual(set(DeviceType.USUAL_WEB) - {name for name, *_ in DeviceType.USUAL}, set())           # (each is one of the usual types)
        self.assertEqual(set(web.values()), {'', 'http'})
