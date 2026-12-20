[Geneseeer](../README.md) › [Documentation](README.md) › Interface design

# Interface design

How the interface is built, so that it stays one thing: the design core every page is made from, what keeps pages
fast, and the conventions for adding to it.

**On this page**

- [The design core](#the-design-core)
- [Kept fast](#kept-fast)
- [Adding to the interface](#adding-to-the-interface)
- [Interface conventions](#interface-conventions)

## The design core

The interface is built from one set of values and one set of pieces, in `inventory/static/ui/`:

- `tokens.css` names every color, size of type, space, corner, shadow, layer and timing. An installation's two colors
  (Settings → Appearance) are `--main` and `--highlight`; every tint is mixed from them there.
- `dark.css` gives the colors among those names the values of a dark page, and nothing else. Every page's head asks for
  it after `tokens.css` under a condition (`{% look %}`): while the device is dark, until a browser chooses a **Theme**
  in the account menu (the cookie `theme`); then always, or never. On a screen only, so paper is light. No other
  stylesheet, template or script knows which theme a page has: each asks for a color by its name. The server works an
  installation's two colors out for the dark page as it does for the light one (`appearance.night`: the main color made
  lighter, its hue kept, until it is seen on the dark surface and white is still read on it), and each kind of cable's
  (`appearance.cables_by_night`). A room's color is worked out by the stylesheets, where it is drawn (the plan, the
  legend, a list's dot): a share as light and a share as strong as it was chosen (`--room-light`, `--room-strength`,
  both whole by day). What the map draws to stay takes its colors from the stylesheets, not from its script, so the map
  changes with the page and prints as by day.
- `core.css` draws plain HTML in the app's way (a button, a box to type in or a table written with no class is already
  right) and defines each piece once: the head of what is open and the trail of layers above it, tiles, facts and
  lines, the list, cards, menus, the dialog, tags, mentions, notices.
- `frame.css` is the frame every page stands in: the bar across the top, the panel (what is open, where it is, what
  narrows it) with its edge, and the stage (the thing itself: the map, a list, a form).
- `stack.js` is the panel's stack as it moves, a level down and back up (the map's panel moves the same way, and so
  does a new page reached from the stack, from what it was, kept in the tab), with the core's values and timings that
  scripts are told. It is loaded first, in the page's head; `ui.js` and the scripts that draw a page (the map's) come
  at the foot of its body, before anything is painted, and what else a page adds is deferred.
- `ui.js` is how the pieces behave: the search, the dialog, menus, the panel's edge, Edit with Undo and Save, saving a
  page, narrowing and sorting lists, keeping the stack for the page a choice of it leads to, rows that open what is
  under them, pictures and icons that are picked where they are shown, and saying aloud (to a screen reader) what a
  save, a sort or a narrowed list did.

