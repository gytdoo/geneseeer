"""People as contacts (inventory/contacts.py): exported as a vCard and as Google's and Outlook's CSV, holding what the
login is shown; and contact lists imported, from those, from People's own export and from other CSVs: read robustly
and within bounds, previewed (who is added, updated and skipped, and why) and changed only once confirmed, as far
as the login may change People. And what goes out comes back in changing nothing."""
import base64
import codecs
import csv
import io
import os
import re
import time
import unicodedata
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from config import hosting
from inventory import access, contacts, exports, people, security
from inventory.models import Account, Building, Floor, Person, Role, Room
from .base import PeopleBase, cookie, picture
from .test_people_and_inventory import pdf_text


def png(size=(600, 400), color=(200, 40, 40)):
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, 'PNG')
    return out.getvalue()


def vcard(*cards, version='3.0'):
    """A vCard file of these cards, each given as its lines between BEGIN and END."""
    return ''.join(f'BEGIN:VCARD\r\nVERSION:{version}\r\n' + ''.join(line + '\r\n' for line in lines) + 'END:VCARD\r\n' for lines in cards)


def rows_of(text, header):
    """A CSV file's rows as {column: value}, checked to have exactly this header."""
    found = list(csv.reader(io.StringIO(text.lstrip(contacts.MARK))))
    assert found[0] == header, found[0]
    return [dict(zip(header, row)) for row in found[1:]]


class ContactsBase(PeopleBase):
    """Big Bob (5th grade, in the lab, with a number) and Garner, as PeopleBase has them; another building, hidden,
    with a room of its own, which Vera Stone is based in."""

    def setUp(self):
        super().setUp()
        Person.objects.filter(pk=self.bob.pk).update(phone='+1 309-555-0142')
        self.vault = Room.objects.create(floor=Floor.objects.create(building=Building.objects.create(name='Annex', hidden=True)), number='9', name='Vault',
                                         points=[[0, 0], [10, 0], [10, 10], [0, 10]])
        self.vera = Person.objects.create(first_name='Vera', last_name='Stone', role='Bursar')
        self.vera.rooms.add(self.vault)

    def exported(self, kind, query=''):
        response = self.client.get(f'/people/?export={kind}{query}')
        self.assertEqual(response.status_code, 200)
        return b''.join(response.streaming_content if response.streaming else [response.content]).decode('utf-8')

    def preview(self, data, name='contacts.vcf'):
        """A file chosen in the Add menu: what the People page then says, or the preview it leads to."""
        upload = SimpleUploadedFile(name, data if isinstance(data, bytes) else data.encode())
        return self.client.post('/people/import/', {'file': upload}, follow=True)

    def said(self, page):
        return ' '.join(str(m) for m in page.context['messages'])

    def in_file(self, page):
        """What a preview weighed, in the file's order (it lists those it would add first, then those it would update)."""
        return sorted(page.context['rows'], key=lambda w: w.contact.n)

    def outcomes(self, page):
        return [(w.contact.name, w.kind) for w in self.in_file(page)]

    def confirm(self, page, take=None, more=None):
        """The preview's form sent as its page draws it: Import (or Show more, more: how many to draw), with the boxes of
        the contacts it drew as they stand (each ticked that is offered and not left out, unless take says which).
        The page it then leads to; what it said, for Import."""
        take = [w.contact.n for w in page.context['rows'] if w.ticked] if take is None else take
        sent = {'file': page.context['token'], 'seen': page.context['seen'], 'drawn': page.context['drawn'], 'take': take, **({'more': more} if more else {})}
        done = self.client.post('/people/import/', sent, follow=True)
        return done if more else self.said(done)

    def everyone(self):
        """People as they stand, in full: what an import must leave as it was when it has nothing new."""
        return [(p.first_name, p.last_name, p.role, p.email, p.phone, p.notes, p.photo.name, sorted(p.rooms.values_list('pk', flat=True)))
                for p in Person.objects.order_by('pk')]


class ExportTests(ContactsBase):
    def test_a_vcard_for_everyone_listed_as_an_address_book_reads_it(self):
        hosting.save({'site_name': 'Port Halden Schools'})
        Person.objects.filter(pk=self.garner.pk).update(first_name='Ann, the second', last_name='Garner; Jr.', role='Art\\Music')
        text = self.exported('vcf')
        self.assertEqual(text.count('BEGIN:VCARD\r\n'), 3)
        self.assertEqual(text.count('END:VCARD\r\n'), 3)
        self.assertNotIn('\n', text.replace('\r\n', ''))                  # (every line ends CRLF)
        bob = text[:text.index('END:VCARD')]
        for line in ('VERSION:3.0', 'N:Bob;Big;;;', 'FN:Big Bob', 'ORG:Port Halden Schools;Northgate', 'TITLE:5th grade', 'EMAIL;TYPE=INTERNET,WORK:bbob@school.example',
                     'TEL;TYPE=WORK,VOICE:+1 309-555-0142', 'X-GENESEEER-ROOM:22 – Lab (Northgate)'):
            self.assertIn(line + '\r\n', bob)
        vera = text[text.index('FN:Vera Stone'):]
        for line in ('ORG:Port Halden Schools;Annex', 'X-GENESEEER-ROOM:9 – Vault (Annex)'):           # (their building, as company and department, and their rooms)
            self.assertIn(line + '\r\n', vera)
        self.assertIn('N:Garner\\; Jr.;Ann\\, the second;;;', text)        # (what would end a part, or part a list, escaped)
        self.assertIn('TITLE:Art\\\\Music', text)
        self.assertNotIn('PHOTO', text)
        self.assertIn('filename="people-', self.client.get('/people/?export=vcf')['Content-Disposition'])
        self.assertTrue(self.client.get('/people/?export=vcf')['Content-Type'].startswith('text/vcard'))

    def test_long_lines_are_folded_without_cutting_a_letter(self):
        Person.objects.filter(pk=self.bob.pk).update(role='Directrice adjointe des études, ' * 3)
        text = self.exported('vcf')
        for line in text.split('\r\n'):
            self.assertLessEqual(len(line.encode()), 75, line)
        self.assertIn('TITLE:' + 'Directrice adjointe des études\\, ' * 3 + '\r\n', text.replace('\r\n ', ''))

    def test_photos_go_with_the_vcard_only_when_asked_for(self):
        self.client.post('/people/', {f'p{self.bob.pk}-photo': picture()})
        self.assertNotIn('PHOTO', self.exported('vcf'))
        text = self.exported('vcf', '&photos=1').replace('\r\n ', '')
        line = next(line for line in text.split('\r\n') if line.startswith('PHOTO'))
        self.assertTrue(line.startswith('PHOTO;ENCODING=b;TYPE=JPEG:'))
        jpeg = base64.b64decode(line.split(':', 1)[1])
        with Image.open(io.BytesIO(jpeg)) as seen:
            self.assertEqual(seen.format, 'JPEG')
            self.assertLessEqual(max(seen.size), contacts.PHOTO_SIZE)

    def test_google_and_outlook_get_their_own_columns(self):
        hosting.save({'site_name': 'Port Halden Schools'})
        google = rows_of(self.exported('google'), contacts.GOOGLE)            # (rooms in the list's order: by building, then floor)
        bob = next(row for row in google if row['Last Name'] == 'Bob')
        self.assertEqual({key: value for key, value in bob.items() if value}, {
            'First Name': 'Big', 'Last Name': 'Bob', 'E-mail 1 - Label': 'Work', 'E-mail 1 - Value': 'bbob@school.example', 'Phone 1 - Label': 'Work',
            'Phone 1 - Value': '+1 309-555-0142', 'Organization Name': 'Port Halden Schools', 'Organization Title': '5th grade', 'Organization Department': 'Northgate',
            'Custom Field 1 - Label': 'Room', 'Custom Field 1 - Value': '22 – Lab (Northgate)'})
        self.assertEqual(len(contacts.GOOGLE), 36)
        outlook = rows_of(self.exported('outlook'), contacts.OUTLOOK)
        bob = next(row for row in outlook if row['Last Name'] == 'Bob')
        self.assertEqual({key: value for key, value in bob.items() if value}, {
            'First Name': 'Big', 'Last Name': 'Bob', 'Company': 'Port Halden Schools', 'Department': 'Northgate', 'Job Title': '5th grade', 'Business Phone': '+1 309-555-0142',
            'E-mail Address': 'bbob@school.example', 'E-mail Type': 'SMTP', 'E-mail Display Name': 'Big Bob', 'Office Location': '22 – Lab (Northgate)'})
        self.assertEqual(next(row for row in outlook if row['Last Name'] == 'Stone')['Department'], 'Annex')
        self.assertEqual(len(contacts.OUTLOOK), 92)
        self.assertTrue(self.exported('outlook').startswith(contacts.MARK))           # (the mark that says the file is UTF-8)
        self.assertTrue(all(self.client.get(f'/people/?export={kind}').streaming for kind in ('vcf', 'google', 'outlook')))         # (written as they are sent)
        self.assertIn('filename="people-google-', self.client.get('/people/?export=google')['Content-Disposition'])

    def test_what_a_spreadsheet_could_run_is_marked_as_text_but_a_phone_number(self):
        Person.objects.filter(pk=self.bob.pk).update(role='=HYPERLINK("http://x.example","y")', first_name='@risk')
        Person.objects.filter(pk=self.garner.pk).update(role='\tcmd', phone='+cmd|\' /C calc\'!A0')
        for kind, header, role, phone in (('google', contacts.GOOGLE, 'Organization Title', 'Phone 1 - Value'), ('outlook', contacts.OUTLOOK, 'Job Title', 'Business Phone')):
            rows = {row['Last Name']: row for row in rows_of(self.exported(kind), header)}
            self.assertEqual(rows['Bob'][role], '\'=HYPERLINK("http://x.example","y")')
            self.assertEqual(rows['Bob']['First Name'], "'@risk")
            self.assertEqual(rows['Bob'][phone], '+1 309-555-0142')            # (digits and dialing signs: nothing to run)
            self.assertEqual(rows['Garner'][role], "'\tcmd")
            self.assertEqual(rows['Garner'][phone], '\'+cmd|\' /C calc\'!A0')
        self.assertIn("'+1 309-555-0142", self.exported('csv'))                # (the People list's own CSV marks every one)

    def test_an_export_holds_what_the_login_is_shown(self):
        self.client.force_login(self.viewer)              # (not shown hidden buildings: not the Annex)
        text = self.exported('vcf')
        self.assertIn('EMAIL;TYPE=INTERNET,WORK:bbob@school.example', text)
        self.assertIn('X-GENESEEER-ROOM:22 – Lab (Northgate)', text)
        self.assertNotIn('Vault', text)
        self.assertNotIn('Annex', text)
        self.staff_may(people_email=False, people_phone=False)
        for kind in ('vcf', 'google', 'outlook'):
            text = self.exported(kind)
            self.assertNotIn('bbob@', text, kind)
            self.assertNotIn('555-0142', text, kind)
        self.staff_may(exports=False)
        self.assertTrue(self.client.get('/people/?export=vcf')['Content-Type'].startswith('text/html'))         # (no export: the page itself)
        self.assertNotContains(self.client.get('/people/'), 'asvcard')

    def test_an_export_follows_the_list_and_is_noted(self):
        with self.assertLogs(security.log, 'INFO') as logged:
            text = self.exported('vcf', '&q=garner')
        self.assertEqual(text.count('BEGIN:VCARD'), 1)
        self.assertIn('FN:Garner', text)
        self.assertIn('it exported "People matching "garner"" as vCard (1 rows)', '\n'.join(logged.output))
        with self.assertLogs(security.log, 'INFO') as logged:
            self.exported('vcf', '&photos=1')
        self.assertIn('as vCard with photos', '\n'.join(logged.output))

    def test_the_export_menu_offers_them(self):
        page = self.client.get('/people/?q=bob').content.decode()
        for seen in ('<form method="get" id="asvcard" hidden></form>', '<input type="hidden" name="q" value="bob" form="asvcard">', '<input type="hidden" name="export" value="vcf" form="asvcard">',
                     'name="photos" value="1" form="asvcard"> Include photos', 'href="?q=bob&amp;export=google"', 'href="?q=bob&amp;export=outlook"'):
            self.assertIn(seen, page)
        self.assertNotIn('asvcard', self.client.get('/inventory/?view=list').content.decode())          # (People's alone)


