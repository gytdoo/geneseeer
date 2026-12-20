[Geneseeer](../README.md) › [Documentation](README.md) › Using the app

# Using the app

What every page has in common: the bar at the top, the panel at the left, Edit mode, the links between pages, and how
it all fits a phone.

**On this page**

- [The bar and the search](#the-bar-and-the-search)
- [The panel](#the-panel)
- [Edit mode](#edit-mode)
- [Links between pages](#links-between-pages)
- [Keys](#keys)
- [Phones](#phones)

## The bar and the search

The bar at the top has the sections a login's permissions open (**Map**, **Inventory**, **People**, **Downloads**
(called **My files** for an email login that has them, which it opens on), and **Settings** for admins) and a search
box that searches buildings, devices, wall jacks, rooms, people, models, files and the contents of carts and storage.
Press `/` to jump to it, and type it as you would say it: `printer`, `room 111`, or `library` and a few letters of the
building it is in.

What is found is listed in parts (Rooms, Devices, People), each under its name and how many it holds, and the part that
answers best comes first: `101` finds the rooms 101, and after them the devices named for it. In each part, what is
named as typed comes first, then what begins so, then what has it in its name. Each result is drawn as it is in the rest
of the app (a room in its color, a person's photo, a device's badge, a model's picture), with what it is beside its name
and where it is under it, and with what was typed marked. A device or a person found by other than its name says by what: its
serial number, its model, its MAC address, what it holds, someone's phone number.

Where several kinds are found, the first five of each are listed, and **Show more** lists the rest, twenty of a kind at
the most (`20+`: type more to narrow them down). At the foot, **See all in** leads to everything that matches, as a list
in Inventory and, when someone was found, in People. The arrow keys move through the results, Enter opens one (with none
chosen, the first) and Escape clears the box. A result opens the item where it lives: a location on the map, a person's
page or a model's page (a device, for a login without the map: its row in Inventory).

Where the window is too narrow for all of it, the bar gives way a piece at a time, each piece staying as its icon.
The search box narrows first, to where its words still fit. Then the account shows as its initials, and Undo and Save
as their icons. Then the organization's name is set smaller, and on two lines, and after that it makes way for the
sections' names (the logo stays). Then the sections show as icons, which leaves the name its room again; then the
name goes too, and last the word Edit. The bar measures what it needs rather than going by the window's width, so a
login with fewer sections keeps their names in a narrower window. It keeps room for Undo and Save whether or not they
are out, so turning Edit on moves nothing but the search, which gives them their room as they slide out and says the
same words before and after. A tablet has this bar; a phone has one of its own ([Phones](#phones)).

The account button at the right says who is logged in: an email login by their first name, any other by its username,
with **Admin** under an admin's alone. It opens a menu that says who is logged in, with **My profile** (an email
login's), **Change password**, **Theme** and **Log out**; on a phone, **Help** and an admin's way to **Settings** too.

**Theme** is how this browser shows the pages. **Auto** follows the device, light or dark, and changes when it does;
**Light** and **Dark** stay as chosen. The browser keeps the choice, not the login: a phone can be dark while the
computer at the desk is light, and the login page already has it. On a dark page the map is dark too: each room's color
is deepened and each cable's lightened, so both are told apart as they are by day. What is printed is always light.

![The map of a school's first floor in dark mode: the rooms and the cables keep a color of their own each](screenshots/dark.png)

## The panel

### The stack

With several buildings, the map's panel lists them at its top, the one shown full size; a building with several floors
has them as a row of buttons under its name, the one shown marked. A building chosen opens on the floor last looked at
there (else its first), and so does a building opened from another page or from the search.

Every page's panel works the way the map's does: a stack. At its top are the page's choices, the one open full size
where it stands among them and the others as small rows, one press away: on the map the buildings, on Inventory and
People the buildings with All buildings, on Downloads its collections, in Settings the sections (one list). Where
there are more than six (a district's buildings), they fold away behind the heading: pressing it unfolds them under
it, with a box to find one in when there are many, and pressing it again folds them. What is a level down is listed
under the stack as small rows (Inventory's types; Downloads' tags, models, buildings and people): chosen, one becomes
the heading, with the others at its level about it, and the heading above shrinks into a line at the top of the panel,
which leads back up. Only the lines (up) and a heading that folds its level carry an arrow. A model's and a person's
own pages carry the same lines over their headings.

Inventory's Location (on the map, in carts, with people, in storage) narrows whatever is open, so it is a list of its
own under the stack, the choice in force marked. Every list of the stack is in order of name, so a filter changes its
counts and never its order (names are in one order everywhere: 2 before 10, capitals with small letters, an accented
letter with its own).

> [!TIP]
> At the foot of every panel is the page's **Help** (on a phone, at the foot of the page, under its list, where
> **Help** in the account menu leads; on the map, of its sheet): opened, it stays open from page to page until it is closed.

### Its width

The panel is as wide as it was left. Drag its edge (the line between it and the page) to make it wider or narrower,
from 280 pixels to half the window (640 at the most); a double-click on the edge puts it back as it starts (344
pixels, and less in a window under 1,280, down to 280 at 1,200). The width is the same on every page, kept by the
browser, and in place as each page is first drawn. From the keyboard, Tab to the edge: the arrow keys move it, Home
and End make the panel as narrow or as wide as it goes, and Enter puts it back. While the edge moves, what is beside
the panel keeps its place (the panel covers or uncovers it) and is laid out once, as the edge is let go: a long list
shown whole takes a moment then (People's 1,883 rows, under a second, where they become cards), and none while the
edge moves.

Everything in the panel fits the narrowest; where the room runs short, a device's picture at its heading is drawn
smaller, and a job title gives way before a name. The map's forms follow, in a panel as narrow as a window of 1,200
pixels starts with: a line's label stands over its box, an occupant's job title is left off, a cable's two ends and a
link's name and address take a line each, and the picture leaves the heading's boxes its room. (While a device is
edited its picture is drawn small at any width: its name, model and type are boxes then, and a model's name is long.)

### How it moves

The stack moves as it changes, so that where each thing went can be followed: a row that is chosen grows into the
heading where it stands, rows that go close up where they stood (the others of a long level fold into its new
heading), and rows that come open out. A filter (Inventory's Location) moves only the rows it adds or takes away, and
the choice in force takes its color as the one before gives it up. It moves the same when the choice leads to another
page: a Settings section, a model or a person opened from a list, a line back up from their pages; there it moves
within the height it ends at, and what is under it (a person's details, their files) stands in its place from the
first. With "reduce motion" set on the computer, nothing moves.

## Edit mode

An account that can change something on a page has an Edit control at the right of the bar at the top (an admin, on
every page). With Edit off, what a page shows is only read (adding still works), and a button that only Edit can use
is not shown grayed out: it is drawn when Edit is on, and where a page calls for it the words **Turn on Edit** stand
in its place. Turn it on and it takes the highlight
color, as does the line under the bar, and **Undo** and **Save** slide out from under it while the search gives way;
turn it off and they slide back in. (On a phone, whose bar has no room for them, they take a line of their own,
which comes down from under the bar, what is under it moving down with it, and goes back up under it; over the map it
comes down as a curtain does, and what is on the map stays where it is.) The switch itself says Edit on and off and keeps its
place and its size; and for a login that may change something somewhere, its place is kept, empty, on a page where
nothing can be (an email login's map), so the bar never shifts.

- Editing happens in place: with Edit on, a page shows the same content in the same layout, as fields. This applies to
  the map's side panel, the Inventory and People lists and cards, and person and model pages. Edit is for changing and
  deleting what is there: **adding** to a list needs no Edit (placing on the map does). Add person, Add model, a person's **Add equipment**, **Add files**
  wherever files are kept, every Add in Settings (a building, a floor, a room type, a device type, an account, a
  backup location, Back up now and Upload; importing a new building), and importing a catalog file on Inventory, are
  offered to whoever may add there, Edit on or not.
  (What is added to a model's own record, its links and supplies, is editing that record.)
- What marks a thing is pressed to change it. A color is changed in its swatch; a photo, a model's picture or the logo
  is clicked to choose another (the one chosen shows at once, and the × at its corner takes it off); a device type's
  badge opens its color and the icons to pick from. Nothing appears elsewhere to do it.
- Save and Undo act on the page being edited. On the map that is everything changed there since the last save: what
  was moved, reshaped or routed, and what is typed into the side panel. `Ctrl+S` saves, and so does Enter in a box (in
  an Add form's box, it is that form's Add), on every page. In Notes, Enter begins another line, and notes keep the
  lines they are typed on.
- What is being changed is in sight whole: Notes, and the names in a list or at the head of a panel, fold onto as many
  lines as they take, and their box is as tall as they are.
- A save says what it did, by name: who or what was added (a person or a model, with a link to its page), changed,
  merged or deleted, and what a deletion took with it or let go of (a person's login and files, the people based in a
  building, the building an account managed the files of). The same words go into the activity log, with who saved.
  Where the page's own message is out of sight (far down a list, or on a phone below the panel) it is said under the bar
  as well.
- If a save fails, the reason is shown under the control and the entered values are kept.
- Leaving a page with unsaved changes asks whether to save, discard or keep editing.
- Anything drastic asks first, in the app's own dialog: deleting something (on the map, or rows marked for deletion when
  a page is saved, saying what goes with each), merging one entry into another, undoing more than one typed change,
  restoring or deleting a backup, putting part of one back, removing a deleted file from the backups, shutting the
  server down, logging out every other session.
- A page or panel left open while someone else edits the same thing does not put their work back to how it was. A list
  sends only what was changed in it, and so does what Downloads has open at its own level (a file, a folder, a tag); a
  change to a row that someone else deleted meanwhile is refused, and says so. Where one thing is saved whole (an item
  on the map, a person's page, a model's page, the Server and Backups sections) and someone else has changed it since, the
  second save is refused and says so. What is moved on the map is held to the same: a thing moved on one page and
  moved by someone else meanwhile refuses that page's Save (their rename or note of it does not).
- Closing or reloading a page with unsaved changes asks first, and text typed while a save is in progress is kept.

> [!NOTE]
> The Edit setting is remembered between pages. It prevents accidental changes; it is not a permission. What a login
> can change is determined by its permissions, on the server.

## Links between pages

On the pages and in their lists, a room, building, device, person or model that is mentioned is shown as a chip that
links to it: a room in the color it has on the map, a device with its type badge, a person with their initials or
photo. Rooms, buildings and devices open on the map; people and models open their pages. The map's side panel names
what it mentions as plain links within its sentences.

## Keys

| Key or gesture | What it does |
|:---|:---|
| `/` | Jumps to the search box |
| `Ctrl+S` | Saves the page being edited, on every page |
| `Enter` in a box | Saves too; in an Add form's box, it is that form's Add; in Notes, it begins another line |
| `←` and `→`, with a file open in Downloads | Go to the file before it and the one after it |
| Dragging the panel's edge | Makes the panel wider or narrower, from 280 pixels to half the window (640 at the most) |
| A double-click on the panel's edge | Puts the panel back as it starts (344 pixels, and less in a window under 1,280) |
| Tab to the panel's edge, then the arrow keys | Move the edge; Home and End make the panel as narrow or as wide as it goes, and Enter puts it back |

The map has keys of its own: see [Keys and gestures on the map](map.md#keys-and-gestures-on-the-map).

## Phones

<p align="center">
  <a href="screenshots/phone.png"><img src="screenshots/phone.png" width="260" alt="The map on a phone, with a classroom open in the sheet below it"></a>
</p>

Pages do not scroll sideways on a phone. Filters open as a sheet from the bottom of the screen, lists become one card
per row with labeled values (**Sort**, an icon beside **Add** over the list, orders them: cards have no headings to
press), and on the map the selected item appears in a sheet below the map. On a tablet or in a narrow window a list
that has room for its columns stays a table, and one that has not becomes cards with their values side by side.

The sheet is drawn up or down by its grip or its heading to any height, up to where the map's tools and a strip of the
map still show, and stays where it is let go (kept, like the panel's width on a computer); what scrolls in it keeps
scrolling. Let go near the bottom, it folds to one line, the name of what is open, which a tap opens again to where it
was; the grip, tapped, folds and opens it, and a fling carries it on. While the sheet moves the map holds still, and
settles into the room left once the sheet is at rest.

**Layers** opens as a sheet over the panel's, the map in sight over it; **Close**, or its button again, puts it away.

With Edit on, the edit tools share the one line of the map's tools: the zoom buttons and Print step aside (a pinch
zooms), and Rotate, Layers and Measure stay where they stand. A form's foot (Move, Delete) stands at the form's end in
the sheet, where on a computer it stays in sight at the panel's foot; and in the tables of ports a port's number and
its status, which are pressed, are a finger tall.

The choices about the heading of a page's panel (the other buildings, the other collections, the other sections of
Settings), and a long list of them
that stands open there on a computer (People's buildings), fold behind the heading on a phone: a tap on it unfolds
them, and the page follows the window as it is resized.

A phone's bar holds only what a finger can press: the sections as icons, the search as a magnifier that opens over
the bar when pressed, Edit, and the account button, whose menu holds Settings for an admin. It stays on one line down
to 320 pixels: the logo gives way first. A bar is a phone's where it has no room to be anything else, which it
measures: a tablet held upright, and a phone turned on its side, have the bar a computer has, with Settings among the
sections, a box to search in, and Undo and Save in the bar itself.

---

**Previous:** [Running it on a server](server.md) · **Next:** [The map](map.md)