Pages hold no values of their own and make no pieces of their own: they ask for a piece by its class. The map has
pieces only it uses (markers, labels, handles, the compact table of a switch's ports), kept in `map.css` and drawn
from the same tokens; the few sizes the map library must be told in pixels stand in `map.js`, each the size its token
says. `/design/` in a running copy (for admins, and linked from nowhere: a page for development and for
`testing/behavior.py`) shows every shared piece in every state.

`testing/automated/test_design.py` fails on a color, a length (fixed, or one that follows the text or the window) or a
duration written in a stylesheet other than `tokens.css`, on a color or a movement's length written in a script, on a
`style` attribute that is not a custom property, on a class that no stylesheet knows, on a part's own value given the
name of a token (a part may have values of its own, `--gap` or `--size`, under names of their own), and on a tint that
could not be read on what it is written on, whatever two colors an installation chooses, on a light page and on a dark
one. `dark.css` is held to the names `tokens.css` has and to colors alone (with those two shares). The stylesheets are
layered (`tokens.css` gives the order), so a later layer wins without having to out-shout an earlier one.

## Kept fast

The same tests hold the interface to what a browser can do quickly, because each of these was measured making pages
several times slower to draw than they need be:

- **Every rule can be filed.** A browser files a rule under the last thing its selector names (a tag, a class, an id,
  an attribute) and tries it only on elements of that kind. A rule that ends in a list (`:where(h1, h2)`,
  `:is(a, button)`), in `*` or in a bare state is tried on every element of every page. Each thing listed is written
  as a selector of its own (`:where(h1), :where(h2)`); the few exceptions are named in the test.
- **`:has()` is never asked of what holds a list or a page** (`.listing`, `.stage`, a `form`): the browser asks again
  each time anything inside changes, and draws all of it again. Of a row, a cell or a chip it is fine. Where a
  container must know something about its contents, the template or `ui.js` says so with an attribute (`data-changed`
  on a row that holds a change).
- **A movement is given only to what is shown.** An animation on something a browser is not drawing (the box of a menu
  that is shut) never ends, and the page is drawn again sixty times a second for it: a menu's arrival is declared on
  `details[open] > .pop`, not on `.pop`. `testing/behavior.py` leaves the main pages alone for a second each and fails
  if one is not still.
- **Nothing is measured before the page is drawn.** A script that asks how big something is while the page is being
  made has the whole page laid out on the spot. `ui.js` and `map.js` measure when the browser has just laid out anyway
  (a `ResizeObserver`), and all of one kind of thing in one pass, never one after changing another. The one exception
  is the panel's stack on a page reached from one of its choices (below): it is measured once, as soon as the panel
  has been parsed, when the bar and the panel are all there is to lay out.
- **Going from page to page is not a movement.** The new page is simply there, with the bar and the panel where they
  were. Only the panel's stack moves, when one of its choices (or a model or person opened from a list) led there, as
  it would have moved in place: `stack.js`, loaded first in the page's head, keeps the panel out of sight until it has
  set the stack moving, so that the first frame painted is where the movement starts, never where it ends.
- **What a page has hundreds of does not ask a box of its own its width.** The cards of models are laid out by their
  grid, as many to a row as fit and never fewer than two (`@media` only sets them closer on a phone), not by a
  question asked of each card's box. Rows of a list become cards by the room of the list (one container, `.tablewrap`,
  which every cell of it asks): measured, that costs a few milliseconds more on a page of a hundred rows than asking
  the window did, and twice as much where thousands of rows cross the line as the window or the panel is resized
  (about half a second more on this machine, once, at the crossing). A measured box is otherwise for the few things
  that really go by their own room: a card of settings, a help block, the model picker, the map's toolbars.
- **What tells the bar is said, not looked for.** Save and Undo follow an event (`tracked`) that a page's form and the
  map send when what there is to save or to take back has changed; nothing looks on a timer.

## Adding to the interface

Adding to the interface, so that it stays one thing:

1. A new page extends `base.html` and fills `panel` and `stage` with pieces that exist: look for them on `/design/`
   before writing anything.