class ReadingTests(ContactsBase):
    """Contact lists as other programs write them, with what they do that the standards do not say."""

    def read(self, data):
        """A file read as an import reads it; its photos kept in self.photos."""
        self.photos = io.BytesIO()
        return contacts.read(io.BytesIO(data if isinstance(data, bytes) else data.encode()), self.photos)

    def photo(self, contact):
        at, size = contact.photo
        return self.photos.getvalue()[at:at + size]

    def test_vcard_3_as_apple_and_google_write_it(self):
        found = self.read(vcard(
            ['N:Lee;Ann;;;', 'FN:Ann Lee', 'ORG:Port Halden;Northgate', 'TITLE:Principal', 'item1.EMAIL;type=INTERNET;type=HOME;type=pref:ann@home.example',
             'item2.EMAIL;type=INTERNET;type=WORK:alee@school.example', 'item1.X-ABLabel:_$!<Home>!$_', 'TEL;type=CELL;type=VOICE;type=pref:(309) 555-0100',
             'TEL;type=WORK;type=VOICE:(309) 555-0111', 'TEL;type=WORK;type=FAX:(309) 555-0199', 'PHOTO;VALUE=uri:https://lh3.googleusercontent.com/a/photo.jpg'],
            ['N:O\'Neil\\, Jr.;Sam;;Dr.;', 'FN:Dr. Sam O\'Neil\\, Jr.', 'NOTE:Line one\\nline two', 'TITLE:Custodian\\; nights',
             'EMAIL;TYPE="internet,work":', ' soneil@school.example']))
        ann, sam = found.contacts
        self.assertEqual(found.kind, 'vCard')
        self.assertEqual((ann.first, ann.last, ann.role, ann.email, ann.phone, ann.photo), ('Ann', 'Lee', 'Principal', 'alee@school.example', '(309) 555-0111', None))
        self.assertEqual((sam.first, sam.last, sam.role, sam.email), ('Sam', "O'Neil, Jr.", 'Custodian; nights', 'soneil@school.example'))
        self.assertEqual(found.said, ['A photo given as a web address is left out: it is never fetched.'])

    def test_vcard_2_1_with_quoted_printable_and_bare_types(self):
        photo = base64.b64encode(png()).decode()
        data = ('BEGIN:VCARD\r\nVERSION:2.1\r\nN;CHARSET=ISO-8859-1;ENCODING=QUOTED-PRINTABLE:M=FCller;J=F6rg\r\n'
                'FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:J=C3=B6rg M=C3=BCller\r\n'
                'TITLE;ENCODING=QUOTED-PRINTABLE:Head of =\r\nScience\r\n'
                'TEL;WORK;VOICE:555-0123\r\nTEL;HOME:555-0999\r\nEMAIL;PREF;INTERNET:jmuller@school.example\r\n'
                'PHOTO;JPEG;ENCODING=BASE64:\r\n' + ''.join(f'  {photo[at:at + 70]}\r\n' for at in range(0, len(photo), 70)) + '\r\n'
                'AGENT:\r\nBEGIN:VCARD\r\nVERSION:2.1\r\nN:Assistant;An\r\nEND:VCARD\r\n'
                'END:VCARD\r\n').encode('latin-1')
        (joerg,) = self.read(data).contacts
        self.assertEqual((joerg.first, joerg.last, joerg.role, joerg.phone, joerg.email), ('Jörg', 'Müller', 'Head of Science', '555-0123', 'jmuller@school.example'))
        self.assertEqual(self.photo(joerg), png())

    def test_vcard_4_with_data_addresses_and_tel_addresses(self):
        photo = base64.b64encode(png()).decode()
        (kim,) = self.read(vcard(['FN:Kim Park', 'N:Park;Kim;;;', 'TEL;VALUE=uri;TYPE="work,voice";PREF=1:tel:+1-309-555-0101;ext=42',
                                  'EMAIL;TYPE=work:kpark@school.example', f'PHOTO:data:image/png;base64,{photo}'], version='4.0')).contacts
        self.assertEqual((kim.first, kim.last, kim.phone, kim.email, self.photo(kim)), ('Kim', 'Park', '+1-309-555-0101 ext. 42', 'kpark@school.example', png()))

    def test_a_card_with_only_a_formatted_name_or_only_one_name(self):
        found = self.read(vcard(['FN:Mary Ann Stone'], ['N:;Cher;;;', 'FN:Cher'], ['ORG:Acme Supply'])).contacts
        self.assertEqual([(c.first, c.last) for c in found], [('Mary', 'Ann Stone'), ('', 'Cher'), ('', '')])

    def test_text_however_it_is_written(self):
        card = vcard(['N:Ruiz;José;;;', 'TITLE:Señor €uro'])
        for raw in (card.encode(), codecs.BOM_UTF8 + card.encode(), card.encode('utf-16'), card.encode('utf-16-le'), card.encode('utf-16-be'),
                    card.encode('cp1252'), card.replace('\r\n', '\n').encode(), card.replace('\r\n', '\r').encode()):
            (jose,) = self.read(raw).contacts
            self.assertEqual((jose.first, jose.last, jose.role), ('José', 'Ruiz', 'Señor €uro'), raw[:12])

    def test_google_csv_with_labels_and_several_values_in_a_cell(self):
        header = contacts.GOOGLE + ['E-mail 2 - Label', 'E-mail 2 - Value']
        row = dict.fromkeys(header, '')
        row.update({'First Name': 'Ann', 'Last Name': 'Lee', 'Organization Title': 'Principal', 'E-mail 1 - Label': '* Home', 'E-mail 1 - Value': 'ann@home.example',
                    'E-mail 2 - Label': 'Work', 'E-mail 2 - Value': 'alee@school.example', 'Phone 1 - Label': 'Mobile', 'Phone 1 - Value': '555-0100 ::: 555-0101',
                    'Custom Field 1 - Label': 'Room', 'Custom Field 1 - Value': '22 – Lab (Northgate)', 'Notes': 'Two\nlines'})
        out = io.StringIO()
        csv.writer(out).writerows([header, [row[name] for name in header]])
        found = self.read(out.getvalue())
        (ann,) = found.contacts
        self.assertEqual(found.kind, 'Google CSV')
        self.assertEqual((ann.first, ann.last, ann.role, ann.email, ann.phone, ann.rooms), ('Ann', 'Lee', 'Principal', 'alee@school.example', '555-0100', ['22 – Lab (Northgate)']))

    def test_outlook_csv_as_its_sample_lays_it_out(self):
        row = dict.fromkeys(contacts.OUTLOOK, '')
        row.update({'Title': 'Dr.', 'First Name': 'Anita', 'Last Name': 'Jorgensen', 'Job Title': 'Librarian', 'Mobile Phone': '555-555-9999', 'Business Phone': '555-555-1212',
                    "Assistant's Phone": '555-555-0000', 'E-mail Address': 'Anita@contoso.example', 'E-mail Display Name': 'Anita Jorgensen (Anita@contoso.example)',
                    'Office Location': '22 – Lab (Northgate)', 'Location': 'Redmond'})
        out = io.StringIO()
        csv.writer(out, lineterminator='\r\n').writerows([contacts.OUTLOOK, [row[name] for name in contacts.OUTLOOK]])
        found = self.read(out.getvalue().encode('cp1252'))
        (anita,) = found.contacts
        self.assertEqual(found.kind, 'Outlook CSV')
        self.assertEqual((anita.first, anita.last, anita.role, anita.email, anita.phone, anita.rooms),
                         ('Anita', 'Jorgensen', 'Librarian', 'Anita@contoso.example', '555-555-1212', ['22 – Lab (Northgate)']))

    def test_other_csvs_by_the_names_of_their_columns(self):
        (jan,) = self.read('First Name;Last Name;E-mail Address;Mobile\r\nJan;de Vries;jan@school.example;06 1234 5678\r\n').contacts      # (semicolons: a decimal comma)
        self.assertEqual((jan.first, jan.last, jan.email, jan.phone), ('Jan', 'de Vries', 'jan@school.example', '06 1234 5678'))
        (pat,) = self.read('Name\tTitle\tEmail\tPhone\r\nPat Kim\tNurse\tpkim@school.example\text. 210\r\n').contacts
        self.assertEqual((pat.first, pat.last, pat.role, pat.email, pat.phone), ('Pat', 'Kim', 'Nurse', 'pkim@school.example', 'ext. 210'))
        found = self.read('"Name","Title","Email","Phone","Building","Room","Equipment","First name","Last name"\r\n'
                          '"Mary Ann Lee, Jr.",\'=SUM(1),,\'+1 555 0100,Northgate,"22 – Lab, 23",Laptop,Mary Ann,"Lee, Jr."\r\n')
        self.assertEqual(found.kind, 'People export')
        (ann,) = found.contacts            # (her names as their own columns have them: the whole name does not say where the first ends)
        self.assertEqual((ann.first, ann.last, ann.role, ann.phone, ann.rooms, ann.buildings), ('Mary Ann', 'Lee, Jr.', '=SUM(1)', '+1 555 0100', ['22 – Lab, 23'], ['Northgate']))

    def test_one_name_column_written_last_first_is_read_so(self):
        found = self.read('Name,Email\r\n"Stone, John",jstone@school.example\r\n"Garcia Lopez, Maria Jose",\r\n"Garner, Jr.",\r\n"Lee, Ann, PhD",\r\nPat Kim,\r\n"de Vries,  Jan ",\r\n",Nobody",\r\n')
        self.assertEqual([(c.first, c.last) for c in found.contacts],
                         [('John', 'Stone'), ('Maria Jose', 'Garcia Lopez'), ('Garner,', 'Jr.'), ('Lee,', 'Ann, PhD'), ('Pat', 'Kim'), ('Jan', 'de Vries'), ('', ',Nobody')])
        page = self.preview('Full Name,Job Title\r\n"Bob, Big",Principal\r\n"Stone, Vera",\r\n', 'staff.csv')          # (and so found among those here)
        self.assertEqual([(w.contact.name, w.kind, w.how) for w in self.in_file(page)], [('Big Bob', 'update', 'name'), ('Vera Stone', 'skip', 'name')])

    def test_a_spreadsheets_own_first_line_saying_what_parts_its_cells_is_passed_over(self):
        for sep in (',', ';', '\t'):
            (ann,) = self.read(f'sep={sep}\r\nFirst Name{sep}Last Name{sep}Email\r\nAnn{sep}Lee{sep}alee@school.example\r\n').contacts
            self.assertEqual((ann.first, ann.last, ann.email), ('Ann', 'Lee', 'alee@school.example'))

    def test_the_address_a_card_prefers_comes_before_one_it_only_calls_internet(self):
        (jurgen,) = self.read(vcard(['N:Muller;Jurgen;;;', 'EMAIL;INTERNET:second@school.example', 'EMAIL;PREF;INTERNET:first@school.example'], version='2.1')).contacts
        self.assertEqual(jurgen.emails, ['first@school.example', 'second@school.example'])
        (ann,) = self.read(vcard(['N:Lee;Ann;;;', 'EMAIL;TYPE=INTERNET,HOME:home@school.example', 'EMAIL;TYPE=INTERNET:plain@school.example', 'EMAIL;TYPE=INTERNET,WORK:work@school.example'])).contacts
        self.assertEqual(ann.emails, ['work@school.example', 'plain@school.example', 'home@school.example'])

    def test_a_job_title_is_read_from_title_role_or_job_title_alike(self):
        for column in ('Title', 'Role', 'Job Title', 'Job title'):
            (pat,) = self.read(f'Name,{column}\r\nPat Kim,Nurse\r\n').contacts
            self.assertEqual(pat.role, 'Nurse', column)
        (pat,) = self.read('First Name,Last Name,Title,Job Title,E-mail Address\r\nPat,Kim,Dr.,Nurse,pkim@school.example\r\n').contacts
        self.assertEqual(pat.role, 'Nurse')                    # (Outlook's Title is the Dr. before a name, beside its Job Title)
        self.assertEqual(self.client.get('/people/?export=csv').content.decode().lstrip('\ufeff').splitlines()[0].split(',')[:2], ['Name', 'Title'])       # (as People's own export calls it)

    def test_what_cannot_be_read_is_refused_with_a_word_on_what_to_send(self):
        xlsx = self.client.get('/people/?export=xlsx').content
        pdf = self.client.get('/people/?export=pdf').content
        for raw, said in ((xlsx, 'Excel workbook'), (b'PK\x03\x04' + b'\x00' * 40, 'zip file'), (pdf, 'PDF'), (png(), 'not text'),
                          (b'<?xml version="1.0"?><vcards xmlns="urn:ietf:params:xml:ns:vcard-4.0"><vcard/></vcards>', 'XML'),
                          (codecs.BOM_UTF8 + b'<html><body>x</body></html>', 'XML or a web page'), (b'', 'empty'), (b'  \r\n', 'empty'),
                          (b'Id,Amount\r\n1,2\r\n', 'names no column of names'), (b'First Name,Last Name\r\n', 'no contacts'),
                          (b'BEGIN:VCARD\r\nVERSION:3.0\r\n', 'no contacts'), (b'\x1f\x8b\x08\x00', 'compressed'), (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 8, 'Excel workbook'),
                          (b'Name,Notes\r\nAnn,"' + b'x' * 140_000 + b'"\r\n', 'cannot be read as CSV')):
            with self.assertRaisesMessage(ValueError, said):
                self.read(raw)

    def test_bounds(self):
        with mock.patch.object(contacts, 'MOST_CONTACTS', 2):
            self.assertEqual(len(self.read(vcard(['FN:A'], ['FN:B'])).contacts), 2)
            with self.assertRaisesMessage(ValueError, 'more than 2 contacts'):
                self.read(vcard(['FN:A'], ['FN:B'], ['FN:C']))
            with self.assertRaisesMessage(ValueError, 'more than 2 contacts'):
                self.read('Name\r\nA\r\nB\r\nC\r\n')
        with mock.patch.object(contacts, 'MOST_BYTES', 100):
            self.assertIn('larger than', self.said(self.preview(vcard(['FN:A' * 60]))))
        with mock.patch.object(contacts, 'MOST_PHOTO', 100):
            (one,) = self.read(vcard(['FN:Big Photo', 'PHOTO;ENCODING=b;TYPE=PNG:' + base64.b64encode(png()).decode()])).contacts
            self.assertEqual((one.photo, one.notes), (None, [f'Photo left out: it is larger than {100 * 3 // 4 // 1024 ** 2} MB.']))
        (one,) = self.read(vcard(['FN:Bad Photo', 'PHOTO;ENCODING=b;TYPE=JPEG:not*base64!'])).contacts
        self.assertEqual((one.photo, one.notes), (None, ['Photo left out: it could not be read.']))


