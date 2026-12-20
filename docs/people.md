[Geneseeer](../README.md) › [Documentation](README.md) › People

# People

The staff, by building and room, with what each of them is assigned.

![People: the buildings in the panel, and a school's staff with their rooms and equipment](screenshots/people.png)

**On this page**

- [The People list](#the-people-list)
- [Adding and changing people](#adding-and-changing-people)
- [Rooms and the map](#rooms-and-the-map)
- [What a login is shown](#what-a-login-is-shown)
- [Export](#export)
- [Import contacts](#import-contacts)
- [Email addresses](#email-addresses)
- [Phone numbers](#phone-numbers)

## The People list

People lists staff with their building and rooms and their assigned equipment. Each person is based in one building,
in one or more of its rooms (a classroom and an office), or in no building. It is laid out like Inventory: the
buildings at the top of the panel on the left (all of them, or one) and, over the list, **Sort** (last name, first
name, title, email, phone, building or room), **Cards** or **List** (the default), and **Export**.

- The panel is a tree. At its front, **All buildings**, with how many people there are, and the buildings listed under
  it, each with its count (**No building** last, for those based in none). A building chosen is the heading, the other
  buildings standing about it as small rows (folded away behind it past six), and the list is its people. A person
  opened stands under the lines of All buildings and of their building, among the other people of that building: past
  six they fold away behind the person's heading, with a box to find one (and in a building of more than a hundred,
  the box finds them on the server as it is typed). Their page's **Building** line leads to that building's people
  too.
- The **Location** column shows each person's building and their rooms in it (their rooms alone, with a building
  chosen in the panel), and **Contact** their email address with their phone number under it. A column nobody listed
  has anything in is left out. Each of these headings, and **Name**, sorts by both of its things in turn (Name: by
  last name, then by first name; Location: by building, then by room). For Contact: click it to sort by email (the
  heading then says Email), again to reverse, again to sort by phone, again to reverse, and once more for email.
  Reversed, the people with no address or no number come first, which is the quick way to see who is missing one.

## Adding and changing people

- **Add person** over the list adds someone, Edit on or not: the building (the one open in the panel, to begin with),
  then a room of it. With Edit on, rows and cards are editable: name, title, email, phone, building and room, and the
  trash icon deletes someone on Save. What they carry and any login they have go with them; an admin is told first,
  and by the save, what else does: the login by its address, how many files and folders are kept for them, and the
  buildings whose files they manage. A login's own entry has no trash icon: the login it is using would go with it.
- **A building, then its rooms.** A person's room boxes offer the rooms of the building chosen beside them, each by its
  name there ("22 – Lab"), and take a room's number or its name alone ("22") where one room there is called that; a room
  of another building is refused, and the save says whose it is. Choosing another building moves the person: their room
  boxes empty at once, as Save will let those rooms go, and offer the new building's (choosing the first one again puts
  them back). Save says who moved where ("Avery Collins moved to Lakeview HS."), and so does the activity log.
- Equipment is shown as chips. With Edit on, the × on a chip takes it off the person on Save (a portable device is
  removed; a device on the map stays there, unassigned), and **Add** selects a model to add a portable device.
- A person's page shows contact details, their building and rooms, and equipment. With Edit on, the same page edits
  them in place (a **Building** box above their rooms), along with the photo, notes and portable devices, and offers
  **Merge or delete** (one's own page, Merge alone). What someone carries is deleted with them, and devices on the map
  assigned to them stay, unassigned. Merged, the entry kept stays based in its building (or takes the other's, if it
  has none), and the other's rooms in another building are let go, which the save says. Where both have a login, the
  entry kept keeps its own, and the other's goes: if that one had been set up, the save says so to an admin (and the
  activity log, whoever merged them), and whether the one kept is set up. **Add equipment**, over their equipment, adds
  something they carry by its model, Edit on or not: with Edit off it is added by itself, at once, and changes nothing
  they have; with Edit on, with the page's Save.
- For an admin, a person's page also holds the files kept for them (documents, videos, anything to keep safe), under
  **Files** in its panel: **Add files** adds more (Edit off, as soon as they are chosen), and with Edit on the trash
  icon deletes one, with Save. Deleting the person deletes their files; merging two people keeps both sets. And, while
  email logins are on, their **Login** card (see [Accounts and permissions](accounts.md#email-logins)).

## Rooms and the map

- A room is assigned by choosing it in a person's room box, or on the map by adding the person under a room's
  **Occupants**: someone based in another building moves to the room's, the rooms of the one they leave let go, and
  the map's Save says who moved where. Someone based in no building is simply based in the room's. Two people of one
  name are offered with what tells them apart (their title, or else their address), and a name two share, typed alone,
  is asked about rather than taken for either.
- A device on the map is assigned to a person with **Assigned to**, the box under its model at the head of its panel
  (with Edit on).
- A login without People is shown, of who is in a room on the map, their names (and their email addresses and phone
  numbers where it is given those), but no job titles or photos; the guest, as it starts, is shown nobody.

## What a login is shown

Of each person, a login given People sees their name, job title, photo, building and rooms, and what else its
permissions say: email addresses, phone numbers, notes, who has what. What it is not given is left out of the list, a
person's page, the map, the search, the sorting and the exports, and its saves leave it as it was.

## Export

**Export** downloads the list as Excel, CSV or PDF; the Excel and CSV files end with each person's first and last name
in columns of their own, so that imported they come back exactly. It also offers the list as contacts, for an address
book:

| Contacts as | What it is |
|:---|:---|
| **vCard** | One file, a card for each person, which Apple Contacts, Google Contacts and Outlook read; with **Include photos** checked, each one's photo goes in it, as a JPEG |
| **Google CSV**, **Outlook CSV** | In the columns of the sample each publishes for importing |

A contact holds the person's name, title (as job title), this copy's name and their building (as company and
department), their email address and phone number for a login shown them, and their rooms, where it is shown their
building (each with its building's name, "22 – Lab (Main Building)"). Contacts are listed by name, and a file is
written as it is sent, so that even tens of thousands of people, photos and all, start to download at once. In the
CSVs a cell that could run as a spreadsheet formula is marked as text, but for a phone number.

## Import contacts

### What it reads

**Import contacts**, at the head of the **Add person** menu, is for a login that edits People, Edit on or not. It
reads a vCard (2.1, 3.0 or 4.0, any number of contacts) or a CSV: Google's, Outlook's, People's own export, or any
whose first row names its columns. A single Name column written "Last, First" is read as that (unless what follows the
comma is a suffix such as Jr. or PhD). Two contacts of one name are one person listed twice unless their titles or
numbers tell them apart with neither in common, or each has an address of its own.

### The preview

Choosing the file shows a preview, and nothing changes until **Import** is pressed: who would be **added**, who
**updated** (found by any email address the file gives for them, or else by their name, however it is capitalized or
its accents are written) and who **skipped**, and why (no name, listed twice, a name two people share, nothing new).
Those to add come first, then those to update, a hundred at a time; clearing a contact's box leaves them out, and
**Show more** keeps the boxes as they are. The preview also says how many would get an email login, while those are
on.

### What an import changes

An import adds, fills in and corrects, and never empties what the file leaves empty: name, title (a column called
Title, Role or Job Title), building and rooms (by those names, or by their names within the building named beside
them, else the one they are based in), and an email address and a phone number only for a login shown them; a photo in
the file goes to someone who has none.

### Buildings and rooms

Each contact is based in one building: the one a Building column names exactly (as People's own export has it), else
the one their department names exactly (as the vCard, Google and Outlook exports have it, so that importing an export
puts everyone back in their building), else their first room's; rooms the file names in another are left out, and the
preview and the import say so (none of them in the building they stay in, their rooms stay as they are). Someone found
here who is based elsewhere moves there, the rooms of the building they leave let go (but not out of a building the
login is not shown), and the import says so once, as a move; someone moved by somebody else meanwhile is left where
they are, and that is said.

Updating the people already here takes Edit on. A login shown some buildings only adds only those who would be based
in one of them (anyone else it would never see). An address in the file that is in use here is left out, and a usual
address goes as it does everywhere (below): the preview says where someone added or renamed will have none.

### How it is saved

The import is made once, however often it is confirmed, and is refused, the preview shown again, if People changed or
Edit was switched since it was drawn. It is saved a lot at a time, each holding the database a moment, so that other
saves go on while a long one runs; each lot reads its people as they then stand, and what someone else changed
meanwhile is left as it is, and said. It is said and logged as any save of People is, and one that stops part way says
how far it got and shows the rest again. An import that changes anyone already here backs up the data first (listed as
**Before an import**), and says so.

### The file

A file may be 250 MB and 50,000 contacts, in UTF-8 (a stray byte in it is shown as �, and said), UTF-16 or
Windows-1252; a line of it, a photo aside, is read so far and no further. A zip (such as an Excel workbook), a PDF or
XML is turned away with a word on what to send instead, and a photo given as a web address is never fetched. Exported
and imported back, a list changes nothing.

## Email addresses

If Email is empty, the address defaults to first initial + last name at the default email domain, which is set in
Settings → Users & permissions, in plain letters, as a mail system writes them: jnunez@ for José Núñez, lkowalski@ for
Łukasz Kowalski. A name with no such letter (one written in another script) has no default: type the address in.

An address that two people would both be given this way (carkwright@ for Cedric and for Charlotte Arkwright) is shown as
neither's: type the real ones in. While email logins are on, one that a person's login holds stays theirs: if
Charlotte is added, or someone is renamed Charlotte Arkwright, while Cedric logs in with carkwright@, it stays his, and the
save says she has none. Nothing is written into his record for it, so his address still follows his own name and the
email domain, his login with it. A login named with letters the address writes plain (jnúñez@ for jnunez@) holds it
too, and of two logins that hold one address, the one that has been set up keeps it: someone who logs in is never shut
out for a login nobody uses. A login renamed as its address changes keeps its password; their Login card and their own
page say what it was, and the activity log says each login renamed and each let go of.

An address another person already has typed in (however it is capitalized), or that a login is named by, cannot be
typed in for anyone else, whether email logins are on or off, wherever it is typed: "That address is already in use".
What is no email address is refused as such first ("Enter a valid email address"), whatever account may have that
name.

## Phone numbers

A phone number is a number or an extension, typed as it is dialed. It is also found by the search box, shown with a
room's occupants on the map and included in exports and map files.

---

**Previous:** [Inventory and models](inventory.md) · **Next:** [Downloads](downloads.md)