2. A piece that does not exist yet is added once, to `core.css` (and to `ui.js` if it does something), with a sample
   on `/design/` and a line under [Interface conventions](#interface-conventions) below. It takes its values from
   `tokens.css`; a value that is not there yet is named there first.
3. Then `geneseeer test design` (the guard), and in a browser `testing/crawl.py`, `testing/behavior.py` and, for the
   map, `testing/maptools.py` (see [`testing/README.md`](../testing/README.md)): the first says whether anything was
   written outside the core, the others whether the pages still hold together and still do what they did.

## Interface conventions

### Every page is the same two columns

A template fills in `panel` and `stage` (`base.html`). The panel begins with its stack (`_levels.html`, as `stack.py`
gives it: the lines that lead back up, each a layer above, and the heading of what is open among the choices at its
level); a page that is one form while editing opens it in `before` and closes it in `after`.

### The panel's width is the reader's

Its edge, `.sizer` (`base.html`), is a narrow strip astride the line between the panel and the stage (beside it, over
the stage, where a scrollbar takes room at the panel's edge), taken only by a press on it (`ui.js`); the width it
leaves is `--side` on the page, as `stack.js` puts it there before anything is drawn (kept by the browser: `side`),
and nothing on the panel itself, so that only a computer's frame gives the panel a width; `frame.css` holds it between
`--side-least` and `--side-most`. What a panel holds is drawn to fit the least: a part that needs to give way asks the
panel's own width (`@container (max-width: 19rem)`), never the window's. In a panel that narrow a line's label
(`.line`) stands over what it labels, as a fact's does, on every page, read or changed: a value has the panel's width
for its words, and a box is as wide as a box is anywhere (`core.css`). As the edge moves the stage keeps its size
and place (a margin takes up what the panel gives or takes), and the panel and its edge stand over it (`--z-panel`):
nothing beside the panel is laid out again until the edge is let go, so a list switches between rows and cards once at
the most. The edge says so on the strip (`sizing`, then `size` with the width at each step, then `sized`): the map
holds still too (its box reaches on under the panel) and is told its new size once, at the end (`map.js`, hold), as it
is for a phone's sheet.

### Every page begins with its bar

Every page begins with its bar (a `listbar`, the same height whatever it holds). At its left what the page holds: a
count (a bold number and what it counts), or where there is nothing to count how it stands (Server: Running;
Appearance: this installation's logo, name and colors), with the tags that go for the whole page. At its right what
acts on the whole page, in one order: the main action (Add, Back up now, Restart), then filters, Sort, the view,
Export. What a page is, is said in its panel (the heading, and Help), never in a line of its own above its content.
Sections further down (a card, a list among others) have a header of the same shape: its title and tags at the left,
its actions at the right.

### Each thing moves as what it is

Each thing moves as what it is (`stack.js`): a row of the stack changes size and color where it stands, closes up as
it goes and opens out as it comes; a list that comes or goes whole does so as one, with its title; what is under the
stack and belongs to what is open (a device's details) comes in with its heading, unless the same words stood there
before. What stays put whatever is open is marked `data-fixture` (the note that editing is off, a phone's button for
the lists): it never comes in, and opens out or closes up only between a page that has it and one that has not. A
title in the panel is the stack's only as the title of a list of its rows (a thing's files, standing over such a
list, are no part of it). A notice of how things stand is simply there; only news (a notice with `role="status"` or
`"alert"`: what a save just did) arrives.

### How something stands is said once

Chosen is `aria-current`, pressed `aria-pressed`, sorted `aria-sort`, open `open` or `aria-expanded`: the stylesheet
draws from the same attribute a screen reader is told. What every setting does is not said on each: a setting takes
effect as it is saved, so only one that waits says when (`Applies after restart`, at the end of its own note; never on
the card, where the ones that do not wait would have to say so). A column's word is not said again in its cells: a box
under the heading Hidden is a box alone, named for a screen reader by its `aria-label`.

### Help

A control is explained in one line at most. Longer guidance goes in the page's help, one to a page, in its panel's
foot: `{% help %}…{% endhelp %}` in a template's `{% block foot %}`, `helpBlock(html)` in `map.js` (whose foot has it
whatever is open in the panel). The foot (`.side > .foot`) holds what is about the page as a whole and not about what
is open in it: the help, and over it Downloads' storage. It is written after the panel and stands under it; on a
phone, where the side column is no box (`display: contents`) and the frame is one column, it stands after the stage,
so that what was come for is not kept waiting by it (the map's, a sheet under the map, keeps it in the sheet). There,
at the foot of a page that may be long, the account's menu has the way to it (`_helplink.html`: `.if-narrow`, drawn
only where the frame is one column; pressed, the help is opened and brought into sight, `ui.js`). The
keyboard still meets it right after the panel, as the page is written: `reading-flow` is not used to say otherwise,
because with a column that is no box Chromium then passes over the whole stage. It is no part of the stack, and
nothing moves it but the panel's end. It is called Help everywhere, and written as short terms, each with one plain
sentence (a `<dl>`), steps as a list, a topic of its own under an `<h3>`, and no more than the page needs. Left open,
it is open on every page until it is closed again: across pages, when Edit is switched, and when the map's panel is
drawn again (the `help` cookie, read by both). A script reads and keeps cookies only through `UI.cookie` and
`UI.setCookie`, which name them as the page says this installation's are named (`data-cookies`): never by a name of
its own.

### Menus and disclosures

Anything that opens is a `<details>` element, either `.menu` (a button with a floating box: Add, Sort, Export, the
account menu, the map's Layers) or `.fold` (a pill that expands in place: help, a floor's tracing image). The floating
box is `.pop`, with `.choices` for a list to pick from (a box to check among them, `label.check`, goes with the choice
over it: a vCard's photos) and `.form` for a short form. A box opened from a row of a list is a `.pop` with the
`popover` attribute and a button with `popovertarget`: the browser draws it over everything, so the list's edge cannot
cut it off, and the stylesheet stands it under its button. On a phone the map's Layers is a sheet from the foot of the
screen, over the panel's and with a `.sheethead` as the lists' sheets have (`map.js` gives its box the `popover`
attribute there): what is switched in it is seen on the map over it.

### Changed where it is shown

While editing, the mark of a thing is what is pressed to change it. A color is `<input type="color">`, which is drawn
as its swatch. A picture is `label.pic` around the picture as it is otherwise shown, in `span.picked` with a
`label.drop` × where there is one to take off; `ui.js` shows the file chosen in its place. A type's badge is
`button.badge`, which opens its color and `.icons` (the icons to pick from, filled in by `ui.js` from the page's
`#icons`). A list keeps its columns: none is added for a color or an icon while editing.

### Choosing a file

A box for a file is `label.filepick` around it, which says on itself which file was chosen, and says at once one too
large to send (`data-most`, `ui.js`). `label.filepick.dropzone` takes a file dropped on it as well, as though picked,
and is marked while one is held over it (the setup page's restore).

### A model box

A model box (`input[data-pick="model"]`, filled by `picker.js`) is followed by a hidden box of the same name that
holds the number of the model picked into it (empty for text used as typed). The two are sent together (a row of a
list sends every box of a name it sends one of), and the server reads them with `models.picks`, which refuses a page
that sends a box alone as out of date. The server goes by the number: text is used only when none was picked, and then
exactly as it is written (`Product.match`); a box sent empty is no model, whatever number came with it. The map's
forms keep the number the same way (`model_id`, `c_model`). Undo puts the number back with the name: on a page,
`picker.js` puts back what the page drew in the hidden box (a browser's reset leaves a hidden box as it was last set);
on the map, the box and its number are one step.

### A box that finds people

A box that finds people (`input[data-finds]`, `names.js`; Downloads' Add a manager and Users' Whose): it asks the
server as it is typed (`downloads_page.finding`), never carrying everyone in the page, and lists a few of those it
finds under it (a `.pop` popover), each with their face, initials or the account icon and a line about them. With a
hidden box after it, it is one choice, whose key goes there as a model box's number does; otherwise each one picked is
handed to the page (the event `picked`), which shows it where it will stand. Enter takes only the one reached with the
arrow keys (none is, at first), so a name two people share is never taken for one of them unasked; one that can't be
picked is listed muted, with why, and passed over. Esc shuts the list alone.

### Any number of something

A row of boxes for each one there is, and one empty row for the next, in an element marked `data-more`. `ui.js` adds
another empty row as the last is typed in (or picked into), and Undo takes the added rows away. A row left empty is
nothing: the server passes over it. A model's links and its supplies are kept so. Nothing is typed as lines of text
for the server to take apart.

### Dialogs

The app never uses the browser's `alert` or `confirm`. `window.ask(text, {title, ok, danger})` resolves to true or
false and `window.tell(text, title)` reports something (`ui.js`). A button that does something drastic carries
`data-ask` (and optionally `data-ask-title`, `data-ask-ok`) and is asked about automatically; with `data-ask-password`
the dialog also takes the admin's password, which the server checks (`security.confirm_it_is_you`). A choice that
belongs to that one press is made there too, not in a box elsewhere on the page: `data-ask-also` is the name it is sent
by when checked, `data-ask-also-said` what checking it means (a backup's server settings, at Restore).

### Every list is one list

`section.listing` with a `.listbar` (how many, then Add, Sort and whatever else acts on the whole list, from
`_listtools.html`), a `table.list.stack` whose rows become cards where the list has less room than its table needs,
and headings that sort. A list the server sorts and pages takes a `sort` query parameter (`?sort=name`,
`?sort=-name`): its keys are defined beside the page's view and `{% th 'name' 'Name' %}` renders the heading. A list
that is all on the page is sorted there: `{% sorter 'Name' %}`, and where it is its page's own list it has the Sort
menu of those headings in its bar, `{% sortmenu 'table-id' 'Name:ascending' 'Size' %}` (a phone draws a list as cards,
which have no headings: the menu is then what sorts it, and nothing stands over the cards. A list sorted on the page
that has no menu, being one of several on its page, keeps its headings in a line over its cards, to sort by: the
table's `id`, which the menu names, is what tells the two apart in `core.css`). A list draws the columns in which a row it draws says something: its view asks
`pages.columns(rows, sort, qty=lambda row: …)` of each column that may be empty, and the template draws that column's
heading and cells under `{% if cols.qty %}` (a list of access points has no Quantity and no Specs, and their room goes
to the columns that are left; while editing, a box is something to fill in, and the column a list is in order by is
drawn whatever it holds). A building that is chosen is named in the panel, and not again in every row; so is a
type, whose cards stand under no line of their own, and a model, at its own level in Downloads. One thing has one name in every list (Name, Quantity, Location, Specs, Notes; In use), and a list's count
says how many and of what ("130 items"). What a list's
bar has stands in it however many rows it lists, one or none included, and
with a filter or a tag in force: nothing in the bar moves from under the pointer as the list is narrowed. On a phone
Sort is its icon, beside Add. An Add form is a small template (`_addperson.html`,
`_addtype.html`) inside the page's one form; nothing is added from a row at the foot of a list. (The map's panel is
narrower than any list: a switch's ports are a compact table of its own, `table.ports`, with the same headings that
sort.) Where a row holds a list of its own (a building, its floors), the pair is one `tbody.group`: the row, with
`a.opens[aria-controls]` at its head, and `tr.under` beneath it, hidden until the row is opened (`ui.js` keeps what
was open across a Save or a sort).

### A file and what it shows

A file is known by its mark (`.filemark`, its content in `_filemark.html`): its kind's icon (`icons.of_file`), with its
ending under it where there is room (a card, a preview's place), and, of a picture that may be shown, a small copy of it
laid over that (`links.thumb`). One that does not come is taken away by `ui.js` and the icon is there under it, so no
list ever shows a broken picture. The mark is a link to the file
wherever its name is one, and with Edit on, where its name is a box, it is the way to open it. Downloads' Cards
(`_filecards.html`) are a model's card with that mark filling the frame (`.shot.full`).

Open, a file has the stage (`_preview.html`): the bar every list has, with the ones before and after it (`.steps`), how much
there is of it and what can be done with it; under that, what it shows (`.preview`), or an `.empty` that says why not. Its
height is known before it comes (a picture's from its first bytes), so nothing under it moves as it does.

### Mentions

`{% ref thing %}` renders a room, building, device, person or model as a linked chip. Use it wherever a page names
one. (The map's panel, which `map.js` writes, names them as links.)

### What the search finds

The bar's search (`search.py`, `ui.js`, `#findresults` in `frame.css`) lists what it finds in parts, a kind of thing to
each, under the panel's label with its count. A label stays in sight while its part is gone through, and the way to the
whole lists stays at the foot. A result is a thing in a row (`.what`), drawn by the server with the mark that thing has
everywhere else, so that a kind is told at a glance: its name, what it is beside that, an address or a count at the
line's end, and under them what it was found by, where it is and who is in it. What was typed stands in `<mark>`
wherever it was found, so a result never leaves its reader wondering why it is there.

The order is the search's own (`search.rank`): called that, begins so, has it in its name, found by something else. The
parts stand in the order of their best, then each part in the same order. A part that was cut says so (`20+`) and gives
no number it does not know.

### Editing in place

With Edit on, a page renders fields where it otherwise renders text, inside one form saved by the Save in the bar.
There are no separate edit forms. Rows and cards of a list, the sections of Settings, and each part that holds a box
of what Downloads has open at its own level (a file, a folder, a tag: `_file.html`, `_folder.html`, `_headname.html`)
are marked `data-row`: of what is inside them `ui.js` sends only the fields that were changed (a box that was
unchecked is sent empty), so field names must be unique on the page and a save must change only what it is sent. The
map's side panel does the same (`changedOnly` in `map.js`). A page that shows the whole of one thing (a person, a
model, the Server and Backups sections) has no rows and sends every box: it is drawn with a mark of how the thing stood
(`pages.seen`, in a hidden box named `…seen`), and its save is refused if the thing has been changed from somewhere
else since (`pages.as_seen`), so a page left open does not put back what was changed meanwhile. What a change takes
that is no change itself (the admin's own password) is no box of the page: the server says the save needs it, and
`ui.js` asks for it in the dialog and sends the save again with it (`confirm-password`).
`testing/automated/test_forms.py` saves every such page from the names its template gives.

With Edit off a page draws what can be done then. A setting is read as what it is set to: its words, the mark it has
elsewhere (who a file's link lets in), or its box with the fieldset round it disabled, which `core.css` draws as the
words in it. A choice of a few is not drawn as its buttons, which look ready to be pressed.
A button that only Edit can use (a backup's Restore and Delete, Restart and Shut down, a file's Replace) is drawn with
Edit on, never grayed out to wait for it: a grayed button says why only to a pointer held over it, which a phone has
not. What says it instead is the note at the head of a Settings
panel, which names what Edit is for on that page (`_settingspanel.html`), and, where the page itself calls for the
control (a restart that is waiting, an update that is ready, a looked-at map file that would replace a building), the
words "Turn on Edit" in the control's place: `<button type="button" class="link" data-edit-on>`, which turns Edit on
(`ui.js`). The page is drawn again as it does, so what the words stand in has to be there on the page drawn again:
a map file looked inside has an address of its own for that (`?looked=`, the answer to its form being a redirect
there). Edit is a guard for people and no lock: what is allowed is decided on the server by permissions and
passwords, whichever is drawn. A button that waits for something other than Edit (a backup's Download, from outside
the network) is still drawn, disabled, with its reason.

Turning Edit on moves nothing but what it adds. What is read in a heading, in a line of what is known, on a page of
Settings or in a row of a list is a box in place: a small one, set round the words it changes, so that they stand where
they were read and their line is as tall as it was (`core.css`, "a box in place": `--tall`, `--air` and `--drop` say how
tall it is and how far in its words start, `--out` and `--over` how far its edge stands out from them). What opens to be
filled in, a form of its own (`.pop`, a dialog), has boxes of the full size, wherever it opens, and under a finger every
box has. What Edit puts at a line's end (Delete, at a row's) has its room there while the line is only read, for whoever
may edit: `th.end.kept`, over a cell that is empty then. The row being read far down a long list stays where it stands in
the window, however much taller the rows over it are with boxes in them (`ui.js`, `redraw`; `stack.js`).

A list being edited keeps the shape it is read in. Its headings say what share of it each column has (`third`,
`quarter`, … `tenth`: `{% th … cls='fifth' %}`), read and edited alike, and the one that says none has the rest, so that
each stands where it stood. A list that gains columns as it is edited takes them after those that are read (Inventory,
whom a thing is assigned to and its notes; Downloads, tags and notes): its last column is then another one, and the page
works out which has no share (`pages.shares`). Settings' buildings take theirs between the name and the counts, which
keep the list's end. Three things are not held still: a column that comes in between others where nothing in it was
recorded (Specs) pushes those after it; a row is as tall as its boxes, and a box shows all it holds; and where the list
is short of room (a window narrower than 1440), its boxes ask for more than its words did, and it shares out what there
is. A box in a row asks for the room of what it says,
`size="{{ p.role|chars }}"` (as many letters as it holds, within a least and forty), so a column of long names is wide,
one of short titles is not, and the list shares its room out as it does when it is read; a list to pick from asks for
its longest choice. A box never changes width as it is typed in: nothing moves under the keyboard. Where a row's name
is boxes one over the other (a device's name over its model), what stands beside it is set the same way, its memory
over its storage; on a card they have the room to stand side by side. Two boxes that belong under a name together are
`.fields.beside`: on one line where the column has the room for both, one over the other where it has not, and they ask
the list for no room of their own (a file's folder and who its link lets in: a third of the list, the share
its name has, holds the two). A box with no room for a label says what it holds with an icon at its start
(`label.iconbox`: the folder a file is in). The place to add a mention (`input.addchip`) is as wide as its words where
it is typed in and not picked (a tag, a manager), and in a row of a list as wide as its column, whatever is typed in
it.

A place is written one way wherever a row has one, from the outside in, as the panel's stack stands: the building, the
room under it, and under that what holds the thing there, a rack or a cart (`.chips.place`). Where a list's rows are
one line each (a model's page) the same three stand on that line in the same order, so that in a list sorted by
location the rooms of one building line up. The building chosen in the panel is not named again in the rows. What a
file is for has a column of its own, and where that is a device its place stands under it in words, as the search says
it ("District Office, 107 – MDF"), not in a second column of links.

No box hides what is being changed in it. Notes, and a name where its place is narrow (a row of a list, a card, a
heading), are typed in a box that folds them as the page does when they are read, and is as tall as they are:
`{% grows %}` (`templatetags/assets.py`; on the map `notesBox`, `map.js`), the only textarea there is. What holds it
open is its words written again behind it (`.grows`, `core.css`), so nothing is measured. Notes keep the lines they are
typed on (`models.kept_lines`); a name (`one=True`) is one line of text however it folds, and Enter in it saves, as in
a box of one line (`ui.js` hears that Enter itself: a browser gives a textarea's to the text). A box of one line that
is narrower than what it holds (a place, a model: what is picked rather than typed) ends it in "…".

### Changes on the map wait for Save

`map.js` keeps what is changed there (see "nothing is saved until Save" in it) until Save, which sends it as one
`POST /api/floors/<id>/changes/`: every place and route that differs and what was typed into the panel, saved whole or
not at all. (What is placed new or deleted, a photo, a device's files, a switch port's state and a panel port recorded
by its own button go at once, as [the map's chapter](map.md#what-does-not-wait-for-save) says.) To show a change as a
save would bring it out (cables following a move, rooms snapped and checked) the map asks
`POST /api/floors/<id>/try/`, which works it out and saves nothing. Scripts that drive a copy do the same
(`Visitor.on_the_map` in `testing/visitor.py`, and what `testing/walk.py` types). The look ahead answers with the
floor as it would stand and with `mine`, the things of it that this page's own changes come to; everything else in the
answer is as it is saved, whoever saved it, and `map.js` takes it as saved (`takeIn`), so Save sends this page's
changes and nobody else's. With each thing it moves, Save sends where it stood and ran as the page last took the floor
as saved (`seen`, from `placeSeen`: never from what a panel asked for since). One that someone else has moved since
refuses the whole Save with a 409 that names it (`map_page.theirs`), as a form's `seen` does for what is typed; only
what the map moves is compared, of what the login may write. A Save with no `seen` (a script's) is taken as it comes.
What changes a room, a device or a wall jack from somewhere else (who is based in a room, from People; a cable run
patched at the panel; a switch port's state) marks it as changed too, so a panel opened before is refused rather than
putting the old state back.

### On the map, a marker's size goes by the distance

A marker is never drawn so large that a room's markers hide the room and its name. Close up (5 pixels to the foot and
nearer) it is whole. Farther out it shrinks with its room, but more slowly: each time the plan is halved, a marker loses
a third. The rule is one sum (`shareAt` in `map.js`), and a test walks it from close up to the largest floor there is:
it never grows on the way out, takes no step the eye would catch, and covers less than thirteen feet of the floor, not
half a classroom, for as long as it can shrink. The names give way in turn (`dodgeNames`): to a clear place in the room,
then to the number alone (`bare`).

A marker's size is written with its place (`Mark`, which puts a scale beside the library's own translation), and for
where a zoom is going as the zoom begins: the plan and what stands on it go there in the one motion, and the browser has
one thing to move for each marker, as it had before they changed size at all. Anything that goes by a marker's size (a
room's name, a card, what a pointer is on while something is placed or carried) asks for the size it is drawn at
(`drawnAt`, `drawnHalf`), the one place in the script that knows it; a marker's hover text alone is placed once, for a
whole marker, and brought nearer as it opens (`--nearer`).

What a small marker has no room for goes: the waves on its corner, where it is on Wi-Fi (`far`, a class on the map),
then its icon and its count, and the wall jacks with their cards (`dots`). It is then a dot of its type's color, as
large as its marker would be, and never under 8 pixels. A dot keeps its own card, where Labels is on and there is
room. What has to be found on a whole floor keeps its icon (17 pixels at the least): the network's own places (a rack,
and a switch or a patch panel standing outside one: `gear`), the one that is open, and one that would take what is being
placed or carried, which is ringed for as long as the pointer is on it as it is then drawn. A small marker takes a press
where it is drawn, with a little air: never in the box a whole one would stand in, which would take the presses meant
for the room around it.

Paper is not the screen: nothing on it can be pointed at or zoomed, so a printed floor has every marker with its icon
and every wall jack, whatever the screen showed, and the name of every room (`namesOnPaper`): as the screen writes it,
smaller (`fine`), up the room (`upright`), or a number or a letter (`keyed`) that the list printed with it explains.
What goes on it is asked first (`#printbox`, a `dialog.ask`): it begins as Layers has it, and the map is dressed for the
page as it prints (`wear`) and put back after, so nothing chosen for paper is kept on the screen.

### Long lists

`pages.some(rows, request.GET)` returns the rows to draw (100 to begin with, more with `?rows=`, and never more than
`pages.MOST`, 2,000, whatever the address asks: a list drawn whole was seconds of the server's time and a page of
megabytes), and `_more.html` renders the Show more and Show all links under the list (Show 2,000 under a longer one,
and at that many, how the others are reached). More of a list drawn, the row the reader was at stays where it stood
in the window (`ui.js`, `readingAt`), whatever the list comes back as: a column that came in with the new rows may
have made cards of it. Inventory's Cards are drawn the same way, a hundred cards at a time
(`inventory_page.cards_drawn`), and the model picker shows 150 of what it finds. What has to be read for a
whole list (an export, a sort by something that is not a column) is read by the batch (`pages.batches`): the database
takes only so many values in one question.

### Lists and their room

A list is never cut off, and never scrolls in a box of its own: it runs as long as it is, and the page is what
scrolls. One that fits its stage is marked `data-fits` by `stack.js` and keeps its headings in sight.
In a window narrower than 1536px (a laptop's) the columns stand a little closer and the boxes of a list being edited
ask for less (a bare name keeps the room its box has while editing, so that a list that can be edited as a list can be
read as one); narrower than 1440px an email address may fold at its @ and the line under a name folds sooner, so that
most lists fit beside the panel. (`breakable` says where an address may fold, and a folder's path: after a slash, in
any window.) Notes are never set in less than `--field-sm`, nor a file's name in less than `--label-wide`: a list that
cannot give them that is cards. What folds is running text: a date with its time, and a short answer, keep their line
(`td.when`, `td.one`), and so does what is counted under a state. A row's buttons stand on one line in any window;
those of `.actions.short` (a file's Download, a backup's) give up their words, read and edited alike, where the list
has less than 60rem, and have them again on a card; a list of files, which has the most columns, keeps no room there for
the Delete that Edit puts at a row's end (`th.kept.spare`). The line under a name is as wide as it is long up to
`--chip`; where the name has a share of the list, it folds within that (`small.folds`, and a file's); one that is a
sentence, of a row that stands for itself (Email logins), is `small.said` and stands in two lines of `--form`.

A list's rows become cards (if they can: `table.stack`) where the list has less room than its table needs, whatever
the window, and it is a table again where it has the room: three short columns stay a table beside the panel in a
window of 900px, a list of seven turns into cards as the panel beside it is widened. The list is a container (`list`),
and the rules for cards stand in `core.css` once, in a query of its room in its own ems; what its table needs (the
least width its columns can be set in) is read off the table by `stack.js` the first time it does not fit, and given
to the list as its font size, a tenth of it (`--cards-under`): from then on the stylesheet alone decides, as the
window or the panel changes width. On a phone (a window of 480px or less), and on a sheet of paper too narrow for the
columns, every list is cards; wider than that it is the list's room alone that decides, so a list of three columns is
a table on a tablet held upright. A card sets its labeled values side by side where it has room for two
(`--card-field` each) and one under the other where it has not, its name across its head; with room for two, what is
done with the row (its first `td.end`: Download, Map) stands at the card's top right, beside the name, and is still
reached after the values by the Tab key. Where a card has room for one value to a line, a row's counts share one
line, each with what it counts after it as a sentence would say it: the cell says the word, in the number it is of
(`data-unit="floor{{ n|pluralize }}"`: "2 floors", "150 rooms", "308 devices"; its `data-label` is the column's
heading, which a card has not), and they stand in thirds of the card, so in line from card to card.

A list whose rows cannot be cards scrolls sideways, marked `data-wide`, with a shadow inside the edge it runs under.
In a column where some rows show a picture and others a badge, the badge takes the class `wide` and stands in a
picture's room, so the names start level. `{{ thing.specs|parts }}` keeps each part of "8 GB · 256 GB" whole where a
line breaks.

### What waits for an admin

`b.due`, a small count after what leads there (accounts waiting for approval: Settings in the bar and in the account
menu, Users & permissions among the sections of Settings). In the bar it stands at the corner of the link, over it (on a
phone, of the account button, whose menu holds Settings), so that nothing in the bar moves for it.

### Small controls

`label.remove` marks a row to be deleted with the next Save, which asks first; with `data-says`, the question says what
goes with it, as the server worked it out for the page (a folder's files, a person's login and files, who is based in a
building); with `data-keeps` it takes off something that is kept (a device unassigned, a place no longer backed up to),
and Save does not ask. `label.drop` is the × that takes a chip off on Save; `input.addchip` adds one through the model
picker: a pill round its word, as small as the mentions beside it where it saves as soon as a model is picked
(`data-sends`). Where settings are only read (Edit is off), an empty box says "Not set" (the template writes it as the
box's placeholder), or what empty means where it means something ("This server").

Under a finger a button and a box to type in are 44 px tall (`--control`). What is only a mark is drawn the size it
always has: a badge, a swatch, a face, a file's mark (`--badge`, `--badge-lg`), and so is a pill that leads
somewhere; what can be pressed of these has its room round what is drawn, in a part that is not seen (`a.ref::after`,
`a.goto::after`, the × of a tag or a picture, a file's SHA-256). Mentions one over another are a finger's line apart (`--touch-line`, 36
px).

---

**Previous:** [Development](development.md) · **Back to:** [Documentation](README.md)