class PreviewTests(ContactsBase):
    def test_choosing_a_file_shows_who_is_added_updated_and_skipped_and_changes_nothing(self):
        before = self.everyone()
        page = self.preview(vcard(['N:Bob;Big;;;', 'TITLE:Principal', 'EMAIL:bbob@school.example'],            # Bob, found by his address: a new role
                                  ['N:Garner;;;;', 'TEL:555-0177'],                                                # Garner, found by his name: a number
                                  ['N:Lee;Ann;;;', 'EMAIL:alee@school.example'],                                    # nobody here: added
                                  ['N:Bob;Big;;;', 'EMAIL:BBOB@school.example'],                                    # Bob again
                                  ['ORG:Acme Supply'],                                                             # no name
                                  ['N:Garner;;;;']))                                                               # Garner again
        self.assertEqual(page.status_code, 200)
        self.assertTemplateUsed(page, 'inventory/people_import.html')
        self.assertEqual(self.outcomes(page), [('Big Bob', 'update'), ('Garner', 'update'), ('Ann Lee', 'add'), ('Big Bob', 'skip'), ('', 'skip'), ('Garner', 'skip')])
        rows = self.in_file(page)
        self.assertEqual((rows[0].how, rows[0].changes), ('address', [('Title', '5th grade', 'Principal')]))
        self.assertEqual((rows[1].how, rows[1].changes), ('name', [('Phone', '', '555-0177')]))
        self.assertEqual([w.why for w in rows[3:]], [contacts.TWICE, 'No name.', contacts.TWICE])
        for seen in ('1 to add', '2 to update', '3 skipped', 'Title: 5th grade → Principal', 'Listed twice in the file', 'name="take" value="3" checked', 'name="take" value="4" disabled'):
            self.assertContains(page, seen)
        drawn = page.content.decode()
        self.assertLess(drawn.index('value="3" checked'), drawn.index('value="1" checked'))          # (those it would add first, then those it would update)
        self.assertLess(drawn.index('value="2" checked'), drawn.index('value="4" disabled'))
        self.assertEqual(self.everyone(), before)

    def test_found_by_name_two_people_share_is_asked_about(self):
        Person.objects.create(first_name='Big', last_name='Bob', role='Coach')
        page = self.preview(vcard(['FN:Big Bob', 'TEL:555-0100'], ['FN:Big Bob', 'TITLE:coach', 'TEL:555-0101']))
        self.assertEqual(self.outcomes(page), [('Big Bob', 'skip'), ('Big Bob', 'update')])
        self.assertIn('2 people are called Big Bob (5th grade, Coach)', self.in_file(page)[0].why)
        self.assertEqual(Person.objects.get(pk=self.in_file(page)[1].person).role, 'Coach')
        Person.objects.create(first_name='Big', last_name='Bob')          # (one with no job title is said to have none, in People's word for it)
        self.assertIn('3 people are called Big Bob (5th grade, Coach, no title)', self.in_file(self.preview(vcard(['FN:Big Bob', 'TEL:555-0100'])))[0].why)

    def test_two_of_one_name_are_two_people_where_role_or_number_tell_them_apart(self):
        page = self.preview('First Name,Last Name,Job Title,Phone\r\nChris,Twin,Custodian,555-0001\r\nChris,Twin,Nurse,555-0002\r\nChris,Twin,nurse,\r\n'
                            'Chris,Twin,Coach,555-0001\r\nPat,Plain,,\r\nPat,Plain,,\r\nPat,Plain,Aide,\r\n', 'staff.csv')
        rows = self.in_file(page)
        self.assertEqual([(w.contact.name, w.contact.role, w.kind, w.why) for w in rows],
                         [('Chris Twin', 'Custodian', 'add', ''), ('Chris Twin', 'Nurse', 'add', ''), ('Chris Twin', 'nurse', 'skip', contacts.TWICE),          # (the nurse again)
                          ('Chris Twin', 'Coach', 'skip', contacts.TWICE),          # (the custodian's number: the same person, whatever they are called there)
                          ('Pat Plain', '', 'add', ''), ('Pat Plain', '', 'skip', contacts.TWICE), ('Pat Plain', 'Aide', 'skip', contacts.TWICE)])      # (nothing tells these apart)
        self.confirm(page)
        self.assertEqual(sorted(Person.objects.filter(last_name='Twin').values_list('role', 'phone')), [('Custodian', '555-0001'), ('Nurse', '555-0002')])
        again = self.preview('First Name,Last Name,Job Title,Phone\r\nChris,Twin,Custodian,555-0001\r\nChris,Twin,Nurse,555-0002\r\n', 'staff.csv')
        self.assertEqual([(w.kind, w.why) for w in self.in_file(again)], [('skip', 'Nothing new.')] * 2)          # (each found again, by their role)

    def test_nothing_new_is_skipped_and_nothing_the_file_leaves_empty_is_emptied(self):
        page = self.preview(vcard(['N:Bob;Big;;;'], ['N:Garner;;;;', 'TITLE:']))
        self.assertEqual(self.outcomes(page), [('Big Bob', 'skip'), ('Garner', 'skip')])
        self.assertEqual({w.why for w in self.in_file(page)}, {'Nothing new.'})

    def test_with_edit_off_only_the_new_are_offered(self):
        del self.client.cookies[cookie('editing')]
        page = self.preview(vcard(['N:Bob;Big;;;', 'TITLE:Principal'], ['N:Lee;Ann;;;']))
        self.assertEqual([(w.kind, w.offered) for w in self.in_file(page)], [('update', False), ('add', True)])
        self.assertContains(page, 'Turn on Edit</button> to update them too')
        self.assertIn('Added Ann Lee.', self.confirm(page, take=[1, 2]))         # (Bob, sent anyway, is left as he is)
        self.assertEqual(Person.objects.get(pk=self.bob.pk).role, '5th grade')

    def test_a_file_that_cannot_be_read_says_why_on_people(self):
        page = self.preview(b'PK\x03\x04junk', 'people.xlsx')
        self.assertTemplateUsed(page, 'inventory/people.html')
        self.assertContains(page, '<strong>Not saved.</strong> This is a zip file, such as an Excel workbook.')
        self.assertNotContains(page, 'Not imported.')          # (said once: the page's own word for a refusal is enough)

    def test_the_preview_is_this_logins_and_ends_with_its_import(self):
        page = self.preview(vcard(['N:Lee;Ann;;;']))
        token = page.context['token']
        self.assertEqual(self.client.get(f'/people/import/?file={token}').status_code, 200)        # (drawn again, as Edit is switched)
        _, clerk = self.role('Clerk', people='edit', hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        for asked in (f'/people/import/?file={token}', '/people/import/?file=../../secret_key'):
            answer = self.client.get(asked, follow=True)
            self.assertIn('This import is already done, or no longer open', self.said(answer), asked)
            self.assertNotContains(answer, 'Not saved.')          # (nothing was to be saved: it is said, not warned of)
        bare = self.client.get('/people/import/', follow=True)
        self.assertEqual((bare.redirect_chain[-1][0], self.said(bare)), ('/people/', ''))          # (no import asked for: People, and nothing to say)
        self.client.force_login(self.it)
        self.confirm(page)
        self.assertIn('This import is already done, or no longer open', self.said(self.client.get(f'/people/import/?file={token}', follow=True)))

    def test_a_long_list_is_drawn_a_hundred_at_a_time_and_its_boxes_kept(self):
        page = self.preview(vcard(*[[f'N:Lee{n:03};Ann;;;'] for n in range(150)]))
        self.assertEqual((len(page.context['rows']), page.context['found'], page.context['more']), (100, 150, 200))
        self.assertContains(page, 'Showing the first 100 of 150.')
        self.assertContains(page, 'name="more" value="200">Show more</button>')
        page = self.confirm(page, take=[n for n in range(1, 101) if n != 5], more=200)        # #5 left out, then the rest drawn
        self.assertEqual(len(page.context['rows']), 150)
        self.assertEqual([w.contact.n for w in page.context['rows'] if not w.ticked], [5])
        self.assertNotContains(page, 'name="more"')
        self.assertTrue(self.confirm(page).startswith('Saved. Imported contacts.vcf. Added Ann Lee000, Ann Lee001, Ann Lee002, Ann Lee003, Ann Lee005, Ann Lee006 and 143 more.'))
        self.assertEqual(Person.objects.filter(last_name__startswith='Lee').count(), 149)
        self.assertFalse(Person.objects.filter(last_name='Lee004').exists())
        # Those never drawn are imported too: Import does not take only the page in sight.
        page = self.preview(vcard(*[[f'N:Ray{n:03};Bo;;;'] for n in range(150)]))
        self.assertEqual(len(page.context['rows']), 100)
        self.confirm(page)
        self.assertEqual(Person.objects.filter(last_name__startswith='Ray').count(), 150)

    def test_its_photos_are_held_beside_it_not_in_it(self):
        photo = base64.b64encode(png()).decode()
        page = self.preview(vcard(['N:Lee;Ann;;;', f'PHOTO;ENCODING=b;TYPE=PNG:{photo}'], ['N:Ray;Bo;;;']))
        token = page.context['token']
        kept = hosting.uploads() / f'contacts-{self.it.pk}-{token}.json'
        self.assertNotIn(photo[:40], kept.read_text())
        self.assertEqual(kept.with_suffix('.photos').read_bytes(), png())
        self.assertEqual(kept.stat().st_mode & 0o777, 0o600)
        self.confirm(page)
        self.assertFalse(list(hosting.uploads().glob('contacts-*')))
        self.assertTrue(Person.objects.get(last_name='Lee').photo)
        page = self.preview(vcard(['N:Kim;Pat;;;']))            # (none in it: no file of them)
        self.assertEqual(sorted(path.suffix for path in hosting.uploads().glob('contacts-*')), ['.json', '.plan'])

    def test_a_login_keeps_only_its_last_few_files(self):
        tokens = [self.preview(vcard([f'N:Lee{n};Ann;;;'])).context['token'] for n in range(contacts.HELD + 2)]
        kept = [path.name for path in hosting.uploads().glob('contacts-*.json')]
        self.assertEqual(len(kept), contacts.HELD)
        self.assertIn(f'contacts-{self.it.pk}-{tokens[-1]}.json', kept)


class ImportTests(ContactsBase):
    def test_confirmed_the_import_makes_what_the_preview_said_and_is_noted(self):
        page = self.preview(vcard(['N:Bob;Big;;;', 'TITLE:Principal', 'EMAIL:bbob@school.example'], ['N:Lee;Ann;;;', 'TITLE:Nurse', 'EMAIL:alee@school.example', 'TEL:555-0100',
                                  'X-GENESEEER-ROOM:22 – Lab (Northgate)']))
        with self.assertLogs(security.changes, 'INFO') as logged:
            said = self.confirm(page)
        self.assertEqual(said, 'Saved. Imported contacts.vcf. Added Ann Lee. Changed Big Bob. A backup was taken before the import.')
        self.assertIn('it changed people: Imported contacts.vcf. Added Ann Lee. Changed Big Bob. A backup was taken before the import.', '\n'.join(logged.output))
        ann = Person.objects.get(last_name='Lee')
        self.assertEqual((ann.first_name, ann.role, ann.email, ann.phone, list(ann.rooms.all())), ('Ann', 'Nurse', 'alee@school.example', '555-0100', [self.room]))
        self.assertEqual(Person.objects.get(pk=self.bob.pk).role, 'Principal')
        self.assertFalse(list(hosting.uploads().glob('contacts-*')))             # (the file is let go of once imported)

    def test_an_import_that_changes_anyone_takes_a_backup_first_and_says_so(self):
        said = self.confirm(self.preview('First Name,Last Name,Job Title\r\nNew,Person,Aide\r\n', 'staff.csv'))
        self.assertIn('Added New Person.', said)
        self.assertNotIn('backup', said)
        self.backups_taken.assert_not_called()          # (it only added someone: nobody here was changed)
        said = self.confirm(self.preview('First Name,Last Name,Job Title\r\nBig,Bob,Principal\r\nNewer,Person,Aide\r\n', 'staff.csv'))
        self.backups_taken.assert_called_once_with('before-import')
        self.assertIn('A backup was taken before the import.', said)
        self.assertEqual(Person.objects.get(pk=self.bob.pk).role, 'Principal')
        # With Edit off those here are not changed, and no backup is taken for those it adds.
        self.backups_taken.reset_mock()
        self.client.cookies.pop(cookie('editing'))
        self.confirm(self.preview('First Name,Last Name,Job Title\r\nBig,Bob,Janitor\r\nNewest,Person,Aide\r\n', 'staff.csv'))
        self.backups_taken.assert_not_called()
        self.assertEqual(Person.objects.get(pk=self.bob.pk).role, 'Principal')

    def test_an_import_whose_backup_cannot_be_taken_is_refused_with_nothing_changed(self):
        """No room on the disk for the backup it takes first: the import is refused, saying why, as a restore is, rather
        than answering with an error page; nobody is changed or added, and the preview is shown again to import later."""
        import sqlite3
        before = self.everyone()
        page = self.preview('First Name,Last Name,Job Title\r\nBig,Bob,Principal\r\nNewer,Person,Aide\r\n', 'staff.csv')
        self.backups_taken.side_effect = sqlite3.OperationalError('database or disk is full')
        with self.assertLogs('geneseeer', 'ERROR') as logged:
            done = self.client.post('/people/import/', {'file': page.context['token'], 'seen': page.context['seen'], 'drawn': page.context['drawn'],
                                                         'take': [w.contact.n for w in page.context['rows'] if w.ticked]}, follow=True)
        self.assertEqual((done.status_code, done.request['PATH_INFO']), (200, '/people/import/'))
        self.assertIn('The data could not be backed up first (OperationalError: database or disk is full), so nothing was imported. Nothing was changed.', self.said(done))
        self.assertIn('could not be backed up before an import of staff.csv', logged.output[0])
        self.assertEqual(self.everyone(), before)
        self.backups_taken.side_effect = None                   # (room again: it imports, its backup taken first)
        self.assertIn('A backup was taken before the import.', self.confirm(self.preview('First Name,Last Name,Job Title\r\nBig,Bob,Principal\r\n', 'staff.csv')))

    def test_contacts_left_out_are_not_imported(self):
        page = self.preview(vcard(['N:Lee;Ann;;;'], ['N:Ray;Bo;;;'], ['N:Kim;Pat;;;']))
        self.assertEqual(self.confirm(page, take=[1, 3]), 'Saved. Imported contacts.vcf. Added Ann Lee, Pat Kim.')
        self.assertFalse(Person.objects.filter(last_name='Ray').exists())
        page = self.preview(vcard(['N:Ray;Bo;;;']))
        self.assertIn('Nothing was chosen to import', self.confirm(page, take=[]))
        self.assertFalse(Person.objects.filter(last_name='Ray').exists())

    def test_a_preview_left_open_while_people_changed_is_drawn_again_not_imported(self):
        page = self.preview(vcard(['N:Bob;Big;;;', 'TITLE:Principal'], ['N:Lee;Ann;;;']))
        Person.objects.filter(pk=self.bob.pk).update(role='Coach')
        self.assertIn('People changed, or Edit was switched, while this preview was open', self.confirm(page))
        self.assertEqual((Person.objects.get(pk=self.bob.pk).role, Person.objects.filter(last_name='Lee').exists()), ('Coach', False))

    def test_a_photo_in_the_file_is_given_to_someone_who_has_none(self):
        from django.conf import settings
        photo = base64.b64encode(png((1200, 900))).decode()
        page = self.preview(vcard(['N:Lee;Ann;;;', f'PHOTO;ENCODING=b;TYPE=PNG:{photo}'], ['N:Bob;Big;;;', f'PHOTO;ENCODING=b;TYPE=PNG:{photo}'],
                                  ['N:Ray;Bo;;;', 'PHOTO;ENCODING=b;TYPE=JPEG:' + base64.b64encode(b'not a picture at all').decode()]))
        self.assertEqual([w.changes for w in self.in_file(page)][1], [('Photo', '', 'Added')])
        self.assertEqual(self.in_file(page)[2].notes, ['Photo left out: This file is not a supported image. Use PNG, JPEG, WebP or GIF.'])
        self.confirm(page)
        for person in Person.objects.filter(last_name__in=['Lee', 'Bob']):
            self.assertTrue(person.photo.name.endswith('.webp'), person)
            with Image.open(settings.MEDIA_ROOT / person.photo.name) as kept:
                self.assertEqual((kept.format, max(kept.size)), ('WEBP', 480))
        self.assertFalse(Person.objects.get(last_name='Ray').photo)
        kept = Person.objects.get(pk=self.bob.pk).photo.name
        self.confirm(self.preview(vcard(['N:Bob;Big;;;', f'PHOTO;ENCODING=b;TYPE=PNG:{photo}'])))          # (one they have is theirs)
        self.assertEqual(Person.objects.get(pk=self.bob.pk).photo.name, kept)

    def test_a_refused_import_leaves_no_photo_behind(self):
        from django.conf import settings
        photo = base64.b64encode(png()).decode()
        page = self.preview(vcard(['N:Lee;Ann;;;', f'PHOTO;ENCODING=b;TYPE=PNG:{photo}']))

        def refusing(user):
            def check(*touched):
                raise contacts.ValidationError('Refused.')
            return check
        with mock.patch.object(contacts.logins, 'watching_admins', refusing):
            self.assertIn('Refused.', self.confirm(page))
        self.assertFalse(Person.objects.filter(last_name='Lee').exists())
        self.assertEqual([path for path in (settings.MEDIA_ROOT / 'people').glob('*')] if (settings.MEDIA_ROOT / 'people').exists() else [], [])

    def test_the_import_is_made_a_lot_at_a_time_and_one_that_stops_keeps_what_it_made(self):
        lots = []

        def counting(user):
            def check(*touched):
                lots.append(sorted(Person.objects.filter(last_name__startswith='Lee').values_list('last_name', flat=True)))
                if len(lots) == 3:
                    raise contacts.ValidationError('Refused.')
            return check
        page = self.preview(vcard(*[[f'N:Lee{n};Ann;;;'] for n in range(7)]))
        with mock.patch.object(contacts, 'BATCH', 2), mock.patch.object(contacts, 'next_lot', lambda size, took: 2), mock.patch.object(contacts, 'PAUSE', 0), \
                mock.patch.object(contacts.logins, 'watching_admins', counting), self.assertLogs(security.changes, 'INFO') as logged:
            done = self.client.post('/people/import/', {'file': page.context['token'], 'seen': page.context['seen'], 'drawn': page.context['drawn'],
                                                         'take': [w.contact.n for w in page.context['rows']]}, follow=True)
        self.assertEqual(lots, [['Lee0', 'Lee1'], ['Lee0', 'Lee1', 'Lee2', 'Lee3'], ['Lee0', 'Lee1', 'Lee2', 'Lee3', 'Lee4', 'Lee5']])         # (each lot saved on its own)
        self.assertEqual(sorted(Person.objects.filter(last_name__startswith='Lee').values_list('last_name', flat=True)), ['Lee0', 'Lee1', 'Lee2', 'Lee3'])
        said = self.said(done)
        self.assertEqual(said, 'Saved. Imported contacts.vcf in part. Added Ann Lee0, Ann Lee1, Ann Lee2, Ann Lee3. Refused. What was not imported is shown again.')
        self.assertContains(done, '<strong>Not imported.</strong> Refused. What was not imported is shown again.')
        self.assertIn('it changed people: Imported contacts.vcf in part. Added Ann Lee0, Ann Lee1, Ann Lee2, Ann Lee3. It stopped there: Refused.', '\n'.join(logged.output))
        self.assertTemplateUsed(done, 'inventory/people_import.html')            # (the rest, shown again: those made are nothing new now)
        self.assertEqual([(w.contact.name, w.kind) for w in self.in_file(done)], [(f'Ann Lee{n}', 'skip' if n < 4 else 'add') for n in range(7)])
        self.assertIn('Added Ann Lee4, Ann Lee5, Ann Lee6.', self.confirm(done))

    def test_email_logins_follow_once_the_import_is_made(self):
        from django.contrib.auth import get_user_model
        from inventory import logins
        hosting.save({'email_logins': True})
        logins.sync()
        self.confirm(self.preview(vcard(['N:Lee;Ann;;;', 'EMAIL:alee@school.example'], ['N:Ray;Bo;;;'], ['N:Bob;Big;;;', 'EMAIL:robert.bob@school.example'])))
        made = dict(get_user_model().objects.filter(account__person__isnull=False).values_list('account__person__last_name', 'username'))
        self.assertEqual({name: made.get(name) for name in ('Lee', 'Ray', 'Bob')}, {'Lee': 'alee@school.example', 'Ray': 'bray@school.example', 'Bob': 'robert.bob@school.example'})

    def test_rooms_are_found_by_their_names_and_only_in_buildings_the_login_is_shown(self):
        Room.objects.create(floor=self.floor, number='23', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        _, clerk = self.role('Clerk', people='edit', people_email=True, people_phone=True, hidden_buildings=False, all_types=True)
        self.client.force_login(clerk)
        page = self.preview(vcard(['N:Lee;Ann;;;', 'X-GENESEEER-ROOM:23 (Northgate)', 'X-GENESEEER-ROOM:9 – Vault (Annex)'],
                                  ['N:Garner;;;;', 'X-GENESEEER-ROOM:23 (northgate)']))
        ann, garner = self.in_file(page)
        self.assertEqual(ann.notes, ['Left out: "9 – Vault (Annex)", which is not a room here that your account can assign.'])
        self.assertEqual(garner.changes, [('Rooms', '22 – Lab (Northgate)', '23 (Northgate)')])
        self.confirm(page)
        self.assertEqual([r.label for r in Person.objects.get(last_name='Lee').rooms.all()], ['23'])
        self.assertEqual([r.label for r in Person.objects.get(pk=self.garner.pk).rooms.all()], ['23'])
        # Vera, based in the Annex, which the clerk is not shown, stays there with her room, whatever the file says of her rooms.
        page = self.preview(vcard(['N:Stone;Vera;;;', 'X-GENESEEER-ROOM:23 (Northgate)']))
        vera, = self.in_file(page)
        self.assertEqual((vera.kind, vera.why, vera.notes), ('skip', 'Nothing new.', ['Building and rooms left as they are: they are based in a building your account is not shown.']))
        self.assertNotContains(page, 'Annex')
        self.assertEqual((Person.objects.get(pk=self.vera.pk).building.name, [r.label for r in Person.objects.get(pk=self.vera.pk).rooms.all()]), ('Annex', ['9 – Vault']))

    def test_a_login_not_shown_addresses_or_numbers_neither_matches_nor_sets_them(self):
        _, clerk = self.role('Clerk', people='edit', hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        page = self.preview(vcard(['N:Bobby;Robert;;;', 'EMAIL:bbob@school.example', 'TEL:555-0100'], ['N:Garner;;;;', 'EMAIL:garner@school.example', 'TEL:555-0101']))
        self.assertEqual(self.outcomes(page), [('Robert Bobby', 'add'), ('Garner', 'skip')])          # (not found by an address it is not shown)
        self.assertNotContains(page, 'bbob@')
        self.assertNotContains(page, '555-0101')
        self.confirm(page)
        robert = Person.objects.get(last_name='Bobby')
        self.assertEqual((robert.email, robert.phone), ('', ''))

    def test_only_a_login_that_edits_people_imports(self):
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get('/people/'), 'contactsin')
        self.assertEqual(self.client.get('/people/import/').status_code, 403)
        self.assertEqual(self.client.post('/people/import/', {'file': SimpleUploadedFile('a.vcf', vcard(['N:Sneak;;;;']).encode())}).status_code, 403)
        self.staff_may(people='')
        self.assertEqual(self.client.get('/people/import/').status_code, 403)
        self.assertFalse(Person.objects.filter(last_name='Sneak').exists())
        self.client.force_login(self.it)
        page = self.client.get('/people/').content.decode()
        self.assertIn('<form method="post" action="/people/import/" enctype="multipart/form-data" id="contactsin" hidden>', page)
        self.assertIn('name="file" form="contactsin"', page)

    def test_an_email_login_with_settings_is_changed_by_an_admin_alone(self):
        alice = Person.objects.create(first_name='Alice', last_name='Arkwright')
        alice.rooms.add(self.room)
        user = self.email_login(alice)
        Account.objects.filter(user=user).update(role=Role.objects.create(key=None, name='', settings=True, people='edit'))
        _, clerk = self.role('Clerk', people='edit', people_email=True, hidden_buildings=True, all_types=True)
        self.client.force_login(clerk)
        said = self.confirm(self.preview(vcard(['N:Arkwright;Alice;;;', 'EMAIL:alice@elsewhere.example'])))         # her address changed: refused
        self.assertIn('Only an admin can change or remove the email login of Alice Arkwright', said)
        self.assertEqual(Person.objects.get(pk=alice.pk).email, '')
        # One whose usual address is hers is added without it: her login holds it, so it stays hers, nothing typed in.
        self.assertEqual(self.confirm(self.preview(vcard(['N:Arkwright;Alan;;;', 'X-GENESEEER-ROOM:22 – Lab (Northgate)']))), 'Saved. Imported contacts.vcf. Added Alan Arkwright.')
        user.refresh_from_db()
        common = people.shared('school.example')
        self.assertEqual((Person.objects.get(pk=alice.pk).email, user.username), ('', 'aarkwright@school.example'))
        self.assertEqual((Person.objects.get(pk=alice.pk).address('school.example', common), Person.objects.get(first_name='Alan').address('school.example', common)),
                         ('aarkwright@school.example', ''))


class KeptRightTests(ContactsBase):
    """What an import must hold to however it is sent, whatever happens while it runs, and whoever sends it."""

    def take_all(self, page):
        return [w.contact.n for w in page.context['rows'] if w.offered]

    # --- made once ---

    def test_an_import_confirmed_twice_at_once_is_made_once(self):
        page = self.preview(vcard(['N:Lee;Ann;;;']))
        self.assertContains(page, 'data-once')          # (the browser sends its form once: ui.js)
        sent = {'file': page.context['token'], 'seen': page.context['seen'], 'drawn': page.context['drawn'], 'take': self.take_all(page)}
        real, second = contacts.bring_in, []

        def while_it_runs(*args):
            if not second:              # (the same confirmation again, a double click or a retry, while the first is under way)
                second.append(self.client.post('/people/import/', sent, follow=True))
            return real(*args)
        with mock.patch.object(contacts, 'bring_in', while_it_runs):
            first = self.client.post('/people/import/', sent, follow=True)
        self.assertEqual(self.said(second[0]), 'This import is already under way.')
        self.assertEqual(self.said(first), 'Saved. Imported contacts.vcf. Added Ann Lee.')
        self.assertEqual(self.said(self.client.post('/people/import/', sent, follow=True)), 'This import is already done, or no longer open. To import the file, choose it again.')
        self.assertEqual(Person.objects.filter(last_name='Lee').count(), 1)

    def test_two_requests_holding_one_list_claim_it_once(self):
        token = self.preview(vcard(['N:Lee;Ann;;;'])).context['token']
        one, other = contacts.held(token, self.it), contacts.held(token, self.it)
        self.assertEqual((one.claim(), other.claim()), (True, False))
        with self.assertRaises(FileNotFoundError):          # (nor does a Show more sent alongside bring it back)
            other.leave({1})
        self.assertIsNone(contacts.held(token, self.it))
        one.give_back()
        self.assertIsNotNone(contacts.held(token, self.it))

    # --- what changes while it runs ---

    def test_a_long_import_leaves_as_it_is_what_was_changed_while_it_ran(self):
        Room.objects.create(floor=self.floor, number='23', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        store = Room.objects.create(floor=self.vault.floor, number='10', name='Store', points=[[20, 0], [30, 0], [30, 10], [20, 10]])
        _, clerk = self.role('Clerk', people='edit', people_email=True, people_phone=True, hidden_buildings=False, all_types=True)       # (not shown the Annex)
        self.client.force_login(clerk)
        page = self.preview(vcard(['N:Lee;Ann;;;', 'X-GENESEEER-ROOM:23 (Northgate)'],
                                  ['N:Bob;Big;;;', 'TITLE:6th grade', 'X-GENESEEER-ROOM:23 (Northgate)'],
                                  ['N:Garner;;;;', 'TITLE:Custodian', 'TEL:+1 309-555-0177']))
        lots = []

        def meanwhile(user):            # (someone else's saves, between the import's lots)
            lots.append(1)
            if len(lots) == 2:
                self.vera.rooms.add(store)                                   # (in a building the clerk is not shown)
                Person.objects.filter(pk=self.garner.pk).update(role='Head custodian')
            return lambda *touched: None
        with mock.patch.object(contacts, 'BATCH', 1), mock.patch.object(contacts, 'next_lot', lambda size, took: 1), mock.patch.object(contacts, 'PAUSE', 0), \
                mock.patch.object(contacts.logins, 'watching_admins', meanwhile):
            said = self.confirm(page)
        self.assertEqual(len(lots), 3)
        self.assertEqual(said, "Saved. Imported contacts.vcf. Added Ann Lee. Changed Big Bob, Garner. Changed by someone else meanwhile, and left as it is: Garner's title. A backup was taken before the import.")
        bob, garner = Person.objects.get(pk=self.bob.pk), Person.objects.get(pk=self.garner.pk)
        self.assertEqual(sorted(r.label for r in bob.rooms.all()), ['23'])
        self.assertEqual(sorted(r.label for r in self.vera.rooms.all()), ['10 – Store', '9 – Vault'])        # (the rooms the clerk is not shown, as they now stand)
        self.assertEqual((bob.role, garner.role, garner.phone), ('6th grade', 'Head custodian', '+1 309-555-0177'))

    def test_rooms_someone_changed_meanwhile_are_left_as_they_are(self):
        Room.objects.create(floor=self.floor, number='23', points=[[30, 0], [40, 0], [40, 10], [30, 10]])
        page = self.preview(vcard(['N:Bob;Big;;;', 'X-GENESEEER-ROOM:23 (Northgate)']))

        def meanwhile(user):
            Person.objects.get(pk=self.bob.pk).rooms.remove(self.room)          # (moved out of the lab by someone else, as the import began)
            return lambda *touched: None
        with mock.patch.object(contacts.logins, 'watching_admins', meanwhile):
            said = self.confirm(page)
        self.assertEqual(said, "Saved. Imported contacts.vcf. Changed by someone else meanwhile, and left as it is: Big Bob's rooms. A backup was taken before the import.")
        self.assertEqual(list(Person.objects.get(pk=self.bob.pk).rooms.all()), [])

    # --- whoever sends it ---

    def test_the_guest_adds_only_those_it_would_see_and_takes_nobodys_address(self):
        """The guest, given People to change, is shown only those based in a building it is shown (the Annex is hidden)."""
        alice = Person.objects.create(first_name='Alice', last_name='Arkwright')
        alice.rooms.add(self.vault)
        user = self.email_login(alice)
        Role.objects.filter(key='guest').update(people='edit', people_email=True, all_types=True)
        self.client.force_login(access.set_guest(True))
        cards = vcard(['N:Arkwright;Alan;;;', 'X-GENESEEER-ROOM:22 – Lab (Northgate)'], ['N:Lee;Ann;;;'], ['N:Kim;Sam;;;', 'X-GENESEEER-ROOM:9 – Vault (Annex)'])
        page = self.preview(cards)
        alan, ann, sam = self.in_file(page)
        self.assertEqual((alan.kind, ann.kind, sam.kind), ('add', 'skip', 'skip'))
        self.assertEqual(ann.why, 'Not added: no building given, nor a room of one, is a building your account is shown, so you would not see them.')
        self.assertEqual(sam.why, ann.why)
        self.assertIn('Their usual address (first initial and last name) is already in use here, so they have none until one is entered for them.', alan.notes)
        self.assertNotContains(page, 'Alice')
        self.assertEqual(self.confirm(page), 'Saved. Imported contacts.vcf. Added Alan Arkwright.')
        user.refresh_from_db()
        self.assertEqual((user.username, user.is_active), ('aarkwright@school.example', True))       # (her login, as it was)
        self.assertEqual(Person.objects.get(pk=alice.pk).address('school.example', people.shared('school.example')), 'aarkwright@school.example')
        again = self.preview(cards)                 # (the same file again: nobody added twice)
        self.assertEqual(self.outcomes(again), [('Alan Arkwright', 'skip'), ('Ann Lee', 'skip'), ('Sam Kim', 'skip')])
        self.assertEqual(Person.objects.filter(last_name__in=['Lee', 'Kim']).count(), 0)

    def test_someone_added_on_people_takes_nobodys_address_either(self):
        alice = Person.objects.create(first_name='Alice', last_name='Arkwright')
        alice.rooms.add(self.vault)
        user = self.email_login(alice)
        _, clerk = self.role('Clerk', people='edit', people_email=True, hidden_buildings=False, all_types=True)
        self.client.force_login(clerk)
        said = self.save(**{'new-first': 'Ada', 'new-last': 'Arkwright'})
        ada = Person.objects.get(first_name='Ada')
        said, _, way = said.partition(' <a ')          # (the way to their page comes after what is said)
        self.assertEqual(said, 'Saved. Added Ada Arkwright. Ada Arkwright has no email address: the usual one (first initial and last name) is already in use. Enter one for them.')
        self.assertIn(f'href="/people/{ada.pk}/"', way)
        user.refresh_from_db()
        self.assertEqual(user.username, 'aarkwright@school.example')
        self.assertEqual(ada.address('school.example', people.shared('school.example')), '')

    def test_an_address_in_the_file_that_is_someones_here_is_never_taken(self):
        hidden = Person.objects.create(first_name='Zoe', last_name='Hidden', email='zoe@school.example')
        hidden.rooms.add(self.vault)
        Role.objects.filter(key='guest').update(people='edit', people_email=True, all_types=True)
        self.client.force_login(access.set_guest(True))          # (not shown Zoe, based in the Annex, which is hidden)
        page = self.preview(vcard(['N:Lee;Ann;;;', 'EMAIL:zoe@school.example', 'X-GENESEEER-ROOM:22 – Lab (Northgate)'], ['N:Garner;;;;', 'EMAIL:ZOE@school.example']))
        ann, garner = self.in_file(page)
        self.assertEqual((ann.kind, ann.sets['email'], ann.notes), ('add', '', ['Email left out: the address is already in use here.']))
        self.assertEqual((garner.kind, garner.why, garner.notes), ('skip', 'Nothing new.', ['Email left as it is: ZOE@school.example is already in use here.']))
        self.assertNotContains(page, 'Zoe')
        self.confirm(page)
        self.assertEqual((Person.objects.get(last_name='Lee').email, Person.objects.get(pk=self.garner.pk).email), ('', ''))

    # --- bounds ---

    def test_a_preview_is_worked_out_once_however_often_it_is_drawn(self):
        with mock.patch.object(contacts, 'plan', wraps=contacts.plan) as planned:
            page = self.preview(vcard(*[[f'N:Lee{n};Ann;;;'] for n in range(120)]))
            self.client.get(f'/people/import/?file={page.context["token"]}')
            shown = self.confirm(page, more=200)
            self.assertEqual(len(shown.context['rows']), 120)
            self.assertEqual(planned.call_count, 1)
            self.confirm(shown)                     # (and once more as it is confirmed, as People then stands)
            self.assertEqual(planned.call_count, 2)
        self.assertEqual(Person.objects.filter(last_name__startswith='Lee').count(), 120)

    def test_a_cell_naming_rooms_is_read_only_so_far(self):
        asked = []
        found, unknown = contacts.named(['Lab, ' * 20000], lambda text: asked.append(text))
        self.assertLessEqual(len(asked), contacts.MOST_PIECES * 12)
        self.assertLessEqual(sum(map(len, asked)), contacts.MOST_PIECES * 12 * contacts.MOST_CELL)
        self.assertEqual(len(unknown), contacts.MOST_PIECES)
        row = contacts.read(io.BytesIO(('First Name,Last Name,Room\r\nAnn,Lee,"' + 'Lab, ' * 20000 + '"\r\n').encode()), io.BytesIO()).contacts[0]
        self.assertLessEqual(len(row.rooms[0]), contacts.MOST_CELL)

    def test_a_line_too_long_is_cut_and_never_said_back_whole(self):
        huge = 'a' * 3_000_000
        page = self.preview(vcard(['N:Lee;Ann;;;', f'EMAIL:{huge}@school.example', f'NOTE:{huge}'], ['N:Kim;Sam;;;']))
        self.assertEqual(self.outcomes(page), [('Ann Lee', 'add'), ('Sam Kim', 'add')])
        ann = self.in_file(page)[0]
        self.assertLessEqual(len(ann.contact.email), contacts.CELL)
        self.assertEqual(ann.notes, [f'Email left out: "{"a" * 59}…" is not a valid address.'])
        self.assertLess(len(page.content), 200_000)
        self.assertNotContains(page, 'a' * 100)

    def test_a_photo_on_one_line_may_be_longer_than_any_other_line(self):
        noise = Image.frombytes('RGB', (220, 220), os.urandom(220 * 220 * 3))
        out = io.BytesIO()
        noise.save(out, 'PNG')
        line = base64.b64encode(out.getvalue()).decode()
        self.assertGreater(len(line), contacts.MOST_LINE)
        photos = io.BytesIO()
        found = contacts.read(io.BytesIO(vcard(['N:Lee;Ann;;;', f'PHOTO;ENCODING=b;TYPE=PNG:{line}']).encode()), photos)
        self.assertIsNotNone(found.contacts[0].photo)

    # --- matching ---

    def test_names_match_however_they_are_written_and_that_is_no_change(self):
        tanya = Person.objects.create(first_name='Tanya', last_name='Griffin')
        jose = Person.objects.create(first_name='José', last_name='Núñez')
        tanya.rooms.add(self.room)
        jose.rooms.add(self.room)
        page = self.preview(vcard(['N:GRIFFIN;TANYA;;;'], [f'N:{unicodedata.normalize("NFD", "Núñez")};{unicodedata.normalize("NFD", "José")};;;']))
        self.assertEqual([(w.kind, w.person, w.why) for w in self.in_file(page)], [('skip', tanya.pk, 'Nothing new.'), ('skip', jose.pk, 'Nothing new.')])

    def test_someone_is_found_by_any_of_the_addresses_given_for_them(self):
        page = self.preview(vcard(['N:Bob;Robert;;;', 'EMAIL;TYPE=work:robert@other.example', 'EMAIL;TYPE=home:bbob@school.example']))
        bob, = self.in_file(page)
        self.assertEqual((bob.kind, bob.person, bob.how), ('update', self.bob.pk, 'address'))
        self.assertEqual(bob.changes, [('Name', 'Big Bob', 'Robert Bob')])          # (his address is one of those given: it stays)

    # --- reading ---

    def test_a_utf8_file_with_a_stray_byte_is_read_as_utf8(self):
        found = contacts.read(io.BytesIO('First Name,Last Name\r\nJosé,Núñez\r\nAnn,Lee'.encode() + b'\xff\r\n'), io.BytesIO())
        self.assertEqual([c.name for c in found.contacts], ['José Núñez', 'Ann Lee' + contacts.MISSING])
        self.assertEqual(found.said, [f'1 letter of the file could not be read, and is shown as {contacts.MISSING}.'])
        page = self.preview('First Name,Last Name\r\nJosé,Núñez\r\n'.encode() + b'Ann,L\xffee\r\n', 'people.csv')
        self.assertContains(page, f'1 letter of the file could not be read, and is shown as {contacts.MISSING}.')
        self.assertEqual(contacts.read(io.BytesIO('First Name,Last Name\r\nJosé,Lee\r\n'.encode('cp1252')), io.BytesIO()).contacts[0].name, 'José Lee')

    def test_a_card_ends_at_its_end_and_begins_at_its_begin_whatever_came_before(self):
        soft = ('BEGIN:VCARD\r\nVERSION:2.1\r\nN:Lee;Ann\r\nNOTE;ENCODING=QUOTED-PRINTABLE:a note=\r\nEND:VCARD\r\n'
                'BEGIN:VCARD\r\nVERSION:2.1\r\nN:Kim;Sam\r\nEND:VCARD\r\n')
        unended = 'BEGIN:VCARD\r\nVERSION:3.0\r\nN:Lee;Ann;;;\r\nBEGIN:VCARD\r\nVERSION:3.0\r\nN:Kim;Sam;;;\r\nEND:VCARD\r\nBEGIN:VCARD\r\nN:Ray;Jo;;;\r\n'
        for text in (soft, unended):
            names = [c.name for c in contacts.read(io.BytesIO(text.encode()), io.BytesIO()).contacts]
            self.assertEqual(names, ['Ann Lee', 'Sam Kim'] + (['Jo Ray'] if text == unended else []), text)

    # --- the list held ---

    def test_a_file_refused_leaves_the_previews_open(self):
        tokens = [self.preview(vcard([f'N:Lee{n};Ann;;;'])).context['token'] for n in range(contacts.HELD)]
        self.assertIn('This is a zip file', self.said(self.preview(b'PK\x03\x04junk', 'people.xlsx')))
        for token in tokens:
            self.assertEqual(self.client.get(f'/people/import/?file={token}').status_code, 200)

    def test_a_previews_photos_are_kept_as_long_as_it_is(self):
        page = self.preview(vcard(*[['N:Lee;Ann;;;', f'PHOTO;ENCODING=b;TYPE=PNG:{base64.b64encode(png()).decode()}']] + [[f'N:Kim{n};Sam;;;'] for n in range(120)]))
        files = sorted(hosting.uploads().glob(f'contacts-*-{page.context["token"]}.*'))
        self.assertEqual([path.suffix for path in files], ['.json', '.photos', '.plan'])
        long_ago = time.time() - 2 * 24 * 3600
        for path in files:
            os.utime(path, (long_ago, long_ago))
        self.confirm(page, more=200)                # (a box kept: the list written again)
        self.assertEqual([path.stat().st_mtime > time.time() - 3600 for path in files], [True, True, True])

    # --- what the preview says ---

    def test_the_preview_says_who_will_get_an_email_login(self):
        cards = vcard(['N:Lee;Ann;;;'], ['N:Kim;Sam;;;', 'EMAIL:sam@other.example'], ['N:Bob;Bella;;;'])
        self.assertNotContains(self.preview(cards), 'email login')
        self.email_login(self.bob)                  # (email logins on: Big Bob's holds bbob@)
        page = self.preview(cards)
        self.assertContains(page, '2 will get an email login, which they set up on the login page.')
        self.assertEqual(self.in_file(page)[2].notes, [contacts.USUAL_IN_USE])
        self.confirm(page)
        self.assertEqual(sorted(Account.objects.filter(person__last_name__in=['Lee', 'Kim', 'Bob']).values_list('user__username', flat=True)),
                         ['alee@school.example', 'bbob@school.example', 'sam@other.example'])         # (Bella has none: bbob@ is Big Bob's, his login holding it)
        self.assertEqual(Account.objects.get(person=self.bob).user.username, 'bbob@school.example')

    def test_with_no_login_holding_it_a_usual_address_two_would_be_given_is_neithers(self):
        page = self.preview(vcard(['N:Bob;Bella;;;']))             # (email logins off: bbob@ is Big Bob's by default alone)
        self.assertEqual(self.in_file(page)[0].notes, [contacts.USUAL_NEITHERS])
        self.confirm(page)
        common = people.shared('school.example')
        self.assertEqual([p.address('school.example', common) for p in Person.objects.filter(last_name='Bob').order_by('pk')], ['', ''])
        self.assertEqual(list(Person.objects.filter(last_name='Bob').values_list('email', flat=True)), ['', ''])          # (nothing typed into either)

    def test_a_rename_in_the_file_takes_no_address_a_login_holds(self):
        tanya = Person.objects.create(first_name='Tanya', last_name='Bailey')
        tanya.rooms.add(self.room)
        bobs = self.email_login(self.bob)
        hers = Account.objects.get(person=tanya).user
        page = self.preview(vcard(['N:Bob;Bella;;;', 'EMAIL:tbailey@school.example']))         # (Tanya, found by her address, renamed)
        tanya_row, = self.in_file(page)
        self.assertEqual((tanya_row.kind, tanya_row.person, tanya_row.changes), ('update', tanya.pk, [('Name', 'Tanya Bailey', 'Bella Bob')]))
        self.assertEqual(tanya_row.notes, ['Their new usual address (first initial and last name) is already in use here, so they will have none until one is entered for them; '
                                           'their email login is off until then.'])
        self.confirm(page)
        bobs.refresh_from_db()
        hers.refresh_from_db()
        self.assertEqual((bobs.username, hers.username.startswith('~')), ('bbob@school.example', True))         # (Big Bob's, as it was; hers off until she has one)
        self.assertEqual(Person.objects.get(pk=tanya.pk).address('school.example', people.shared('school.example')), '')

    def test_edit_switched_after_the_preview_shows_it_again(self):
        for before, after in (('1', ''), ('', '1')):
            self.client.cookies[cookie('editing')] = before
            page = self.preview(vcard(['N:Bob;Big;;;', 'TITLE:6th grade'], ['N:Lee;Ann;;;']))
            self.client.cookies[cookie('editing')] = after
            done = self.client.post('/people/import/', {'file': page.context['token'], 'seen': page.context['seen'], 'drawn': page.context['drawn'],
                                                         'take': [w.contact.n for w in page.context['rows'] if w.ticked]}, follow=True)
            self.assertEqual(self.said(done), 'People changed, or Edit was switched, while this preview was open. It is shown again as things now stand: check it, then import.')
            self.assertContains(done, '<strong>Not imported.</strong> People changed')
            self.assertNotContains(done, 'Not saved.')
            self.assertEqual((Person.objects.get(pk=self.bob.pk).role, Person.objects.filter(last_name='Lee').exists()), ('5th grade', False))
            contacts.let_go(page.context['token'], self.it)


class RoundTripTests(ContactsBase):
    """What People exports comes back in changing nothing: each kind of file, as the login that made it."""

    def setUp(self):
        super().setUp()
        Person.objects.filter(pk=self.garner.pk).update(first_name='Ann, the second', role='=SUM(1)', phone='-5', email='garner@school.example')
        Person.objects.create(first_name='Mary Ann', last_name='Stone', role="'+1 is a role", phone='ext. 12').rooms.add(self.room)
        self.client.post('/people/', {f'p{self.bob.pk}-photo': picture()})

    def test_every_export_imports_back_changing_nothing(self):
        before = self.everyone()
        for kind, ending in (('vcf', 'vcf'), ('vcf&photos=1', 'vcf'), ('google', 'csv'), ('outlook', 'csv'), ('csv', 'csv')):
            page = self.preview(self.exported(kind).encode(), f'people.{ending}')
            self.assertEqual({(w.kind, w.why) for w in self.in_file(page)}, {('skip', 'Nothing new.')}, kind)
            self.assertEqual([w.notes for w in self.in_file(page)], [[], [], [], []], kind)
            self.assertEqual(self.everyone(), before, kind)

    def test_as_a_login_shown_less_too(self):
        self.client.force_login(self.viewer)
        self.staff_may(people='edit', people_email=False)
        before = self.everyone()
        for kind in ('vcf', 'google', 'outlook', 'csv'):
            page = self.preview(self.exported(kind).encode())
            self.assertEqual({(w.kind, w.why) for w in self.in_file(page)}, {('skip', 'Nothing new.')}, kind)
            self.assertEqual(self.everyone(), before, kind)

    def test_many_go_out_and_come_back_changing_nothing(self):
        Person.objects.bulk_create([Person(first_name=f'Pat{n}', last_name=f'Many{n:04}', role='Aide', phone=f'ext. {n}') for n in range(1200)])
        for room, many in zip(Room.objects.all(), Person.objects.filter(last_name__startswith='Many')[:2]):
            many.rooms.add(room)
        text = self.exported('vcf')
        self.assertEqual(text.count('BEGIN:VCARD'), 1204)
        names = [line[3:] for line in text.split('\r\n') if line.startswith('FN:')]
        self.assertEqual(names[:3], ['Big Bob', 'Ann\\, the second Garner', 'Pat0 Many0000'])          # (in the order of their names)
        before = self.everyone()
        page = self.preview(text.encode())
        self.assertEqual((page.context['found'], page.context['skips'], len(page.context['rows'])), (1204, 1204, 100))
        self.assertEqual(self.everyone(), before)

    def test_the_lists_own_csv_brings_names_of_several_words_back_as_they_were(self):
        Person.objects.create(first_name='Mary Ann', last_name='Van Dyke', role='Art')
        Person.objects.create(first_name='Ann, the second', last_name='Garner, Jr.', role='Music')
        text = self.exported('csv')
        self.assertEqual(text.lstrip(contacts.MARK).splitlines()[0], 'Name,Title,Email,Phone,Building,Room,Equipment,First name,Last name')
        wanted = sorted(Person.objects.values_list('first_name', 'last_name', 'role'))
        page = self.preview(text.encode(), 'people.csv')
        self.assertEqual((page.context['kind'], {w.why for w in self.in_file(page)}), ('People export', {'Nothing new.'}))        # (back into its own copy: nothing to do)
        Person.objects.all().delete()
        self.confirm(self.preview(text.encode(), 'people.csv'))
        self.assertEqual(sorted(Person.objects.values_list('first_name', 'last_name', 'role')), wanted)
        # A list to read has each name once. (Read as a reader copies it out: its letters are drawn in its own font, by
        # number, so its raw bytes never held the words, there or not. Its headings and names are read, then.)
        read = re.sub(r'\s+', '', pdf_text(self.client.get('/people/?export=pdf').content))          # (a long name in a narrow column is broken over two lines)
        for said in (*exports.PEOPLE_READ, 'Mary Ann Van Dyke', 'Ann, the second Garner, Jr.'):
            self.assertIn(re.sub(r'\s+', '', said), read)
        self.assertNotIn('Firstname', read)
        self.assertNotIn('Lastname', read)

    def test_into_an_empty_copy_everyone_comes_back(self):
        wanted = [(p.name, p.role, p.address('school.example', ()), p.phone, sorted(r.pk for r in p.rooms.all())) for p in Person.objects.order_by('last_name', 'first_name')]
        text = self.exported('vcf&photos=1')
        Person.objects.all().delete()
        page = self.preview(text.encode())
        self.assertEqual({w.kind for w in self.in_file(page)}, {'add'})
        self.confirm(page)
        got = [(p.name, p.role, p.address('school.example', ()), p.phone, sorted(r.pk for r in p.rooms.all())) for p in Person.objects.order_by('last_name', 'first_name')]
        self.assertEqual(got, wanted)
        self.assertTrue(Person.objects.get(last_name='Bob').photo)
